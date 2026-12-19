# Copperhead and agentic-pcb: a comparison

State of 2026-12-19. Written for the owner of agentic-pcb, to decide what to adopt from Copperhead, what to
keep, and whether Copperhead can be one arm of the benchmark.

## Sources and method

- **[CH]** github.com/copperheadhq/copperhead, branch `main` at commit `95f401b` (2026-12-17), cloned on
  2026-12-19 and read as files only. Nothing of it was installed or run. Paths like `README.md` or
  `src/routing-engine/splice.ts` below are relative to that commit.
- **[CH docs]** the same pages as `docs/src/content/docs/` in [CH]; the published site docs.copperhead.sh was
  checked on 2026-12-19 for the CLI reference page.
- **[site]** copperhead.sh, read 2026-12-19.
- **[GH]** GitHub API on 2026-12-19: repository metadata, releases, issue and PR counts, contributors, the
  organisation's other repositories. npm registry and npm download API on the same day.
- **[#66]** github.com/copperheadhq/copperhead/issues/66 with all 121 comments, read 2026-12-19.
- **[HN]** news.ycombinator.com/item?id=49610059, "Show HN: Copperhead – Cursor for circuit boards",
  2026-09-08, 250 points, 115 comments; read 2026-12-19 through the hn.algolia.com API.
- **[boards]** github.com/copperheadhq/copperhead-555-oscillator, -tps5430-buck-converter,
  -stm32-data-logger, -quiet-orbit: READMEs and `docs/CHANGELOG.md`, read 2026-12-19.
- **[bench]** github.com/copperheadhq/copperbench README, read 2026-12-19.
- **[AP]** this repository as of commit `a99c1b5` (2026-12-19): README, `docs/`, `profiles/general/`, `src/agentic_pcb/checks/`,
  `bench/specs/`, `variants/`.
- **[pilot-01]** the finished run `pilot-01` (run id `20261219-010326-9c5fbe`): `summary.json`, `DECISIONS.md`,
  `reviews/`. Gallery: https://atuzlak.github.io/agentic-pcb-gallery/.

Where a claim could not be checked, it says so.

## Short answer

- They solve different problems. Copperhead is an **agent with its own tools**: it writes the schematic with
  a deterministic engine, places parts, routes with Freerouting and verifies with KiCad. agentic-pcb is a
  **judge and recorder around other agents**: phases, deterministic gates, an independent reviewer, budget
  and cost records, and a benchmark across agents and models.
- Copperhead is stronger at **making** the design files: tested, reproducible authoring tools, edit safety,
  change requests on existing boards, a large test suite and CI.
- agentic-pcb is stronger at **judging and recording**: an independent reviewer that the working agent cannot
  bypass, cost in USD with caps, parts with stock data, simulation limits, release checks, and one complete
  end-to-end run with a model (pilot-01), which Copperhead has not published for its own pipeline.
- The two fit together: Copperhead could do the design work in one benchmark arm while agentic-pcb's gates
  and reviewer judge it.

## Comparison table

| Dimension | Copperhead | agentic-pcb |
|---|---|---|
| What it is | An AI agent: own agent loop (TypeScript, npm package `copperhead`), CLI and REPL; models are "reasoning backends" | A gated, recorded workflow and benchmark; the agent product (Claude Code, Codex, ...) does the work with its own tools |
| How KiCad files change | `do`: anchored exact-match text edits, read-only parser. `create`: own IR `schematic.intent.json` compiled to `.kicad_sch` by a deterministic engine; board populated from the netlist, parts moved with a tool, copper from the router, pours from KiCad's filler | No write path in the core. Agents write files as they choose (pilot-01: kicad-sch-api and pcbnew scratch scripts). Optional redraw engine (netlist or description to a KiCad 10 project) in the `redraw` variants |
| Phases | 8 stages: spec, architecture, parts, schematic, layout, outputs, firmware, dev plan. Plus `do` and `sync` for changes to existing boards | architecture, schematic, pcb, firmware, release (order package for a chosen house), docs, final review; `scope` can stop at schematic, pcb or release; audio profile adds enclosure |
| Placement and routing | Grid packing, then the model places with `move_footprint`; Freerouting 2.6 headless on a scratch copy, new copper spliced in only if DRC adds no finding; survey on 11 public boards | None in the core. The layout agent places and routes (pilot-01: by hand with a pcbnew script, Freerouting not installed). Gates check the result |
| Verification | ERC after every mutation, DRC when the board changed, repair cycles then git rollback; docs-vs-schematic drift; constraint registry; legibility errors gate the schematic stage; footprints and pad nets compared with the schematic | Per-phase checks: ERC, DRC with schematic parity, footprint overlap, 3D models, silkscreen, stackup, order package vs board and schematic, stock, cost summary, ngspice limits, readability, hygiene |
| Independent reviewer | None in `create` or `do`: the working agent's `finish` is gated only by deterministic checks. `copperhead review` is experimental and needs `copperhead-tools`, which is not public (see below) | Every phase needs `VERDICT: PASS` from a fresh, read-only reviewer session, optionally of another vendor; the working agent cannot write reviews |
| Schematic readability | Engine draws by rules; 9 error-severity legibility families gate; 0–100 score; golden corpus in CI; one sheet per design | `schematic_readability` metrics, renders judged by the reviewer; baseline of 837 open designs and 3 human rating rounds; hierarchical sheets |
| Parts | Manifest with symbol and footprint checked against installed KiCad libraries, pins against pads; MPNs `UNVERIFIED` by default; no stock or price data; BOM export for JLCPCB, DigiKey, Mouser | Local JLCPCB catalogue (stock, price, Basic/Extended, snapshot date); stock check and Extended-part limit in the release gate; datasheets by web fetch |
| Simulation | None wired in; SPICE gate has a parser only (2 of 17 tasks done) | `ngspice_meas` gate with frozen limits that can only be tightened |
| Cost, time, interventions | Per stage: wall time, turns, tokens in/out; no USD, no money cap (turn cap only), no count of human inputs | USD by role, model and phase; active and wall time; human inputs by kind; caps per run, month and provider with pause and resume |
| Evidence | 4 example boards, none built; no published clean `create` run; a USD 50 bounty for one is open since 2026-07-24 | pilot-01: complete 7-phase run with models, USD 30.21, not built. Predecessor bass-interface (other workflow): built and measured |
| Agents and models | Anthropic API, OpenAI API, Claude Code (Agent SDK), Codex CLI, Cursor Agent CLI, any OpenAI-compatible endpoint (Groq, OpenRouter, Gemini, Ollama) | Claude Agent SDK (used in pilot-01); launcher templates for claude, codex, gemini, opencode, goose, qwen and others, not yet confirmed by a real run |
| MCP | `copperhead mcp`, experimental: 5 outcome-level tools, deliberately no file-edit tool | `agentic-pcb mcp`: status, ready, check, done, review (dry run), readability, budget |
| CI | `copperhead check` is LLM-free and network-free, `--json`, pre-commit hook installed by `init`; own CI runs about 1,700 test cases with KiCad 10 | `agentic-pcb check` and `readability` are deterministic but there is no CI workflow and no pre-commit hook in the repository |
| Licence | Apache-2.0, NOTICE file, CLA for contributions; paid cloud plans | Apache-2.0 |
| Maturity | v0.15.1, 15 releases since 2026-07-18, 466 commits, 25 contributors, 789 stars | Alpha, created 2026-12-17, 65 commits, one author, no release |
| Documentation | Docs site with concepts, workflows and detailed reference pages; honest maturity section; some gaps and a stale roadmap | README and about 15 docs; detailed, but with some drift (see the last section) |

## Notes per dimension

**What it is.** Copperhead calls itself "Cursor for circuit boards", an agent that "designs, documents, and
validates real PCBs from a prompt" ([CH] `README.md`). Its loop, tools and safety rails are its own; Claude
Code, Codex and Cursor are used "purely as a reasoning backend" ([CH] `README.md`, "Saved login"). It is run
by a company, Copperhead Private Limited ([CH] `NOTICE`), with paid cloud plans at USD 49 per user per month
and up ([site]). agentic-pcb does not design anything itself; it decides when a phase is done and records
what it cost ([AP] `docs/architecture.md`).

**How it changes KiCad files.** Three mechanisms in Copperhead:
- `do` on any repository edits `.kicad_sch` and `.kicad_pcb` "by anchored exact-match text replacement"; its
  s-expression parser "is strictly read-only" ([CH docs] `concepts/agent-loop.md`).
- In `create`, the model writes `schematic.intent.json` (parts, nets, subsystem groups, no coordinates) and a
  deterministic engine draws the sheet, "byte for byte" the same for the same intent; the agent's file tools
  refuse to edit an engine-drafted sheet ([CH docs] `reference/schematic-drafting.md`). The engine writes file
  format `20231120` (KiCad 8 syntax) ([CH] `src/kicad/emit.ts`).
- The board is populated from the schematic's netlist by a deterministic step that copies each footprint
  with its pad nets and schematic link ([CH] `src/kicad/populate.ts`); the model moves parts with
  `move_footprint` and may edit zones and the outline as text; the router writes copper and KiCad fills
  pours ([CH] `src/commands/create.ts`, stage 5 prompt).

The author's statement on HN that "copperhead operates on its own IR, which then compiles to KiCad files"
([HN]) is true for the schematic in `create`, not for `do`. agentic-pcb's `docs/related_work.md` still
describes Copperhead as "LLM text edits"; that was true before the drafting engine (archived as done on
2026-08-26, [CH] `openspec/changes/archive/2026-08-26-deterministic-schematic-drafting/`).

**Phases and scope.** Copperhead `create` has 8 stages, each a full agent loop with its own gate; a failing
gate stops the pipeline and a re-run resumes from repository state ([CH docs] `workflows/create-from-brief.md`).
Outputs are Gerbers, drill, DXF, STEP, SVG, `BOM.csv` and a JLCPCB BOM; firmware is a scaffold with `pins.h`;
the last stage is a bring-up plan. There is no cost-summary or order-package gate, no enclosure and no
assembly guide. agentic-pcb's general profile has 7 phases and can be limited by `scope`
([AP] `docs/manufacturing_and_scope.md`). Copperhead also covers changes to an existing board (`do`, `sync`);
agentic-pcb only reopens phases.

**Placement and routing.** Copperhead never lets the model write tracks. It exports the placed board through
KiCad's `pcbnew` to Specctra DSN, runs Freerouting headless on a scratch copy, imports the session, and
splices only new tracks and vias into the original file; a route that adds a DRC finding is not written
([CH] `README.md`, "Board routing"; `src/routing-engine/splice.ts`). Its routing survey on 11 public boards
routed 1,697 of 1,816 connections (93 %), 5 boards completely, and added no DRC finding on 10 of them; it also
lists the limits: power widths are a heuristic, no impedance or return-path awareness, large boards take
13–38 minutes ([CH docs] `reference/routing-survey.md`). The router reached `main` on 2026-12-10 and
was first released in v0.15.0 ([CH] git history of `src/routing-engine/route.ts`), so it is nine days old. agentic-pcb has no placement or routing tool. In pilot-01
the layout agent "created and routed [the board] by hand with KiCad's own Python API" in a scratch script,
because Freerouting was not installed ([pilot-01] `DECISIONS.md` D28).

**Verification.** Copperhead's two invariants: no edit tool exists until a validated OpenSpec proposal exists,
and no change counts as done until ERC (and DRC if the board changed) passes; after `maxRepairCycles` repairs
that did not help, the run rolls back to a git snapshot ([CH docs] `concepts/guardrails.md`). A
"sync-obligations ledger" refuses the commit while a drift check, a constraint counterpart or a decision-log
entry is missing. All of these are deterministic. Nobody but the working agent looks at the design: the code
itself says "nothing else in the run ever *looks* at the board" ([CH] `src/commands/create.ts`, comment above
`renderStageArtifacts`). The experimental `copperhead review` (model passes propose, deterministic verifiers
decide) calls an external `copperhead-tools` program ([CH] `src/review/tools-client.ts`); that package was not
found on npm or among the organisation's public repositories on 2026-12-19, so this review could not be
checked. agentic-pcb's `done` re-runs the checks, verifies frozen hashes and requires a PASS verdict written
by a fresh reviewer session with read-only tools ([AP] `docs/architecture.md`). In pilot-01 the reviewer
gave 9 FAIL verdicts out of 17 and found real faults that the gates had passed: silkscreen text below
JLCPCB's legible height, and schematic-parity warnings hidden because the gate runs DRC at error severity
([pilot-01] `DECISIONS.md` D39, D40). The price: the reviewer was USD 17.15 of the USD 30.21 ([pilot-01] `summary.json`).

**Schematic readability.** Copperhead's engine places power as symbols, decoupling beside its IC, connectors
at edges, two-pin parts on the pins they serve, and draws captioned group boxes; error findings in 9 families
(off-grid, symbol overlap, text collision, wire through symbol, out of frame, ungrouped symbol, unlabeled group,
group overlap, empty title block) block the schematic stage; a 0–100 score is advisory; golden sheets are
pinned in CI ([CH docs] `reference/schematic-legibility.md`, `reference/schematic-drafting.md`). The score's
reference values come from the 15 KiCad 10 demo projects; no human rating study was found. Engine output is a
single sheet; hierarchical output is open issue #207 ([GH]). agentic-pcb measures readability on any KiCad 10
schematic, has a baseline of 837 open designs and three pre-registered human rating rounds, and found that
AI raters do not agree with the human rater ([AP] `docs/roadmap.md`). Its default gate (score 80) is not
calibrated and does not block in the pilot variant ([AP] `variants/pilot.yaml`).

**Parts.** Copperhead's stage 3 writes a parts manifest; each part's symbol and footprint must resolve in the
installed KiCad libraries and its pins must match the footprint's pads ([CH] `src/kicad/parts/validate.ts`).
MPNs stay `UNVERIFIED` until checked, and the BOM export leaves unverified rows out ([CH] `README.md`,
"Ordering"). Stock, price and datasheet lookup are proposed but not implemented: 0 of 33 tasks of
`openspec/changes/add-part-research-tools/tasks.md`. The 555 example ships with "every part ... still marked
UNVERIFIED" ([boards] 555 README). agentic-pcb gives agents a local JLCPCB catalogue with a snapshot date and
gates stock and Extended parts at release ([AP] `docs/parts_data.md`). Pilot-01 shows why: the first
regulator chosen from memory had 2 pieces in stock.

**Simulation.** Copperhead has none in its pipeline. `src/kicad/spice.ts` parses a `## Simulation` block and
compiles `.meas` lines, but no module imports it and 15 of 17 tasks of the SPICE gate are open
([CH] `openspec/changes/add-spice-verification-gate/tasks.md`). On HN in September the author answered the
simulation question with "we are building tool plane integrations" ([HN]). One example board README mentions
an ngspice study ([boards] 555), which was done outside the pipeline. agentic-pcb's `ngspice_meas` gate with
frozen, tighten-only limits comes from bass-interface.

**Cost, time and interventions.** Copperhead writes a JSONL transcript and `summary.md` per run, and for
`create` a `REPORT.md`/`report.json` with wall time, turns, input and output tokens and response-cache replays
per stage ([CH] `src/commands/create.ts`, `writeRunReport`). There is no USD figure, no money cap (only
`maxTurns`, default 40 per run) and no count of human inputs; Cursor runs report 0 tokens ([CH docs]
`reference/configuration.md`). agentic-pcb prices every session, caps spend per run, month and provider, and
counts human inputs ([AP] `docs/architecture.md`, `docs/tracking.md`).

**Evidence.**
- Copperhead's README says the agent loop is "Implemented, not yet proven ... its acceptance tests need a live
  model and have not been observed passing end to end" ([CH] `README.md`, "Maturity").
- Bounty [#66] asks for one clean 8-stage `create` run. It is open since 2026-07-24. The latest progress
  reports in it reach stage 4 or 5; one comment sums up that the strongest earlier attempt "reached stage 4
  with clean ERC/DRC but then hit large structured-edit/provider failures". PRs #454 and #517 add offline
  tests with mocked models; #454 reports the live 8-stage run as "incomplete".
- Four boards are published as "Designed with copperhead. Never built: do not order expecting it to work"
  ([GH], organisation repositories). Their changelogs show `create` stages plus many person-directed `do`
  runs: 60 entries for the 555 oscillator, 119 for the TPS5430 buck. In the TPS5430 log, 31 entries record
  board commits "the person made ... with a pcbnew script ... outside copperhead do" (teardrops, stitching,
  sense trace) ([boards] TPS5430 `docs/CHANGELOG.md`). The 555 pipeline "stopped at stage 7 on a copperhead
  firmware-gate limitation" ([boards] 555 `docs/CHANGELOG.md`). No run cost or model is published for them.
- The home page shows three of them under "Boards made with Copperhead": "Each one started as a written brief
  and ended as a KiCad project with gerbers" ([site]). It does not say how much a person steered them. In the
  555 log the stage-8 bring-up plan was "written by hand because the pipeline stopped at stage 7".
- agentic-pcb: pilot-01 went through all 7 phases unattended with Claude Sonnet, Opus and Haiku 5.5:
  USD 30.21, 2.8 h active, 12.1 h wall, 10 of 18 attempts failed and were redone, and the log has 4
  human-input events (2 change requests, 2 operator edits) ([pilot-01] `summary.json`). It is a 14-part board
  and has not been built. bass-interface was built and measured, but with the hand-orchestrated predecessor
  workflow, not with agentic-pcb ([AP] `gallery/entries.yaml`). One run is one data point.

**Agents and models.** Copperhead selects a provider by prefix: `claude`, `gpt-5`, `claude-code`, `codex`,
`cursor`, `compat:<id>` ([CH docs] `reference/configuration.md`). Which providers have completed a full
`create` is not documented. agentic-pcb lets each agent product use its own tools; only the Claude Agent SDK
adapter has run for real ([AP] `docs/agent_adapters.md`). Copperhead can compare models inside one fixed loop;
agentic-pcb can also compare agent products.

**MCP.** `copperhead mcp` serves `copperhead_check`, `_do`, `_sync`, `_init`, `_doctor` over stdio, marked
experimental with a `0.` protocol major; there is "no file-edit tool, no raw KiCad tool" so a host agent
cannot skip the gates ([CH] `README.md`, "MCP server"). agentic-pcb's MCP server exposes its gate functions
and leaves editing to the host agent.

**CI.** `copperhead check` runs ERC, DRC, drift and spec validation with "no LLM calls and no network
requests", and `init` installs a pre-commit hook that runs it ([CH docs] `workflows/verify-and-sync.md`).
Copperhead's own CI installs KiCad 10 and runs 114 test files, about 1,700 test cases ([CH]
`.github/workflows/ci.yml`, `test/`). agentic-pcb has about 30 test files and no CI workflow.

**Licence.** Both Apache-2.0. Reuse of Copperhead code needs the licence text, the NOTICE content
("Copyright 2026 Copperhead Private Limited") and a note of changes (Apache-2.0 section 4). Contributing back
needs their CLA ([CH] `.github/cla/CLA.md`). Freerouting is GPL-3.0; Copperhead runs it as a separate program
and never bundles it ([CH] `README.md`), which agentic-pcb can do the same way.

**Maturity** ([GH], 2026-12-19). Copperhead: created 2026-07-18; v0.15.1 on 2026-12-15, 15 npm versions;
466 commits on `main`; 25 contributors; 789 stars, 187 forks; 154 open and 66 closed issues; 268 open and 118
merged PRs (many bounty-driven); 1,569 npm downloads from 2026-11-19 to 2026-12-18; last push 2026-12-17.
Commits per month: July 232, August 94, September 94, October 5, November 12, December 29. About 40,000 lines
of TypeScript in `src/`. agentic-pcb: created 2026-12-17, 65 commits by one author, about 17,000 lines of
Python, 0 stars, no release.

**Documentation.** Copperhead's README has an honest maturity section, and the docs explain the drafting
rules and the routing results with their limits in detail. Gaps: the CLI reference (repo and docs.copperhead.sh)
does not list `review`, `export`, `mcp` or `skill`; `ROADMAP.md` still describes the state of July (v0.3.0);
HN commenters found the website copy machine-written ([HN]). agentic-pcb's documents are detailed but have
drift of their own (last section).

## 1. Where Copperhead is clearly better, and what to adopt

1. **Deterministic tools for the board.** Board populate from the schematic, rotation-safe part moves, routing
   with Freerouting, DRC-guarded splicing and zone refill are fixed, tested code in Copperhead. In agentic-pcb
   each run's agent improvises them: pilot-01 used scratch scripts for the schematic (D20), the board and its
   routing (D28), the JLCPCB CSVs (D37) and silkscreen positions (D38, D39), none kept in the project.
   **Adopt:** an `agentic-pcb route` tool (CLI and MCP) built from Copperhead's routing step: reuse
   `src/routing-engine/specctra-helper.py` (Python, 1,646 lines, runs in KiCad's interpreter; DSN export, SES
   import, tidy, ground stitching) and `src/kicad/refill-zones.py` as files with attribution, and port the
   splice and "no new DRC finding" rule from `splice.ts`/`route.ts`. Also port the populate step
   (`src/kicad/populate.ts`: footprints with pad nets and schematic links, no GUI needed), which pilot-01 had
   to write ad hoc because kicad-cli 10 has no "update PCB from schematic".
2. **Edit safety.** A git snapshot before each change and a rollback when verification cannot be repaired;
   a cap on repair cycles that did not help. agentic-pcb commits each attempt but leaves a failed state in
   place. **Adopt** as an option of the run driver: roll back to the last passing commit after a failed
   attempt, or at least start the next attempt from it.
3. **Readable diffs for reviewers.** `copperhead pcb textconv` prints a board one fact per line for `git diff`
   ([CH] `src/pcb-ir/textconv.ts`). The pilot-01 pcb reviewer worked from raw `git diff`s of the board file to
   confirm that no segment, via, zone, pad or footprint line had changed ([pilot-01] `reviews/pcb.md`). **Adopt** the idea (or the code) for review bundles.
4. **Changes to an existing board** (`do`, `sync`) with LLM-free drift checks between design docs and the
   schematic, a pre-commit hook and CI. agentic-pcb has no CI and no change-request flow. **Adopt** a CI
   workflow that runs `pytest` and the deterministic checks; consider a drift check for BOM and pinout tables.
5. **Engineering scale:** 15 releases, about 1,700 tests, KiCad 10 in CI, broad provider support including
   local models. Not something to copy, but a reason to reuse their tested parts instead of rewriting them.

## 2. Where agentic-pcb is clearly better

1. **An independent reviewer that the working agent cannot bypass.** Copperhead's gates are deterministic only,
   and its own code notes that nothing looks at the board. In pilot-01 the reviewer caught real faults that
   every gate had passed. Copperhead's grounded review depends on a tool that is not public.
2. **Evidence of a complete run with a model**, with cost, time, attempts and interventions recorded
   (pilot-01). Copperhead has not published one for `create` after five months; two of its four example boards
   (TPS5430, 555) show person-directed runs and steps done by hand, and no board's cost is published. Neither project has built a board made
   by its current tool.
3. **Cost accounting and caps in money**, per role, model and phase, with pause and resume, and human inputs
   counted. Copperhead counts tokens and turns only.
4. **Parts with stock data** and a release gate that checks the order package against the board and the
   schematic (layer count, outline, drill hits, BOM and CPL rows, stock, Extended parts). Copperhead leaves
   MPNs unverified and its fab release gate is 1 of 16 tasks done.
5. **Simulation limits as a gate** that can only be tightened. Copperhead has no simulation in the pipeline.
6. **Agent-agnostic gates and a benchmark across agent products**, not only models. **Readability measured
   against human ratings** and a large baseline, and **hierarchical** schematics.

Caveats: agentic-pcb is three days old, has one author and one completed run on a small board, and its
authoring step is weak (point 1 of section 1). Its non-Claude adapters have not run.

## 3. Copperhead as one arm of the benchmark

Feasible. Copperhead does the design work through `copperhead create`; agentic-pcb's gates and a fixed judge
assess the result; cost and time are recorded the same way as for the other arms. The licence allows it; no
Copperhead code needs to be imported. What the adapter needs, from [CH] `README.md`, `src/cli.ts` and
[CH docs] `reference/cli.md`, `reference/configuration.md`:

1. **Toolchain in the arm's image:** Node 20 or newer, `npm install -g copperhead@0.15.1` (pinned), the OpenSpec
   CLI (`copperhead doctor` checks it; the spec gate needs it), KiCad 10 with its Python `pcbnew`, Java 25 or
   newer and a pinned Freerouting 2.6 jar (`router.freeroutingJar`), git with an author identity (a missing
   identity killed stage commits, [#66]). Record all versions in the run configuration.
2. **Brief from the spec.** Copperhead reads a brief with "What it is / Must do / Budgets / Constraints / Out of
   scope" ([CH docs] `workflows/create-from-brief.md`). Convert each benchmark `SPEC.md` once, by a fixed rule,
   and freeze and hash the brief like the spec. Put numeric limits into `.copperhead/config.json` `budgets` with
   units in the names. The conversion is lossy; record what was dropped.
3. **Project setup:** fresh git repository with an empty baseline commit (rollback needs it),
   `.copperhead/config.json` with `schematic`, `board`, `docs`, `model`, `maxTurns`, `router`; KiCad paths equal
   to the `paths:` of `agentic-pcb.yaml` so the gates find the files.
4. **Running unattended:** `copperhead --repo <dir> --plain create --brief brief.md --model <m>` without a TTY
   (then a turn-budget stop fails and restores instead of asking, [CH] `src/cli.ts`). Exit 0 means all stages
   done, 1 a stop. `create` resumes from repository state, so the adapter re-invokes it up to a fixed limit and
   counts each invocation as a session. A stop for a constraint conflict or a missing footprint ([CH]
   `src/cli.ts`, `create` description) needs a human decision: count it as an intervention, or end the run as
   not completed (fairness rule 6 of `docs/model_benchmark.md`).
5. **Model:** `claude-<id>` (Anthropic API) or `compat:<id>` give token counts; `claude-code:<id>` uses a
   saved login; `cursor` reports 0 tokens and is unusable for cost. Use the same model as the arm it is compared
   with.
6. **Cost and caps:** Copperhead has no money cap. The adapter reads tokens per stage from
   `.copperhead/runs/report.json` and the JSONL transcripts, prices them with `data/token_prices.csv`, and stops
   the process when the run cap is reached. Unclear without a run: whether provider cache-read and cache-write
   tokens are in the transcripts (the report's "cache" column counts Copperhead's own response replays).
7. **Phase mapping and gates:** spec-seed and architecture → architecture; parts and schematic → schematic;
   layout-draft → pcb; outputs → release; firmware → firmware; dev plan → docs. Copperhead does not produce
   agentic-pcb's named documents, `cpl.csv`, `stock_check.csv`, `cost_summary.json` or renders. Use a dedicated
   profile that keeps the gates both can be held to (ERC, DRC with parity, footprint overlap, stackup and
   outline, readability, Gerbers vs board with `paths: {fab_dir: outputs}`) and report the missing artefacts
   as missing, not as passed.
8. **Review:** run agentic-pcb's fixed judge on each mapped phase after Copperhead finishes. Two variants are
   possible and should be named separately: (a) Copperhead as it is, judged at the end; (b) Copperhead inside
   the attempt loop, where a FAIL review is passed back as `copperhead do "<findings>"`, at most 5 attempts.
9. **Records:** keep `.copperhead/runs/` (transcripts, `REPORT.md`, `report.json`) as attempt artefacts and
   import its events into the event log. Copperhead redacts keys in transcripts; the Codex provider's own logs
   are outside that redaction ([CH] `README.md`).

Expect early failures that are not the model's: [#66] and the repository's `pipeline-run-logs/` report
stalls in stages 1 and 4, and issue #235 one in stage 3 with the Codex provider.
A first run on the smallest spec (pilot-01's) within a small cap would show whether the arm is usable.

## 4. What agentic-pcb duplicates ("existing tools first")

1. **The redraw engine vs Copperhead's drafting engine.** Both turn a netlist into a KiCad schematic by fixed
   rules, prove the result by a netlist round trip, and were tested on the KiCad demo projects ([CH]
   `manual-tests/real-designs/README.md`; [AP] `docs/architecture.md`, "Redraw engine"). Copperhead's has had
   five months of work, multi-unit symbols, a golden corpus in CI and a legibility gate. The survey of
   2026-12-18 ([AP] `docs/schematic_engine_survey.md`) did not look at it. Differences that may still justify
   agentic-pcb's own engine: redraw keeps the source's symbols, UUIDs and hierarchy and writes hierarchical
   sheets in KiCad 10 format, in Python; Copperhead's draws one sheet in KiCad 8 syntax and needs Node.
   **Before more work on redraw milestone 2:** add Copperhead's engine to the survey and run both on the same
   inputs (pilot-01, the bass-interface netlist), measured with agentic-pcb's readability metrics and the human
   rating protocol. Pilot-01's agent tried redraw first and dropped it for overlapping texts and a floating
   block ([pilot-01] `DECISIONS.md` D20).
2. **Readability metrics vs the legibility checker and score.** Large overlap (off-grid, overlaps, text
   collisions, wires through symbols, crossings, frame). agentic-pcb's metric is better calibrated (humans,
   837 designs); Copperhead's models KiCad's text geometry closely (label offsets, field angles). Keep agentic-
   pcb's metric; use `copperhead score schematic --file <sheet>` (LLM-free) as a second opinion in the
   readability study rather than extending the geometry checks alone.
3. **Board populate and routing** are not in agentic-pcb's core, but its agents rewrote them per run (section 1,
   point 1). Reusing Copperhead's step removes that duplication.
4. **JLCPCB BOM conversion:** pilot-01's 20-line `make_csv.py` does what `copperhead export bom --supplier
   jlcpcb` does. Small; a shared exporter in agentic-pcb would also do.
5. **Benchmark:** copperbench measures models on KiCad *edit* tasks inside Copperhead, graded without a model
   ([bench]); agentic-pcb measures whole spec-to-board runs across agent products, with a reviewer and USD per
   completed board. Different scope; not a duplicate. Cite it, and compare its task format and "grading never
   calls a model" rule with the fixed judge of `docs/model_benchmark.md`.
6. **Not a duplicate:** the gate engine, budget and recorder. Copperhead's gates live inside its own agent
   loop, so they cannot judge other agents. The reason given in `docs/architecture.md` still holds.

## Drift found in agentic-pcb's own documents (not changed here)

- `docs/related_work.md` lists Copperhead as "LLM text edits ... not a layout tool" with 785 stars. Out of date:
  it has a drafting engine, Freerouting routing, an MCP server and copperbench (789 stars on 2026-12-19).
- `docs/architecture.md` still says "Status: pre-alpha ... No agent run has gone end to end yet" and, under open
  points, "No run with a model yet", while the README reports pilot-01 as complete.
