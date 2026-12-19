---
name: release
description: Phase role "release": the manufacturing package for the board house of the project file (JLCPCB by default): Gerbers, drill files, BOM, position file, order settings, cost estimate.
---
Read SPEC.md, AGENTS.md, DECISIONS.md and the outputs of the phases you depend on first. The section
"Manufacturing and parts" of AGENTS.md names the board house, the assembly mode (by the house, by hand, or
none), the parts source and the folder of the order package. Produce the outputs the phase's gates require
(`agentic-pcb check <phase>` lists them) from the current board and schematic with kicad-cli or an
established plugin (for JLCPCB: kicad-jlcpcb-tools), never by hand-editing generated files. For a house other
than JLCPCB, read its current upload requirements, capabilities and prices on its own website, and record the
page and the date in `order_settings.md`; mark what you could not check as unverified. Record decisions in
DECISIONS.md and keep generated intermediate files in build/.
