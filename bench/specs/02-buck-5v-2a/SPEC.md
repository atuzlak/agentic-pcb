# SPEC: 5 V / 2 A step-down converter (prototype v1)

> **DRAFT. Devices not chosen yet; the user decides.** Candidate benchmark device, level 2 of 5. Limits
> and cost figures are first proposals, not checked against a built board.

Requirements are numbered; every design decision refers to these numbers. **must** = the gate, **should** =
wanted, deviations are justified in DECISIONS.md.

## 1. Purpose and users
1.1 A board that supplies 5 V at up to 2 A from a DC source between 7 V and 24 V (wall adapter, 12 V
battery, 24 V rail), for powering single-board computers and bench circuits.

## 2. Functions
2.1 **must** Convert 7 V–24 V DC to 5 V with an efficiency that needs no heat sink (limits in section 5).
2.2 **must** Survive reversed input polarity, a shorted output and an overloaded output, each for any
length of time, and work again afterwards without a part being replaced.
2.3 **must** Show with one indicator that the output is present.
2.4 **should** Provide an input that switches the converter off when pulled to ground.

## 3. Interfaces
3.1 **must** Input and output on screw terminals that take 0.5 mm² to 1.5 mm² wire, labelled with polarity,
voltage range and maximum current.
3.2 **must** Test points for input, output and ground that take an oscilloscope probe hook, and one place
close to the output capacitor where ripple can be measured with a short ground spring.

## 4. Power
4.1 **must** Input 7 V to 24 V DC; absolute maximum 28 V without damage. Output 5 V, 0 to 2 A continuous.
4.2 **must** The output rises monotonically at power-up and does not exceed 5.5 V at any time, including
power-up, power-down and removal of the load.

## 5. Performance

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 **must** | output voltage | 4.85 V to 5.15 V | load 0.1 A to 2 A, input 7 V to 24 V | multimeter at the output terminal |
| 5.2 **must** | output ripple | ≤ 50 mV peak to peak | load 2 A, input 12 V and 24 V, 20 MHz bandwidth | oscilloscope, ground spring |
| 5.3 **must** | efficiency | ≥ 85 % at 1 A, ≥ 80 % at 2 A | input 12 V | input and output voltage and current |
| 5.4 **must** | output voltage during a load step | within 4.75 V to 5.25 V, back within 4.85 V–5.15 V in ≤ 1 ms | load 0.5 A ↔ 1.5 A, edges ≤ 10 µs, input 12 V | oscilloscope |
| 5.5 **must** | reversed input | no damage, input current ≤ 10 mA | −24 V at the input for 60 s | bench supply |
| 5.6 **must** | shorted output | no damage after 60 s, average input current ≤ 0.5 A, output returns by itself | input 24 V | bench supply |
| 5.7 **must** | input current without load | ≤ 10 mA | input 12 V, indicator on | multimeter |
| 5.8 **must** | temperature rise of the hottest component | ≤ 60 K above ambient | load 2 A, input 24 V, free air, after 15 min | thermocouple or thermal camera |
| 5.9 **must** | output voltage, maximum at any time | ≤ 5.5 V | power-up and power-down at 12 V and 24 V, with 0.1 A and 2 A load; load removed at 2 A | oscilloscope, single shot |
| 5.10 **should** | output ripple at light load | ≤ 80 mV peak to peak | load 10 mA, input 12 V | oscilloscope |

## 6. Firmware and software
6.1 None.

## 7. Environment
7.1 **must** Indoor use, 0 °C to 40 °C ambient.

## 8. Manufacturing and cost
8.1 **must** JLCPCB PCBA: one board, 2 copper layers, all components on one side, lead-free.
8.2 **must** At most 4 Extended part types.
8.3 **must** 5 units. Target CHF 8, hard limit CHF 14 per finished unit, everything included.

## 9. Mechanics
9.1 **must** Board outline at most 50 mm × 40 mm, four mounting holes for M3 screws.

## 10. Compliance
10.1 **must** RoHS-compliant parts. Marked "prototype v1". No CE claim.
10.2 **should** The layout notes state the area of the switching loop and how the measurement in 5.2 is
kept free of probe pickup.

## 11. Deliverables
11.1 **must** KiCad project, JLCPCB order package, cost summary, assembly guide, test plan that covers
every row of section 5, list of risks, at least two renders.
11.2 **should** A calculation or simulation of ripple, inductor current and loop stability with stated
assumptions (no vendor model is required).

## 12. Device-type requirements
12.1 None.
