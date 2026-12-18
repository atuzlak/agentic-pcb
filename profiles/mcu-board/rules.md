## Profile rules: mcu-board (on top of general)

- The microcontroller's datasheet and hardware design guide decide its support circuit: decoupling at
  every supply pin, the capacitors of the core regulator, reset and boot pins, the oscillator. Quote the
  document and page for each in DECISIONS.md.
- Pin map in `docs/04_mcu_pin_map.md`: every pin with its net, its function and its state at reset;
  unused pins are terminated as the datasheet asks.
- The board can be programmed and debugged without soldering: a debug header or test points, or the
  bootloader of the device with its boot button. The SPEC or the assumptions say which.
- Crystal: the load capacitors follow from the crystal's load capacitance and the estimated stray
  capacitance; the calculation is in the schematic notes.
- Firmware is part of the device. `firmware/build.sh` builds it from source and `firmware/README.md` says
  how to flash it; `NOT_NEEDED.md` is not accepted. The pin assignments in the code come from the pin map,
  and the firmware leaves no input floating.
