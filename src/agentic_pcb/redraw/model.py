"""The circuit as the redraw engine sees it: parts (one per symbol unit), pins, nets, and the
functional blocks of each sheet. Geometry is in grid units (1 unit = 1.27 mm = 50 mil),
x to the right and y down, as on a KiCad sheet."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

G = 1.27                      # grid in mm
CHAR = 0.95                   # advance of one character in grid units at the default 1.27 mm font
RAIL_NAME = re.compile(r"^[+-]\d")           # +5V_L, -7V8_B: named after a voltage, drawn as a power symbol
GROUND_NAME = re.compile(r"^(A|D|P)?GND|^VSS|^0V$", re.I)

# exit direction of a wire leaving a pin, in sheet coordinates
L, R, U, D = (-1, 0), (1, 0), (0, -1), (0, 1)
ORIENTS = [(r, m) for m in ("", "y") for r in (0, 90, 180, 270)]


def xform(px: float, py: float, rot: int, mirror: str) -> tuple[float, float]:
    """Library coordinates (mm, y up) -> offset from the symbol origin on the sheet (mm, y down).
    Same convention as kicad.schematic.Symbol.to_sheet: rotate, then mirror in sheet axes."""
    a = math.radians(rot)
    c, s = round(math.cos(a)), round(math.sin(a))
    x = px * c - py * s
    y = -px * s - py * c
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    return x, y


def units(v_mm: float) -> float:
    return v_mm / G


@dataclass(eq=False)
class Net:
    name: str                                   # name in the source netlist
    pins: list["Pin"] = field(default_factory=list)
    rail: "Rail | None" = None
    net_class: str = ""

    @property
    def short(self) -> str:
        return self.name.rsplit("/", 1)[-1]

    def sheets(self) -> set:
        return {p.part.sheet for p in self.pins}

    def __repr__(self) -> str:
        return f"Net({self.name})"


@dataclass(eq=False)
class Rail:
    """A supply or ground net drawn with power symbols."""
    value: str
    lib_id: str
    up: bool                                    # symbol points up (supplies) or down (ground, negative)
    flip: bool = False                          # the library symbol is drawn the other way: rotate it 180
    synthesized: bool = False


@dataclass(eq=False)
class Pin:
    part: "Part"
    number: str
    name: str
    lx: float                                   # library position, mm, y up
    ly: float
    angle: int
    etype: str
    net: Net | None = None
    nc: bool = False                            # no-connect flag in the source

    def at(self, rot: int, mirror: str) -> tuple[int, int]:
        x, y = xform(self.lx, self.ly, rot, mirror)
        return round(x / G), round(y / G)

    def exit(self, rot: int, mirror: str) -> tuple[int, int]:
        a = math.radians(self.angle)
        x, y = xform(-round(math.cos(a)), -round(math.sin(a)), rot, mirror)
        return round(x), round(y)

    def __repr__(self) -> str:
        return f"{self.part.ref}.{self.number}"


@dataclass(eq=False)
class Part:
    """One placed symbol: a single-unit part or one unit of a multi-unit part."""
    ref: str
    unit: int
    lib_id: str
    value: str
    raw: list                                   # the source (symbol ...) node, quoting kept
    body_mm: list[tuple[float, float]]          # outline points of the library symbol, mm, y up
    pins: list[Pin] = field(default_factory=list)
    sheet: "SheetModel | None" = None
    block: "Block | None" = None
    src_rot: int = 0
    src_mirror: str = ""
    lib_fields: dict = field(default_factory=dict)   # name -> (x mm, y mm, angle, justify, hidden) in the library
    units_total: int = 1
    order: int = 0                               # position in the source file

    @property
    def prefix(self) -> str:
        m = re.match(r"[A-Za-z#]+", self.ref)
        return m.group(0) if m else ""

    @property
    def name(self) -> str:
        return self.ref if self.units_total <= 1 else f"{self.ref}{chr(64 + self.unit)}"

    def signal_nets(self) -> list[Net]:
        out = []
        for p in self.pins:
            if p.net is not None and p.net.rail is None and p.net not in out:
                out.append(p.net)
        return out

    def rails(self) -> list[Net]:
        out = []
        for p in self.pins:
            if p.net is not None and p.net.rail is not None and p.net not in out:
                out.append(p.net)
        return out

    def connected_pins(self) -> list[Pin]:
        return [p for p in self.pins if p.net is not None]

    def body(self, rot: int, mirror: str) -> tuple[float, float, float, float]:
        """Bounding box of the body (pins included) around the origin, grid units."""
        pts = [xform(x, y, rot, mirror) for x, y in self.body_mm]
        pts += [xform(p.lx, p.ly, rot, mirror) for p in self.pins]
        if not pts:
            return (-1, -1, 1, 1)
        xs, ys = [p[0] / G for p in pts], [p[1] / G for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def __repr__(self) -> str:
        return f"Part({self.name})"


@dataclass(eq=False)
class Block:
    """A functional block of a sheet: framed, titled, with its notes."""
    title: str
    notes: list[str] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    sheet: "SheetModel | None" = None


@dataclass(eq=False)
class SheetModel:
    name: str                                   # "input"; "" for the root
    file: str                                   # file name of the source sheet
    path: str                                   # sheet path names, "/input/"
    uuid: str = ""
    sheet_uuid: str = ""                        # uuid of the sheet symbol in the parent
    title_block: list | None = None             # raw (title_block ...) node
    paper: str = "A3"
    blocks: list[Block] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)        # free text not inside a block
    lib_symbols: dict[str, list] = field(default_factory=dict)   # raw nodes by lib_id
    page: str = ""
    flags: set = field(default_factory=set)     # names of nets that carry a PWR_FLAG on this sheet
    sheet_notes: dict = field(default_factory=dict)      # root only: sheet name -> text drawn in its symbol

    def parts(self) -> list[Part]:
        return [p for b in self.blocks for p in b.parts]

    def __repr__(self) -> str:
        return f"Sheet({self.name or '/'})"


@dataclass
class Design:
    name: str                                   # project name
    root_file: str
    root_uuid: str
    sheets: list[SheetModel] = field(default_factory=list)       # root first
    nets: dict[str, Net] = field(default_factory=dict)
    rails: dict[str, Rail] = field(default_factory=dict)
    flag_lib: tuple[str, list] | None = None    # (lib_id, raw node) of the PWR_FLAG symbol, if the source uses it
    warnings: list[str] = field(default_factory=list)
    all_libs: dict = field(default_factory=dict)             # every embedded library symbol of the source
    version: str = "20260306"
    generator_version: str = "10.0"
    from_netlist: bool = False                               # built from a netlist or description: no source drawing

    @property
    def root(self) -> SheetModel:
        return self.sheets[0]
