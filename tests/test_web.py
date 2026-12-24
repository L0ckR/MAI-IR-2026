import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.web import open_server, result_title


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        tsv, index = work / "docs.tsv", work / "index.bin"
        binary = ROOT / "build/ir"
        tsv.write_text("".join(
            f"https://example.org/{i}?a=1&b=2\tСтатья <em>{i}</em>\tinsulin "
            f"{'asthma' if i == 1 else 'diabetes'}\n" for i in range(1, 52)
        ), encoding="utf-8")
        subprocess.run([binary, "build", tsv, index], check=True, timeout=15, capture_output=True)
        cls.server = cls.enterClassContext(open_server(binary, index, 0))
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        thread = threading.Thread(target=cls.server.serve_forever)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def get(self, status=200, **args):
        try:
            response = urlopen(self.url + "?" + urlencode(args), timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, status)
            self.assertEqual(response.headers.get_content_charset(), "utf-8")
            return response.read().decode()

    def test_form_and_empty_results(self):
        self.assertIn('role="search"', self.get())
        self.assertIn("Ничего не найдено", self.get(q="несуществующее"))

    def test_pagination_and_escaping(self):
        html = self.get(q="insulin", mode="b")
        self.assertEqual(html.count("<li>"), 50)
        self.assertIn("Найдено документов — 51", html)
        self.assertIn("q=insulin&amp;mode=b&amp;page=2", html)
        self.assertIn("Статья &lt;em&gt;", html)
        self.assertIn("?a=1&amp;b=2", html)
        html = self.get(q="insulin", mode="b", page=2)
        self.assertEqual(html.count("<li>"), 1)
        self.assertIn('start="51"', html)
        self.assertIn("← Назад", html)
        self.assertNotIn("Далее →", html)
        self.assertNotIn("href=", result_title("X", "javascript:alert(1)"))

    def test_modes_and_concurrent_queries(self):
        def count(mode):
            return self.get(q="insulin asthma", mode=mode).count("<li>")

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(count, "brbrbr")), [1, 50] * 3)

    def test_rejected_input_does_not_break_next_query(self):
        pid = self.server.engine.pid
        for args in ({"q": "insulin\n0\tb\tasthma"}, {"q": "x" * 513},
                     {"q": "asthma", "page": "-2"}, {"q": "insulin", "mode": "x"},
                     {"q": "(insulin &&"}):
            with self.subTest(args=args):
                self.assertIn('role="alert"', self.get(400, **args))
        self.assertEqual(self.get(q="asthma").count("<li>"), 1)
        self.assertEqual(self.server.engine.pid, pid)


if __name__ == "__main__":
    unittest.main()
