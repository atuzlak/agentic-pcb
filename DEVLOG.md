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

## 2026-12-18 — Open research project, permissive licence
- agentic-pcb is a free, open research project under a permissive licence (Apache-2.0).
- Consequences: no AGPL dependencies (kicad-mcp-pro is AGPL: use it only as an optional external tool, never vendored or imported); outside contributions are welcome under the same licence.

## 2026-12-18 — Human-design readability baseline: Slurm array for Euler (built and tested locally, not run on Euler yet)
- Goal: where does bass-interface (43.5/100) fall among human-drawn KiCad schematics, and what is a realistic gate (80 was set by hand)? New folder `bench/human_baseline/`: repository selection, per-repository measurement, Slurm array, progress display, aggregation, bundle and setup scripts for Euler, offline tests. README there has the commands.
- Frame (GitHub REST repository search, 2026-12-18, unauthenticated, 159 requests in 17 min, nothing truncated): 10489 repositories from `language:"KiCad Schematic"` (37), `language:"KiCad Layout"` (4218; GitHub labels most KiCad repositories this way, so it was added to the brief's Schematic/topic queries) and `topic:kicad` (6368). Eligible 5496: no forks, last push on or after 2021-11-01 (4827 older repositories cannot hold a KiCad 6 file), at most 200 MB (165 larger), bass-interface itself excluded.
- 2026 split: new `topic:kicad` repositories were 385-544 per year in 2021-2025 and 2815 in 2026 (2155 since July). 2026 may include AI-generated designs, so the human baseline is repositories created up to 2025-12-31; 2026 is a separate stratum, reported apart as "2026, may include AI-generated designs", with bass-interface's percentile in both. Every line records creation, last-push and measured-commit dates; the summary also shows the baseline restricted to commits before 2026.
- Sample (seed 20261218, seeded hash order inside each stratum, prefix-stable): 1500 candidates created before 2026 (proportional to the 2703 eligible per creation year; 3x oversampling for about 500 usable) and 250 created in 2026 (of 2793; 2.5x for about 100 usable). Committed: `sample.csv`, `selection_meta.json`, `frame.csv.gz`.
- Measurement: shallow, blob-less, sparse clone of only `*.kicad_pro`/`*.kicad_sch` (no hooks, templates, credentials, symlinks, LFS, submodules), up to 10 projects per repository, each analysed in a `python -I` child (300 s limit) with exactly `readability.report.run(render=False)`; every file the parser opens must lie inside the clone (sheet paths such as `../x.kicad_sch` are refused before kicad-cli sees the project). kicad-cli runs through a wrapper: `apptainer exec --containall` of `kicad/kicad:10.0.9` on Euler, the native one locally (empty HOME, template library tables). Only metrics are kept; clones are deleted at once.
- Local test (laptop, chunk 0 = first 5 rows of the sample, run through `human_baseline.sbatch` with `module`/`apptainer` stubbed, kicad-cli 10.0.9 native): 14 s. hunes3d/kAIcad skipped (no KiCad files, a Python tool); cameo-5958/pokeboy 65.5 (KiCad 8, 111 symbols); n-nagmn/mictorHSMC skipped (4 symbols); nicojramos/nrf52840-ble-sensor-node 86.9 (KiCad 9, 48 symbols); desanv01/Flight-Controller-V1 71.1 (KiCad 9, 9 sheets, 328 symbols, 4 copies of the design). Four of the five are 2026 repositories. A KiCad 7 file read fine in a shakedown run. bass-interface through the same pipeline: **43.5**, all category scores identical to the baseline. A second run of the task skipped all five (resume works).
- Not changed: metrics, gates, parser. `pyproject.toml` runs `bench/` tests too (49 pass, 1 skipped as before).
- Found while testing: inside a container stand-in the kicad-cli wrapper could resolve `kicad-cli` to itself, so the wrapper now calls KiCad with the image's own PATH; my first bench `conftest.py` shadowed `tests/conftest.py` (removed).
- Assumptions: one project per repository (the largest by symbols) in the main distribution, all projects reported too; fewer than 5 symbols is not a design; a failed netlist export counts as parse_error (the decoupling metric would be missing, so the score would not be comparable); pre-KiCad-6 nightly files skipped.
- Open: the frame only sees repositories with the topic or a KiCad primary language (optional broader query `kicad in:name,description`); KiCad 6 files keep per-instance references in `symbol_instances`, which the reader does not use (matters only for sheets used more than once); git on Euler compute nodes is untested (the job falls back to `module load git`); the usable share is unknown until the run.

## 2026-12-18 — Human-design baseline measured on Euler
- Run on Euler (88 array tasks, about 10 min), 1750 sampled GitHub repositories, results in `bench/human_baseline/results/` (metrics only, no design files). Summary: `results/summary/summary.md`.
- Human baseline (repos created before 2026, n = 837 usable): median readability 70.1 (P25 62.0, P75 77.5). bass-interface (43.5, same pipeline) is at percentile 1.3: 11 of 837 score lower. Among large designs (200+ symbols, n = 49; median 59.6) 3 score lower, so the result is not only a size effect.
- Where bass-interface loses: connections (21.3, percentile 1.1: labels instead of wires, supply labels) and hierarchy (0, percentile 0.8: no interfaces on the top sheet). It is at or above the human median for grid and annotation.
- Gate as first proposed is not calibrated: only 2.5 % of human designs pass all its conditions, 19.4 % reach score 80; the zero-overlap (18.8 %), zero-crossing (28.9 %) and power-orientation (31.4 %) limits fail most human designs. Recalibrate before using it as a hard gate; candidates: score at or above the human median for the design's size class, plus human-level connections and hierarchy.
- 2026 repositories (n = 146): median 70.8, similar to the baseline; a different profile (more on-grid and fully annotated, less decoupling placement), which proves nothing about AI use.
- Caveat: the metrics and weights were written after seeing bass-interface's problems and are not yet validated against human ratings; this places designs on our scale, it does not validate the scale. Next: a small human-rating calibration.

## 2026-12-18 — First blind rating: the score needs rebuilding around wiring
- The author rated 30 blind schematics (`bench/human_baseline/rating/`). Score v0.1 agrees only weakly (Spearman 0.34); the share of label-only pins agrees strongly (−0.86), wired ratio +0.66; grid, orientation and annotation style carry no signal. Details: `bench/human_baseline/rating/analysis_rater_A.md`.
- bass-interface remains at the bottom on the axis that matters to the rater (wired ratio 0.0; lowest among large human designs 0.40).
- Next: score v0.2 (wiring-centred, size-aware, style metrics out or minor), validated on a fresh blind set and more raters before any gate uses it.

## 2026-12-18 — Score v0.2 failed its pre-registered validation
- Set 2 (30 new + 5 repeats, blind): v0.2 Spearman 0.52 (CI 0.20–0.75) vs target 0.60; v0.1 0.24. Criterion not met; v0.2 not adopted for gates. Rater consistent on repeats (MAD 0.4). Details: `bench/human_baseline/rating/analysis_set2.md`.
- Insight: framed, titled functional blocks make label-heavy MCU/connector sheets readable; the anti-pattern is small parts floating with labels and no block structure. v0.3 needs new metrics (label-only small parts, titled block frames) and a set 3.

## 2026-12-18 — Milestone 1: redraw engine, bass-interface redrawn with wires and proven identical
- Survey first ([docs/schematic_engine_survey.md](docs/schematic_engine_survey.md)): schematizer 0.3.0 (MIT) exists and places and routes the whole design in 3.5 s, but the drawing is not acceptable (flow reversed, ground symbols sideways, text over text, 378 items off grid, 8 four-way junctions, one of six seeds fails to route) and the file is in the KiCad 9 format. SKiDL 3.0.0 pulls in `inspice` (GPL-3.0-or-later). circuit-synth labels every pin; its "93/100" file is a memory benchmark with no wires and no labels. KiCad 10 has no schematic API (kicad-python marks it "KiCad 11"). Decision: own engine in `src/agentic_pcb/redraw/`, deterministic, KiCad as the judge.
- Engine: reads the source project as a circuit, places each framed block from its ICs, transistors and connectors outward (ground down, supplies up, series parts in line, feedback as loops), wires short open connections with a maze router, labels the rest, builds the top sheet with sheet pins. Symbols keep uuids and instance paths.
- Proof on the whole of bass-interface: KiCad netlists identical (417 components, 248 nets, 1110 pins; 32 cross-sheet nets renamed `X` -> `/X`), ERC 0 -> 0, score v0.1 43.5 -> 66.4, v0.2 17.7 -> 66.2, small parts connected only by labels 364 -> 17 of 402, pins wired to a part 0 -> 582. Details and pictures: [docs/milestone1_report.md](docs/milestone1_report.md). No human rating of the result yet.
- What failed on the way, and what it changed: (1) the first complete run had 6 shorted nets and 78 dangling wire ends although every step looked right; the netlist comparison found all of them, so it became part of the engine run and not an optional check. (2) Collision tests between groups let a wire pass over a pin where the joint was allowed to touch; the exemption now applies to wire ends only, and a last cell-by-cell check takes out any wire that would touch another net (4 wires on bass-interface) and reports it. (3) Decoupling capacitors on top and bottom supply pins could not be wired without crossing the neighbouring pins; they stand in a row next to the IC instead. (4) Feedback loops collided with their own pin stub and silently fell back to labels until the stub was drawn first. (5) A test design showed a no-connect flag moved off its pin: caught by the pin-type comparison.
- Decisions: cross-sheet signals go through hierarchical labels and sheet pins (the renames are accepted, net classes follow); supplies named like a voltage become power symbols; notes and frames of the source are kept; parts move to the frame of their neighbours, never to another sheet.
- Workflow: `agentic-pcb redraw`, gates `netlist_equivalence` and `erc_baseline`, variant `redraw`. Tests: 72 pass, 1 skipped; the original still scores 43.5 / 17.7.
- Open: sheet sizes (A1 for usb_audio), 131 crossings on the top sheet, islands around pin-mapped ICs, text overlaps, netlist-only input without a source drawing.


## 2026-12-18 — Structure metrics measured; they add little
- Baseline re-measured on Euler with the structure metrics (`bench/human_baseline/results_v03/`, same 1750 repos and commits). Against the 60 rated schematics (sets 1+2): label-only small parts share +0.26, titled frames +0.16, label-only pins at large parts per sheet +0.63, lookups per sheet +0.63, v0.2 +0.65 (pooled; set 2 alone 0.52).
- Cross-validated models (fit on one set, test on the other; leave-one-out on all 60) all land at about 0.6–0.7; the structure metrics do not improve on lookups + density. The hypothesis from three images (labels at MCU/connector pins are accepted inside titled blocks) is not supported by the data.
- Decision: no v0.3 for now. v0.2 stays an indicator (agreement about 0.5–0.65 with rater A), not a gate. The decisive test of the redraw engine is a blind human rating of the redrawn sheets.

## 2026-12-18 — Redraw engine passes its first human test
- Rating set 3 (pre-registered): redrawn bass-interface pages rated higher than the originals in 10 of 10 pairs (originals 1–2, redrawn 3–5); redrawn median 5 vs blind human pages 4. Both criteria met. Not blind for the bass pages (the rater is the author); one rater. Details: `bench/human_baseline/rating/analysis_set3.md`.
- Score v0.2 tracked the 15 blind human pages well (Spearman 0.84).
- Next for the engine: usb_audio (pin-mapped circuits), top-sheet crossings, sheet sizes; then blind raters who don't know the project.

## 2026-12-18 — AI rater: Claude models don't rate readability like the human rater
- Opus 5.5, Sonnet 5.5 and Haiku 5.5 rated the 95 items of rating sets 1–3 (same question and scale, 2 repetitions, Batch API, $2.45 of API credit). Spearman with rater A 0.25 / 0.14 / 0.23; pre-registered criterion (≥ 0.70) not met. Very consistent with themselves (93–96 %), scale compressed to 2–4. Details: `bench/ai_rater/analysis.md`.
- Consequence: no model as readability judge for now; the reviewer keeps looking at renders, v0.2 stays the indicator, human ratings stay the reference. Untested ideas: full-resolution tiles, pairwise comparisons (before/after) instead of absolute ratings.

## 2026-12-18/19 — Run driver, agent adapters, replay end to end (no run with a model yet)
- **Run driver:** `agentic-pcb run` drives the loop of bass-interface's CLAUDE.md generically: ready phases in parallel, work session, gate, review by a fresh session, retry with the findings up to the attempt limit, `done`, one commit per attempt and per finished phase; budget caps pause with the state saved, `resume` continues without repeating a session. Dry run by default. A work session that leaves the gate failing counts as an attempt; a session that did not run at all stops the run instead of using attempts; a review without a verdict line is never a pass.
- **Existing tools first:** Harbor (Apache-2.0) runs one agent per task in Docker and has no phase gates, and Docker is not available on Euler; Snakemake, Prefect and doit (MIT/Apache) run a graph but know nothing of attempts, verdicts, blocked phases or a budget pause, which already live in the gate engine. Decision: about 450 lines of our own driver on top of the engine; plain Slurm arrays as the outer loop on Euler (as in `bench/human_baseline`), and the SQLite export plus a small script as the collector.
- **Adapters:** Claude through the **Claude Agent SDK** (`claude-agent-sdk` 0.2.199, **MIT**, optional extra `claude`), because the plan's API credits cover the SDK and not Claude Code; it is now the agent of the `default` and `low-cost` variants, and `claude -p` stays available as agent `claude`. The headless CLIs keep their templates in `launchers.yaml`, now with parsers for the final message, the token usage and the reported cost (claude, codex, gemini, opencode). No adapter for Claude Managed Agents (the user's decision).
- **What was checked and what was not** ([docs/agent_adapters.md](docs/agent_adapters.md)): `claude` against `claude --help` of the installed 2.1.352; the SDK against the installed package (option and result fields; installed from the source distribution, 1.4 MB, so it uses the `claude` on PATH instead of bringing a 155 MB copy); codex, gemini and opencode against their sources and docs only (not installed here). **No session of any agent was started**, so every adapter is untested against a live session. Which credential draws on the plan's SDK credits (API key or the Claude Code login) is not known to this code: the runner refuses to start without `ANTHROPIC_API_KEY` unless `AGENTIC_PCB_CLAUDE_AUTH=login` is set on purpose.
- **Replay** ([docs/replay.md](docs/replay.md)): a replay agent copies the recorded files of each phase of bass-interface v1 into a fresh project and writes the review verdict from the gate checks. Result of the full run (no model, no network, 21 min 55 s): all 10 phases done; 22 sessions; the injected gate failure (schematic, 205 of 206 checks) and the injected review FAIL (jlcpcb) each led to a second attempt that passed; pause at the synthetic cap of USD 12 with exit code 3, `resume` refused without budget, continued after the cap was raised, without repeating a finished session; 23 commits; 165 recorded events; the reference checkout unchanged. The cost figures of the replay are synthetic. The same loop runs in seconds on made-up files in `tests/test_driver.py`.
- **Found by the replay:** `start` crashed in a project that already has a `docs/` or `firmware/` folder, because the role of that name was looked up as a path first. Fixed (only a profile may be a folder), with a test. And the release check demanded inner-layer Gerbers from every board, so no 2-layer board could have passed the general profile; it now takes the inner layers from the board there.
- **General profile:** the limits of the device (cost per unit and currency, layer count, outline, Extended part types) come from the `design:` block of the project file (`from: design.<key>` in phases.yaml), are frozen with it, and gate the run; `start` refuses while a required one is missing. The audio profile and its reproduction of bass-interface are unchanged.
- **Draft device specs** (`bench/specs/`, five levels, each marked draft; the user decides): USB-C 3.3 V supply, 5 V / 2 A step-down converter, USB sensor node, USB power monitor, USB-powered microphone preamplifier. Limits and cost figures are first proposals; nothing was run, built or measured.
- **Euler harness** (`bench/harness/`): Slurm array template, setup, image definition, run matrix, progress and collector. Files only: never submitted, no image built; the matrix and the collector were tried locally with made-up data.
- **Redraw engine in the schematic phase:** variant `redraw-auto` runs the step `redraw` between the work session and the gate. It calls `agentic-pcb redraw` (the engine's command, nothing else), writes the netlist and the ERC report of the session's drawing to `reference/`, and puts the redrawn sheets and the engine's copy of the project file in place if the engine accepts them and no readability score got lower; otherwise the session's drawing stays and the reason goes to the next session. Tested with the real engine on a small label-only schematic made up for the test and on bass-interface's ten sheets: all sheets replaced, `netlist_equivalence` and `erc_baseline` pass on the project afterwards. The ten-sheet test found that the project file must follow (the engine moves the net-class patterns of nets it renames; 21 nets lost their class without it). Not tested in a run with a model.
- **Assumptions:** two phases run at the same time by default and share one working copy (a commit of one can contain unfinished files of the other); gate checks and the redraw step run one after another; the replay copies the files as they are today, not the state at the end of each phase in 2026.
- **Spec files as inputs:** `init --spec-dir` freezes the files of the spec (`spec/limits.json`, `spec/acceptance.md`, `spec/sim_limits.json`) at start like SPEC.md, and a `gates:` block in the spec's `project.yaml` adds gates of the device after the variant's (levels 4 and 5: ngspice decks against `spec/sim_limits.json` in the schematic phase).
- **Profiles build on each other:** `extends: general` in a profile's `profile.yaml` inherits phases, files and rules; `add_checks` appends to a phase, `checks` replaces. `profiles/mcu-board` is the first (pin map, firmware required); it is a draft and has not been used for a design. The audio profile stands alone, unchanged.
- **Not done:** `agentic-pcb review --execute` still reads results the old way; the general profile itself has no simulation gate (levels 1 to 3 have no simulation limits); `spec/limits.json` is frozen but no check reads it (the bench limits are for the test plan and the later measurements).
- **First real run (the user's decision; nothing was started):** device `bench/specs/01-usbc-3v3-supply`, variant `pilot`: Sonnet 5.5 for architecture, schematic, layout and release, Haiku 5.5 for firmware and docs, Opus 5.5 as reviewer, 3 attempts, one phase at a time, cap USD 25 for the run and USD 100 for the month. The readability gate reports but does not block in `pilot`, because that gate is not calibrated (2.5 % of the human designs of the baseline pass all its conditions). Estimate from assumed session sizes and the price table, not from a measurement: 6 work sessions and 7 reviews, about 40 to 45 million tokens (almost all cache reads), about USD 19 if every phase passes at the first attempt and USD 25 to 45 with retries; the cap pauses the run at USD 25. Work sessions have shell access with the rights of the account that starts them: a container, a VM or a spare account is the safer place.
- **First real run, commands:** `agentic-pcb init <dir> --spec-dir bench/specs/01-usbc-3v3-supply --variant-name pilot --git`, then in `<dir>`: `agentic-pcb run` (dry run), `agentic-pcb run --execute --until architecture --max-sessions 2`, `agentic-pcb run --execute`. Needs the Agent SDK (`pip install -e '.[claude]'`) and `ANTHROPIC_API_KEY` (or `AGENTIC_PCB_CLAUDE_AUTH=login` on purpose). The `--until architecture` step is the cheap first test of the adapter against a live session (one Sonnet work session and one Opus review, about USD 3 by the same assumptions); then `agentic-pcb run --execute` continues.
- Disk: free space on / fell from 485 MB to about 310 MB during the replay run (the run itself writes to /tmp, which is memory; the files that had grown were other programs' caches and the sync journal of `~/ethEE`, not this repository) and was back at about 500 MB afterwards. A work folder for a real run should not be on this disk as it is.
- Tests: 124 passed, 3 skipped without the reference checkout (was 72 passed, 1 skipped). With the checkout (`AGENTIC_PCB_REFERENCE`) the three skipped ones pass too: the readability baseline, the redraw step on the ten sheets, and the replay through the driver (up to the schematic phase in 272 s, and all ten phases with `AGENTIC_PCB_REPLAY_FULL=1` in 29 min). The reference checkout was only read; its `git status` is unchanged.
