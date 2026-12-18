# Acceptance tests: 5 V / 2 A step-down converter

> **DRAFT. Devices not chosen yet; the user decides.** Nothing has been built or measured.

Equipment: bench supply 0–30 V / 3 A with current limit and readings, two multimeters, load resistors or an
electronic load (2.5 Ω / 10 W for 2 A, 5 Ω, 50 Ω, 500 Ω), MOSFET load switch with a function generator,
oscilloscope (≥ 20 MHz) with a ground spring, thermocouple or thermal camera.

| Test | Requirement | Procedure | Pass |
|---|---|---|---|
| A1 | 5.1 | Input 7, 12, 24 V; load 0.1, 1, 2 A; read the output at the terminal | every reading 4.85–5.15 V |
| A2 | 5.2 | Load 2 A, input 12 V and 24 V; scope at the ripple point, 20 MHz limit | ≤ 50 mV peak to peak |
| A3 | 5.3 | Input 12 V; measure input and output voltage and current at 1 A and 2 A | ≥ 85 % at 1 A, ≥ 80 % at 2 A |
| A4 | 5.4 | Load switched 0.5 A ↔ 1.5 A at 100 Hz, input 12 V | within 4.75–5.25 V, settled in ≤ 1 ms |
| A5 | 5.5, 2.2 | −24 V at the input for 60 s, current limit 1 A | input current ≤ 10 mA; test A1 passes afterwards |
| A6 | 5.6, 2.2 | Input 24 V, output shorted for 60 s, then released | average input current ≤ 0.5 A; output back by itself; test A1 passes afterwards |
| A7 | 5.7 | Input 12 V, no load | ≤ 10 mA |
| A8 | 5.8 | Input 24 V, load 2 A, 15 min, free air | hottest component ≤ ambient + 60 K |
| A9 | 5.9, 4.2 | Single-shot captures of the output: supply switched on and off at 12 V and 24 V with 0.1 A and 2 A; 2 A load disconnected | never above 5.5 V; rise without a dip |
| A10 | 5.10 | Load 10 mA, input 12 V | ≤ 80 mV peak to peak (should) |
| A11 | 4.1 | Input 28 V for 60 s, load 0.1 A | no damage; test A1 passes afterwards |
| A12 | 3.1, 9.1, 10.1 | Visual check, calipers | labels, outline ≤ 50 × 40 mm, M3 holes, "prototype v1" |
