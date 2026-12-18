# Acceptance tests: USB-powered microphone preamplifier

> **DRAFT. Devices not chosen yet; the user decides.** Nothing has been built or measured.

`sim_limits.json` (draft): the design provides the three ngspice decks named there. `ein_150r_dbu` is the
equivalent input noise at 60 dB gain with a 150 Ω source, 20 Hz–20 kHz; `gain_min_db` / `gain_max_db` the
gain at 1 kHz at both ends of the control; `fr_20hz_db` / `fr_20khz_db` the response relative to 1 kHz at
40 dB gain; `v_open` / `v_7ma` the phantom voltage at an input pin unloaded and with 7 mA drawn in total.

Equipment: USB audio interface with balanced line inputs and outputs and known levels (analysis with REW or
a comparable program), 150 Ω termination plugs (one that blocks DC), 2 × 75 Ω matched pair for the
common-mode test, attenuator, oscilloscope, multimeter, USB current meter, load resistors for the phantom
test, a dynamic microphone or a 150 Ω dummy.

| Test | Requirement | Procedure | Pass |
|---|---|---|---|
| A1 | 5.3 | 1 kHz at −50 dBu in; read the output at both ends of the gain control | ≤ 20.5 dB and ≥ 59.5 dB |
| A2 | 5.1 | Gain 60 dB, 150 Ω termination; RMS output noise 20 Hz–20 kHz minus the measured gain | ≤ −125 dBu |
| A3 | 5.2 | As A2 with phantom on and the DC-blocking termination | within 1 dB of A2 |
| A4 | 5.4 | Sweep 20 Hz–20 kHz at 40 dB and 60 dB gain | within ±0.5 dB of the 1 kHz value |
| A5 | 5.5 | 1 kHz, output +4 dBu, gain 40 dB | THD+N ≤ 0.01 % |
| A6 | 5.6 | Raise the level until THD = 0.1 % | output ≥ +18 dBu |
| A7 | 5.7 | Both input pins driven together through 2 × 75 Ω, 1 kHz; compare with the differential gain | ≥ 60 dB |
| A8 | 5.8 | Phantom on: voltage at each pin, open, and with each pin loaded to ground so that 3.5 mA flows per pin | 44–52 V open, 20–28.5 V loaded |
| A9 | 5.9 | Input terminated, gain 40 dB, averaged FFT, phantom off and on | no discrete tone above −100 dBu |
| A10 | 5.10 | Single-shot scope capture of the output at power-on and power-off | ≤ −20 dBu peak |
| A11 | 5.11 | 10 shorts of each pin to ground and 10 hot plugs of the 150 Ω dummy with phantom on | A2 and A5 pass afterwards |
| A12 | 5.12 | USB current meter; scope across a shunt at power-up; phantom loaded, output +18 dBu | ≤ 400 mA at all times |
| A13 | 12.1 | Positive pulse on pin 2 | positive pulse on the output tip |
| A14 | 5.13, 5.14 | As A7 at 1 kHz and 10 kHz; as A2 | should-limits |
