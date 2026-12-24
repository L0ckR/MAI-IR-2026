"""Crawl one origin and export unique HTML pages for the indexer."""

import argparse
import hashlib
import re
import sys
import time
from contextlib import contextmanager
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

import psycopg
import yaml

if __package__:
    from .pg_local import local_postgres
else:
    from pg_local import local_postgres

AGENT = "MAIIRBot"
MAX_BYTES = 8 * 1024 * 1024


def normalize(base, href):
    try:
        u = urlsplit(urljoin(base, href.strip()))
        if u.scheme not in ("http", "https") or not u.hostname or u.username is not None:
            return None
        host = u.hostname.encode("idna").decode("ascii")
        if ":" in host:
            host = f"[{host}]"
        if u.port is not None and u.port != (443 if u.scheme == "https" else 80):
            host += f":{u.port}"
        url = urlunsplit((u.scheme, host, u.path or "/", u.query, ""))
        escaped = quote(url, safe=":/?[]@!$&'()*+,;=%")
        return re.sub(r"%[0-9a-fA-F]{2}", lambda m: m[0].upper(), escaped)
    except ValueError:
        return None


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.body, self.links = [], [], []
        self.hidden = 0
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template", "noscript"):
            self.hidden += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "a" and not self.hidden:
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template", "noscript"):
            self.hidden = max(0, self.hidden - 1)
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if not self.hidden:
            (self.title if self.in_title else self.body).append(data)


def clean(parts):
    return " ".join(" ".join(parts).replace("\x00", " ").split())


class NoRedirect(HTTPRedirectHandler):
    # Redirects must pass the same origin and robots checks as ordinary links.
    def redirect_request(self, *args):
        return None


@contextmanager
def database(settings, root):
    """Use a managed local cluster or a regular libpq connection from YAML."""
    if "local_dir" in settings:
        if set(settings) != {"local_dir"}:
            raise ValueError("db.local_dir cannot be combined with server options")
        with local_postgres(root / settings["local_dir"]) as params:
            with psycopg.connect(**params, autocommit=True) as db:
                yield db
    else:
        if "path" in settings or not settings:
            raise ValueError("Specify db.local_dir or PostgreSQL connection parameters")
        with psycopg.connect(**settings, autocommit=True) as db:
            yield db


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS queue (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            url TEXT NOT NULL UNIQUE, depth INTEGER NOT NULL,
            due DOUBLE PRECISION NOT NULL DEFAULT 0, etag TEXT, modified TEXT);
        CREATE INDEX IF NOT EXISTS schedule ON queue(due, depth, id);
        CREATE TABLE IF NOT EXISTS pages (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            url TEXT NOT NULL UNIQUE, source TEXT NOT NULL,
            fetched_at BIGINT NOT NULL, html BYTEA NOT NULL, digest BYTEA NOT NULL,
            title TEXT NOT NULL, body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS by_hash ON pages(digest);
    """)


def crawl(db, cfg):
    logic = cfg["logic"]
    delay, refresh = float(logic["delay"]), float(logic["refresh_seconds"])
    depth_limit, limit = int(logic["max_depth"]), int(logic["max_pages"])
    starts = cfg["source"]["seed"]
    seeds = [normalize("", s) for s in (starts if isinstance(starts, list) else [starts])]
    source = cfg["source"]["name"]
    if not seeds or not all(seeds) or not source or min(delay, refresh, depth_limit) < 0 or limit < 1:
        raise ValueError("Invalid source or crawl limits")
    origin = urljoin(seeds[0], "/")
    if any(not url.startswith(origin) for url in seeds):
        raise ValueError("Use a separate database for each origin")
    with db.transaction():
        initialize(db)
        previous = db.execute("SELECT url FROM queue LIMIT 1").fetchone()
        if previous and not previous[0].startswith(origin):
            raise ValueError("Use a separate database for each origin")
        with db.cursor() as cur:
            cur.executemany("INSERT INTO queue(url,depth) VALUES(%s,0) ON CONFLICT(url) DO NOTHING",
                            [(seed,) for seed in seeds])

    opener = build_opener(NoRedirect)
    last_request = 0

    def get(url, headers):
        nonlocal last_request
        time.sleep(max(0, last_request + delay - time.monotonic()))
        last_request = time.monotonic()
        try:
            return opener.open(Request(url, headers={"User-Agent": AGENT, **headers}), timeout=20)
        except HTTPError as response:
            return response

    robots = RobotFileParser()
    start = time.time()
    for i in range(limit):
        row = db.execute("""SELECT url,depth,etag,modified FROM queue
                            WHERE due <= %s AND depth <= %s
                            ORDER BY due,depth,id LIMIT 1""", (start, depth_limit)).fetchone()
        if not row:
            break
        url, depth, etag, modified = row
        if i == 0:
            with get(origin + "robots.txt", {}) as response:
                if response.code == 200:
                    robots.parse(response.read(MAX_BYTES).decode("utf-8-sig", "replace").splitlines())
                elif response.code in (404, 410):
                    robots.parse([])
                else:
                    raise RuntimeError(f"robots.txt HTTP {response.code}, crawl suspended")
            delay = max(delay, robots.crawl_delay(AGENT) or 0)

        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        links, page, status = [], None, "robots.txt"
        try:
            if robots.can_fetch(AGENT, url):
                with get(url, headers) as response:
                    status = response.code
                    if status in (301, 302, 303, 307, 308):
                        links = [response.headers.get("Location", "")]
                    elif status == 200 and response.headers.get_content_type() == "text/html":
                        raw = response.read(MAX_BYTES + 1)
                        if len(raw) > MAX_BYTES:
                            raise ValueError("page larger than 8 MiB")
                        charset = response.headers.get_content_charset() or "utf-8"
                        page = Page()
                        page.feed(raw.decode(charset, "replace"))
                        page.close()
                        links = page.links
                        etag = response.headers.get("ETag")
                        modified = response.headers.get("Last-Modified")
        except (URLError, OSError, HTTPException, ValueError, LookupError) as error:
            page, status = None, str(error)
        print(status, url, file=sys.stderr)
        # Either both the page and its outgoing links are committed, or neither is.
        with db.transaction():
            if page:
                db.execute("""INSERT INTO pages(url,source,fetched_at,html,digest,title,body)
                              VALUES(%s,%s,%s,%s,%s,%s,%s)
                              ON CONFLICT(url) DO UPDATE SET html=excluded.html,
                              source=excluded.source,
                              digest=excluded.digest, fetched_at=excluded.fetched_at,
                              title=excluded.title, body=excluded.body
                              WHERE pages.digest != excluded.digest""",
                           (url, source, int(time.time()), raw, hashlib.sha256(raw).digest(),
                            clean(page.title) or url, clean(page.body)))
            if depth < depth_limit:
                for href in links:
                    child = normalize(url, href)
                    if child and child.startswith(origin):
                        db.execute("INSERT INTO queue(url,depth) VALUES(%s,%s) "
                                   "ON CONFLICT(url) DO NOTHING",
                                   (child, depth + 1))
            db.execute("UPDATE queue SET due=%s,etag=%s,modified=%s WHERE url=%s",
                       (time.time() + refresh, etag, modified, url))


def export_pages(db, path):
    # Stream results in insertion order, keeping the first URL for each HTML digest.
    with db.transaction(), db.cursor(name="export_pages") as cur:
        cur.execute("""SELECT url,title,body FROM pages
                       WHERE id IN (SELECT min(id) FROM pages GROUP BY digest)
                       ORDER BY id""")
        with path.open("w", encoding="utf-8") as out:
            for record in cur:
                print(*record, sep="\t", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    path = parser.parse_args().config
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    export = path.parent / cfg["export"]
    if export.resolve() == path.resolve():
        parser.error("Export and config paths must differ")
    if "local_dir" in cfg["db"]:
        pgdata = (path.parent / cfg["db"]["local_dir"]).resolve()
        if export.resolve().is_relative_to(pgdata):
            parser.error("Export must be outside PostgreSQL data directory")
    with database(cfg["db"], path.parent) as db:
        crawl(db, cfg)
        export_pages(db, export)


if __name__ == "__main__":
    main()
