#!/usr/bin/env bash
# progress.sh: state of every run of matrix.csv (Euler login node). NOT RUN.
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=/dev/null
. ./bench.env
python3 - matrix.csv "$BENCH_RESULTS/runs" <<'PY'
import collections, csv, pathlib, sys
rows = list(csv.DictReader(open(sys.argv[1])))
res = pathlib.Path(sys.argv[2])
count = collections.Counter()
for r in rows:
    f = res / r["name"] / "status"
    st = f.read_text().strip() if f.is_file() else "missing"
    count[st] += 1
    print(f"{st:10} {r['name']}")
print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(count.items())) + f"  (of {len(rows)})")
PY
squeue -u "$USER" -n apcb-bench -h -o '%T' 2>/dev/null | sort | uniq -c || true
