# Schematic engine: tool survey

Checked on 2026-12-18 for Milestone 1 (turn a netlist into a readable, wired KiCad 10 schematic).
Question for every tool: can it place and wire a schematic from a netlist, does it write KiCad 10
files, and may agentic-pcb import it? Licence rule of the project: only MIT, Apache or BSD code is
imported or vendored; no AGPL or other copyleft that would bind agentic-pcb.

Versions and licences are from PyPI and the GitHub API on that day. "Tried" means run here on
bass-interface; everything else was read as source or metadata only. Third-party code was read as
data and never executed, except the PyPI wheel of schematizer (MIT), which was installed into the
project venv for the trial and removed again.

## Result

No existing tool draws a schematic that passes as readable for a design of this size, and none
writes the KiCad 10 format. **schematizer** is the only one that places and routes automatically
and is worth keeping as a comparison; the engine in `src/agentic_pcb/redraw/` is our own, small and
deterministic, and uses KiCad itself (`kicad-cli`) for netlists, ERC and renders.

| Tool | Version · released | Licence | Places and wires from a netlist? | KiCad 10 files? | Verdict |
|---|---|---|---|---|---|
| [schematizer](https://github.com/devbisme/schematizer) | 0.3.0 · 2026-12-05 | MIT (deps numpy BSD, simp-sexp MIT) | **yes** (Python + compiled Rust engine) | no: writes version 20250114 (KiCad 9); kicad-cli 10 reads it | **tried; baseline, not the engine** (below) |
| [SKiDL](https://github.com/devbisme/skidl) | 3.0.0 · 2026-10-16 | MIT, but depends on `inspice` (GPL-3.0-or-later) | via schematizer | as schematizer | not imported (GPL dependency); nothing gained over calling schematizer directly |
| [circuit-synth](https://github.com/circuit-synth/circuit-synth) | 0.12.1 · 2026-01-09 | MIT, about 25 dependencies (openai, fastapi, scipy ...) | places, but puts a label on every pin; its wire router is not used by the generator | no (20250114) | not suitable: label soup by design |
| [kicad-sch-api](https://github.com/circuit-synth/kicad-sch-api) | 0.5.6 · 2025-11 | MIT | no: coordinates by hand, one pin-to-pin `auto_route_pins` | no (20250114) | not suitable |
| [kicad-skip](https://github.com/psychogenic/kicad-skip) | 0.2.5 · 2024-02 | LGPL-2.1 | no (editing API) | not maintained for 10 | excluded: licence, age |
| [kiutils](https://github.com/mvnmgrx/kiutils) | 1.4.8 · 2024 | GPL-3.0 | no (file API) | no | excluded: licence |
| KiCad IPC API, [kicad-python](https://gitlab.com/kicad/code/kicad-python) | 0.9.3 · 2026-12-01 | MIT | – | **no schematic API in KiCad 10**: the `Schematic` class is marked "KiCad 11"; `kicad-cli` 10.0.9 has no api command | wait for KiCad 11 (11.0.0-rc1 is of 2026-12-15) |
| [mixelpixx KiCAD-MCP-Server](https://github.com/mixelpixx/KiCAD-MCP-Server) | v2.10.0 · 2026-12-03 | MIT, depends on kicad-skip (LGPL) | no: an agent places by coordinates; has tidy-up and a legibility check | 9 and 10 | not an engine; useful later as an editing tool beside it (separate process, not imported) |
| Seeed kicad-mcp-server | – | **no licence file** found by GitHub | not checked further | – | excluded: unlicensed |
| [kicad-mcp-pro](https://github.com/oaslananka/kicad-mcp-pro) | not checked (see [related_work.md](related_work.md)) | AGPL-3.0 | an agent places; functional grouping | not checked | excluded: licence |
| [netlistsvg](https://github.com/nturley/netlistsvg) | last push 2024-01 | MIT | yes, but to SVG only (digital-style), JavaScript | – | not suitable: no KiCad output, needs node (not installed) |
| [ELK / elkjs](https://github.com/kieler/elkjs) | – | EPL-2.0 according to the project (GitHub reports no SPDX id) | layered graph layout (Java/JavaScript) | – | not used: weak copyleft, second runtime; layout only. The PyPI package named `elkjs` is unrelated (prints ASCII trees), do not install it |
| microsoft/SchGen | archived | MIT | research prototype for KiCad 8 | no | not maintained |

## The schematizer trial

Input: bass-interface as a generic hierarchical netlist (our converter; multi-unit parts split per
unit because schematizer cannot spread units over blocks): 443 parts, 209 nets, 35 nodes. Placed and
routed in 3.5 s. The numbers below are for its raw output, measured with `agentic-pcb readability`.

| Trial | v0.1 | v0.2 | wired pins | label-only pins | overlaps | crossings | off grid | power symbols misoriented |
|---|---|---|---|---|---|---|---|---|
| sheet `input`, flat | 64.0 | 85.4 | 51 | 10 | 5 | 4 | – | 6 of 18 |
| whole design, one sheet per block | 53.2 | 97.2 | 614 | 133 | 74 | 169 | 378 | 60 of 276 |

The v0.2 figure of the second row is inflated by 35 very small sheets and is not comparable.
Looking at the drawings (`build/engine_m1/survey/*.png`):

- signal flow reversed (the input jack on the right, mirrored), ground symbols lying on their side,
  op-amp units rotated, supplies that are not KiCad power symbols drawn as global labels;
- text over text, parts cramped, no frames, titles, notes or title block;
- 8 four-way junctions, 378 items off the 50 mil grid;
- routing failed on one of six seeds ("wire runs over pin");
- its built-in netlist check reported every net as unconnected on KiCad 10.0.9: a false alarm (it reads
  KiCad's netlist line by line with a pattern that no longer matches the format). Our own
  comparison showed the flat `input` output electrically identical to the source.

So schematizer works and is quick, but its output needs the same amount of tidy-up as drawing
afresh, and its file format is one KiCad version behind. Reproduce the trial with
`pip install --only-binary :all: schematizer==0.3.0` and the scripts kept in
`build/engine_m1/survey/` (the converter `kicad_to_generic.py`, `run_schematizer.py`).

## The claim about circuit-synth's score

A circuit-synth test file scored 93/100 in our human baseline. The file is
`tests/performance/07_memory_usage/memory_circuit/memory_circuit.kicad_sch`: 100 parts connected to
nothing but 200 power symbols, no wires, no labels. It is a memory benchmark, and the score says
that an empty drawing has nothing to object to, not that the generator draws readable schematics.
Its generated ESP32-C6 example scores 57 with 0 wired pins and 76 label-only pins.

## Milestone 2: symbols for a circuit without a drawing (checked 2026-12-18)

Question: for netlist-only input the engine needs each symbol from the KiCad libraries, in the form
a schematic embeds it (derived symbols resolved), and a placed-symbol node with all fields. Does a
permissively licensed tool already do that for KiCad 10?

| Tool | What it has for this step | Why not used |
|---|---|---|
| kicad-sch-api 0.5.6 (MIT; wheel downloaded and read as data, not installed or run) | a library cache that resolves `extends` (`library/cache.py`), symbol placement by coordinates | writes file version 20250114 (KiCad 9) from its own object model, so symbols cannot be handed to our writer as they stand; depends on sexpdata, pydantic, mcp, fastmcp, jinja2; its `cli/netlist.py` only exports netlists through kicad-cli, it does not read one |
| schematizer 0.3.0 (MIT), SKiDL 3.0.0 | take symbols from the libraries while generating | as in Milestone 1: KiCad 9 format, drawing not acceptable; SKiDL pulls in a GPL dependency |
| kicad-cli 10.0.9 | `sym export svg`, `sym upgrade` | no command that embeds or flattens a library symbol; KiCad 10 has no schematic API |

Decision: own loader, `src/agentic_pcb/redraw/library.py` (about 200 lines, no new dependency). It
reads only the wanted symbol out of a library file, resolves `extends` by KiCad's rule (an empty
mandatory field is inherited, other fields replace or are added, unit names follow the derived
symbol) and keeps KiCad's own text, so the embedded copy is the library's. Checked by KiCad
itself: ERC reports no `lib_symbol_mismatch` for the 417 parts of bass-interface drawn from its
netlist alone, and the netlist comparison includes library name, pin types and units of every part.

## Milestone 2: page packing and the top sheet (2026-12-19)

No further tool was searched for or tried for these two steps, and none was added as a dependency.

- **Top sheet.** The method is the layered drawing that ELK implements (columns by signal flow,
  crossing reduction by sweeps, lanes for nets that pass a column, ordered tracks in the channels
  between columns). ELK itself stays excluded for the reasons in the table above (EPL-2.0, a Java or
  JavaScript runtime beside Python). The plan is own code, `src/agentic_pcb/redraw/top.py` (about 360
  lines); on bass-interface it brings the top sheet from 131 crossings to 6. Python libraries for
  layered graph layout were not surveyed; that is open if the own plan stops being enough, for
  example for buses.
- **Paper size.** Choosing the order and the row breaks of a handful of blocks per sheet is a small
  search, `src/agentic_pcb/redraw/pack.py` (120 lines). Rectangle-packing libraries were not
  surveyed.
- **Other designs.** The engine was run on the 15 KiCad demo projects that have a schematic; see
  [milestone2_report.md](milestone2_report.md) for the result of each. The comparison with
  schematizer on bass-interface (above) was not repeated.

## Consequences

- Own engine, kept small: read the circuit, place by pin side and signal flow, wire, label the rest,
  compare the netlist. See [milestone1_report.md](milestone1_report.md) and
  [milestone2_report.md](milestone2_report.md).
- `kicad-cli` stays the judge: netlist export (XML), ERC, PDF.
- Revisit when KiCad 11 is stable (schematic IPC API) and when schematizer writes the KiCad 10 format;
  the netlist comparison works for any tool's output, so a second backend can be tried at any time.
