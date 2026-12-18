# Acceptance tests: USB sensor node

> **DRAFT. Devices not chosen yet; the user decides.** Nothing has been built or measured.

Equipment: computers with Linux, Windows 11 and macOS, a serial terminal that timestamps lines, bench supply
−5 V to +12 V, multimeter, 1 MΩ resistor, reference thermometer (±0.1 °C), USB current meter, stopwatch.

| Test | Requirement | Procedure | Pass |
|---|---|---|---|
| A1 | 5.1, 6.4 | Plug in on each operating system, no driver installed | serial port present within 3 s; lines arrive |
| A2 | 2.3 | Capture 20 lines | format `ms,degC,mV`; time increases |
| A3 | 5.2 | Still air, reference thermometer 1 cm from the sensor, wait 15 min, compare at two ambient temperatures between 20 °C and 30 °C | difference ≤ 0.5 °C |
| A4 | 5.3 | Device at room temperature unplugged for 30 min; plug in; note the reading at 10 s and at 15 min, constant ambient | rise ≤ 0.3 °C |
| A5 | 5.4 | Input 0.05, 0.5, 1.65, 3.0, 3.25 V from the bench supply, multimeter in parallel | error ≤ 1 % of reading + 5 mV |
| A6 | 5.5 | −5 V for 60 s, +12 V for 60 s at the input | readings 0 and full scale; test A5 passes afterwards |
| A7 | 5.6 | 1 MΩ in series with 3.0 V | reading ≥ 1.5 V (input ≥ 1 MΩ) |
| A8 | 5.7, 2.4 | Log 10 min at each rate; press the button to change | 1.00 ± 0.02 and 10.0 ± 0.2 lines/s; indicator follows |
| A9 | 5.8 | USB current meter, 10 lines/s | ≤ 50 mA |
| A10 | 5.9 | 1000 lines with the input shorted and at 1.65 V | standard deviation ≤ 2 mV (should) |
| A11 | 2.5, 6.1–6.3 | Build with `firmware/build.sh` on a clean checkout; load the image over USB as described | build succeeds, host tests pass, the device runs the new image |
| A12 | 3.2, 3.3, 9.1, 10.1 | Visual check, calipers | labels, debug access, outline ≤ 60 × 25 mm, "prototype v1" |
