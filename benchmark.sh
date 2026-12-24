#!/usr/bin/env bash
# Requires the full corpus. Run from the repository after ./check.sh.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
test -s data/corpus.tsv || { echo 'Run python3 scripts/corpus.py first' >&2; exit 1; }
for size in 1000 10000 4294967295; do
    build/ir tokens data/corpus.tsv --limit "$size"
done | tee results/tokens.txt
build/ir build data/corpus.tsv data/index.bin --raw data/plain.bin --zipf data/zipf.tsv | tee results/build.txt
build/ir build data/corpus.tsv data/exact.bin --no-stem | tee results/exact.txt
for index in index plain; do
    build/ir scan "data/$index.bin" | tee "results/scan-$index.tsv"
done
diff <(cut -f1,2,4 results/scan-index.tsv) <(cut -f1,2,4 results/scan-plain.tsv)
python3 scripts/measure.py
python3 scripts/quality.py
python3 scripts/zipf.py | tee results/zipf.txt
