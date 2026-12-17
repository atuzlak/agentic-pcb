# Regression: extracted checks vs. the original bass-interface check script

Run 2026-12-17 with `tests/regression/compare_reference.py`. Both the original `scripts/check.py <phase>` and `agentic-pcb check <phase>` (profile mixed-signal-audio, variant baseline-bass-interface, fixture `tests/fixtures/bass-interface/agentic-pcb.yaml`) ran on the same reference checkout, each in a bubblewrap overlay whose writes are discarded. A phase counts as identical when both produce the same multiset of (PASS/FAIL, check name) results.

| phase | original: passed / results (exit) | agentic-pcb: passed / results (exit) | identical | same order | time original / new (s) |
|---|---|---|---|---|---|
| architecture | 9 / 9 (0) | 9 / 9 (0) | yes | yes | 0.2 / 0.3 |
| schematic | 206 / 206 (0) | 206 / 206 (0) | yes | yes | 66.4 / 73.0 |
| jlcpcb | 15 / 15 (0) | 15 / 15 (0) | yes | yes | 0.1 / 0.2 |
| docs | 12 / 12 (0) | 12 / 12 (0) | yes | yes | 0.1 / 0.2 |

Files in the reference checkout modified during the run: 1 (<bass-interface>/state/usage.json)

Order differs only where a module reports its own preconditions first (for example `PCB file exists` comes from the board-rules module, after the layout-notes check); the gate decision does not depend on the order.
