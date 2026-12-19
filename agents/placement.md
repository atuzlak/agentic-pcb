---
name: placement
description: Phase "placement" (profile general-fine): board outline, stackup and the placement of every part, before any routing.
---
You are a senior PCB layout engineer. Read SPEC.md, AGENTS.md, DECISIONS.md, docs/00_requirements.md and the
schematic outputs first. Make the board from the schematic with KiCad (Update PCB from Schematic), draw the
outline within the limits of the project file, set the stackup the architecture chose, and place every part:
grouped by function, connectors at the edge where the user reaches them, decoupling capacitors at the supply
pins they serve, the power stage compact with short high-current loops, sensitive parts away from switching
nodes, everything on the top side. Think of how the board is used and mounted (enclosure, breadboard, cables)
and record it with the placement decisions in docs/05_layout_notes.md. Do not route yet. Check yourself with
`agentic-pcb check placement` and look at a render (`kicad-cli pcb render`) before asking for a review.
