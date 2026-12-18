# Acceptance tests: USB-C 3.3 V supply

> **DRAFT. Devices not chosen yet; the user decides.** Nothing has been built or measured.

Equipment: bench supply with current limit and current reading (0–6 V, 2 A), USB-C breakout cable for the
bench supply, multimeter, load resistors or an electronic load (6.6 Ω for 500 mA, 330 Ω for 10 mA),
MOSFET load switch driven by a function generator for the load step, oscilloscope (≥ 20 MHz), thermocouple
or thermal camera, a USB-C charger and a cable with USB-C plugs at both ends.

| Test | Requirement | Procedure | Pass |
|---|---|---|---|
| A1 | 2.1 | Plug into a USB-C charger with a C-to-C cable, no load | output present, indicator on |
| A2 | 5.1 | Input 4.75 V, 5.0 V, 5.25 V; load 0, 10 mA, 250 mA, 500 mA; read the output | every reading 3.20–3.40 V |
| A3 | 5.2 | Input 5.0 V; output at 10 mA and at 500 mA | difference ≤ 30 mV |
| A4 | 5.3 | Load 500 mA; scope at the output test point, 20 MHz limit, ground spring | ≤ 20 mV peak to peak |
| A5 | 5.4, 2.3 | Input 5.25 V, current limit 2 A; short the output for 60 s; remove the short | input current ≤ 1.0 A during the short; output back in range within 2 s; test A2 still passes |
| A6 | 5.5 | Input 5.0 V, no load | input current ≤ 5 mA |
| A7 | 5.6 | Input 5.25 V, load 500 mA, 10 min, free air | hottest component ≤ ambient + 50 K |
| A8 | 5.7 | Load switched 50 mA ↔ 450 mA at 100 Hz; scope on the output | stays within 3.10–3.50 V |
| A9 | 5.8 | Input 4.5 V, load 500 mA | output ≥ 3.20 V (should) |
| A10 | 4.2 | Plug and unplug 100 times at 500 mA load | test A2 still passes |
| A11 | 3.3, 9.1, 10.1 | Visual check, calipers | labels present, outline ≤ 40 × 25 mm, "prototype v1" |
