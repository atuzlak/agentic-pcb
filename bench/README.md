# bench/ (planned)

**Built:** [human_baseline/](human_baseline/README.md), the human-design readability baseline: a random sample
of open KiCad 6+ projects from GitHub scored with the same pipeline as bass-interface, as a Slurm array on Euler
(not run yet).

The benchmark runs the agentic-pcb workflow on a fixed set of device specifications and compares models,
agent products and workflow variants. Nothing here has run yet. The arms and the rules are described in
[docs/model_benchmark.md](../docs/model_benchmark.md); the arm definitions already exist as variants
(`variants/bench-*.yaml`).

## Benchmark devices: selection criteria (devices not chosen yet)

The device set is still open. It will be chosen by these criteria:

1. **Coverage together:** across the set, the devices cover **digital** (microcontroller, USB or another
   digital interface, firmware), **analog** (precision or low-noise signal path, filters, amplifiers) and
   **power** circuits (regulators, a switching converter, protection). One device may cover several.
2. **Cheap to manufacture at JLCPCB:** one board within the economic PCBA limits (2 or 4 layers, ≤ 100 ×
   100 mm, parts on one side, mostly Basic parts, few Extended part types), so that 5 units of every
   finished design can actually be ordered and built within a small budget.
3. **Measurable with ordinary lab equipment:** every requirement in the spec can be verified with a
   multimeter, a bench supply, an oscilloscope, a USB audio interface or a function generator, so that
   "the board works" is a measurement, not an opinion.
4. **Reference:** **bass-interface** (github.com/atuzlak/bass-interface) is the reference device. Its
   SPEC, gates and measured results anchor the scale; its readability baseline is in
   [docs/baseline_bass_interface.md](../docs/baseline_bass_interface.md).

Further requirements for a spec: written in the profile's spec template (numbered, measurable
requirements), free of hints about the solution, with a limits file that the deterministic checks can use,
and public (it is sent to cloud models).

*Examples only, to illustrate the criteria (not a selection):* a USB-powered bench current monitor
(digital + analog + power), a small adjustable buck regulator board (power), a phono or microphone
preamplifier (analog). No spec files for new devices exist yet.

## Planned structure

```
bench/
  specs/<device>/        SPEC.md, limits, measurement plan (once the devices are chosen)
  harness/               container image recipe (KiCad, ngspice, agentic-pcb, the pinned agent harnesses),
                         Slurm job template for the Euler arm, the run driver (one arm × one device × one repetition)
  score/                 fixed judge: deterministic gates + readability + a pinned judge model + human sampling;
                         leaderboard generation from the SQLite export
  results/               summaries and leaderboards meant for publication (masked); raw logs stay local
```

## Metrics (per arm, over all repetitions)

- **Cost per completed board** = total cost of all runs of the arm / number of runs that completed every
  phase. Local GPU runs report GPU-hours instead of USD (and a notional cost at a stated rate).
- Completion rate, phases done, blocked phases, review attempts per phase.
- Gate quality of the final design: ERC/DRC, simulations against limits, readability score, hygiene.
- Independent judge score and, for completed boards that get built, the measured result against the spec.
- Active and wall time, tokens, model calls, tool calls, API errors and refusals.
- Human interventions per run by kind (setup, continue, design); runs with design input are reported
  separately.
