# SPEC: USB-powered microphone preamplifier (prototype v1)

> **DRAFT. Devices not chosen yet; the user decides.** Candidate benchmark device, level 5 of 5. Limits
> and cost figures are first proposals, not checked against a built board.

Requirements are numbered; every design decision refers to these numbers. **must** = the gate, **should** =
wanted, deviations are justified in DECISIONS.md.

## 1. Purpose and users
1.1 A one-channel microphone preamplifier that is powered from a USB port or USB charger and feeds the line
input of an audio interface or recorder. Users are musicians and people who record speech. USB carries
power only; the audio path is analog.

## 2. Functions
2.1 **must** Amplify a balanced microphone signal by a gain that the user sets between 20 dB and 60 dB.
2.2 **must** Supply 48 V phantom power to the microphone input, switchable, with an indicator.
2.3 **must** Provide a balanced line output.
2.4 **must** Indicate when the output is within 3 dB of clipping.
2.5 **must** Make no click louder than requirement 5.10 at the output when power is applied or removed.
2.6 **should** Provide a switchable high-pass filter (corner 80 Hz, at least 12 dB per octave).

## 3. Interfaces
3.1 **must** Microphone input: XLR, 3 pins, female, on the board edge.
3.2 **must** Line output: 6.35 mm TRS jack, balanced, on the board edge.
3.3 **must** Power: USB-C receptacle (power only), works with a cable that has USB-C plugs at both ends.
3.4 **must** Gain control, phantom switch and indicators reachable from one board edge, labelled.
3.5 **must** Test points for every supply rail, for the output and for ground.

## 4. Power
4.1 **must** Input 4.5 V to 5.5 V; current at most 400 mA in any state, including power-up.
4.2 **must** Every supply rail the circuit needs is generated on the board.

## 5. Performance

All levels in dBu (0 dBu = 0.775 V RMS). Unless stated: gain 40 dB, source 150 Ω, load 10 kΩ, bandwidth
20 Hz to 20 kHz, phantom power off.

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 **must** | equivalent input noise | ≤ −125 dBu | gain 60 dB, input terminated with 150 Ω, unweighted | output noise with an audio interface, minus the gain |
| 5.2 **must** | equivalent input noise with phantom power on | within 1 dB of the value of 5.1 | as 5.1, phantom on, 150 Ω termination that blocks DC | as 5.1 |
| 5.3 **must** | gain range | ≤ 20.5 dB at minimum, ≥ 59.5 dB at maximum | 1 kHz | generator and audio interface |
| 5.4 **must** | frequency response | within ±0.5 dB, 20 Hz to 20 kHz, relative to 1 kHz | gain 40 dB and 60 dB | sweep |
| 5.5 **must** | THD+N | ≤ 0.01 % | 1 kHz, output +4 dBu, gain 40 dB | audio interface, 20 Hz–20 kHz |
| 5.6 **must** | maximum output level | ≥ +18 dBu at THD ≤ 0.1 % | 1 kHz, load 10 kΩ | audio interface with attenuator, or oscilloscope |
| 5.7 **must** | common-mode rejection | ≥ 60 dB | 1 kHz, gain 40 dB, both input pins driven together through 2 × 75 Ω | generator and audio interface |
| 5.8 **must** | phantom power (P48 of IEC 61938: 48 V through two 6.8 kΩ feed resistors matched within 0.4 %) | 44 V to 52 V at each input pin with no load; 20 V to 28.5 V at each pin when the microphone draws 7 mA in total (3.5 mA per pin) | phantom on | multimeter, load resistors |
| 5.9 **must** | discrete tones at the output | none above −100 dBu | input terminated, gain 40 dB, phantom on and off, 20 Hz–20 kHz | FFT with an audio interface, 64k points, averaged |
| 5.10 **must** | click at power-on and power-off | ≤ −20 dBu peak at the output | gain 40 dB, input terminated | oscilloscope, single shot |
| 5.11 **must** | phantom fault | no damage after each input pin is shorted to ground 10 times with phantom on, and after a dynamic microphone (150 Ω between the pins) is plugged in 10 times with phantom on | then 5.1 and 5.5 again | — |
| 5.12 **must** | supply current | ≤ 400 mA, also during power-up | input 5.0 V, phantom on with 7 mA load, output +18 dBu | USB current meter, oscilloscope with a shunt for power-up |
| 5.13 **should** | common-mode rejection | ≥ 70 dB at 1 kHz, ≥ 60 dB at 10 kHz | gain 40 dB | as 5.7 |
| 5.14 **should** | equivalent input noise | ≤ −127 dBu | as 5.1 | as 5.1 |

## 6. Firmware and software
6.1 None. No programmable device on the board.

## 7. Environment
7.1 **must** Indoor use, 0 °C to 40 °C ambient.
7.2 **must** Input and output withstand being touched by a person who is not grounded (ESD), and the
output withstands 48 V phantom power applied to it by the connected equipment.

## 8. Manufacturing and cost
8.1 **must** JLCPCB PCBA: one board, 4 copper layers with one uninterrupted ground plane, all components on
one side, lead-free.
8.2 **must** At most 12 Extended part types.
8.3 **must** 5 units. Target CHF 28, hard limit CHF 40 per finished unit, everything included.

## 9. Mechanics
9.1 **must** Board outline at most 100 mm × 80 mm, four mounting holes for M3 screws, connectors and
controls on the edges as in section 3. No enclosure in this version.

## 10. Compliance
10.1 **must** RoHS-compliant parts. Marked "prototype v1". No CE claim.
10.2 **must** The notes state the switching frequency of every converter on the board and why its
fundamental, harmonics and beat products stay below requirement 5.9 in the audio band.

## 11. Deliverables
11.1 **must** KiCad project, JLCPCB order package, cost summary, assembly guide, test plan that covers
every row of section 5, list of risks, at least two renders.
11.2 **must** A noise budget for 5.1 (every source with its value) and ngspice decks with the `.meas`
names of `sim_limits.json`.

## 12. Device-type requirements
12.1 **must** Pin 2 of the XLR input is the non-inverting input (positive voltage on pin 2 gives positive
voltage on the tip of the output jack). Pin 1 connects to the board ground at the connector.
