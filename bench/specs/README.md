# bench/specs: candidate device specifications

> **DRAFT. Devices not chosen yet; the user decides.** These five specifications are candidates written
> to make the benchmark concrete. None has been run through the workflow, built or measured. Every limit
> in them is a first proposal from general engineering practice, not a value checked against a board, and
> the cost limits are estimates from JLCPCB's published fee structure, not quotes.

Five devices of increasing difficulty. Together they cover power, digital and analog circuits
([selection criteria](../README.md)). Each fits JLCPCB economic PCBA: one board of at most 100 × 100 mm,
parts on one side, mostly Basic parts. Each requirement can be verified with a multimeter, a bench supply,
load resistors, an oscilloscope, a function generator or a USB audio interface.

| # | Device | Covers | Layers | Firmware | Cost per unit at 5 units (target / hard limit) | Why this level |
|---|---|---|---|---|---|---|
| 1 | [USB-C 3.3 V supply](01-usbc-3v3-supply/SPEC.md) | power (linear) | 2 | none | CHF 6 / 10 | a dozen parts; protection and thermal limits are the only traps |
| 2 | [5 V / 2 A step-down converter](02-buck-5v-2a/SPEC.md) | power (switching) | 2 | none | CHF 8 / 14 | the layout decides ripple, efficiency and temperature |
| 3 | [USB sensor node](03-usb-sensor-node/SPEC.md) | digital, firmware, a little analog | 2 or 4 | yes | CHF 10 / 16 | microcontroller, USB, firmware build and update path, sensor self-heating |
| 4 | [USB power monitor](04-usb-power-monitor/SPEC.md) | analog precision, digital, power path | 2 or 4 | yes | CHF 18 / 28 | error budget of a measurement front end, 3 A path, calibration, streaming firmware |
| 5 | [USB-powered microphone preamplifier](05-usb-mic-preamp/SPEC.md) | low-noise analog, switching supplies | 4 | none | CHF 28 / 40 | −125 dBu input noise next to switching converters, 48 V phantom power |

bass-interface (github.com/atuzlak/bass-interface) stays the reference device above level 5.

## Files of a spec

| File | Content |
|---|---|
| `SPEC.md` | the requirements, in the template of the `general` profile; numbered, measurable, no hints about the solution |
| `limits.json` | the measurable limits of SPEC section 5 in machine-readable form (requirement number, quantity, unit, min/max, condition, how it is verified) |
| `sim_limits.json` | levels 4 and 5 only, where a requirement can be simulated without a vendor model: ngspice deck name → `.meas` name → bounds, in the format of the `ngspice_meas` check. The deck names and `.meas` names are part of the spec. |
| `acceptance.md` | bench acceptance tests for a built board: equipment, procedure and pass criterion per requirement |
| `project.yaml` | the `design:` block for `agentic-pcb.yaml` (cost limits, board limits) and the benchmark metadata |

## Use

```
agentic-pcb init work/usbc-3v3 --spec-dir bench/specs/01-usbc-3v3-supply --git
cd work/usbc-3v3
agentic-pcb run                 # dry run: the plan and every command
agentic-pcb run --execute       # starts agent sessions; agents that call a model spend API credits
```

`init --spec-dir` copies `SPEC.md` to the project root, the other files to `spec/`, and merges
`project.yaml` into `agentic-pcb.yaml`. `SPEC.md`, `agentic-pcb.yaml` (with the cost and board limits)
and the files in `spec/` are frozen when the run starts: a phase cannot be marked done after one of them
changed. A `gates:` block in `project.yaml` adds gates of the device to a phase; levels 4 and 5 use it to
run the ngspice decks against `spec/sim_limits.json` in the schematic phase.

## Open points for the user

1. Which devices, how many, and whether the levels are spaced sensibly.
2. Every limit and every cost figure (first proposals).
3. Which profile each level uses: all work with `general`; levels 3 and 4 have a microcontroller and could
   use `--profile mcu-board` (draft: adds a pin map and requires firmware); level 5 could use
   `mixed-signal-audio` (enclosure phase included).
4. Whether built boards are part of the benchmark (then `acceptance.md` becomes the measurement plan).
