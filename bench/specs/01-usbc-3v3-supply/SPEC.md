# SPEC: USB-C 3.3 V supply (prototype v1)

> **DRAFT. Devices not chosen yet; the user decides.** Candidate benchmark device, level 1 of 5. Limits
> and cost figures are first proposals, not checked against a built board.

Requirements are numbered; every design decision refers to these numbers. **must** = the gate, **should** =
wanted, deviations are justified in DECISIONS.md.

## 1. Purpose and users
1.1 A small board that turns the 5 V of a USB-C port into a protected 3.3 V supply for breadboard and
bench circuits. Users are students and engineers at a lab bench.

## 2. Functions
2.1 **must** Supply 3.3 V from any USB-C source that provides 5 V (charger, computer port, power bank),
including through a cable with USB-C plugs at both ends. No USB data, no Power Delivery negotiation.
2.2 **must** Show with one indicator that the 3.3 V output is present.
2.3 **must** Survive a short circuit of the output for any length of time and recover by itself.
2.4 **should** Have a switch that turns the 3.3 V output off without unplugging.

## 3. Interfaces
3.1 **must** One USB-C receptacle (power only).
3.2 **must** Output on pins with 2.54 mm pitch: 3.3 V, GND, and the unregulated 5 V input. Each of the
three also has a test point that takes an oscilloscope probe hook.
3.3 **must** Every connector, the indicator and the switch are labelled on the silkscreen, with the
output voltage and the maximum current.

## 4. Power
4.1 **must** Input 4.5 V to 5.5 V. Output current 0 to 500 mA continuous.
4.2 **must** No damage when the input is connected or disconnected under full load, 100 times.

## 5. Performance

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 **must** | output voltage | 3.20 V to 3.40 V | load 0 to 500 mA, input 4.75 V to 5.25 V at the connector | multimeter at the output test point |
| 5.2 **must** | change of the output voltage with load | ≤ 30 mV | load 10 mA → 500 mA, input 5.0 V | multimeter |
| 5.3 **must** | ripple and noise at the output | ≤ 20 mV peak to peak | load 500 mA, 20 MHz bandwidth, input from a bench supply | oscilloscope, short ground spring |
| 5.4 **must** | input current with the output shorted | ≤ 1.0 A, no damage after 60 s, output returns within 2 s after the short is removed | input 5.25 V | bench supply current reading |
| 5.5 **must** | input current without load | ≤ 5 mA | input 5.0 V, indicator on | multimeter |
| 5.6 **must** | temperature rise of the hottest component | ≤ 50 K above ambient | load 500 mA, input 5.25 V, free air, after 10 min | thermocouple or thermal camera |
| 5.7 **must** | output voltage during a load step | stays within 3.10 V to 3.50 V | load 50 mA ↔ 450 mA, edges ≤ 10 µs | oscilloscope |
| 5.8 **should** | output voltage at low input | ≥ 3.20 V | input 4.5 V, load 500 mA | multimeter |

## 6. Firmware and software
6.1 None.

## 7. Environment
7.1 **must** Indoor use, 0 °C to 40 °C ambient.
7.2 **should** The USB connector withstands being touched by a person who is not grounded (ESD) without
damage to the regulator.

## 8. Manufacturing and cost
8.1 **must** JLCPCB PCBA: one board, 2 copper layers, all components on one side, lead-free.
8.2 **must** At most 2 Extended part types; every other part is a Basic part.
8.3 **must** 5 units. Target CHF 6, hard limit CHF 10 per finished unit, everything included (boards,
assembly, parts, set-up fees, shipping share).

## 9. Mechanics
9.1 **must** Board outline at most 40 mm × 25 mm.
9.2 **should** The output pins fit a solderless breadboard (pins on a 2.54 mm grid, pointing down).

## 10. Compliance
10.1 **must** RoHS-compliant parts. Marked "prototype v1" on the silkscreen. No CE claim.

## 11. Deliverables
11.1 **must** KiCad project (schematic, PCB), JLCPCB order package (Gerbers, BOM, placement, stock check),
cost summary, assembly guide, test plan that covers every row of section 5, list of risks, at least two
renders.

## 12. Device-type requirements
12.1 None.
