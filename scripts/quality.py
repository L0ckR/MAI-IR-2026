"""Binary title relevance. Unlisted documents in the original pool score zero."""
import csv
import json
import math
from pathlib import Path


def metrics(hits, relevant):
    labels = [int(int(row[0]) in relevant) for row in hits]
    dcg = sum(rel / math.log2(rank + 1) for rank, rel in enumerate(labels, 1))
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(relevant), 5) + 1))
    remaining, err = 1.0, 0.0
    for rank, rel in enumerate(labels, 1):
        err += remaining * (rel / 2) / rank
        remaining *= 1 - rel / 2
    return sum(labels) / 5, dcg, dcg / ideal if ideal else 0, err


def main():
    qrels = json.loads(Path("tests/relevance.json").read_text())
    runs = json.loads(Path("results/queries.json").read_text())["runs"]
    with Path("results/quality.tsv").open("w") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["mode", "query", "P@5", "DCG@5", "nDCG@5", "ERR@5"])
        for mode, data in runs.items():
            totals = [0.0] * 4
            for q, ids in qrels.items():
                scores = metrics(data[q]["docs"], set(ids))
                writer.writerow([mode, q, *(f"{v:.6f}" for v in scores)])
                totals = [a + b for a, b in zip(totals, scores)]
            writer.writerow([mode, "MEAN", *(f"{v/len(qrels):.6f}" for v in totals)])


if __name__ == "__main__":
    main()
