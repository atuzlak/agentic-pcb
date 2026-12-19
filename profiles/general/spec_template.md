# SPEC: <device name> (version)

Requirements are numbered; every design decision refers to these numbers. Mark each as **must** or
**should**. Keep measurable limits measurable (value, unit, condition). Leave out sections that don't
apply and say so ("none").

## 1. Purpose and users
1. <what the device does, for whom, in which situation>

## 2. Functions
2. <the functions the device must perform, one requirement each>

## 3. Interfaces
3. <connectors, buttons, displays, LEDs, wireless links, with positions if they matter>

## 4. Power
4. <source (USB, battery, mains adapter, ...), voltages and currents, battery life, protection, behaviour at plug-in/out>

## 5. Performance
5. <measurable limits for the device's key quantities: value, unit, condition, and how it is measured>

| # | quantity | limit | condition | how measured |
|---|---|---|---|---|
| 5.1 | | | | |

## 6. Firmware and software
6. <microcontroller or none, behaviour, update path, host software; "none" if the device has no firmware>

## 7. Environment
7. <operating temperature, supply range, humidity, indoor/outdoor, ESD exposure>

## 8. Manufacturing and cost
8. <board house and assembly: by the house, by hand, or none (bare boards); where the parts are bought (default
   and recommendation: JLCPCB PCBA with parts from its library, one board <= 100 x 100 mm, parts on one side,
   Basic parts where possible); layers, number of units, target and hard per-unit cost with currency. Copy the
   house, the assembly mode and the parts source into `design.fab` and `design.parts` of agentic-pcb.yaml>

## 9. Mechanics
9. <board outline and mounting, enclosure or none, connectors at the edge>

## 10. Compliance
10. <EMC, RoHS, safety, markings for the target market>

## 11. Deliverables
11. <order package, documentation, test plan, renders, firmware. If only part of the design is wanted (for
    example the schematic only), say so here and set `scope:` in agentic-pcb.yaml>

## 12. Device-type requirements (optional)
12. <requirements only this kind of device has, e.g. audio: noise and distortion; RF: band and output
    power; power supply: efficiency and ripple. A device-type profile may add its own section here.>
