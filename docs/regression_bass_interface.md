# Regression: extracted checks vs. the original bass-interface check script

Run 2026-12-17 with `tests/regression/compare_reference.py`. Both the original `scripts/check.py <phase>` and `agentic-pcb check <phase>` (profile mixed-signal-audio, variant baseline-bass-interface, fixture `tests/fixtures/bass-interface/agentic-pcb.yaml`) ran on the same reference checkout, each in a bubblewrap overlay whose writes are discarded. A phase counts as identical when both produce the same multiset of (PASS/FAIL, check name) results.

| phase | original: passed / results (exit) | agentic-pcb: passed / results (exit) | identical | same order | time original / new (s) |
|---|---|---|---|---|---|
| architecture | 9 / 9 (0) | 9 / 9 (0) | yes | yes | 0.2 / 0.3 |
| schematic | 206 / 206 (0) | 206 / 206 (0) | yes | yes | 66.4 / 73.0 |
| pcb | 13 / 13 (0) | 13 / 13 (0) | yes | no | 19.1 / 18.2 |
| firmware | 3 / 3 (0) | 3 / 3 (0) | yes | yes | 69.6 / 79.5 |
| jlcpcb | 15 / 15 (0) | 15 / 15 (0) | yes | yes | 0.1 / 0.2 |
| enclosure | 14 / 14 (0) | 14 / 14 (0) | yes | no | 32.4 / 30.5 |
| docs | 12 / 12 (0) | 12 / 12 (0) | yes | yes | 0.1 / 0.2 |
| final | 272 / 272 (0) | 272 / 272 (0) | yes | no | 197.1 / 199.5 |
| pcb_fix | 34 / 34 (0) | 34 / 34 (0) | yes | no | 17.9 / 19.6 |
| measurement_kit | 29 / 29 (0) | 29 / 29 (0) | yes | yes | 37.5 / 39.2 |
| sim_validation | 6 / 6 (0) | 6 / 6 (0) | yes | yes | 297.5 / 304.0 |

Files in the design folders of the reference checkout modified during the run: 0.

The reference is a live repository. Other work committed there during the run, outside the folders the checks use (only the top-level folders are named here): .git, docs (9 paths). The checks themselves wrote only into the discarded overlay.

Order differs only where a module reports its own preconditions first (for example `PCB file exists` comes from the board-rules module, after the layout-notes check); the gate decision does not depend on the order.

Limitation: the reference passes every gate, so this run compares passing results only. Failing paths are covered by the unit tests; a negative regression on a deliberately broken copy of the reference is still to do.
