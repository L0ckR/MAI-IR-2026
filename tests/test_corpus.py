import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.corpus import article, build, fetch


def sample(host="one", title="A medical article", word="data"):
    return {
        "metadata": {"s2fieldsofstudy": ["Medicine"], "oa_license": "CCBY",
                     "oa_url": f"https://{host}.example/article"},
        "text": title + "\n\n" + (word + "\t\n") * 2000,
    }


class CorpusTest(unittest.TestCase):
    def test_title_and_word_boundary(self):
        item = sample(title="Clinical\ttrial\nresults")
        url, title, body, count, host = article(item)
        self.assertEqual((title, count, host), ("Clinical trial results", 2000, "one.example"))
        self.assertEqual(body, " ".join(["data"] * 2000))
        item["text"] = item["text"].removesuffix("data\t\n")
        self.assertIsNone(article(item))

    def test_rejects_bad_metadata(self):
        for key, value in [("s2fieldsofstudy", ["Physics"]), ("s2fieldsofstudy", None),
                           ("oa_license", None), ("oa_url", "file:///test"),
                           ("oa_url", "http://a\tb"), ("oa_url", "https://[bad")]:
            with self.subTest(key=key, value=value):
                item = sample()
                item["metadata"][key] = value
                self.assertIsNone(article(item))

    def test_duplicates_and_sizes(self):
        rows = [sample(), sample("two", "A MEDICAL ARTICLE", "trial"),
                sample("three", "Secondary study"), sample("one", "New heading", "trial"),
                sample("four", "New heading", "effects")]
        lines = [(json.dumps(row) + "\n").encode() for row in rows]
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with gzip.open(path / "docs.gz", "wb") as stream:
                stream.writelines(lines)
            stats = build([path / "docs.gz"], path)
            tsv = (path / "corpus.tsv").read_bytes()
            self.assertEqual(stats["total"]["documents"], 2)
            self.assertEqual(stats["total"]["raw_bytes"], len(lines[0]) + len(lines[-1]))
            self.assertEqual(stats["total"]["text_bytes"], (5 + 8) * 2000 - 2)
            self.assertEqual(stats["sha256"], hashlib.sha256(tsv).hexdigest())
            self.assertEqual(set(stats["sources"]), {"one.example", "four.example"})
            self.assertEqual([len(x.split(b"\t")) for x in tsv.splitlines()], [3, 3])

    def test_rejects_corrupted_archive(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            (path / "peS2o-0000.json.gz").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                fetch(path, 0, "0" * 64)


if __name__ == "__main__":
    unittest.main()
