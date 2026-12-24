"""Crawl one origin and export unique HTML pages for the indexer."""

import argparse
import hashlib
import re
import sqlite3
import sys
import time
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

import yaml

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
    db.executescript("""
        CREATE TABLE IF NOT EXISTS queue (
            url TEXT PRIMARY KEY, depth INTEGER NOT NULL, due REAL DEFAULT 0,
            etag TEXT, modified TEXT);
        CREATE INDEX IF NOT EXISTS schedule ON queue(due, depth);
        CREATE TABLE IF NOT EXISTS pages (
            url TEXT PRIMARY KEY, source TEXT, fetched_at INTEGER, html BLOB,
            digest BLOB, title TEXT, body TEXT);
        CREATE INDEX IF NOT EXISTS by_hash ON pages(digest);
    """)
    with db:
        previous = db.execute("SELECT url FROM queue LIMIT 1").fetchone()
        if previous and not previous[0].startswith(origin):
            raise ValueError("Use a separate database for each origin")
        db.executemany("INSERT OR IGNORE INTO queue(url,depth) VALUES(?,0)",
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
                            WHERE due <= ? AND depth <= ?
                            ORDER BY due,depth,rowid LIMIT 1""", (start, depth_limit)).fetchone()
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
        with db:
            if page:
                db.execute("""INSERT INTO pages VALUES(?,?,?,?,?,?,?)
                              ON CONFLICT(url) DO UPDATE SET html=excluded.html,
                              digest=excluded.digest, fetched_at=excluded.fetched_at,
                              title=excluded.title, body=excluded.body
                              WHERE pages.digest != excluded.digest""",
                           (url, source, int(time.time()), raw, hashlib.sha256(raw).digest(),
                            clean(page.title) or url, clean(page.body)))
            if depth < depth_limit:
                for href in links:
                    child = normalize(url, href)
                    if child and child.startswith(origin):
                        db.execute("INSERT OR IGNORE INTO queue(url,depth) VALUES(?,?)",
                                   (child, depth + 1))
            db.execute("UPDATE queue SET due=?,etag=?,modified=? WHERE url=?",
                       (time.time() + refresh, etag, modified, url))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    path = parser.parse_args().config
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    database = path.parent / cfg["db"]["path"]
    export = path.parent / cfg["export"]
    if export.resolve() in (database.resolve(), path.resolve()):
        raise ValueError("Export path must differ from the database and config paths")
    db = sqlite3.connect(database)
    try:
        crawl(db, cfg)
        with export.open("w", encoding="utf-8") as out:
            for record in db.execute("""SELECT url,title,body FROM pages WHERE rowid IN
                                        (SELECT min(rowid) FROM pages GROUP BY digest)
                                        ORDER BY rowid"""):
                print(*record, sep="\t", file=out)
    finally:
        db.close()


if __name__ == "__main__":
    main()
