#!/usr/bin/env bash
# Fetch each project of the rating set at the measured commit (sparse, KiCad files only),
# render all its sheets to PNG with kicad-cli, delete the clone. Nothing from the clone is executed.
set -u
OUT=${1:-build/rating}; CLONES=${2:-$(mktemp -d)}
mkdir -p "$OUT/img"
python3 -I -c 'import json,sys; [print(i["id"], i["repo"], i["commit"], i["project"], sep="|") for i in json.load(open(sys.argv[1]))["items"]]' "$OUT/manifest_private.json" |
while IFS='|' read -r id repo sha proj; do
  ls "$OUT/img/${id}"_p*.png >/dev/null 2>&1 && { echo "$id already rendered"; continue; }
  free=$(df -Pm / | awk 'NR==2{print $4}'); [ "$free" -lt 350 ] && { echo "stop: only ${free} MB free"; break; }
  d="$CLONES/$id"; rm -rf "$d"; mkdir -p "$d"
  export GIT_LFS_SKIP_SMUDGE=1 GIT_TERMINAL_PROMPT=0
  timeout 180 git -c core.hooksPath=/dev/null clone -q --depth 1 --filter=blob:none --sparse --no-checkout "https://github.com/$repo.git" "$d/r" || { echo "$id clone failed"; continue; }
  git -C "$d/r" sparse-checkout set --no-cone '*.kicad_sch' '*.kicad_pro' >/dev/null 2>&1
  if [ "$(git -C "$d/r" rev-parse HEAD)" != "$sha" ]; then
    timeout 180 git -C "$d/r" -c core.hooksPath=/dev/null fetch -q --depth 1 --filter=blob:none origin "$sha" || { echo "$id commit $sha not fetchable"; rm -rf "$d"; continue; }
  fi
  git -C "$d/r" -c core.hooksPath=/dev/null checkout -q "$sha" 2>/dev/null || git -C "$d/r" -c core.hooksPath=/dev/null checkout -q
  if timeout 300 kicad-cli sch export pdf -o "$d/sch.pdf" "$d/r/$proj" >/dev/null 2>&1; then
    pdftoppm -l 3 -r 130 -png "$d/sch.pdf" "$OUT/img/${id}_p"
    echo "$id ok: $(ls "$OUT/img/${id}"_p*.png | wc -l) page(s)"
  else
    echo "$id render failed"
  fi
  rm -rf "$d"
done
