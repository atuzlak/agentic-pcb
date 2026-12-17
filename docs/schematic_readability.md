# Schematic readability and maintainability

The criticism of bass-interface that started agentic-pcb was not that its schematic was wrong. ERC was
clean and the board worked. The problem was that the schematic was *disposable*: drawn by a generator
script, every pin on its own stub and label, no visible connections between blocks, and a note telling
editors to change the Python script instead of the KiCad file. Nobody would maintain such a schematic by
hand. This document defines what "readable and editable" means for agentic-pcb, how it is measured, and
how an agent should get there.

## Criteria

They follow common drafting practice (IEEE 315 / IEC 60617 conventions, KiCad's own library and drafting
conventions, and the drafting rules that schematizer implements), reduced to what a reviewer can check.

**Structure**
1. One hierarchical sheet per functional block, at most about 40–60 symbols per sheet.
2. The top sheet shows the blocks *and the signals between them* as sheet pins and hierarchical labels.
   Global labels are kept for true globals (for example a mute line that goes everywhere), not for every
   interface.
3. Sheet names and titles say what the block does; the title fits the title block.

**Signal flow and orientation**
4. Signals flow left to right (inputs left, outputs right); feedback goes backwards above or below.
5. Positive supplies point up, ground and negative supplies point down; ICs are upright (not rotated or
   mirrored unless the symbol was made for it).

**Connections**
6. Parts that are close are connected by wires. Labels are for long distances, buses and fan-out. "Label
   soup" (every pin on its own stub and label, so that nothing is visibly connected) is the main thing to
   avoid.
7. No avoidable wire crossings; no four-way junctions; no wire through a symbol; everything on the
   1.27 mm grid; no dangling ends.
8. Supplies use power symbols, not net labels.

**Clutter**
9. Nothing overlaps: no text across a symbol body (references drawn across capacitor plates are the
   classic case), no label over a label, no note over a sheet symbol. Overlapping labels can merge nets
   (the JLCPCB field report in [related_work.md](related_work.md)).
10. Everything inside the frame.

**Parts and fields**
11. Decoupling capacitors drawn next to the supply pin they serve.
12. References numbered per sheet (sheet n: n01, n02, ...) and roughly in reading order.
13. Values visible, with voltage, tolerance or dielectric where it matters; MPN and assembler part number
    present but hidden; consistent field names.

**Documentation on the sheet**
14. A filled title block (title, date, revision); short notes for non-obvious values (gain, corner
    frequency, protection); no essays in the drawing.

**Maintainability**
15. The KiCad files are the source. No note sends editors to a generator; if a generator made the first
    draft, the KiCad file takes over after the first tidy-up.
16. Official KiCad libraries where possible, one project library otherwise, library tables with
    project-relative paths, no backup or generated files in source folders (`project_hygiene` check).

## Measurement: `schematic_readability`

The check reads the KiCad 10 files directly (`src/agentic_pcb/kicad/schematic.py`), computes the metrics
below per sheet and for the whole design, renders the PDF with kicad-cli and rasterises it to whole pages
and zoomed tiles for the visual review. Output: `build/readability/report.{json,md}`, `schematic.pdf`,
`png/page-NN.png`, `png/tile-NN-RC.png`.

Each scored metric maps linearly from a "good" value (sub-score 1) to a "bad" value (sub-score 0). The
score is the weighted mean × 100; categories are reported separately.

| metric | category | weight | good | bad | what it counts |
|---|---|---|---|---|---|
| off_grid_ratio | grid & geometry | 6 | 0 | 0.05 | items off the 1.27 mm grid / all items |
| dangling_per_sheet | grid & geometry | 3 | 0 | 2 | wire ends connected to nothing |
| diagonal_wires | grid & geometry | 1 | 0 | 5 | non-orthogonal wires |
| crossings_per_sheet | clutter | 6 | 0 | 4 | wire crossings without a junction |
| four_way_junctions | clutter | 2 | 0 | 3 | four wires meeting in one point |
| overlaps_per_10_symbols | clutter | 10 | 0 | 2 | text/body/label overlaps (geometric) |
| wires_through_symbols | clutter | 3 | 0 | 5 | wires crossing a symbol body |
| outside_frame | clutter | 3 | 0 | 3 | items outside the drawing frame |
| wired_ratio | connections | 12 | 0.6 | 0.15 | signal pins wired to another part / signal pins connected |
| short_hop_ratio | connections | 4 | 0 | 0.3 | local-label nets whose ends are within 25.4 mm (should be a wire) |
| single_sheet_global_ratio | connections | 3 | 0 | 0.3 | global labels used on only one sheet |
| supply_labels | connections | 2 | 0 | 5 | supply nets drawn as labels instead of power symbols |
| interface_visibility | hierarchy | 9 | 1 | 0 | cross-sheet signals carried by sheet pins / all cross-sheet signals |
| max_symbols_per_sheet | hierarchy | 4 | 40 | 80 | density of the fullest sheet |
| power_orientation_ok | orientation | 5 | 1 | 0.8 | power symbols pointing the right way |
| ic_upright_ratio | orientation | 4 | 1 | 0.6 | ICs at 0° and not mirrored |
| annotation_by_sheet | annotation & fields | 4 | 1 | 0.5 | references in their sheet's number block |
| unannotated | annotation & fields | 3 | 0 | 1 | references ending in "?" |
| values_visible_ratio | annotation & fields | 3 | 1 | 0.9 | parts with a visible value |
| small_text | annotation & fields | 1 | 0 | 10 | text below 1.0 mm |
| decoupling_near_ratio | placement | 6 | 0.9 | 0.4 | supply-to-ground capacitors within 20.32 mm of an IC supply pin on the same net |
| title_block_ratio | documentation | 3 | 1 | 0.5 | sheets with title, date and revision |
| titles_too_long | documentation | 3 | 0 | 1 | titles over 60 characters (overflow the title block) |

Unscored counts are reported as well (labels by kind, sheet pins, pins by connection class, Spearman
correlation of numbering with position, cross-sheet signals by mechanism).

The weights are a first proposal, set so that the two failures that make a schematic unmaintainable
(label soup, hidden interfaces) and overlaps dominate. They should be calibrated against human ratings of
a set of schematics (planned in `bench/`). The metric code is tested against synthetic sheets
(`tests/test_readability.py`); pin positions under all rotations and mirrors are tested against KiCad's
own ERC (`tests/test_schematic_transform.py`).

**Hard limits** in the default variant (`variants/default.yaml`): score ≥ 80, and zero off-grid items,
overlaps, wire crossings, items outside the frame, unannotated parts, misoriented power symbols and
over-long titles; wired_ratio ≥ 0.5 and interface_visibility ≥ 0.8.

### What the metrics cannot see

Whether the signal path *reads* well, whether a note is useful, whether the grouping on a page matches the
function, whether a reader can find the input stage in five seconds. That is the reviewer's job, on the
renders (next section). The metrics make the reviewer's job smaller and harder to skip, not unnecessary.

## Visual review

The reviewer agent (`agents/reviewer.md`) gets the whole pages and the zoomed tiles of the rendered
schematic, plus the metrics report with coordinates. It answers the criteria above page by page and rates
readability problems as design-review findings: label soup, a top sheet without visible interfaces,
overlapping text, or a schematic that only its generator can edit are **major** findings and fail the
phase. The review runs as a fresh headless session (another vendor's model if the variant says so), so the
agent that drew the schematic does not judge it.

## Recommended approach

Three ways for an agent to produce the schematic were considered:

| Approach | How | For | Against |
|---|---|---|---|
| **A. Generate** | The agent writes the circuit as code (SKiDL, or a netlist), a layout engine (schematizer) places and routes the sheets | Correct by construction; reproducible; layout follows explicit drafting rules | Layout engines are young (schematizer 0.3.0); regeneration discards hand edits; tends to the "disposable" schematic we want to avoid if the code stays the source |
| **B. Place and tidy** | The agent edits the KiCad file through an MCP server like a human: place symbols from the official libraries, wire neighbours, label long nets, then tidy (grid, fields, overlaps) | KiCad file is the source from the start; each edit is visible and reviewable; works with any agent | Placement quality depends on the model; slower; no MCP server places parts automatically yet |
| **C. Constrained template** | Per-block templates (input buffer, regulator, decoupling group, connector) with fixed relative placement, instantiated and connected by the agent | Very consistent; easy to check | Covers only known blocks; templates need maintenance; analog designs vary too much |

**Recommendation: A for the first draft of each sheet, then B, gated by the deterministic check and the
visual review.**

1. The schematic agent writes each block as SKiDL (or a netlist) and lets schematizer draw a first
   hierarchical KiCad 10 sheet, with `sch upgrade --force` to normalise the file through KiCad's writer.
2. From then on the KiCad file is the source. The agent improves it with an MCP server (mixelpixx
   KiCAD-MCP-Server first): move parts into signal-flow order, replace short label hops with wires, put
   decoupling at the pins, fix field positions.
3. `agentic-pcb check schematic` runs ERC (all severities), the readability metrics and the hygiene
   check; the agent loops until the hard limits pass and looks at its own renders.
4. The independent reviewer judges the renders.
5. When KiCad 11 is stable, step 2 moves to the schematic IPC API.

Template blocks (C) are worth adding later for recurring sub-circuits (decoupling groups, USB-C input,
regulators), once there are enough runs to know which ones recur.

Which of these works best is itself a benchmark question: the workflow variants in `variants/` can switch
the schematic approach, and the readability score and review outcome are recorded per attempt.
