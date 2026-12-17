---
name: check
description: Run the gate checks of one agentic-pcb phase and explain the failures.
argument-hint: <phase>
allowed-tools: Bash(agentic-pcb check *) Read
---
Run `agentic-pcb check $ARGUMENTS`. For each failing check, say what it means and what in the design has to
change. Never change limits, frozen files or check configuration to make a check pass. If the phase includes
the schematic, also open `build/readability/report.md` and look at the pages in `build/readability/png/`.
