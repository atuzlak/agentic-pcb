## Profile rules: mixed-signal audio

- Newest stable toolchain (KiCad 10 or newer); `agentic-pcb start` records the exact versions.
- JLCPCB assembly (this profile supports JLCPCB only): one board, components on one side, Basic parts
  wherever possible, few Extended part types; every fitted part has an LCSC number or a sourcing note.
- Stackup for 4 layers: signal / solid GND plane (no tracks, no other nets) / power plane (split with
  kicad-splitplane) / signal.
- Analog stages are simulated with ngspice (`.meas` statements, limits in `sim/limits.json` derived from
  SPEC.md with requirement numbers in the deck comments).
- Analog nets are routed deliberately, not by an autorouter; the input stage sits away from USB, clocks
  and switching regulators.
