# Roadmap

Living plan of agentic-pcb. The original plan (milestones M0–M4) is `docs/framework_plan.md` in bass-interface; this file tracks what is done and what comes next. Details and results: [DEVLOG](../DEVLOG.md).

## Done
- **M0 extraction:** phases, gates, budget, recorder, guards, agent integrations; the checks reproduce bass-interface's gates exactly.
- **Readability:** check and score; human baseline of 837 open KiCad designs on Euler; three pre-registered rating rounds (95 items); score v0.2 is an indicator, not a gate.
- **AI rater:** Opus, Sonnet and Haiku 5.5 do not rate readability like the human rater (0.14–0.25); not used as a judge.
- **Redraw engine, milestone 1:** redraws a schematic readable and proves the same circuit; redrawn bass-interface pages rated better in 10 of 10.
- **Board house and scope are choices** (2026-12-19): `design.fab` (JLCPCB by default, PCBWay, Aisler, Eurocircuits, generic; assembly by the house, by hand or none), `design.parts.source`, and `scope:` (schematic, pcb, release, full, single phases on or off). Phase `jlcpcb` renamed `release`, old name kept as an alias. JLCPCB projects keep their gates; every order package is now also compared with its board and schematic ([manufacturing_and_scope.md](manufacturing_and_scope.md)).
- **Finer workflow** (2026-12-19, not yet run with a model): profile `general-fine` (requirements, architecture, parts, schematic, simulation, placement, routing, firmware, release, docs, final), a deterministic gate per new phase, and a review policy per phase in the variant (`pilot-fine`: a cheaper reviewer on the intermediate phases). Comparison plan and cost estimate: [workflow_fine.md](workflow_fine.md).

## In progress (paused at the usage limit; resumed one agent at a time)
- **Redraw engine, milestone 2:** netlist input for new designs, smaller sheets, tidy top sheet, small circuits at the pins of MCUs and codecs.
- **Framework to the first end-to-end run:** done 2026-12-18: run driver (`agentic-pcb run`), adapters (Claude through the Agent SDK, headless CLIs, replay), replay of bass-interface through the whole loop without a model ([replay.md](replay.md)), limits of the device from the project file, five draft benchmark specs (`bench/specs/`, the user decides), Euler harness as files (`bench/harness/`, never submitted). The redraw engine runs as a step of the schematic phase in the variant `redraw-auto` (tested on a small schematic, not yet in a run with a model). Device-type profiles can build on `general` (`extends`; `mcu-board` is the first, a draft); a spec's files are frozen at start and its simulation limits can gate the schematic phase. Open: the first real run with a model (the user's decision; variant `pilot`, command and estimate in the DEVLOG entry of 2026-12-18), then the first submission of the Euler harness.

- **General profile (done 2026-12-18):** `profiles/general` is the default for `init`; its SPEC template has no device-type assumptions. Cost limits, layer count, outline and Extended-part limit now come from the `design:` block of the project file and gate the run (`start` refuses while one is missing).

- **Board gallery and cost cards (done 2026-12-19):** `agentic-pcb gallery build` makes a static site of every board from the recorded run data (the index shows only the boards, as cut-out renders; boards are drawn to one scale; a board's page is short: status, models, costs, time, attempts, links, and a ZIP of the board's files, each checked for private data; the full record with the cost card and status ladder is its `entry.json`); a run registers its entry at every finished phase; `agentic-pcb costs` prints the cost card of a project ([gallery.md](gallery.md)). Built locally only, nothing is published automatically. Later, when there are about ten boards: category filters and category pages.
- **Gallery: boards by other people, board facts (done 2026-12-19):** `agentic-pcb gallery export` writes one self-contained, privacy-checked submission folder, `gallery check` validates it (schema, licence, submitter, privacy, file kinds and sizes, ERC and DRC with schematic parity re-run), `gallery build --submissions` makes the site of the gallery repository (atuzlak/agentic-pcb-gallery: submissions as pull requests, checked and published by GitHub Actions in the official KiCad image). Every board page has a block of facts computed from its KiCad files (size, layers, parts, solder joints, rails, chips, connectors). ERC/DRC are marked verified (re-checked), the run figures reported by the submitter ([gallery.md](gallery.md)).

## Next
1. **Proven sub-circuit library.** Blocks that are known to work, so agents reuse them instead of inventing them, with every AI agent (no training).
   - Sources: manufacturer reference designs and application notes; open hardware that was built and sold. Not: unverified GitHub boards, sites whose terms forbid scraping.
   - Each entry: circuit (netlist and readable schematic snippet), parts (JLCPCB basic parts where possible), operating conditions, source link, licence, evidence that it works.
   - Licences: copy only where the licence allows; share-alike designs only as a reference, or redrawn from datasheet values; record attribution.
   - Use: `agentic-pcb library search/get` and an MCP tool for the agents; checks compare a design's blocks with matching entries (e.g. decoupling, crystal load capacitors, USB-C CC resistors).
   - Measure: "with library vs. without" as a variant in the benchmark.
   - Start small: the 10–15 blocks the draft benchmark specs need.
2. **Pilot run with a model** on the cheapest spec (cap about $20 of API credit), to measure real cost per phase.
   - Then the same spec on both workflows: `pilot` (general) and `pilot-fine` (general-fine), fresh runs, measured on cost, attempts, failed attempts, person inputs, review findings, readability and time ([workflow_fine.md](workflow_fine.md)); the owner decides when.
3. **Benchmark v0** (plan M2): chosen specs, variants, Euler.
4. **Build and measure one new device** (plan M3).
5. **Write-up** (plan M4): semester project / thesis, public results.

## Ideas for later
- Blind raters who don't know the project; pairwise (before/after) AI rating with full-resolution tiles.
- A small specialised model (e.g. schematic placement) as a thesis topic; not a substitute for the library.
