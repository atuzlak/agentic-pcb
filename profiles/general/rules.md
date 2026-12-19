## Profile rules: general

- Newest stable toolchain (KiCad 10 or newer); `agentic-pcb start` records the exact versions.
- The board house, the assembly mode and the parts source are those of the project file (section
  "Manufacturing and parts"); the default is JLCPCB with its assembly service. One board, components on one
  side. For JLCPCB assembly: Basic parts wherever possible, few Extended part types, and every fitted part
  has an LCSC number or a sourcing note.
- Stackup: 2 layers if the design allows it, otherwise 4 with a solid GND plane; choose and justify it in the architecture.
- Simulate the critical analog or power stages with ngspice where the SPEC has measurable limits for them
  (`.meas` statements, limits in `sim/limits.json` with requirement numbers).
- No device-type assumptions: anything specific to the device comes from SPEC.md.
