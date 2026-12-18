# Development log

Dated entries, newest last. Authors: Aleksandar Tuzlak, with Claude Code (Opus 5.5).

## 2026-12-17: first local skeleton

**Research**
- Surveyed tools for agent-made, readable KiCad 10 schematics ([docs/related_work.md](docs/related_work.md)).
  No open readability linter exists; SKiDL 3.0 + schematizer is the only open tool that draws readable
  KiCad 10 sheets from a netlist; the KiCad MCP servers (mixelpixx, kicad-mcp-pro) are the way to edit like
  a human; KiCad 11 (rc1 on 2026-12-16) brings the first schematic IPC API.
- Looked up the headless and configuration formats of Claude Code, Codex CLI, Gemini/Antigravity CLI, Grok
  Build (formerly Cursor), Copilot CLI and the open-source harnesses (opencode, goose, mini-swe-agent), their
  session-log and OpenTelemetry formats, and Euler's GPUs (no H100; PRO 6000 96 GB and A100 80 GB fit the
  30–120B open-weight models; GPU access needs a shareholder group).

**Built**
- Python package `agentic_pcb`: YAML phase graph, gate engine (`done` re-runs checks, frozen files hashed,
  limits tighten-only, attempts and blocking), one module per check extracted from the bass-interface check
  script, new checks `schematic_readability`, `project_hygiene` and a policy-driven `toolchain` check.
- Readability metrics on KiCad 10 files (23 scored metrics, renders for the visual review). Pin positions
  under rotation and mirror are verified against KiCad's own ERC in the tests.
- Budget (price table, month ledger, run/month/provider caps, pause and resume), recorder and tracking
  (run configuration with hashes, session-log and OTel ingestion, active time, summary, SQLite export).
- Agent-agnostic access: CLI, MCP server (official SDK 2.x), Claude Code plugin with hooks, AGENTS.md and
  CLAUDE.md from one source, reviewer launched as a fresh headless session of any configured agent (dry run
  by default; no agent was started).
- Profile `mixed-signal-audio`, variants (default, baseline, cross-vendor review, low cost, benchmark arms),
  role templates with an explicit visual schematic review, benchmark plan with device selection criteria.

**Regression and baseline**
- The extracted checks give the same PASS/FAIL results as the original script on all 11 phases of
  bass-interface ([docs/regression_bass_interface.md](docs/regression_bass_interface.md)). Both ran in a
  bubblewrap overlay whose writes were discarded; the reference checkout was not modified.
- bass-interface schematic readability: **43.5/100** ([docs/baseline_bass_interface.md](docs/baseline_bass_interface.md)).
  Main problems: label soup (0 of 753 signal pins wired to another part), no visible interfaces on the top
  sheet, 146 overlaps, 80 misoriented power symbols, decoupling drawn far from the ICs, a "generated from
  design.py, edit there" note on every sheet.

**Decisions**
- Gates in the core, hooks only as defence in depth, so every agent product meets the same gates.
- Our own readability metrics and KiCad reader (read-only), because nothing existing covers KiCad 10 and
  readability; writing stays with KiCad, MCP servers or schematizer.
- Recommended schematic approach: generate a first draft (SKiDL + schematizer), then the KiCad file is the
  source and is tidied through an MCP server, gated by the metrics and the visual review.
- Benchmark harness: opencode (pinned), goose as backup, mini-swe-agent as control; Euler vLLM as the
  zero-API-cost arm. Benchmark devices not chosen yet; selection criteria recorded.

**Open**
- Licence (MIT or Apache-2.0), KiCad 10 vs 11 as the minimum, the schematic approach, the reviewer vendor,
  the budget split between development and benchmark, Euler access and ETH's view on unattended agents.

## 2026-12-17 (later) — ngspice note, Euler result
- ngspice 45.2: plain `v(node)` in an AC `.meas` gives the real part, not the magnitude; use `vdb()`, `vm()` or `mag()`. A batch deck needs `.save`, and with `.ac` and `.tran` in one deck the AC `.meas` results can go missing (found while building the Euler check kit). The bass-interface decks are not affected: all their AC measurements use `vdb()` or `mag()`. agentic-pcb's rules and SPICE gate must state this.
- Euler: the author's account has public shares only, so it has CPUs but no GPUs (`srun --gpus=1` → "Invalid account or account/partition combination"). The check kit is in a separate local repo, `agentic-pcb-euler-check`.

## 2026-12-18 — Euler CPU test passed
- Compute job 25223637 (2026-12-17, during reduced capacity after the security maintenance): 35/35 PASS in 4 min 52 s on 4 cores. KiCad 10.0.9 and ngspice 44.2 run headless in Apptainer; Python 3.12 venv with kicad-splitplane works; Claude Code, Codex and Gemini CLIs install and start; compute nodes reach the APIs only through `eth_proxy`. Details and rules: `docs/euler.md`.
- The plain-`v()` real-part pitfall is confirmed on ngspice 44.2 as well.
- Next: the human-design baseline (readability check over open GitHub boards) as Slurm array jobs; the agentic-pcb package has to get onto Euler first (scp or the private GitHub repo).

## 2026-12-18 — Open now, commercial option kept open
- Decision by the author: agentic-pcb stays a free, open research project for now; whether anything commercial comes of it is decided after the first results (around summer 2027).
- Consequences now: permissive licence (MIT or Apache-2.0), no AGPL dependencies (kicad-mcp-pro is AGPL: use it only as an optional external tool, never vendored or imported), a contributor agreement before accepting outside code, and no commercial use of Euler.
