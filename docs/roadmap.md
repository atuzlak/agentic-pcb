# Roadmap

Living plan of agentic-pcb. The original plan (milestones M0–M4) is `docs/framework_plan.md` in bass-interface; this file tracks what is done and what comes next. Details and results: [DEVLOG](../DEVLOG.md).

## Done
- **M0 extraction:** phases, gates, budget, recorder, guards, agent integrations; the checks reproduce bass-interface's gates exactly.
- **Readability:** check and score; human baseline of 837 open KiCad designs on Euler; three pre-registered rating rounds (95 items); score v0.2 is an indicator, not a gate.
- **AI rater:** Opus, Sonnet and Haiku 5.5 do not rate readability like the human rater (0.14–0.25); not used as a judge.
- **Redraw engine, milestone 1:** redraws a schematic readable and proves the same circuit; redrawn bass-interface pages rated better in 10 of 10.

## In progress (paused at the usage limit; resumed one agent at a time)
- **Redraw engine, milestone 2:** netlist input for new designs, smaller sheets, tidy top sheet, small circuits at the pins of MCUs and codecs.
- **Framework to the first end-to-end run:** run driver, replay test without model cost, device-type profiles on top of `general`, draft benchmark specs, Euler harness, engine in the schematic phase. Model runs go through the Agent SDK or the API (the plan's API credits cover these, not Claude Code).

- **General profile (done 2026-12-18):** `profiles/general` is the default for `init`; its SPEC template has no device-type assumptions. Open: cost limits and layer count from the project/SPEC so the cost and stackup checks can gate it.

## Next
1. **Proven sub-circuit library.** Blocks that are known to work, so agents reuse them instead of inventing them, with every AI agent (no training).
   - Sources: manufacturer reference designs and application notes; open hardware that was built and sold. Not: unverified GitHub boards, sites whose terms forbid scraping.
   - Each entry: circuit (netlist and readable schematic snippet), parts (JLCPCB basic parts where possible), operating conditions, source link, licence, evidence that it works.
   - Licences: copy only where the licence allows; share-alike designs only as a reference, or redrawn from datasheet values; record attribution.
   - Use: `agentic-pcb library search/get` and an MCP tool for the agents; checks compare a design's blocks with matching entries (e.g. decoupling, crystal load capacitors, USB-C CC resistors).
   - Measure: "with library vs. without" as a variant in the benchmark.
   - Start small: the 10–15 blocks the draft benchmark specs need.
2. **Pilot run with a model** on the cheapest spec (cap about $20 of API credit), to measure real cost per phase.
3. **Benchmark v0** (plan M2): chosen specs, variants, Euler.
4. **Build and measure one new device** (plan M3).
5. **Write-up** (plan M4): semester project / thesis, public results.

## Ideas for later
- Blind raters who don't know the project; pairwise (before/after) AI rating with full-resolution tiles.
- A small specialised model (e.g. schematic placement) as a thesis topic; not a substitute for the library.
