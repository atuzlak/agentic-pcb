#!/usr/bin/env bash
# make_bundle.sh: tarball of the committed state of this checkout, to copy to Euler. Runs locally.
#   bash bench/harness/make_bundle.sh   ->  build/agentic-pcb-bench.tar.gz (a few MB)
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p build
git archive --format=tar.gz --prefix=agentic-pcb/ -o build/agentic-pcb-bench.tar.gz HEAD
echo "build/agentic-pcb-bench.tar.gz: $(du -h build/agentic-pcb-bench.tar.gz | cut -f1), commit $(git rev-parse --short HEAD)"
echo "copy:   scp build/agentic-pcb-bench.tar.gz euler:   then on Euler:  tar xzf agentic-pcb-bench.tar.gz && cd agentic-pcb/bench/harness && bash setup_euler.sh"
