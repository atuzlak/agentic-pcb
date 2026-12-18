# Related work: tools for agent-made, readable KiCad schematics

State of 2026-12-17. Stars, licences and last commits come from the GitHub/GitLab APIs and repository
pages, versions from PyPI and the project release pages. Marked **(unverified)** where only third-party
sources or inference were available. The question asked of every tool: *can an AI agent use it to produce a
KiCad 10 schematic that a human engineer can read and keep editing?*

## KiCad itself

- **KiCad 10.0.9** is the current stable release (2026-12-11); it writes `.kicad_sch (version 20260306)`.
  **KiCad 11.0.0-rc1** was announced on 2026-12-16 (file version 20261130).
- **IPC API:** KiCad 9 and 10 only support API plugins in the PCB editor, and only with a running GUI. The
  KiCad 10 schematic protobuf has types but no commands. **KiCad 11** adds schematic commands
  (`GetSchematicHierarchy`, `GetSchematicNetlist`, `PlaceSymbolFromLibrary`, item get/create), schematic-editor
  plugins and headless use through kicad-cli, and removes the SWIG bindings. kicad-python (kipy 0.9.3, MIT)
  already has a `Schematic` class marked "KiCad 11".
- **kicad-cli 10** covers what a gate needs: `sch erc --format json --severity-all`, `sch export
  pdf|svg|netlist|bom`, `pcb drc --schematic-parity`, and `sch upgrade --force`, which re-saves a generated
  file through KiCad's own writer (a cheap way to normalise generator output).
- **ERC and readability:** KiCad 10 has a few checks that touch readability: `endpoint_off_grid`,
  `four_way_junction` and `single_global_label` (both *ignored by default*), `label_multiple_wires`,
  `isolated_pin_label`, `similar_labels`, `unconnected_wire_endpoint`, `stacked_pin_name`. It has **no**
  check for overlapping symbols or text, wire crossings, signal flow or sheet density. A gate that runs ERC
  with `--severity-error` (as bass-interface does) hides all of these.

## Tools

| Tool | What it does | Licence | Stars · last commit · release | KiCad 10 | Places graphics? | Fit |
|---|---|---|---|---|---|---|
| [SKiDL](https://github.com/devbisme/skidl) 3.0 + [schematizer](https://github.com/devbisme/schematizer) | Circuits as Python; `generate_schematic()` hands a netlist to schematizer, which places and routes hierarchical sheets with drafting rules | MIT | 1761 / 4 · 2026-11 / 2026-12 · 3.0.0 / 0.3.0 | no: schematizer 0.3.0 writes file version 20250114 (KiCad 9), which KiCad 10 reads | **yes, automatic** | tried 2026-12-18: works, output not readable enough; SKiDL 3.0.0 needs `inspice` (GPL-3.0-or-later). See [schematic_engine_survey.md](schematic_engine_survey.md) |
| [mixelpixx KiCAD-MCP-Server](https://github.com/mixelpixx/KiCAD-MCP-Server) | ~67 schematic tools (symbols, wires, labels, hierarchy, ERC, export) and tidy-up tools (`lint_offgrid`, `autoplace_schematic_fields`, `lint_schematic_cosmetic`, floating labels, orphan wires) | MIT | 3982 · 2026-12-16 · v2.10.0 | 9 and 10 | manual coordinates + tidy-up | medium–high |
| [kicad-mcp-pro](https://github.com/oaslananka/kicad-mcp-pro) | Grid-snapped editing with overlap warnings, free-placement search, functional auto-placement, plan/apply/rollback, `sch_visual_qa` and PNG renders | AGPL-3.0 | 306 · 2026-12-17 · v4.32.1 | qualified on 10.0.7/10.0.8 | manual + functional grouping | medium–high |
| [kicad-cli](https://docs.kicad.org/10.0/en/cli/cli.html) / [KiBot](https://github.com/INTI-CMNB/KiBot) / KiAuto | ERC/DRC, PDF/SVG renders, CI outputs | GPL / AGPL-3.0 / Apache-2.0 | – / 768 / 92 · 2026-12 · 10.0.9 / 1.9.1 / 2.3.10 | yes | no (render and check) | **high as the gate** |
| [kicad-happy](https://github.com/aklofas/kicad-happy) | Claude/Codex skills and a GitHub Action for electrical, EMC, SPICE, DFM and release review | MIT | 2088 · 2026-12-14 · v3.0.2 | yes | no | medium (electrical reviewer; no drafting checks found) |
| [KiCad 11 IPC API](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/) + kicad-python | Live, editor-correct schematic edits | GPL / MIT | – · 11.0.0-rc1 | no schematic API in 10 | live edits (11) | low now, **high on KiCad 11** |
| [copperhead](https://github.com/copperheadhq/copperhead) | Brief-to-board agent CLI: the LLM edits KiCad text, loops on ERC/DRC, git snapshots and rollback, DECISIONS.md | Apache-2.0 | 785 · 2026-12-15 · v0.15.1 | 9+ | LLM text edits | low–medium (a peer: process ideas, not a layout tool) |
| [tscircuit](https://github.com/tscircuit/tscircuit) + schematic-trace-solver + circuit-json-to-kicad | TSX circuits with their own schematic layout; KiCad export | MIT | 3199 / 15 / 10 · 2026-12 | not stated; multi-sheet export missing | yes (own format) | medium–low (third-party test: LVS fails because net names differ) |
| [circuit-synth](https://github.com/circuit-synth/circuit-synth) | Python circuits to KiCad projects, Claude agents included | MIT | 302 · 2026-03-08 · v0.12.1 | KiCad 10 PRs open, unmerged | yes (bug #614: ports stacked) | low (stalled) |
| [kicad-sch-api](https://github.com/circuit-synth/kicad-sch-api) | Read/write API for `.kicad_sch` with an MCP server | MIT | 58 · 2025-12-05 · 0.5.6 | no (7/8) | manual coordinates | low (issue #212: load+save corrupts) |
| [kicad-skip](https://github.com/psychogenic/kicad-skip) | S-expression editing from a REPL (clone, wire, label) | LGPL-2.1 | 231 · 2024-05-26 · 0.2.5 | unclear | manual | low–medium (backend of mixelpixx) |
| [kiutils](https://github.com/mvnmgrx/kiutils) | Dataclass parser/writer for all KiCad files | GPL-3.0 | 131 · 2024-07-10 · 1.4.8 | no | manual | low |
| [atopile](https://github.com/atopile/atopile) | `.ato` language: constraints, part picking, PCB update | MIT | 4210 · 2026-10-14 · 0.15.9 (PyPI) | PCB only | **no schematic** | low for schematics |
| [netlistsvg](https://github.com/nturley/netlistsvg) / [ELK](https://github.com/eclipse-elk/elk) | SVG schematics from JSON / layered graph layout | MIT / EPL-2.0 | 847 / 388 · 2024-01 / 2026-12 | no KiCad output | engine only | low (would need our own KiCad writer) |
| Seeed [kicad-mcp-server](https://github.com/Seeed-Studio/kicad-mcp-server) | Analysis, pin-level net tracing; experimental editing | MIT in README, no LICENSE file | 252 · 2026-12-16 | 9+, 10 recommended | experimental | medium for review |
| [lamaalrajih/kicad-mcp](https://github.com/lamaalrajih/kicad-mcp) | Project analysis, DRC, BOM, netlists | MIT | 544 · 2025-10-17 | 9+ | no | low |
| ksch, akcli, openkonnect, zeo | YAML→sch compiler / op-lists + net-diff / IPC MCP server / KiCad fork with agent sidebar | none / MIT / MIT / AGPL | 0–33 | unclear | partly | low (immature) |

No dedicated open-source **readability linter** for KiCad schematics exists. The closest are mixelpixx's
cosmetic lints and kicad-mcp-pro's `sch_visual_qa`.

## Research

- **AMSchem** (arXiv 2611.12333, 2026): a training-free agent for netlist→schematic that separates drawing
  intent from geometry. Deterministic validators plus visual feedback reach 85 % valid schematics, against
  32.5 % for direct generation. It is closest to our "deterministic check + visual review" loop.
- **SchGen** (arXiv 2605.30345, Microsoft; github.com/microsoft/SchGen): an LLM with a code representation
  of relative placement and pin-name wiring that writes editable KiCad schematics (KiCad 8).
- **Schemato** (arXiv 2411.13899): a fine-tuned LLM for netlist→LTspice/CircuiTikz.
- **EEschematic** (arXiv 2510.17002): a multimodal agent for analog schematics with visual chain-of-thought.
- **PCBSchemaGen** (arXiv 2602.00510): LLM code synthesis with a 5-layer verifier, no readability focus.
- **Commercial:** Flux.ai (agent in its own editor; auto-layout is PCB-only), JITX (code-generated schematic
  and layout, proprietary), Quilter (layout only), Cadence and Siemens agents (IC/PCB layout focus).
- **Field report:** JLCPCB's Claude Code + kicad-mcp-pro test (KiCad 10.0.4, Oct 2026) found units placed on
  top of each other and two overlapping labels that silently merged two nets. ERC only warned; a netlist
  comparison caught it. This is why agentic-pcb checks overlaps geometrically and reviews the renders.

## Agent harnesses and products

The tools for running the agents themselves (Claude Code, Codex CLI, Gemini/Antigravity CLI, Grok Build,
Copilot CLI, and the open-source harnesses opencode, goose, mini-swe-agent, OpenHands, Qwen Code) are compared
in [model_benchmark.md](model_benchmark.md).

## What agentic-pcb takes from this

1. **Gate with kicad-cli** (ERC with all severities, netlist, renders). KiBot is an alternative front end for
   the same outputs if the project later needs its output catalogue.
2. **Edit with an MCP server** (mixelpixx first, as it is MIT and the most used; kicad-mcp-pro for its
   placement search and visual QA) so that the agent moves and tidies parts like a human would.
3. **Draw with the redraw engine** (`agentic-pcb redraw`, own code since Milestone 1): schematizer was tried
   and is kept as a comparison only ([schematic_engine_survey.md](schematic_engine_survey.md)). The KiCad file
   is the source after the first tidy-up; the gate `netlist_equivalence` keeps it on the agreed circuit.
4. **Use kicad-happy as a second, electrical reviewer** next to agentic-pcb's own reviewer.
5. **Plan for KiCad 11**: once it is stable, live edits through the schematic IPC API replace text edits.

## What agentic-pcb had to write itself, and why

- **The readability metrics** (`src/agentic_pcb/readability/`): no tool measures overlaps, label soup,
  hidden interfaces, crossings, decoupling distance or power-symbol orientation on KiCad 10 files. ERC has
  only a few of these, mostly ignored by default. The geometry (pin positions under rotation and mirror) is
  checked against KiCad's own ERC in `tests/test_schematic_transform.py`.
- **The gate engine, budget and recorder**: copperhead keeps its loop inside one agent product. agentic-pcb
  needs gates that every agent product (and a benchmark harness) has to pass through, with cost caps and a
  comparable log. Harbor and the benchmark harnesses log runs but do not gate hardware phases.
- **The KiCad file reader** (`src/agentic_pcb/kicad/schematic.py`): kiutils and kicad-sch-api do not support
  KiCad 10 files; kicad-skip is unmaintained. The reader is read-only and small; writing stays with KiCad,
  the MCP servers or schematizer.

## Added 2026-12-17: board corpora and HeyPCB
- **HeyPCB** (https://heypcb.ai, HeyPCB, Inc.): a commercial AI PCB designer ("Describe it. Get a board."), working on KiCad-native files. Its paid plans offer "API and MCP access". Its public gallery, Circuit World (https://heypcb.ai/explore), showed 42,222 boards on 2026-12-17; many are imported from public GitHub KiCad repositories, labelled with the upstream author, repo link and licence. The terms forbid scraping ("Reverse engineer, scrape, or abuse the Service beyond normal product use"), so it is not a data source for agentic-pcb. It is a related product and a possible "agent product" arm of the benchmark, if its terms allow that.
- **HardLabs, "State of Open Hardware on GitHub 2026"** (https://www.hardlabs.io/reports/state-of-open-hardware-2026): KiCad files of 21,229 public GitHub repositories, 40,424 boards, data as of 2026-10-13. Aggregate CSVs can be downloaded and must be credited. It is useful for choosing a corpus.
- **Open Schematics** (https://huggingface.co/datasets/bshada/open-schematics): about 88k schematic records with renders and PCB files, labelled CC-BY-4.0. The source projects keep their own licences.
- **Use in agentic-pcb:** a human-design baseline for the readability and layout metrics (score distribution over many open boards, computed on Euler from the original GitHub repos; only metrics are published, no files). Not a source of benchmark tasks: the models have likely seen these boards in training.
