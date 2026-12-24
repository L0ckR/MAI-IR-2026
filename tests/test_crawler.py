import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.crawler import initialize, normalize
from scripts.pg_local import local_postgres


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        validator = self.headers.get("If-None-Match")
        server.calls.append((self.path, validator, time.monotonic()))
        if self.path == "/robots.txt":
            self.send_response(server.robots_code)
            self.end_headers()
            self.wfile.write(b"User-agent: *\nDisallow: /private\n")
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{server.server_port}/outside")
            self.end_headers()
        elif self.path not in server.pages:
            self.send_error(404)
        elif server.etag and validator == server.etag:
            self.send_response(304)
            self.end_headers()
        else:
            self.send_response(200)
            if server.etag:
                self.send_header("ETag", server.etag)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(server.pages[self.path].encode())


class CrawlerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.pg = cls.enterClassContext(local_postgres(Path(work) / "pgdata"))
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        # The cluster is private to this test class. Isolate each test in its own schema.
        schema = self._testMethodName
        self.params = dict(self.pg, options=f"-csearch_path={schema}")
        self.db = psycopg.connect(**self.params, autocommit=True)
        self.addCleanup(self.db.close)
        self.db.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema)))
        self.server.pages = {"/": "<title>Первая</title>Текст"}
        self.server.calls = []
        self.server.etag = None
        self.server.robots_code = 200

    def run_bot(self, *, pages=10, refresh=3600, delay=0, success=True, seed=None):
        config = self.path / "crawl.yaml"
        config.write_text(yaml.safe_dump({
            "db": self.params, "source": {"name": "local", "seed": seed or self.origin},
            "logic": {"max_depth": 1, "max_pages": pages, "delay": delay,
                      "refresh_seconds": refresh}, "export": "docs.tsv",
        }), encoding="utf-8")
        result = subprocess.run([sys.executable, ROOT / "scripts/crawler.py", config],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if success:
            return (self.path / "docs.tsv").read_text(encoding="utf-8").splitlines()

    def test_normalization(self):
        self.assertEqual(normalize("https://SITE.test:443/a/b", "../я?q=2#x"),
                         "https://site.test/%D1%8F?q=2")
        for href in ["javascript:void(0)", "http://a:b@site.test/", "http://bad:port/"]:
            self.assertIsNone(normalize(self.origin, href))

    def test_local_cluster_restarts_with_queue(self):
        self.server.pages["/"] = '<title>Первая</title><a href="/two">Дальше</a>'
        self.server.pages["/two"] = "<title>Вторая</title>Продолжение"
        self.params = {"local_dir": "pgdata"}
        self.assertEqual(len(self.run_bot(pages=1)), 1)
        self.assertEqual(len(self.run_bot()), 2)
        self.assertEqual([x[0] for x in self.server.calls],
                         ["/robots.txt", "/", "/robots.txt", "/two"])

    def test_failed_schedule_update_rolls_back_page_and_links(self):
        initialize(self.db)
        self.server.pages["/"] = '<title>Первая</title><a href="/two">Вперёд</a>'
        self.db.execute("ALTER TABLE queue ADD CONSTRAINT force_failure CHECK (due = 0)")
        self.run_bot(pages=1, success=False)
        self.assertEqual(self.db.execute("SELECT count(*) FROM pages").fetchone(), (0,))
        self.assertEqual(self.db.execute("SELECT url,due FROM queue").fetchall(),
                         [(self.origin, 0)])
        self.db.execute("ALTER TABLE queue DROP CONSTRAINT force_failure")
        self.assertEqual(len(self.run_bot(pages=1)), 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM queue").fetchone(), (2,))

    def test_seed_list_and_origin(self):
        self.server.pages["/two"] = "<title>Вторая</title>Другой текст"
        self.run_bot(seed=[self.origin, "https://example.org/"], success=False)
        self.assertEqual(self.server.calls, [])
        self.assertEqual(len(self.run_bot(seed=[self.origin, self.origin + "two"])), 2)
        self.run_bot(seed="https://example.org/", success=False)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM queue").fetchone()[0], 2)

    def test_resume_depth_robots_redirect_dedup_and_export(self):
        self.server.pages["/"] = """<title>Один</title>
            <a href="/two#first">вперёд</a><a href="/two#again"></a>
            <a href="/copy"></a><a href="/private"></a><a href="/redirect"></a>
            <a href="//localhost:%d/outside"></a>""" % self.server.server_port
        self.server.pages["/two"] = self.server.pages["/copy"] = (
            "<title>Два\t&amp; три</title>Текст\nстатьи<script>x()</script><a href='/deep'></a>")
        self.assertEqual(len(self.run_bot(pages=1)), 1)
        lines = self.run_bot()
        self.assertEqual([x[0] for x in self.server.calls],
                         ["/robots.txt", "/", "/robots.txt", "/two", "/copy", "/redirect"])
        self.assertEqual(lines, [self.origin + "\tОдин\tвперёд",
                                 self.origin + "two\tДва & три\tТекст статьи"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pages").fetchone()[0], 3)
        self.assertEqual(self.db.execute("SELECT source,html FROM pages WHERE url=%s",
                                         (self.origin,)).fetchone(),
                         ("local", self.server.pages["/"].encode()))
        self.assertEqual(self.run_bot(), lines)
        self.assertEqual(len(self.server.calls), 6)

    def test_conditional_refresh(self):
        self.server.etag = '"v1"'
        first = self.run_bot(refresh=0)
        self.assertGreater(self.db.execute("SELECT fetched_at FROM pages").fetchone()[0], 0)
        self.db.execute("UPDATE pages SET fetched_at=1")
        self.assertEqual(self.run_bot(refresh=0), first)
        self.assertEqual(self.server.calls[-1][:2], ("/", '"v1"'))
        self.assertEqual(self.db.execute("SELECT fetched_at FROM pages").fetchone()[0], 1)
        self.server.etag = '"v2"'
        self.server.pages["/"] = "<title>Другая</title>Изменения"
        self.assertEqual(self.run_bot(refresh=0), [self.origin + "\tДругая\tИзменения"])
        self.assertGreater(self.db.execute("SELECT fetched_at FROM pages").fetchone()[0], 1)

    def test_hash_without_validators_and_delay(self):
        first = self.run_bot(refresh=0, delay=0.05)
        self.assertGreater(self.server.calls[1][2] - self.server.calls[0][2], 0.035)
        self.db.execute("UPDATE pages SET fetched_at=1")
        self.assertEqual(self.run_bot(refresh=0), first)
        self.assertEqual(self.db.execute("SELECT fetched_at FROM pages").fetchone()[0], 1)

    def test_robots_failure_preserves_pending_page(self):
        self.server.robots_code = 503
        self.run_bot(success=False)
        self.assertEqual([x[0] for x in self.server.calls], ["/robots.txt"])
        self.server.robots_code = 404
        self.assertEqual(len(self.run_bot()), 1)


if __name__ == "__main__":
    unittest.main()
