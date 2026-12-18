# SPEC: USB power monitor (prototype v1)

> **DRAFT. Devices not chosen yet; the user decides.** Candidate benchmark device, level 4 of 5. Limits
> and cost figures are first proposals, not checked against a built board.

Requirements are numbered; every design decision refers to these numbers. **must** = the gate, **should** =
wanted, deviations are justified in DECISIONS.md.

## 1. Purpose and users
1.1 An instrument that sits between a DC source and a device under test, measures the voltage and the
current that the device draws, and streams both to a computer, for recording the power consumption of
embedded boards at a lab bench.

## 2. Functions
2.1 **must** Measure the voltage at the device under test, 0 V to 24 V.
2.2 **must** Measure the current into the device under test, 0 A to 3 A, in the supply line (the ground of
source and device stays connected straight through).
2.3 **must** Stream time, voltage and current to a computer over USB as text lines, e.g.
`1234567,12.004,0.5123` (microseconds since start, volts, amperes), at 1000 lines per second.
2.4 **must** Accept text commands over the same USB port: set the line rate (1, 10, 100, 1000 per second,
each line then the mean over its interval), set the current reading to zero with no device connected,
print the stored calibration values, store new calibration values.
2.5 **must** Keep calibration values when unpowered.
2.6 **must** Show with indicators: powered, streaming, over range (voltage above 24 V or current above 3 A).
2.7 **must** New firmware can be loaded over the same USB connector without a programmer.

## 3. Interfaces
3.1 **must** One USB-C connector to the computer (USB 2.0 full speed); the instrument is powered from it
and takes no power from the measured path.
3.2 **must** Source and device under test on screw terminals that take 0.5 mm² to 2.5 mm² wire, labelled.
3.3 **must** Test points for the measured voltage, for both ends of the current path, for ground and for
every supply rail; access for a debug probe.

## 4. Power
4.1 **must** Powered from USB, 4.5 V to 5.5 V, at most 100 mA.
4.2 **must** The measured path may be live before, while or after USB is connected, in any order, without
damage and without current flowing from the measured path into the computer's USB port.

## 5. Performance

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 **must** | voltage error | ≤ ±(0.5 % of reading + 10 mV) | 1 V to 24 V, after calibration at two points, 20 °C to 30 °C | bench supply and multimeter |
| 5.2 **must** | current error | ≤ ±(1 % of reading + 2 mA) | 10 mA to 3 A, after zero and calibration at one point, 20 °C to 30 °C | multimeter in series, load resistors |
| 5.3 **must** | voltage drop in the current path, terminal to terminal | ≤ 100 mV | 3 A | multimeter across the two supply terminals |
| 5.4 **must** | change of the current reading when the measured voltage changes | ≤ 2 mA | no load, measured voltage stepped 1 V → 24 V | the instrument's readings |
| 5.5 **must** | noise of the current reading | ≤ 0.5 mA RMS | no load, 12 V, 1000 lines per second, 10 000 lines | standard deviation of the log |
| 5.6 **must** | bandwidth of the current measurement (−3 dB) | ≥ 300 Hz | load current modulated with a sine by a MOSFET load, 1000 lines per second | amplitude in the log against frequency |
| 5.7 **must** | line rate and timing | 1000 ± 10 lines per second; no line missing in 60 s | streaming to a computer | timestamps in the lines |
| 5.8 **must** | overload | no damage: 5 A for 10 s; 30 V at the terminals for 60 s; source connected with reversed polarity (−24 V) for 60 s with no device connected | each then followed by the checks of 5.1 and 5.2 at one point | bench supply |
| 5.9 **must** | temperature rise of the hottest component | ≤ 40 K above ambient | 3 A, after 15 min, free air | thermocouple or thermal camera |
| 5.10 **must** | current from the instrument into the measured path or the reverse | ≤ 100 µA | USB connected, measured path at 0 V to 24 V, no load | multimeter in series |
| 5.11 **should** | drift of the current zero | ≤ 2 mA | 15 °C to 35 °C | readings with no load |
| 5.12 **should** | current error at low currents | ≤ ±(1 % of reading + 0.5 mA) | 1 mA to 100 mA | multimeter in series |

## 6. Firmware and software
6.1 **must** Firmware source in the repository; `firmware/build.sh` builds it from pinned dependencies
without installing anything system-wide.
6.2 **must** The conversion from raw readings to volts and amperes, the calibration arithmetic and the
command parser are covered by tests that run on the host computer as part of `build.sh`.
6.3 **must** The device appears as a standard USB serial port (CDC-ACM); `firmware/README.md` describes the
line format, every command and the calibration procedure.

## 7. Environment
7.1 **must** Indoor use, 0 °C to 40 °C ambient.
7.2 **should** Connectors withstand being touched by a person who is not grounded (ESD).

## 8. Manufacturing and cost
8.1 **must** JLCPCB PCBA: one board, 2 or 4 copper layers, all components on one side, lead-free.
8.2 **must** At most 8 Extended part types.
8.3 **must** 5 units. Target CHF 18, hard limit CHF 28 per finished unit, everything included.

## 9. Mechanics
9.1 **must** Board outline at most 80 mm × 50 mm, four mounting holes for M3 screws.
9.2 **must** The copper of the 3 A path and its clearances are stated in the layout notes with the
calculation behind requirement 5.9.

## 10. Compliance
10.1 **must** RoHS-compliant parts. Marked "prototype v1" and "max 24 V, 3 A" at the terminals. No CE claim.
10.2 **must** USB vendor and product ID: a pair that may be used for a prototype, source stated.

## 11. Deliverables
11.1 **must** KiCad project, firmware with build script and tests, JLCPCB order package, cost summary,
assembly guide including first programming and calibration, test plan that covers every row of section 5,
list of risks, at least two renders.
11.2 **must** An error budget for 5.1, 5.2 and 5.4: every contribution (tolerances, offsets, temperature
coefficients, resolution, common-mode error) with its value and source, and the sum against the limit.
11.3 **must** ngspice decks for the analog front end with the `.meas` names of `sim_limits.json`.

## 12. Device-type requirements
12.1 None.
