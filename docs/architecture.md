# Architecture

agentic-pcb is a gated, recorded workflow in which AI coding agents design a PCB from a written
specification. It generalises the workflow that produced bass-interface
(github.com/atuzlak/bass-interface): phases with dependencies, a deterministic check per phase, an
independent review per phase, and a "done" step that only passes when both pass. Three things are new:

1. **The gates live in the core, not in one agent product.** Any agent (Claude Code, Codex CLI, Gemini or
   Antigravity CLI, Grok Build/Cursor, an open-source harness) works through the same CLI or MCP server,
   and `done` re-runs the checks itself.
2. **Readable, editable schematics are a gate**, measured deterministically and reviewed visually.
3. **Everything is recorded and budgeted**, so that runs can be compared as a benchmark (models, agents,
   workflow variants) with cost per completed board as a headline metric.

Status: pre-alpha. The engine, checks, guards, budget, recorder and integrations exist and are tested,
and the extracted checks reproduce the reference results. The first run with models, pilot-01, went end to end on 2026-12-19 (see the README).

## Repository layout

```
src/agentic_pcb/
  cli.py            agentic-pcb command (status, ready, check, done, review, start, budget, ingest, ...)
  config.py         project file, profile, variant (with `extends`), gate composition
  phases.py         phase graph validation, topological order, state (.agentic-pcb/state.json)
  gates.py          Engine: start, run_checks, done, verdicts, budget, attempts and git snapshots
  freeze.py         hashes of frozen files; limits may be tightened, never loosened
  recorder.py       append-only JSONL event log per run
  tracking.py       run configuration, session-log / OTel ingestion, time statistics, summary, SQLite export
  budget.py         price table, usage normalisation, month ledger, per-provider caps
  launcher.py       command and prompt of a fresh headless session of the configured agent per role
  driver.py         run driver (`agentic-pcb run`): the whole loop unattended, parallel phases, pause and resume
  adapters/         how the driver gets one session done: Agent SDK runner, headless CLIs, replay (no model)
  poststeps.py      steps between a work session and its gate (the redraw step)
  guard.py          hook logic: never weaken a check, protect state/reviews, stop guard, prompt classes
  rules.py          AGENTS.md and CLAUDE.md from one source
  mcp_server.py     the same functions over MCP (official Python SDK, optional extra)
  sexpr.py, kicad/  KiCad file reader (read-only), kicad-cli wrapper, board helpers
  checks/           one module per check (registry), see below
  readability/      schematic readability metrics and report
  data/             price table, launcher templates, core rules
profiles/<name>/    phase graph, toolchain policy, spec template, limits schema, rules, prompt fragments
variants/           workflow variants (models per role, extra gates, budgets, reviewer vendor)
agents/             role templates (architect, schematic, layout, ..., reviewer)
integrations/       Claude Code plugin, MCP notes
bench/              human readability baseline, replay manifest, draft device specs, Euler harness (files, not run); scoring planned
tests/              pytest; regression against the reference design
build/              everything generated (ignored by git)
```

## Concepts

**Project file** (`agentic-pcb.yaml` in the design repository) names the profile, the variant and the
paths of the design files. `agentic-pcb init` writes one; `tests/fixtures/bass-interface/agentic-pcb.yaml`
maps the reference design.

**Profile** = what kind of board: the phase graph (`phases.yaml`), the toolchain policy, the spec
template, the limits schema for simulations, profile rules and prompt fragments. `profiles/general/` is the
default and makes no device-type assumptions; the limits of the device come from the project file.
A device-type profile can build on another (`extends: general` in its `profile.yaml`): it inherits the
phases, files and rules and only holds what it adds (`add_checks` appends to a phase's checks, `checks`
replaces them; its `rules.md` is rendered after the parent's). `profiles/mcu-board/` is the first one
(a draft, not yet used for a design). `profiles/mixed-signal-audio/` stands alone: its phases and checks
reproduce the bass-interface workflow exactly (architecture, schematic, pcb, firmware, release, enclosure,
docs, final, plus the round-1 phases). The manufacturing phase was called `jlcpcb` until 2026-12-19; the old
name is an alias, and runs that began with it keep it. The board house, assembly mode and parts source
(`design.fab`, `design.parts`) select the release checks, and `scope:` limits a project to part of the phase
graph ([manufacturing_and_scope.md](manufacturing_and_scope.md)).

In `phases.yaml` a check can apply only for some project values (`when: {fab.house: jlcpcb}`, `unless:`), a
phase can have `aliases:`, and `profile.yaml` maps the scope levels to phases (`scope_levels`). A profile that
extends another can rename its phases (`rename_phases`; the old name becomes an alias), drop them
(`remove_phases`) and set their order (`order`). `profiles/general-fine/` does this: general's phases split into
requirements, architecture, parts, schematic, simulation, placement, routing, firmware, release, docs, final, each
with a deterministic gate ([workflow_fine.md](workflow_fine.md)).

**Variant** = how the workflow runs: agent and model (and effort) per role, the reviewer's vendor and
strictness, extra or removed gates per phase, check options, attempt limit, budgets, prompt fragments.
Variants can `extend` each other. `baseline-bass-interface` reproduces the original gates; `default` adds
the readability and hygiene gates and budget caps; `cross-vendor-review` has the reviewer run on another
vendor's agent; `low-cost` uses cheaper models; `pilot` is `low-cost` capped for a first real run;
`redraw` and `redraw-auto` hold the schematic to an agreed circuit and let the redraw engine draw it.
`review_policy` says who reviews each phase: a role (for example a cheaper `reviewer-light`) or `gates` for no
review session; without it every phase has the reviewer. `pilot-fine` and `pilot-fine-gates` use it on the
`general-fine` workflow.

**Phase graph** (YAML):

```yaml
phases:
  schematic:
    deps: [architecture]
    agent: schematic            # role template in agents/
    freeze: ["{sim}/limits.json"]   # hashed when the phase is done
    checks:
      - {check: erc}
      - {check: ngspice_meas, sim_dir: "{sim}", limits: "{sim}/limits.json", min_decks: 3}
  final:
    deps: [docs]
    include: [architecture, schematic, pcb, ...]   # re-run every gate
```

**Checks** are functions registered by name (`@register("erc")`), each in its own module, each emitting
named PASS/FAIL results with details, writing only to `build/`. They were extracted from the bass-interface
check script and generalised: files, toolchain, erc, drc, board_stackup, splitplane, ngspice, jlcpcb,
script, firmware, enclosure_fit, cost_summary, decoupling, and new: **schematic_readability**,
**project_hygiene**, **toolchain** (policy-driven version check), **fab_package** and **package_agrees** (the
order package of any house, and its agreement with the board and the schematic). A crashing check is a failing check.

## The loop and its gates

```
agentic-pcb start          toolchain gate, run id, freeze SPEC.md and the project file, run config recorded
agentic-pcb ready          phases whose dependencies are done (empty while the run is paused)
  agent works on phase P   (its own agent product, through CLI or MCP)
agentic-pcb check P        gate checks, results to build/checks/P.txt and the event log
agentic-pcb review P       fresh headless reviewer session (dry run prints the command)
agentic-pcb verdict P      records reviews/P.md (VERDICT: PASS|FAIL) as one attempt
agentic-pcb done P         re-runs checks + frozen-file hashes + PASS verdict -> done; freezes P's files
```

- **`done` trusts nothing the agent says.** It re-runs the checks, verifies that frozen files are
  unchanged, requires a `VERDICT: PASS` written by a review, and requires the toolchain gate of `start`.
- **Never weaken a check.** SPEC.md, the project file and each phase's freeze files (for example
  `sim/limits.json`) are hashed. `refreeze` accepts a changed limits file only if every bound is the same or
  tighter; loosening needs a human at a terminal. Agent hooks (Claude Code) also refuse such edits before
  they happen, but the core check holds without them.
- **Attempts.** Each review verdict is an attempt (in a phase the review policy leaves to its gates, each
  gate pass recorded by `done` or the driver). After `max_attempts` failures the phase is `blocked`;
  phases that do not depend on it can continue, and the run ends with the block reported.
- **Snapshots.** An attempt is one review. With `git_snapshots`, `review --execute` first commits the
  design repository (`agentic-pcb: <phase> attempt <n>`), so every reviewed state can be restored; the
  readability report and renders of that attempt are kept in `build/attempts/<phase>-NN/`.

## Toolchain gate (newest stable versions)

The first gate of every run is `toolchain`: for each tool in the profile's `toolchain.yaml` it reads the
installed version and looks up the newest stable release (PyPI JSON, GitHub releases or tags, GitLab tags
for KiCad, Repology, apt, flatpak; release candidates and x.99 development versions are skipped). Results
are cached for a day in `build/cache/`.

Per tool the policy says `min` (hard floor), `outdated: warn|fail` and `optional`. The check writes
`build/toolchain.json` and `build/toolchain.md` (installed, latest, source, status) and is recorded in the
run configuration. **It never upgrades anything**; an outdated tool is a warning (or a failure where the
profile says so) for the user to act on. `--offline` skips the lookups.

## Run driver

`agentic-pcb run` drives the loop above without a person or an orchestrating chat session. It prints the
plan and every command by default; `--execute` starts sessions.

```
while phases are ready (independent ones in parallel, default 2):
    work session of the phase's role        one fresh session through an adapter
    gate checks                             fail: counts as an attempt, the failed checks go back to the role
    review by a fresh session               the driver writes reviews/<phase>.md from its final message
    FAIL: back to the role with the review  at most max_attempts attempts, then the phase is blocked
    PASS: done (checks again, frozen files) one git commit per attempt and one per finished phase
```

- **Bounded.** A work session that leaves the gate failing is an attempt, like a failed review, so the
  number of paid sessions per phase cannot exceed twice the attempt limit.
- **Budget.** Before every session the run, month and provider caps are checked, and what is left is
  handed to agents that can enforce it themselves (`--max-budget-usd`). At a cap the run stops with exit
  code 3 and its state saved (per phase: stage and findings); `agentic-pcb resume` and `agentic-pcb run
  --execute` continue without repeating a finished session.
- **A session that did not run** (agent not installed, no credentials, rate limit before any token) stops
  the run after one retry instead of using attempts. A review without a verdict line is never a pass.
- **Blocked phases** do not stop phases that do not depend on them; the run ends with exit code 4.
- **Adapters** ([agent_adapters.md](agent_adapters.md)): Claude through the Claude Agent SDK, the headless
  CLIs of `launchers.yaml` with parsers for their usage output, and a replay agent that copies the recorded
  files of a finished design, for testing the loop without a model ([replay.md](replay.md)).
- **Limits of the device** come from the project file (`design:` block, read by checks with
  `from: design.<key>`); `start` refuses while a required value is missing. The project file can also
  add gates of the device to a phase (`gates: {<phase>: {add: [...]}}`, after the variant's, never
  removing any) and name more files to freeze at start (`freeze:`); `init --spec-dir` fills both from a
  prepared spec (its `spec/` files, its simulation limits).
- **Steps between session and gate** (`driver.post_work` in the variant, `poststeps.py`). One exists:
  `redraw` (variant `redraw-auto`) runs `agentic-pcb redraw` on the schematic the session left, writes the
  netlist and ERC report of the session's drawing to `reference/`, and puts the redrawn sheets in place if
  the engine accepts them and no readability score got lower. The gates then judge what is in the project.
  A step that fails never stops the run; its reason goes to the next session if the gate fails.
- Exit codes: 0 complete or target reached, 1 not started, 3 paused, 4 blocked, 5 error, 6 stopped by
  `--max-sessions` or `--max-hours`.

## Agent-agnostic design

- **One rules source.** `agentic-pcb rules` renders `AGENTS.md` (core rules, phase table, profile rules,
  prompt fragments, budget) and a `CLAUDE.md` that only imports it (`@AGENTS.md`) and adds Claude-specific
  notes. Codex, Gemini CLI (`context.fileName`), Grok Build/Cursor, opencode, goose and Qwen Code read
  AGENTS.md natively.
- **Three ways in:** the CLI; the MCP server (`agentic-pcb mcp`: status, ready, check, done, review dry
  run, readability, budget); and the Claude Code plugin (role agents, skills, hooks, MCP config).
- **Reviewer launched by the core.** `agentic-pcb review P` builds the review prompt (role template,
  phase, gate output, strictness, visual-review instructions, prompt fragments) and starts a **fresh
  headless session** of the agent configured for the reviewer role (`claude -p`, `codex exec`, `gemini -p`,
  `agy -p`, `grok -p`, `copilot -p`, `opencode run`, `goose run`, `mini-swe-agent`, `qwen -p`) with
  read-only tools; the core writes `reviews/P.md` from the final message. Templates are in
  `src/agentic_pcb/data/launchers.yaml`. **By default this is a dry run** that prints the command; only
  `--execute` starts it.
- **Hooks are defence in depth.** The Claude Code hooks (PreToolUse, PostToolUse, Stop, SubagentStop,
  UserPromptSubmit) call `agentic-pcb hook ...`: refuse edits that loosen limits or touch frozen files and
  state, allow review files only for the reviewer, block stopping while phases are open (unless the run is
  paused for budget), record tool calls and human prompts. Other agents get the same protection from the
  core's `done`.

## Budget

The variant sets `budget_usd_per_run`, `budget_usd_per_month` and optionally
`budget_usd_per_provider_month` (for example `{anthropic: 100, openai: 0}`; 0 means "no credentials").
Usage comes from the agents' own reports (`claude -p` JSON, session transcripts, Codex rollouts, Gemini JSON,
OpenTelemetry), is priced with `data/token_prices.csv` (USD per million tokens: input, output, cache read,
5-minute and 1-hour cache writes, web search) and added to a month ledger in `build/ledger/YYYY-MM.jsonl`.

When a cap is reached the run is **paused**, not killed: the state is saved, `ready` returns nothing, the
stop guard lets the agent stop, and `agentic-pcb resume` continues once there is budget again (a new month
or a higher cap). `agentic-pcb summary` reports the cost per completed board.

## Tracking

Every run has an append-only event log (`.agentic-pcb/runs/<run>.jsonl`), a configuration snapshot
(`build/runs/<run>/config.json`), a summary (`build/runs/<run>/summary.json`) and can be exported with all
other runs into one SQLite file. Details in [tracking.md](tracking.md).

## Benchmark

The same engine runs the benchmark: a fixed spec, a fixed tool set and budget, and the variant decides the
agent and model per role. See [model_benchmark.md](model_benchmark.md) and `bench/`.

## Redraw engine (schematic drawing)

`src/agentic_pcb/redraw/` turns a circuit into a drawing: the circuit is decided first (netlist,
values, footprints), the drawing is produced from it and can be produced again. It is used in two
ways:

- as a command: `agentic-pcb redraw <src.kicad_sch> <out_dir>` redraws an existing project into a
  new folder and writes `<out_dir>/.redraw/redraw_report.md` (netlist comparison, ERC against the
  source, readability before and after). Exit code 0 only if the circuit is the same and ERC shows
  no new error;
- in the gate of a schematic phase: variant `redraw` adds `netlist_equivalence` (reference
  `reference/netlist.xml`), `erc_baseline` (reference `reference/erc.json`) and
  `schematic_readability`. The agent may then edit the drawing freely; the gate holds it to the
  agreed circuit. Both reference files are written by the command (`.redraw/source/<name>.netlist.xml` and `erc.json`;
  copy them to `reference/`).

| Module | Does |
|---|---|
| `kicad/netlist.py` | KiCad XML netlist (all components, also those kept off the board) |
| `netlist_equivalence.py` | compares two netlists; net names may differ, nothing else |
| `redraw/source.py`, `model.py` | circuit, blocks, notes and library symbols of a KiCad project |
| `redraw/layout.py`, `draw.py` | placement of a block from its hubs outward, on the 50 mil grid |
| `redraw/route.py` | connectivity, maze router, labels, wire clean-up, last check against shorts |
| `redraw/engine.py`, `write.py` | blocks on a sheet, top sheet with sheet pins, KiCad files |
| `redraw/proof.py` | the report; `checks/erc_baseline.py` and `checks/netlist_equivalence.py` are the gates |

### Interface of the engine

**Input**, one of three; the engine reads it and writes nothing next to it:

| Input | What it carries | Symbols, frames, notes |
|---|---|---|
| root `.kicad_sch` of a project | circuit and drawing | the project's own symbols (uuids and instance paths kept, so a board still belongs to the schematic), frames with titles and notes, title blocks |
| KiCad XML netlist (`kicad-cli sch export netlist --format kicadxml`) | circuit only | symbols from the installed KiCad libraries and `--symbols`; sheets from the netlist's sheet paths (large flat circuits are split); blocks formed by the engine |
| circuit description `.json` / `.yaml` (`agentic-pcb redraw --describe` prints the format) | parts with library symbol, value, footprint, fields; nets as lists of `REF.pin`; optional sheets, blocks with titles, notes, title block | as for a netlist |

A drawing whose hierarchy the engine cannot keep (more than one level, a sheet file used several
times) is drawn from its netlist instead, one sheet per sheet instance, and the report says so.

**Command:** `agentic-pcb redraw <input> <out_dir>` with `--no-route`, `--no-render`,
`--drop-comment REGEX`, `--replace OLD=NEW`, and for an input without a drawing `--symbols PATH`,
`--power-flag NET|auto`, `--name`, `--project FILE.kicad_pro`, `--erc-reference JSON`. Exit code 0
only if the netlist is identical and ERC shows no error that the reference does not have.

**Function:** `agentic_pcb.redraw.engine.redraw(src_root, out_dir, opts=None, verify=True) -> Result`,
then `agentic_pcb.redraw.proof.prove(src_root, result, render=True, dpi=100, erc_reference=None) -> dict`
(the report). `Result` holds `out_root`, `sheets` (statistics and paper size per sheet), `warnings`,
`comparison`, `renamed`, and `equivalent`. Keys of `opts`, all optional: `route` (default true),
`max_route` (70 grid units inside a sheet), `max_route_root` (200, top sheet), `text_replace`,
`drop_comments`, `flatten` (true), and without a drawing `symbols`, `power_flags`, `name`,
`project`, `sheet_parts` (60 parts per sheet), `rehome_units`.

**Output** in `<out_dir>`: a complete KiCad project (`.kicad_pro`, root and sub-sheets), and in
`.redraw/` the proof: `redraw_report.md` and `.json`, `netlist_equivalence.md`,
`source/<name>.netlist.xml` and `source/erc.json` (the reference files for the gates
`netlist_equivalence` and `erc_baseline`), `redrawn/` with the same for the new drawing.

**Guarantees and what is not promised.** Same components with all fields, same pins on the same
nets, same no-connect pins and net classes; only net names may change (a signal that crosses sheets
becomes `/sheet/NAME`; a net that is wired completely has its name written on a wire). A net class
that the source gives through a directive label, or through a wildcard that the new name no longer
matches, is kept by a pattern in the redrawn project file. The drawing is deterministic: the same
input gives the same files. Readability is
not guaranteed: the engine warns in the report where it had to fall back to names, and the
judgement stays with a human looking at the pages.

**Drawing rules in short** (details in [milestone2_report.md](milestone2_report.md)): signal flow
left to right, ground down, supplies up; every block in a titled frame; blocks packed on the
smallest standard paper that holds them; the top sheet in columns by signal flow with sheet pins
ordered for few crossings; a part with seven or more signal pins keeps signal names at its pins and
gets its small circuits (series resistor, pull-up, crystal, test point, decoupling) drawn at the
pin; decoupling of up to three capacitors at the supply pin, more in one row per supply.

Results and limits: [milestone1_report.md](milestone1_report.md),
[milestone2_report.md](milestone2_report.md); why no existing tool:
[schematic_engine_survey.md](schematic_engine_survey.md).

## What is our own code, and why

| Part | Why no existing tool |
|---|---|
| Gate engine, freeze, attempts | Agent products have hooks but no phase gates; copperhead keeps the loop inside one agent. The gates must hold for every agent and for the benchmark harness. |
| Readability metrics | No KiCad readability linter exists; ERC covers only a few aspects, mostly off by default ([related_work.md](related_work.md)). |
| KiCad reader | kiutils and kicad-sch-api do not support KiCad 10; KiCad 10 has no schematic API. Read-only and small; writing stays with KiCad and MCP servers. |
| Redraw engine | schematizer is the only open tool that places and wires from a netlist; tried on bass-interface, its output is not readable enough and is in the KiCad 9 format ([schematic_engine_survey.md](schematic_engine_survey.md)). KiCad still judges the result (netlist, ERC). |
| Run driver | Workflow engines (Snakemake, Prefect, doit) run a graph but know nothing of attempts, verdicts, blocked phases or a budget pause, which already live in the gate engine; Harbor runs one agent per task in Docker (not available on Euler) and has no phase gates. About 350 lines on top of the engine; Slurm arrays stay the outer loop. |
| Budget and ledger | Agent products report cost per session, not across sessions, agents and a month; caps per provider are needed for the benchmark. |
| Session-log ingestion | Each agent has its own format; OpenTelemetry covers part of it and is used where available. |

Everything else is delegated: KiCad and kicad-cli (ERC, DRC, netlists, renders), ngspice, kicad-splitplane,
CadQuery, poppler (rasterising), the MCP Python SDK, and the agents themselves.

## Open points

- KiCad 10 vs 11 as the minimum, schematic approach (see
  [schematic_readability.md](schematic_readability.md)), reviewer vendor and budget split.
- The mirror transform is tested against KiCad; real mirrored symbols from other designs should be added
  to the tests.
- The readability weights need calibration against human ratings.
- No run with a model yet. The loop itself has run end to end with the replay agent ([replay.md](replay.md)).
  The first real run should use the `pilot` variant on the smallest draft spec, within its cap.
