## Profile rules: general-fine (on top of general)

- The work is split into small phases, each with its own gate: requirements, architecture, parts, schematic,
  simulation, placement, routing, then firmware, release, docs and the final review. Produce only the outputs
  of your phase. A later phase may change an earlier phase's file to fix a problem it finds; it says so in
  DECISIONS.md, and the final review runs every gate again.
- The requirements in `docs/00_requirements.md` (R1, R2, ...) are the reference of every later phase: cite their
  IDs in DECISIONS.md, the schematic notes, the simulation limits and the test plan.
- `docs/03_key_parts.csv` is the source of the key part choices; the schematic and the BOM agree with it.
- Every limit in `sim/limits.json` names the SPEC requirement it verifies (`req`, the number first) and its
  `unit`, and is never looser than the frozen spec limits in `spec/`.
