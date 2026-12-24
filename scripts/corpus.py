"""Build the medical-article corpus from four pinned peS2o shards (Python 3.11+)."""
import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen


REVISION = "2caeba1585aaafa3c965410d80af85b09ed11cd9"
BASE = f"https://huggingface.co/datasets/common-pile/peS2o/resolve/{REVISION}/v0/documents"
CHECKSUMS = (
    "7e9f524a417d58a59504a04cc03fd8fc9ed54ee09461bd77ff420f76096742dc",
    "8bf759b5d6ec8cad115921af0fe1ac85d2141893a3501599ecc171adc28fa2ed",
    "932e712c6760a6717f8df40de47c2a5990fe4825f7001c5d3fb0def8119aa2d2",
    "d10d58b250a2ec1f411edfbc1d4e53136ab92c1956f36666252273bef32fdbcb",
)


def fetch(directory, number, expected):
    target = directory / f"peS2o-{number:04}.json.gz"
    path = target if target.exists() else target.with_suffix(".part")
    if path != target:
        print(f"Downloading {target.name}", flush=True)
        with urlopen(f"{BASE}/{target.name}", timeout=90) as response, path.open("wb") as file:
            while chunk := response.read(1024 * 1024):
                file.write(chunk)
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch: {path}")
    if path != target:
        path.replace(target)
    return target


def article(record):
    meta = record["metadata"]
    if "Medicine" not in (meta.get("s2fieldsofstudy") or []):
        return None
    if meta.get("oa_license") not in {"CCBY", "CC0", "pd"}:
        return None
    url = (meta.get("oa_url") or "").strip()
    if not url.startswith(("https://", "http://")) or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        parts = urlsplit(url)
        if not parts.hostname or parts.username is not None:
            return None
    except ValueError:
        return None
    title, _, body = record["text"].replace("\x00", " ").partition("\n\n")
    title = " ".join(title.split())
    if not 10 <= len(title) <= 500:
        return None
    words = body.split()
    if len(words) < 2000:
        return None
    return url, title, " ".join(words), len(words), parts.hostname


def build(archives, directory):
    totals = Counter()
    sources = defaultdict(Counter)
    urls, titles, hashes = set(), set(), set()
    digest = hashlib.sha256()
    temp = directory / "corpus.tsv.tmp"
    with temp.open("wb") as out:
        for path in archives:
            print(f"Reading {path}", flush=True)
            with gzip.open(path) as src:
                for raw in src:
                    row = article(json.loads(raw))
                    if row is None:
                        continue
                    url, title, body, words, host = row
                    key = title.casefold()
                    text = body.encode()
                    fingerprint = hashlib.sha256(text).digest()
                    if url in urls or key in titles or fingerprint in hashes:
                        continue
                    urls.add(url)
                    titles.add(key)
                    hashes.add(fingerprint)
                    line = url.encode() + b"\t" + title.encode() + b"\t" + text + b"\n"
                    out.write(line)
                    digest.update(line)
                    for stats in (sources[host], totals):
                        stats.update(documents=1, raw_bytes=len(raw), text_bytes=len(text),
                                     words=words, tsv_bytes=len(line))
            print(f'{totals["documents"]} documents selected', flush=True)
    if not totals:
        raise ValueError("No matching articles")
    temp.replace(directory / "corpus.tsv")
    report = {
        "revision": REVISION, "sha256": digest.hexdigest(),
        "archive_bytes": sum(p.stat().st_size for p in archives),
        "total": totals,
        "sources": dict(sorted(sources.items(), key=lambda item: -item[1]["documents"])),
    }
    (directory / "corpus.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data"))
    args = parser.parse_args()
    raw = args.directory / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    files = [fetch(raw, i, sha) for i, sha in enumerate(CHECKSUMS)]
    result = build(files, args.directory)
    print(dict(result["total"]), result["sha256"])


if __name__ == "__main__":
    main()
