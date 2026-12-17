"""Tiny generator of KiCad 10 schematic text for the tests (one sheet, embedded test symbols)."""
from __future__ import annotations

import uuid as _uuid

FONT = '(effects (font (size 1.27 1.27)))'


def u() -> str:
    return str(_uuid.uuid4())


ASYM = f'''(symbol "test:ASYM" (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "U" (at 0 6.35 0) {FONT})
  (property "Value" "ASYM" (at 0 -6.35 0) {FONT})
  (property "Footprint" "" (at 0 0 0) (hide yes) {FONT})
  (symbol "ASYM_0_1" (rectangle (start -2.54 3.81) (end 2.54 -3.81) (stroke (width 0) (type default)) (fill (type none))))
  (symbol "ASYM_1_1"
    (pin passive line (at -5.08 2.54 0) (length 2.54) (name "A" {FONT}) (number "1" {FONT}))
    (pin passive line (at 5.08 -1.27 180) (length 2.54) (name "B" {FONT}) (number "2" {FONT}))
    (pin passive line (at 0 -6.35 90) (length 2.54) (name "C" {FONT}) (number "3" {FONT}))))'''

GND = f'''(symbol "power:GND" (power global) (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "#PWR" (at 0 -6.35 0) (hide yes) {FONT})
  (property "Value" "GND" (at 0 -3.81 0) {FONT})
  (symbol "GND_0_1" (polyline (pts (xy 0 0) (xy 0 -1.27) (xy 1.27 -1.27) (xy 0 -2.54) (xy -1.27 -1.27) (xy 0 -1.27))
     (stroke (width 0) (type default)) (fill (type none))))
  (symbol "GND_1_1" (pin power_in line (at 0 0 270) (length 0) (hide yes) (name "GND" {FONT}) (number "1" {FONT}))))'''


class Sheet:
    def __init__(self, paper="A4", title="test sheet", rev="1", date="2026-12-17"):
        self.root = u()
        self.items: list[str] = []
        self.paper, self.title, self.rev, self.date = paper, title, rev, date
        self.n = 0

    def symbol(self, lib_id, ref, x, y, rot=0, mirror="", value=None, fields=None, units_pins=("1", "2", "3")):
        m = f"(mirror {mirror})" if mirror else ""
        props = [f'(property "Reference" "{ref}" (at {x} {y - 7.62} 0) {FONT})',
                 f'(property "Value" "{value or lib_id.split(":")[1]}" (at {x} {y + 7.62} 0) {FONT})',
                 f'(property "Footprint" "" (at {x} {y} 0) (hide yes) {FONT})']
        for k, v in (fields or {}).items():
            props.append(f'(property "{k}" "{v}" (at {x} {y} 0) (hide yes) {FONT})')
        pins = " ".join(f'(pin "{p}" (uuid "{u()}"))' for p in units_pins)
        self.items.append(f'''(symbol (lib_id "{lib_id}") (at {x} {y} {rot}) {m} (unit 1) (exclude_from_sim no)
  (in_bom yes) (on_board yes) (dnp no) (uuid "{u()}") {" ".join(props)} {pins}
  (instances (project "t" (path "/{self.root}" (reference "{ref}") (unit 1)))))''')

    def wire(self, x1, y1, x2, y2):
        self.items.append(f'(wire (pts (xy {x1} {y1}) (xy {x2} {y2})) (stroke (width 0) (type default)) (uuid "{u()}"))')

    def label(self, text, x, y, angle=0, kind="label"):
        extra = '(shape input) ' if kind != "label" else ""
        self.items.append(f'({kind} "{text}" {extra}(at {x} {y} {angle}) {FONT} (uuid "{u()}"))')

    def no_connect(self, x, y):
        self.items.append(f'(no_connect (at {x} {y}) (uuid "{u()}"))')

    def junction(self, x, y):
        self.items.append(f'(junction (at {x} {y}) (diameter 0) (color 0 0 0 0) (uuid "{u()}"))')

    def text(self, s, x, y):
        self.items.append(f'(text "{s}" (exclude_from_sim no) (at {x} {y} 0) {FONT} (uuid "{u()}"))')

    def render(self) -> str:
        return f'''(kicad_sch (version 20260306) (generator "eeschema") (generator_version "10.0") (uuid "{self.root}")
  (paper "{self.paper}")
  (title_block (title "{self.title}") (date "{self.date}") (rev "{self.rev}"))
  (lib_symbols {ASYM} {GND})
  {chr(10).join(self.items)}
  (sheet_instances (path "/" (page "1"))))
'''

    def write(self, path):
        path.write_text(self.render())
        return path
