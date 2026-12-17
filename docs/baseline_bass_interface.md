# Readability baseline: bass-interface schematic

The reference design is bass-interface (github.com/atuzlak/bass-interface), prototype v1: a bass DI,
headphone amplifier and USB audio interface whose 10-sheet KiCad 10 schematic was produced by AI agents in
the predecessor workflow. The electrical design is sound (ERC clean, built and measured). The schematic was
drawn by a generator script, and this baseline records how readable and maintainable that result is, so that
agentic-pcb's schematic gate can be judged against it.

Measured 2026-12-17 with `agentic-pcb readability hardware/bass-interface.kicad_sch` (KiCad 10.0.9),
read-only on the reference checkout. The full report is reproducible with that command (output in
`build/readability/`); the numbers below are copied from it.

## Score: 43.5 / 100

| category | score | main reason |
|---|---|---|
| grid & geometry | 100 | everything on grid, no dangling ends, no diagonal wires |
| clutter | 45.8 | 146 overlaps, 6 wires through symbols |
| connections | 21.3 | no pin is wired to another part: every connection is a label |
| hierarchy | 0 | the top sheet shows no interfaces; up to 95 symbols on one sheet |
| orientation | 44.4 | 80 power symbols point the wrong way |
| annotation & fields | 100 | references numbered per sheet, values visible, no unannotated parts |
| placement | 0 | 2 of 39 decoupling capacitors are drawn near their IC |
| documentation | 50 | title blocks filled, but 9 titles are too long for the title block |

Counts: 10 sheets, 443 symbols (327 power symbols), 1076 wires, 540 local / 227 global / 0 hierarchical
labels, 0 sheet pins.

## Main problems

1. **Label soup.** Of 753 connected signal pins, **0** are wired to another part's pin; all 753 reach their
   net only through a label on a short stub. A reader cannot see any connection without searching for label
   names. 31 local-label nets join points less than 25.4 mm apart that a single wire would show
   (`/power` V_HOLD_C, BOOST_CC, BOOST_FF: 14.8 mm each).
2. **Hidden interfaces.** 38 signals cross sheets, all through global labels. The top sheet's nine sheet
   symbols have no sheet pins, so the block diagram on page 1 shows boxes without a single connection, and a
   text note is drawn over the `front_panel` sheet symbol.
3. **Overlaps (146).** Mostly references and values drawn across capacitor plates and ferrite bodies
   (`/power` C701, C709, C711, FB704, ...; `/input` C601 to C608), plus text over text on the top sheet.
4. **Power symbols upside down or sideways (80).** For example GND at 180° (pointing up) at (393.7, 49.5) on
   `/power`, +8V2 at 180° at (299.7, 101.6), -7V8 at 90°.
5. **Decoupling far from the IC.** Only 2 of 39 supply-to-ground capacitors are within 20 mm of their IC's
   supply pin. For example C632 to C634 are 95 to 97 mm away from the +3V3 pin of U605 (`/usb_audio`). On
   the board, placement is a layout question with its own check (`decoupling_distance`); the schematic
   simply does not show which capacitor belongs to which pin.
6. **Density.** `/usb_audio` has 95 symbols and `/power` 83 on one sheet.
7. **Supplies as labels (22)** such as VBUS and VBUS_F on `/power`; **6 wires through symbols** (LEDs D901 to
   D906 on `/front_panel`); **9 titles over 60 characters**.
8. **Maintainability (project_hygiene).** Every sheet carries a note "Generated from hardware/gen/design.py -
   edit there"; the top sheet says "Source of this schematic: hardware/gen/design.py". The KiCad files are
   therefore not the source, which is exactly the "disposable schematic" criticism. Library tables
   (project-relative), symbol sources, BOM fields, field names and footprints pass. Generated files sit in
   source folders (a board STEP export and a BOM CSV in `hardware/`, a simulation log in `sim/`), and
   Python bytecode caches are left in the working tree.

## Visual check of the renders

The renders confirm the metrics: page 1 (top) is a grid of empty boxes with a long note overlapping the
last box; on the input page (page 7 in the PDF) every resistor and capacitor stands alone with a label at
each end and the reference text runs across the capacitor plates. The notes on the sheets are useful
(divider ratios, corner frequencies, clamp currents), which is the one documentation practice worth keeping.

## What already works

On-grid geometry, no crossings or four-way junctions, references numbered per sheet in reading order
(Spearman ρ = 0.86 between number and position), values with voltage and dielectric visible, all BOM fields
present, official or project library symbols only, and filled title blocks.

## Use as a reference point

A schematic made with agentic-pcb's default variant must reach a score of at least 80 with zero overlaps,
crossings and misoriented power symbols, at least half of the signal pins wired to their neighbours and at
least 80 % of the cross-sheet signals visible as sheet pins, and must pass the visual review. bass-interface
at 43.5 is the "before" point of that comparison.
