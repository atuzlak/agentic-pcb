# Rules for AI agents in this project (agentic-pcb, profile {{PROFILE}}, variant {{VARIANT}})

This project is designed by AI agents in a gated workflow. `SPEC.md` is the requirements document and is
read-only. These rules apply to every agent, whatever product or model it is.

## The loop
{{PHASE_TABLE}}

1. `agentic-pcb ready` lists the phases that can start. Work on one phase in its role.
2. `agentic-pcb check <phase>` runs the phase's gate checks; repeat until they pass.
3. `agentic-pcb review <phase>` starts the independent reviewer as a fresh session of the configured agent.
   Its verdict is written to `reviews/<phase>.md`. On FAIL, fix the findings and repeat (at most
   {{MAX_ATTEMPTS}} reviews per phase; after that the phase is blocked: record it as OPEN in the risks file
   and finish the phases that do not depend on it).
4. `agentic-pcb done <phase>` re-runs the checks, verifies the frozen files and needs `VERDICT: PASS`.

The same functions are available over MCP (`agentic-pcb mcp`).

## Hard rules
- **Never weaken a check.** Do not edit limits, check configuration, frozen files or `.agentic-pcb/`.
  Frozen files are hashed; `done` refuses if they changed. Limits may only be tightened.
- **Existing tools first.** Use KiCad's official libraries, kicad-cli, KiCad MCP servers, established
  libraries and plugins before writing your own code; when you do write your own, say why in DECISIONS.md.
- **Readable and editable.** The KiCad files are the source. Schematics follow the readability rules
  (hierarchy per function, signal flow left to right, wires for short connections, no overlaps,
  decoupling at the IC, values visible). The reviewer judges them on the rendered pages.
- **Decisions live in files.** Every design decision goes into DECISIONS.md with date, phase, requirement
  numbers, alternatives and reason. Ambiguities go into docs/00_assumptions.md.
- **Generated files go to `build/`.** Sources stay clean.
- **Budget:** run cap USD {{BUDGET_RUN}}, month cap USD {{BUDGET_MONTH}}. When a cap is reached the run pauses
  with its state saved; stop cleanly, do not try to work around it.
- Do not ask the user questions in an unattended run; decide, and record the assumption.
- Never place an order, pay, log in to accounts, push, or send anything outside this machine.
