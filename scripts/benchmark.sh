#!/bin/sh
# M1 benchmark: build the deterministic ~30K-word synthetic EPUB and time a full diagnose run.
# Usage: sh scripts/benchmark.sh [OUTPUT_ROOT]   (default ./runs)
set -eu
ROOT=${1:-./runs}
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$ROOT"
uv run python -c "import sys; sys.path.insert(0,'tests/fixtures'); import make_fixtures as m; m.build_large(__import__('pathlib').Path('$ROOT/bench-large.epub'))"
shasum -a 256 "$ROOT/bench-large.epub"
/usr/bin/time -l uv run manuscriptlab diagnose "$ROOT/bench-large.epub" --out "$ROOT/bench-$STAMP" 2> "$ROOT/bench-$STAMP.time" || true
grep -E "real|maximum resident" "$ROOT/bench-$STAMP.time"
uv run python -c "import json;m=json.load(open('$ROOT/bench-$STAMP/manifest.json'));i=m['inventory'];print(m['status'],i['eligible_words'],'words',i['sentences'],'sentences',m['evidence'])"
