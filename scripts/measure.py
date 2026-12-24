"""Compare the same queries and retain a deduplicated pool for title judgments."""
import json
import statistics
import subprocess
from pathlib import Path

QUERIES = [
    "insulin pumps", "asthma children", "breast cancer screening",
    "kidney transplants", "multiple sclerosis", "diabetes retinopathy",
    "malaria vaccines", "hip fractures", "stroke && rehabilitation",
    "(asthma || allergy) !children", "the || and || of", "quadriceps impairment COPD",
]


def run(index, boolean=False):
    args = ["build/ir", "search", f"data/{index}.bin", "--limit", "5"]
    if boolean:
        args.append("--boolean")
    # Discard the first repetition to reduce cold-start effects.
    queries = QUERIES * 6
    proc = subprocess.run(args, input="\n".join(queries) + "\n", encoding="utf-8",
                          capture_output=True, check=True)
    records = {q: {"times": []} for q in QUERIES}
    for i, (q, response) in enumerate(zip(queries, proc.stdout.strip().split("\n\n"), strict=True)):
        head, *rows = response.splitlines()
        status, n, micros = head.split("\t")
        if status != "OK":
            raise ValueError(head)
        docs = [r.split("\t") for r in rows]
        result = records[q]
        if i >= len(QUERIES):
            if result["docs"] != docs or result["count"] != int(n):
                raise ValueError("unstable results")
            result["times"].append(int(micros))
        result.update(count=int(n), docs=docs)
    for result in records.values():
        result["median_us"] = statistics.median(result.pop("times"))
    return records


def main():
    variants = {"rank": run("index"), "raw": run("plain"),
                "exact": run("exact"), "boolean": run("index", True)}
    for q in QUERIES:
        for field in ("count", "docs"):
            if variants["rank"][q][field] != variants["raw"][q][field]:
                raise ValueError(f"compression changed {q}")
    sizes = {k: Path(f"data/{k}.bin").stat().st_size for k in ("plain", "index", "exact")}
    output = Path("results")
    (output / "queries.json").write_text(json.dumps({"sizes": sizes, "runs": variants},
                                                     indent=2, ensure_ascii=False) + "\n")
    with (output / "pool.tsv").open("w") as out:
        print("query", "doc", "title", sep="\t", file=out)
        for q in QUERIES[:8]:
            pool = {doc[0]: doc[2] for v in variants.values() for doc in v[q]["docs"]}
            for doc, title in sorted(pool.items(), key=lambda p: int(p[0])):
                print(q, doc, title, sep="\t", file=out)
    print("Compressed and fixed-size indices: 12 queries agree.")


if __name__ == "__main__":
    main()
