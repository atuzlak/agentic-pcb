# Milestone 2: netlist-only input, smaller sheets, a tidy top sheet, circuits at the pins

2026-12-19. Follows [milestone1_report.md](milestone1_report.md). Test object as before:
bass-interface, prototype v1 (10 sheets, 417 components, 248 nets). Command, unchanged:

    agentic-pcb redraw <bass-interface>/hardware/bass-interface.kicad_sch build/engine_m2/redrawn \
        --drop-comment "generated from .* edit there" \
        --replace "Nets that cross sheets are global labels=Nets that cross sheets go through sheet pins" \
        --replace "Source of this schematic: hardware/gen/design.py.=Redrawn from the generated schematic with agentic-pcb redraw."

About half a minute for the redraw with its proof (netlist exports, ERC, readability report; no
renders). The source project is only read.

What the first human rating of the Milestone 1 pages criticised (rating set 3: `usb_audio` 3,
`top` 4, `meter` 4, `front_panel` 4 of 5) set the goals: a circuit without a drawing as input,
smaller sheets, a top sheet without the 131 crossings, the small circuits of pin-mapped parts drawn
at their pins, fewer text collisions, and runs on designs other than bass-interface.

## Result on bass-interface

| Check | Milestone 1 | Milestone 2 |
|---|---|---|
| Electrical identity (KiCad XML netlists compared) | identical | **identical**: 417 components, 248 nets, 1110 pins; 32 nets renamed (`X` -> `/sheet/X`) |
| ERC (`kicad-cli sch erc`, all severities) | 0 errors, 0 warnings | **0 errors, 0 warnings; no new error** |

| Measure | Source | M1 | M2 |
|---|---|---|---|
| Wire crossings | 0 | 154 | 28 |
| Parts with 2 or 3 pins joined by name only | 364 | 17 | 6 |
| Pins shown by name only | 753 | 164 | 109 |
| Pins wired to another part | 0 | 582 | 659 |
| Text overlaps (as measured) | 146 | 73 | 69 |
| Four-way junctions | 0 | 2 | 0 |
| Sheet pins on the top sheet | 0 | 67 | 67 |
| Readability score v0.1 (indicator only) | 43.5 | 66.4 | 69.4 |
| Readability score v0.2 (indicator only) | 17.7 | 66.2 | 75.0 |

The scores are indications only (v0.2 did not pass its validation against human ratings, and three
Claude models asked to rate pages did not agree with the human rater either). **No rating of the
Milestone 2 pages was run**; the judgement is the user's, blind. Nothing in the engine reads the
metrics.

The renamed nets are the cross-sheet signals, as in Milestone 1 (`X` becomes `/sheet/X` because
they go through sheet pins instead of global labels). A net that is wired completely now gets its
name written on one of its wires, so no net loses the name the designer gave it.

The engine's own notes went from 37 to 27: wires that its last check took out again 4 -> 1,
names that sit directly on a pin for lack of room 13 -> 8; the other 18 are the title-block edits
asked for on the command line.

Per sheet (source / Milestone 1 / Milestone 2):

| Nr | Sheet | Paper M1 -> M2 | Crossings (source / M1 / M2) | Small parts joined by name only (source / M1 / M2) | Pins shown by name only (source / M1 / M2) | Pins wired to a part (source / M1 / M2) | Text overlaps (as measured) (source / M1 / M2) | Four-way junctions M1 -> M2 |
|---|---|---|---|---|---|---|---|---|
| 01 | top | A3 -> A3 | 0 / 131 / 6 | – / – / – | 0 / 0 / 0 | 0 / 0 / 0 | 2 / 0 / 0 | 0 -> 0 |
| 02 | input | A2 -> A3 | 0 / 0 / 0 | 27 / 2 / 2 | 56 / 11 / 11 | 0 / 46 / 48 | 11 / 8 / 6 | 0 -> 0 |
| 03 | meter | A2 -> A3 | 0 / 7 / 8 | 54 / 0 / 0 | 101 / 12 / 10 | 0 / 84 / 93 | 16 / 8 / 8 | 0 -> 0 |
| 04 | mix_monitor | A3 -> A4 | 0 / 0 / 0 | 23 / 0 / 0 | 46 / 8 / 8 | 0 / 36 / 38 | 6 / 4 / 4 | 0 -> 0 |
| 05 | headphone | A3 -> A3 | 0 / 3 / 3 | 43 / 1 / 1 | 87 / 6 / 6 | 0 / 78 / 78 | 10 / 11 / 8 | 0 -> 0 |
| 06 | outputs | A3 -> A3 | 0 / 4 / 4 | 44 / 0 / 0 | 80 / 6 / 6 | 0 / 68 / 68 | 13 / 8 / 8 | 0 -> 0 |
| 07 | usb_audio | A1 -> A2 | 0 / 0 / 0 | 64 / 8 / 0 | 162 / 84 / 39 | 0 / 94 / 148 | 46 / 3 / 6 | 2 -> 0 |
| 08 | power | A2 -> A2 | 0 / 2 / 4 | 58 / 0 / 0 | 100 / 13 / 7 | 0 / 98 / 104 | 36 / 10 / 9 | 0 -> 0 |
| 09 | supervisor | A3 -> A3 | 0 / 1 / 1 | 42 / 0 / 0 | 86 / 7 / 7 | 0 / 68 / 70 | 6 / 8 / 8 | 0 -> 0 |
| 10 | front_panel | A3 -> A4 | 0 / 6 / 2 | 9 / 6 / 3 | 35 / 17 / 15 | 0 / 10 / 12 | 0 / 13 / 12 | 0 -> 0 |

Pages: `build/engine_m2/side_by_side/NN_<sheet>_before.png` (source drawing), `NN_<sheet>_m1.png`
(Milestone 1) and `NN_<sheet>_after.png` (Milestone 2), all at 70 dpi, with the same numbering as
`build/engine_m1/side_by_side/`; `build/engine_m2/redrawn.pdf` (vector pages), the KiCad project in
`build/engine_m2/redrawn/`, and the tables above as `build/engine_m2/comparison_m1_m2.md`.

## Pictures

Top sheet, Milestone 1 (131 crossings) and Milestone 2 (6):

![top sheet, Milestone 1](img/m1/01_top_after.png)
![top sheet, Milestone 2](img/m2/01_top_after.png)

Sheet `usb_audio`, Milestone 1 (A1, small circuits as islands) and Milestone 2 (A2, drawn at the pins):

![usb_audio, Milestone 1](img/m2/07_usb_audio_m1.png)
![usb_audio, Milestone 2](img/m2/07_usb_audio_after.png)

Sheet `front_panel`, Milestone 1 (A3) and Milestone 2 (A4):

![front_panel, Milestone 1](img/m2/10_front_panel_m1.png)
![front_panel, Milestone 2](img/m2/10_front_panel_after.png)

## The goals, one by one

### 1. A circuit without a drawing as input: done

`agentic-pcb redraw` takes, besides a project, a **KiCad XML netlist** or a **circuit description**
in JSON or YAML (`agentic-pcb redraw --describe` prints the format: parts with library symbol,
value, footprint and fields; nets as lists of `REF.pin`; optional sheets, blocks with titles, notes,
no-connect pins, power flags, net classes). Symbols come from the installed KiCad libraries and
from `--symbols`; the loader (`redraw/library.py`) resolves derived symbols the way KiCad does.
Sheets come from the netlist's sheet paths or the description; without them a large circuit is split
into sheets, and blocks are formed around the ICs. A hierarchy the engine cannot keep (several
levels, a sheet used more than once) is no longer refused: it is drawn from its netlist, one sheet
per sheet instance.

Checked: bass-interface drawn from its netlist alone (no drawing read, `--symbols` with the
project's library, `--power-flag auto`): identical circuit (417 components, 248 nets, 1110 pins),
0 ERC errors (17 warnings `footprint_link_issues`: the generated project has no footprint library
table), same paper sizes as from the drawing, 645 pins wired, 112 shown by name only. The blocks
then carry the name of their IC ("U604 RP2040") instead of a function, and there are no notes:
titles and notes can only come from a description. Two fixtures are in the tests
(`tests/fixtures/circuits/preamp.yaml`, `pins.yaml`).

### 2. Sheet size: done

Blocks are no longer packed in source order: for every standard paper from A4 up, the engine tries
orders and row breaks and takes the smallest paper on which all blocks fit with their margins and
the title block stays free (`redraw/pack.py`). Five of ten sheets are one size smaller, none larger:
`usb_audio` A1 -> A2, `input` and `meter` A2 -> A3, `mix_monitor` and `front_panel` A3 -> A4.
`power` stays on A2 with about a third of the sheet empty: its widest block needs the width.

### 3. Top sheet: done

The top sheet is planned as a layered drawing (`redraw/top.py`): sheets in columns by signal flow,
the order inside a column and the order of the pins on each box chosen by sweeps that pull each to
the average position of what it connects to, lanes for nets that pass a column, and in every
channel between two columns the vertical tracks ordered for the fewest crossings. Parallel signals
between the same two sheets leave on neighbouring pins and run side by side. All 67 sheet pins are
wired; **crossings 131 -> 6**, no labels on the top sheet. KiCad buses are not used; on
bass-interface there was nothing left to gain, on a design with wide buses between its sheets there
is (see "Other designs").

### 4. Small circuits at the pins of pin-mapped parts: done for the common cases

A part with seven or more signal pins (RP2040, codecs, the panel connectors) keeps signal names at
its pins, but what hangs on a pin is now drawn there and wired: series resistor, pull-up or
pull-down, test point (in line, at the end of the wire), crystal with its load capacitors closed
round between the two pins, filter and reservoir capacitors, LEDs at a connector. The rules:
room for the name is kept free at every pin first; the pieces are then put on in order of their
height, flat ones first, taller ones further out with a dog-leg if needed; a piece that finds no
place is drawn beside the part and joined by name, and the report says so. A second large part
that shares several nets with the first (the flash at the RP2040, the mating connector) stays
joined by names on purpose.

`usb_audio`: small parts joined by name only 8 -> 0, pins wired 94 -> 148, pins shown by name only
84 -> 39. `front_panel`: five of six LEDs are wired to the connector; one LED and the two switch
units are still islands (3 of 9 small parts).

### 5. Text overlaps, decoupling at the pin, four-way junctions: partly done

- **Decoupling at the pin.** Up to three capacitors are drawn on a short line beside the wire of a
  supply pin, also at the power unit of an op-amp and on pins that leave a part upwards or
  downwards; more than three go into one row per supply below the part. Supply pins that are joined
  share one symbol.
- **Four-way junctions 2 -> 0:** the symbol of joined supply pins stands between two pins.
- **Supply symbols in tight columns.** Where a ground pin sits directly above a supply pin at
  2.54 mm pitch there is no room for both symbols above and below; the symbol is then turned on its
  side in its own row. No symbol is forced onto its neighbours (the first version of the pin
  rows still had such cases).
- **Flags, test points, net ties.** A PWR_FLAG keeps its name clear of the supply symbol next to it
  and is no longer drawn inside a pin; a test point on a supply faces its symbol; a net tie stands
  between its two symbols.
- **Reference and value** of a part with pins on top stay clear of those pins; fields a drawing
  shows besides reference and value are placed below the value.
- **Measured overlaps 73 -> 69.** This number moved little, and it is a poor guide here: the
  measure does not model how KiCad justifies the text of a rotated or mirrored symbol, so the
  twelve findings on `front_panel` (LEDs) and four at the test points of `usb_audio` are not
  collisions in the drawing. Real collisions that are left are listed below.

### 6. Other designs: done; twelve faults found and fixed

The engine was run on all 15 KiCad demo projects that have a schematic (`/usr/share/kicad/demos`,
files of the KiCad package; time limit 15 minutes each in the final run; the redrawn files stayed
under `build/` and were deleted after the run). Pass = identical netlist and no ERC error that the source does not
have. "First run" is what happened before the fault was fixed.

| Design | Parts / nets / pins | Sheets, largest paper | Result | Pins wired to a part (source -> redraw) | Pins by name only | Crossings | Score v0.2 (indicator) | Time | Remarks |
|---|---|---|---|---|---|---|---|---|---|
| pic_programmer | 63 / 111 / 236 | 2, A2 | **pass** | 113 -> 92 | 2 -> 15 | 17 -> 5 | 92.1 -> 87.9 | 32 s | first run: crash, a symbol with a second body style (fault 1) |
| ecc83 | 15 / 13 / 33 | 1, A4 | **pass** | 22 -> 13 | 0 -> 9 | 1 -> 1 | 95.0 -> 84.4 | 27 s | the hand drawing reads better than the redraw |
| interf_u | 24 / 173 / 373 | 1, A1 | **pass** | 60 -> 23 | 193 -> 230 | 39 -> 3 | 14.4 -> 13.4 | 50 s | bus design: mostly names in the source and in the redraw |
| sonde xilinx | 25 / 42 / 108 | 1, A3 | **pass** | 70 -> 42 | 0 -> 19 | 25 -> 0 | 95.0 -> 67.9 | 40 s | first run: new ERC error, flag at a hidden pin (fault 2) |
| stickhub | 94 / 47 / 266 | 1, A2 | **pass** | 239 -> 150 | 0 -> 28 | 15 -> 16 | 93.3 -> 55.1 | 41 s | the hand drawing reads clearly better |
| complex_hierarchy | 68 / 53 / 165 | 3, A3 | **pass** | 124 -> 104 | 0 -> 18 | 2 -> 2 | 95.0 -> 95.7 | 28 s | one sheet used twice: drawn from the netlist, one sheet per use |
| multichannel | 114 / 80 / 280 | 5, A4 | **pass** | 280 -> 237 | 4 -> 45 | 18 -> 8 | 99.2 -> 88.9 | 36 s | one sheet used four times; first run: crash, symbol variant (fault 3) |
| video | 189 / 588 / 2033 | 8, A1 | **pass** | 297 -> 242 | 1157 -> 1211 | 75 -> 1644 | 14.6 -> 15.5 | 56 s | first run: time limit (fault 4), then a net in two pieces (fault 6); top sheet unreadable, the source uses buses |
| kit-dev-coldfire-xilinx_5213 | 160 / 278 / 803 | 3, A2 | **pass** | 326 -> 233 | 251 -> 304 | 72 -> 46 | 29.1 -> 22.9 | 55 s | first run: a net in two pieces, hidden supply pins (fault 6) |
| royalblue54L_feather | 71 / 95 / 313 | 5, A3 | **pass** | 142 -> 96 | 82 -> 99 | 4 -> 5 | 71.2 -> 67.0 | 20 s | first run: net class of two nets lost (fault 8) |
| openair-max | 204 / 155 / 647 | 3, A0 | **pass** | 298 -> 277 | 136 -> 125 | 28 -> 14 | 40.7 -> 42.6 | 37 s | first run: two nets joined (fault 5) and an open pin (fault 9) |
| tiny_tapeout | 150 / 114 / 584 | 2, A0 | **pass** | 236 -> 201 | 210 -> 201 | 12 -> 0 | 21.7 -> 23.6 | 49 s | first run: net class of 29 nets lost (fault 8) |
| cm5_minima | 89 / 221 / 608 | 8, A2 | **pass** | 113 -> 85 | 161 -> 168 | 193 -> 9 | 62.6 -> 59.1 | 25 s | first run: 62 no-connect marks lost (fault 7) |
| jetson-agx-thor-baseboard | 1123 / 1355 / 4712 | 15, A0 | **pass** | 2077 -> 1517 | 737 -> 1034 | 590 -> 1802 | 38.1 -> 30.7 | 209 s | first run: three pairs of nets joined (fault 10), 30 no-connect marks lost (fault 11), then a lost power flag (fault 12) |
| vme-wren | 1507 / 1800 / 6811 | 71, A0 | **pass** | 2912 -> 2293 | 1927 -> 2190 | 789 -> 4803 | 54.0 -> 53.1 | 645 s | sheets used several times: drawn from the netlist; first run: new ERC errors, no-connect marks (fault 11) |

15 of 15 designs pass.

Faults that these runs found, all fixed. Each has a test; for faults 6, 7 and 12 the test is the
run of the demo project itself, which is opt-in because it takes minutes
(`AGENTIC_PCB_LONG_DEMOS=1`):

1. A symbol with a second body style had every pin twice (crash).
2. A PWR_FLAG on a power symbol whose pin is hidden was dropped (new ERC error).
3. The netlist path did not find a symbol that the drawing keeps as its own variant (crash).
4. The track ordering of the top sheet did not finish for a channel with more than a hundred nets;
   it now rates a move from the pairs it changes, with the same result (the design ran into the
   20-minute limit before and takes under a minute now).
5. The open end of a wire that the last check had taken out stayed on the list of points to wire;
   a wire routed from there joined two nets. The engine's own comparison reported it; such points
   are now dropped.
6. Hidden supply pins named unlike their net (`VCC` pins on `+5V`, old libraries) fell off the net;
   the net is now drawn with the symbol of that name.
7. A no-connect mark at the end of a wire, not on the pin, was lost (new ERC errors).
8. A net class given by a directive label on a wire, or by a wildcard that the new net name no
   longer matches, was lost; the redrawn project now gets a pattern for each such net.
9. A name on a single pin was dropped, which left the pin open for ERC.
10. A name written on a wire stayed behind when the last check took the wire out, and then named
    the wire of another net that lay there: three pairs of nets joined on jetson-agx-thor-baseboard. The
    engine's own check looked at wires only and missed it; it now looks at names too.
11. A no-connect mark on a pin that is on a net all the same was dropped: pins stacked on one
    point, a supply symbol on a pin that is left open, two pins tied together and left open.
12. A power flag went with a wire that the last check took out; it now gets a row of its own.

Faults 5, 10 and 12 all follow from the last check taking a wire out again. Why the placement
draws such a wire at all was traced in one case: when the pieces at the pins of a part are put on
one after the other, a wire with a dog-leg can be laid on the row of a neighbouring pin whose own
wire comes later. That cause is not removed, only caught: the second wire is taken out and the net
is joined by name, which is correct but not what a person would draw.

The netlist comparison or ERC caught every one of these faults. Fault 10 the engine's own check of
its wires had missed: without the comparison as part of every run, a redraw with joined nets would
have passed.

What the other designs show: the engine is built for a circuit that has no readable drawing. Where
the source is a careful hand drawing, the redraw is correct but worse than the original. Looked at:
ecc83 and StickHub, where connections that the author drew as wires become names because the
engine finds no clean way, and old-style symbols (connectors with pins on top, a valve) get their
supply symbols and names too close together. The numbers point the same way: in 15 of
the 15 designs the redraw wires fewer pins than the source drawing, in 13 it shows more pins
by name only, and in 11 the score v0.2 is lower (ecc83 95.0 -> 84.4, StickHub 93.3 -> 55.1). All of
these are drawings made by people; bass-interface, a generated drawing with no wires, is the case
the engine improves. On `video`, whose sheets are joined by buses, the top sheet wires every
member on its own: 1644 crossings on an A1 sheet, unreadable. Not every page of every design
was looked at. No baseline repositories were available locally (the human baseline ran on the
cluster), so only the demo projects were used.

## What still looks bad, and why

- **`usb_audio`, RP2040 block.** Reads like a microcontroller sheet now, but the block is loosely
  packed; supplies with more than three capacitors stand in rows away from their pins; the flash is
  joined by six QSPI names; the oscillator that is not fitted (X601) is the library's small symbol
  with crowded pin names under its "not fitted" cross.
- **`front_panel`.** The LED lines reach the connector through dog-legs (2 crossings); one LED and
  the two switch units are still islands; the mating connector J901 only shows names.
- **`power`.** A third of the A2 sheet is empty. USB D+ and D- are now wired from the receptacle
  to the ESD array and loop round it (crossings 2 -> 4).
- **`meter`.** The network round D201/Q201 in the peak detector is still wired with detours
  (8 crossings on the sheet).
- **`outputs`, `headphone`.** At the clamp diodes of the line outputs the names of the two supply
  symbols touch the diode's own texts; at the headphone jack a signal name sits close to the pin
  names.
- **Units of one IC on another sheet** (U101C/D on `input`) are still drawn where the source has
  them when the input is a drawing.
- **Wide parts with many supplies** get ground symbols through dog-legs on crowded sides; tidy
  rows of supplies as a person would draw them are not planned as a whole.
- **Blocks from a netlist alone** are named after their IC and have no notes; a part with no IC
  near it (a lone test point) gets a block of its own.
- **Hand drawings as input** come out worse than they went in (see above); the engine does not
  try to keep any placement of the source.
- **Buses.** Signals that the source draws as a bus are wired one by one on the top sheet and shown
  by name at the parts.

## Limits

- One drawing style: signal flow left to right, supplies as symbols. No buses, no differential
  pair notation, no multi-page blocks.
- A source hierarchy of more than one level or with repeated sheets is flattened to one sheet per
  sheet instance; frames, notes and symbol uuids of the source are then not kept (the board link
  through uuids is lost; reference designators and the netlist are kept).
- Net classes are kept by membership. A class that the source gives through a directive label
  becomes a pattern in the project file; the label itself is not drawn.
- Hidden supply pins with two different names on one net cannot be drawn; the engine says so.
- Time: about half a minute for bass-interface, 645 s for the largest demo project (1507 components, 1800 nets, 71 sheets).
- The readability of the result is not checked by the engine. Its report lists where it fell back
  to names.

## Next steps

1. Blind rating of the Milestone 2 pages by the user (`build/engine_m2/side_by_side/`), mixed with
   the Milestone 1 pages and human designs, before more tuning.
2. Buses: a bundle of many nets between two sheets as one bus on the top sheet, with the members
   named at both ends. Until then, a rule that falls back to names when a top sheet would get
   hundreds of crossings.
3. Supply rows planned per part: all decoupling of one part in one place next to its supply pins,
   also for more than three capacitors; ground symbols of a crowded side on one line.
4. Large parts that share several nets drawn side by side with short wires (flash at the
   microcontroller, mating connectors) instead of names.
5. Use in a run: variant `redraw-auto` after the schematic session of the first pilot design, then
   a rating of that page.
