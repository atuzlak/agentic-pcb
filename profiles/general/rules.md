## Profile rules: general

- Newest stable toolchain (KiCad 10 or newer); `agentic-pcb start` records the exact versions.
- JLCPCB assembly by default: one board, components on one side, Basic parts wherever possible, few
  Extended part types; every fitted part has an LCSC number or a sourcing note.
- Stackup: 2 layers if the design allows it, otherwise 4 with a solid GND plane; choose and justify it in the architecture.
- Simulate the critical analog or power stages with ngspice where the SPEC has measurable limits for them
  (`.meas` statements, limits in `sim/limits.json` with requirement numbers).
- No device-type assumptions: anything specific to the device comes from SPEC.md.
