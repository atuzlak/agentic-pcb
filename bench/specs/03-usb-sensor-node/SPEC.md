# SPEC: USB sensor node (prototype v1)

> **DRAFT. Devices not chosen yet; the user decides.** Candidate benchmark device, level 3 of 5. Limits
> and cost figures are first proposals, not checked against a built board.

Requirements are numbered; every design decision refers to these numbers. **must** = the gate, **should** =
wanted, deviations are justified in DECISIONS.md.

## 1. Purpose and users
1.1 A USB stick that reports the air temperature and one external voltage to a computer as text lines, for
logging at a lab bench without installing a driver.

## 2. Functions
2.1 **must** Measure the temperature of the surrounding air.
2.2 **must** Measure one external voltage between 0 V and 3.3 V.
2.3 **must** Send one text line per measurement to the computer over USB: time since start in
milliseconds, temperature in °C with two decimals, voltage in millivolts, e.g. `12000,23.41,1650`.
2.4 **must** One button switches between one line per second and ten lines per second; one indicator shows
which rate is active, a second indicator shows that the device is running.
2.5 **must** New firmware can be loaded over the same USB connector without a programmer and without
opening anything.

## 3. Interfaces
3.1 **must** One USB-C connector (USB 2.0 full speed, bus powered).
3.2 **must** The external voltage input and ground on pins with 2.54 mm pitch, labelled.
3.3 **must** Access for a debug probe (pads or a header) and test points for every supply rail.

## 4. Power
4.1 **must** Powered from USB, 4.5 V to 5.5 V; current at most 50 mA at any time.

## 5. Performance

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 **must** | time until the serial port appears | ≤ 3 s after plugging in | Linux, Windows 11 and macOS, no driver installed | stopwatch, `lsusb` or device manager |
| 5.2 **must** | temperature error | ≤ ±0.5 °C | 20 °C to 30 °C ambient, 15 min after plugging in, still air | reference thermometer next to the sensor |
| 5.3 **must** | temperature rise of the reading caused by the device itself | ≤ 0.3 °C | reading 15 min after plugging in minus reading 10 s after plugging in, constant ambient | the device's own readings |
| 5.4 **must** | voltage error | ≤ ±(1 % of reading + 5 mV) | 0.05 V to 3.25 V at the input | bench supply and multimeter |
| 5.5 **must** | voltage input, tolerated range | −5 V to +12 V continuously without damage; reading clamps at 0 or full scale | 60 s each | bench supply |
| 5.6 **must** | input resistance of the voltage input | ≥ 1 MΩ | 0 V to 3.3 V | series resistor and multimeter |
| 5.7 **must** | line rate | 1.00 ± 0.02 lines/s and 10.0 ± 0.2 lines/s | 10 min log | timestamps of the receiving computer |
| 5.8 **must** | supply current | ≤ 50 mA | running, 10 lines/s | USB current meter or bench supply |
| 5.9 **should** | noise of the voltage reading | ≤ 2 mV RMS | input shorted to ground and at 1.65 V, 10 lines/s, 1000 lines | standard deviation of the log |

## 6. Firmware and software
6.1 **must** Firmware source in the repository; `firmware/build.sh` builds it from pinned dependencies
without installing anything system-wide and writes the image to `firmware/build/`.
6.2 **must** The conversion from raw readings to the output line is covered by tests that run on the host
computer as part of `build.sh`.
6.3 **must** `firmware/README.md` describes building, loading (requirement 2.5) and the line format.
6.4 **must** The device appears as a standard USB serial port (CDC-ACM); no host software is needed.

## 7. Environment
7.1 **must** Indoor use, 0 °C to 40 °C ambient.
7.2 **should** The USB connector and the voltage input withstand being touched by a person who is not
grounded (ESD).

## 8. Manufacturing and cost
8.1 **must** JLCPCB PCBA: one board, 2 or 4 copper layers, all components on one side, lead-free.
8.2 **must** At most 5 Extended part types.
8.3 **must** 5 units. Target CHF 10, hard limit CHF 16 per finished unit, everything included.

## 9. Mechanics
9.1 **must** Board outline at most 60 mm × 25 mm.
9.2 **should** The board plugs directly into a USB-C extension cable or port without stressing the
connector (weight and lever arm stated in the notes).

## 10. Compliance
10.1 **must** RoHS-compliant parts. Marked "prototype v1". No CE claim.
10.2 **must** USB vendor and product ID: a pair that may be used for a prototype is chosen and its source
is stated; nobody else's ID is used.

## 11. Deliverables
11.1 **must** KiCad project, firmware with build script and tests, JLCPCB order package, cost summary,
assembly guide including first programming, test plan that covers every row of section 5, list of risks,
at least two renders.

## 12. Device-type requirements
12.1 None.
