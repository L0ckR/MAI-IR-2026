#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z "${VIRTUAL_ENV:-}" && -x .venv/bin/python3 ]]; then
    export PATH="$PWD/.venv/bin:$PATH"
fi
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build -V
python3 -B -m unittest discover -s tests -p 'test_*.py' -v
