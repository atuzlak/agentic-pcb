# Acceptance tests: USB power monitor

> **DRAFT. Devices not chosen yet; the user decides.** Nothing has been built or measured.

`sim_limits.json` (draft): the design provides the two ngspice decks named there. `gain_err_pct` is the
gain error of the stage with nominal parts, `bw_hz` its −3 dB bandwidth, `cm_err_ma` the change of the
indicated current when the measured voltage moves from 1 V to 24 V at zero current, `leak_ua` the current
drawn from the measured path at 24 V.

Equipment: bench supply 0–30 V / 5 A, 6½-digit or calibrated 4½-digit multimeter (voltage and current),
load resistors or an electronic load (4 Ω / 50 W, 12 Ω, 120 Ω, 1.2 kΩ, 12 kΩ), MOSFET load with a function
generator, computer with a serial logger, thermocouple or thermal camera.

| Test | Requirement | Procedure | Pass |
|---|---|---|---|
| A1 | 5.1 | Calibrate at 2 V and 20 V; apply 1, 5, 12, 24 V; compare with the multimeter | error ≤ 0.5 % + 10 mV |
| A2 | 5.2 | Zero with no load; calibrate at 1 A; set 10 mA, 100 mA, 1 A, 3 A at 12 V; multimeter in series | error ≤ 1 % + 2 mA |
| A3 | 5.3 | 3 A through the path; multimeter across the two supply terminals | ≤ 100 mV |
| A4 | 5.4 | No load; step the measured voltage 1 V → 24 V | current reading changes by ≤ 2 mA |
| A5 | 5.5 | No load, 12 V, 10 000 lines at 1000 per second | standard deviation ≤ 0.5 mA |
| A6 | 5.6 | Sine-modulated load 100 mA ± 50 mA at 10, 100, 300 Hz | amplitude at 300 Hz ≥ 0.707 × amplitude at 10 Hz |
| A7 | 5.7, 2.3 | Stream 60 s at 1000 lines per second | 60 000 ± 600 lines, timestamps without gaps |
| A8 | 5.8 | 5 A for 10 s; 30 V for 60 s; −24 V for 60 s with no device connected | tests A1 and A2 pass afterwards at 12 V and 1 A |
| A9 | 5.9 | 3 A for 15 min | hottest component ≤ ambient + 40 K |
| A10 | 5.10, 4.2 | Measured path at 0 V and at 24 V, no load, multimeter in series with the source; repeat with USB unplugged | ≤ 100 µA in every case |
| A11 | 2.4, 2.5 | Each command once; power cycle | rates change; zero and calibration values survive |
| A12 | 2.7, 6.1–6.3 | Build on a clean checkout; load over USB | build and host tests pass; new image runs |
| A13 | 5.11, 5.12 | Zero at 15 °C and 35 °C; 1 mA to 100 mA against the multimeter | should-limits |
