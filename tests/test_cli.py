"""Black-box checks against explicit relevance sets and an independent formula."""
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

IR = Path(os.environ.get("IR_BIN", "build/ir")).resolve()


def run(*args, text="", check=True):
    return subprocess.run([IR, *args], input=text, capture_output=True, encoding="utf-8",
                          check=check, timeout=15)


class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.docs = base / "docs.tsv"
        cls.packed, cls.raw, cls.plain = (base / name for name in ("packed", "raw", "plain"))
        cls.table = base / "freq.tsv"
        docs = ["insulin insulin diabetes", "diabetes stroke", "insulin asthma",
                "stroke asthma", "Ёлками", " ".join(["stroke"] * 130 + ["insulin"])]
        cls.docs.write_text("".join(f"https://example.org/{i}\tDoc {i}\t{x}\n"
                                    for i, x in enumerate(docs, 1)), encoding="utf-8")
        run("build", cls.docs, cls.packed, "--raw", cls.raw, "--zipf", cls.table)
        run("build", cls.docs, cls.plain, "--no-stem")

    def hits(self, query, *flags, index=None):
        output = run("search", index or self.packed, *flags, text=query + "\n").stdout
        head, *rows = output.strip().splitlines()
        self.assertTrue(head.startswith("OK\t"), head)
        return [(int(row.split("\t")[0]), float(row.split("\t")[1])) for row in rows]

    def ids(self, *args, **kwargs):
        return [i for i, _ in self.hits(*args, **kwargs)]

    def test_boolean(self):
        for query, ids in [("insulin diabetes", [1]), (" Insulin   &&   DIABETES", [1]),
                           ("insulin || stroke asthma", [1, 3, 4, 6]),
                           ("(insulin || stroke) asthma", [3, 4]),
                           ("stroke !insulin", [2, 4]), ("!!asthma", [3, 4]),
                           ("!(stroke || diabetes)", [3, 5]), ("unknown", []),
                           ("insulin && !insulin", []), ("!unknown", [1,2,3,4,5,6])]:
            with self.subTest(query=query):
                self.assertEqual(self.ids(query, "--boolean"), ids)

    def test_soft_rank_and_strict_filters(self):
        self.assertEqual(set(self.ids("insulin diabetes")), {1, 2, 3, 6})
        self.assertEqual(self.ids("insulin && diabetes"), [1])
        self.assertEqual(self.ids("insulin !stroke"), [1, 3])
        self.assertEqual(self.hits("!!insulin"), self.hits("insulin"))
        self.assertEqual(self.ids("insulin"), [1, 3, 6])
        self.assertAlmostEqual(self.hits("insulin")[0][1],
                               (1 + math.log(2)) * (1 + math.log(7/4)), places=8)

    def test_skipping_and_limiting(self):
        self.assertEqual(self.ids("insulin", "--offset", "1", "--limit", "1"), [3])
        self.assertEqual(self.ids("insulin", "--offset", "3"), [])

    def test_index_and_query_normalization(self):
        self.assertEqual(self.ids("елка"), [5])
        self.assertEqual(self.ids("елка", index=self.plain), [])
        self.assertEqual(self.ids("ЁЛКАМИ", index=self.plain), [5])

    def test_compression(self):
        for query in ("stroke", "!insulin", "ёлками", "asthma || diabetes", "doc"):
            self.assertEqual(self.hits(query), self.hits(query, index=self.raw))
        def checksum(path):
            rows = run("scan", path).stdout.splitlines()
            return [r.split("\t")[1:4:2] for r in rows]
        self.assertEqual(checksum(self.raw), checksum(self.packed))
        self.assertLess(self.packed.stat().st_size, self.raw.stat().st_size)

    def test_frequencies(self):
        table = self.table.read_text().splitlines()
        self.assertEqual(table[1], "1\tstroke\t132\t3\t132.000000")
        self.assertEqual(table[2], "2\tdoc\t6\t6\t66.000000")
        self.assertEqual(sum(int(row.split("\t")[2]) for row in table[1:]),
                         len(run("tokens", self.docs, "--print").stdout.splitlines()))

    def test_syntax_errors_do_not_stop_the_stream(self):
        errors = ["", "(", "x ||", "!()", "x & y", "x | y", "x)", "!" * 70 + "x",
                  "a " * 200, "x" * 4097, "|| x"]
        results = run("search", self.packed, text="\n".join(errors + ["insulin\n"])).stdout
        self.assertEqual(results.count("ERROR\t"), len(errors))
        self.assertIn("OK\t3\t", results)

    def test_corrupt_files_and_bad_tsv(self):
        path = self.docs.parent / "bad"
        path.write_bytes(self.packed.read_bytes()[:-1])
        self.assertNotEqual(run("scan", path, check=False).returncode, 0)
        self.assertNotEqual(run("build", "-", path, text="bad input\n", check=False).returncode, 0)
        for bad in ["u\tfirst\rtitle\tbody", "u\ttitle\tbody\0cut"]:
            self.assertNotEqual(run("build", "-", path, text=bad, check=False).returncode, 0)

    def test_prevent_overwriting_input(self):
        source = self.docs.parent / "source"
        alias = self.docs.parent / "alias"
        source.write_text("url\ttitle\tbody\n")
        alias.symlink_to(source)
        for target in [source, alias]:
            self.assertNotEqual(run("build", source, target, check=False).returncode, 0)
            self.assertEqual(source.read_text(), "url\ttitle\tbody\n")


if __name__ == "__main__":
    unittest.main()
