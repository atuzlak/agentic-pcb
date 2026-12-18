# Milestone 1: from a netlist to a readable, wired schematic

2026-12-18. Test object: bass-interface, prototype v1 (10 sheets, 417 components, 248 nets), whose
schematic connects every pin through a label. Command:

    agentic-pcb redraw <bass-interface>/hardware/bass-interface.kicad_sch build/engine_m1/redrawn \
        --drop-comment "generated from .* edit there" \
        --replace "Nets that cross sheets are global labels=Nets that cross sheets go through sheet pins" \
        --replace "Source of this schematic: hardware/gen/design.py.=Redrawn from the generated schematic with agentic-pcb redraw."

The redraw itself takes about 25 to 30 s (engine plus KiCad's netlist exports) and writes a complete
KiCad 10 project; the proof (ERC, readability reports, renders of both projects) comes on top.
The source project is only read.

## Result

| Check | Result |
|---|---|
| Electrical identity (KiCad XML netlists of both projects compared) | **identical**: 417 components with all fields, 248 nets, 1110 pins; 32 nets carry a new name |
| ERC (`kicad-cli sch erc`, all severities) | source 0 errors, 0 warnings; redrawn **0 errors, 0 warnings** |
| Readability score v0.1 | 43.5 -> **66.4** |
| Readability score v0.2 | 17.7 -> **66.2** |
| Pins wired to another part | 0 -> 582 |
| Pins connected only through a label | 753 -> 164 |
| Parts with 2 or 3 pins connected only through labels | 364 of 402 (90.5 %) -> **17 of 402 (4.2 %)** |
| Power symbols pointing the wrong way | 80 -> 0 |
| Sheet pins on the top sheet | 0 -> 67 |
| Text overlaps (as measured) | 146 -> 73 |
| Wire crossings | 0 -> 154 (131 of them on the top sheet) |
| Four-way junctions | 0 -> 2 |

Both scores are indications only: v0.2 did not pass its validation against human ratings
(Spearman 0.52, target 0.60). The judgement is a blind human rating, which has not been done for
this output. Nothing in the engine reads the metrics.

The 32 renamed nets are the signals that cross sheets: a global label `X` became sheet pins joined
on the top sheet, which KiCad names `/X`. The net-class patterns in the copied project file follow
the new names, so the net classes are identical too. Supplies that the source drew as global labels
(`+5V_L`, `+8V2_B`, `-7V8_B` ...) are now power symbols with the same net names.

Per sheet (source -> redrawn):

| Sheet | Paper | Small parts label-only | Pins wired to a part | Label-only pins | Overlaps | Crossings |
|---|---|---|---|---|---|---|
| top | A3 | – | – | – | 2 -> 0 | 0 -> 131 |
| input | A2 | 27 -> 2 of 32 | 0 -> 46 | 56 -> 11 | 11 -> 8 | 0 -> 0 |
| meter | A2 | 54 -> 0 of 57 | 0 -> 84 | 101 -> 12 | 16 -> 8 | 0 -> 7 |
| mix_monitor | A3 | 23 -> 0 of 23 | 0 -> 36 | 46 -> 8 | 6 -> 4 | 0 -> 0 |
| headphone | A3 | 43 -> 1 of 43 | 0 -> 78 | 87 -> 6 | 10 -> 11 | 0 -> 3 |
| outputs | A3 | 44 -> 0 of 44 | 0 -> 68 | 80 -> 6 | 13 -> 8 | 0 -> 4 |
| usb_audio | A1 | 64 -> 8 of 82 | 0 -> 94 | 162 -> 84 | 46 -> 3 | 0 -> 0 |
| power | A2 | 58 -> 0 of 70 | 0 -> 98 | 100 -> 13 | 36 -> 10 | 0 -> 2 |
| supervisor | A3 | 42 -> 0 of 42 | 0 -> 68 | 86 -> 7 | 6 -> 8 | 0 -> 1 |
| front_panel | A3 | 9 -> 6 of 9 | 0 -> 10 | 35 -> 17 | 0 -> 13 | 0 -> 6 |

The scores exist for the whole design only. The full report of the run is
`build/engine_m1/redrawn/.redraw/redraw_report.md`; all pages before and after are in
`build/engine_m1/side_by_side/` (`NN_<sheet>_before.png`, `NN_<sheet>_after.png`).

## Pictures

Top sheet before: nine boxes without a single connection.

![top sheet before](img/m1/01_top_before.png)

Top sheet after: the sheets with their pins, wired by signal flow.

![top sheet after](img/m1/01_top_after.png)

Sheet `input` before and after:

![input before](img/m1/02_input_before.png)
![input after](img/m1/02_input_after.png)

Sheet `meter` before and after:

![meter before](img/m1/03_meter_before.png)
![meter after](img/m1/03_meter_after.png)

## How the engine draws

1. **Read** (`redraw/source.py`): parts, pins and nets from KiCad's XML netlist; library symbols,
   every field, no-connect flags, power flags, title blocks, and the frames with their titles and
   notes from the drawing. A part whose every neighbour is in another frame moves to that frame.
2. **Place** (`redraw/layout.py`), block by block: ICs, op-amp units, transistors and connectors
   stand upright; what hangs on a pin is drawn on that pin's side. A net leaves the pin as a straight
   line: parts to ground hang down, parts to a supply stand up, parts in series continue the line,
   branches are stacked below. Feedback parts form a loop over or under their amplifier. Supplies
   are power symbols at the pin; decoupling capacitors hang on the supply pin or stand in a row next
   to their IC. Parts with many signal pins get their signal names at the pins.
3. **Wire or name** (`redraw/route.py`): open connections inside a block are wired by a small maze
   router if the way is short and clean (right-angle crossings only, never along another wire);
   otherwise the pieces of the net get a label. A net that leaves the sheet ends in a hierarchical
   label.
4. **Compose** (`redraw/engine.py`): frame, title and notes around each block, blocks packed on the
   smallest sheet that holds them, the top sheet with one box per sheet (inputs left, outputs
   right, columns by signal flow) and the same router for the connections between them.
5. **Write** (`redraw/write.py`): symbols are the source's own nodes with uuids and instance paths,
   so a board that belongs to the source still belongs to the redrawn schematic.
6. **Prove** (`redraw/proof.py`): netlist comparison, ERC against the source, readability report.

Safety net: before anything is written, every wire is checked cell by cell; a wire that would touch
a pin or wire of another net is taken out and replaced by labels, and reported. On bass-interface
this happened for 4 wires in 2 places. The netlist comparison afterwards is the real proof.

## What still looks bad, and why

- **Sheet sizes.** Blocks are packed in rows in source order; a tall block leaves empty space beside
  it. `usb_audio` lands on A1, `input` and `meter` on A2 with about half the sheet empty.
- **Top sheet.** 131 crossings: pins are ordered by name and driver, not to shorten the wires, and
  parallel signals are not bundled. Readable as an overview, not tidy.
- **Units of one IC drawn apart from their circuit.** U101C/D (the meter rectifier) are drawn on
  sheet `input` as in the source and appear as two op-amps with labels; moving a unit to another
  sheet changes its sheet path and was left out of this milestone.
- **Pin-mapped parts** (RP2040, codecs, the panel connectors): signal names at the pins are intended,
  but their small circuits (crystal, series resistors, test points) are scattered as islands joined
  by labels; this is where most of the remaining 164 label-only pins and 14 of the 17 label-only small
  parts are (`usb_audio` 8, `front_panel` 6). Front panel LEDs are not wired to the connector either.
- **Text overlaps** (73 measured): mostly reference or value text of neighbouring parts and of
  power symbols at connector pins; field placement is rule-based and not checked against wires.
- **Peak detector in `meter`:** the network around D201/Q201 is wired by the router with detours;
  correct, but harder to read than a hand drawing.
- **Notes are copied verbatim.** Statements in a note about the old drawing stay unless replaced on
  the command line (two replacements were used above).
- **10 "wire through symbol" findings** of the readability report (source: 6) were not examined.
- **Decoupling.** Capacitors on left and right supply pins hang on the pin; those of top and bottom
  pins and of op-amp supply units stand in a row below the part. The readability report counts
  3 of 51 capacitors (source: 2 of 39) as near their IC, by its distance measure.
- **Sheet titles.** 6 of 10 (source: 9) are still longer than the title block field.

## Limits

- Hierarchy of one level, every sheet file used once; deeper hierarchies and repeated sheets are
  refused with a message.
- The source must be a KiCad schematic (it carries the library symbols). A netlist alone, for
  example from SKiDL, needs a step that fetches the symbols from the libraries: not built yet.
- Supplies drawn as global labels are recognised by their name (`+5V_L`, `-7V8_B`) and drawn with
  the library symbol of another supply in the design, the value giving the net name.

## Next steps

1. Blind rating of the redrawn sheets by the same rater, mixed with human designs, before any
   further tuning.
2. Packing: block shapes chosen to fit the sheet, so that the sheet sizes come down.
3. Top sheet: pin order by barycentre, buses for signal groups.
4. Islands around pin-mapped parts: draw crystal, series resistors and test points at their pin.
5. Symbols from libraries for netlist-only input; then try the engine in the schematic phase of a
   run (variant `redraw`).
6. More source designs in the tests (KiCad demo projects, baseline set) to find layouts the engine
   does not handle.
