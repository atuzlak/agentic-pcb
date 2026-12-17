"""Read a KiCad 6-10 schematic hierarchy into a small geometric model.

Only what the readability metrics need: placed symbols with their absolute pin positions and
body boxes, wires, labels, junctions, no-connect flags, text, sheet symbols with pins, paper
size and title block. Connectivity across sheets is taken from KiCad itself
(``kicad-cli sch export netlist``), not recomputed here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .. import sexpr
from ..sexpr import children, first, floats, value

PAPER_MM = {
    "A5": (210, 148), "A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594),
    "A0": (1189, 841), "A": (279.4, 215.9), "B": (431.8, 279.4), "C": (558.8, 431.8),
    "D": (863.6, 558.8), "E": (1117.6, 863.6), "USLetter": (279.4, 215.9),
    "USLegal": (355.6, 215.9), "USLedger": (431.8, 279.4),
}

CHAR_W = 0.6   # average stroke-font advance as a fraction of the font height (approximation)


@dataclass
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    @staticmethod
    def around(points, pad: float = 0.0) -> "Box | None":
        pts = list(points)
        if not pts:
            return None
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return Box(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    def shrink(self, d: float) -> "Box":
        return Box(self.x0 + d, self.y0 + d, self.x1 - d, self.y1 - d)

    @property
    def area(self) -> float:
        return max(0.0, self.x1 - self.x0) * max(0.0, self.y1 - self.y0)

    def intersection(self, o: "Box") -> float:
        w = min(self.x1, o.x1) - max(self.x0, o.x0)
        h = min(self.y1, o.y1) - max(self.y0, o.y0)
        return w * h if w > 0 and h > 0 else 0.0

    def contains_point(self, x: float, y: float) -> bool:
        return self.x0 < x < self.x1 and self.y0 < y < self.y1

    def hits_segment(self, x1, y1, x2, y2) -> bool:
        """Does the segment pass through the open box? (Liang-Barsky clip)"""
        dx, dy = x2 - x1, y2 - y1
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, x1 - self.x0), (dx, self.x1 - x1), (-dy, y1 - self.y0), (dy, self.y1 - y1)):
            if p == 0:
                if q <= 0:
                    return False
            else:
                t = q / p
                if p < 0:
                    t0 = max(t0, t)
                else:
                    t1 = min(t1, t)
        return t1 - t0 > 1e-9


@dataclass
class LibPin:
    number: str
    name: str
    x: float
    y: float
    angle: float
    length: float
    etype: str
    hidden: bool
    unit: int          # 0 = common to all units


@dataclass
class LibSymbol:
    lib_id: str
    is_power: bool
    pins: list[LibPin]
    body: dict[int, list[tuple[float, float]]]   # unit -> outline points (lib coordinates, y up)
    unit_count: int = 1


@dataclass
class Field:
    name: str
    value: str
    x: float
    y: float
    angle: float
    hidden: bool
    size: float
    justify: tuple[str, ...] = ()


@dataclass
class Symbol:
    lib_id: str
    x: float
    y: float
    rot: float
    mirror: str            # "", "x" or "y"
    unit: int
    in_bom: bool
    on_board: bool
    dnp: bool
    fields: dict[str, Field]
    lib: LibSymbol | None
    sheet: "Sheet | None" = None
    ref: str = ""

    @property
    def value(self) -> str:
        f = self.fields.get("Value")
        return f.value if f else ""

    @property
    def is_power(self) -> bool:
        return bool(self.lib and self.lib.is_power) or self.ref.startswith("#PWR") \
            or self.lib_id.lower().startswith("power:")

    @property
    def is_virtual(self) -> bool:
        return self.ref.startswith("#") or self.is_power

    @property
    def prefix(self) -> str:
        p = ""
        for ch in self.ref:
            if ch.isalpha() or ch == "#":
                p += ch
            else:
                break
        return p

    def to_sheet(self, px: float, py: float) -> tuple[float, float]:
        """Library coordinates (y up) -> absolute sheet coordinates (y down).

        Rotation is counter-clockwise on screen; the mirror is applied after the rotation,
        in sheet coordinates (KiCad's SetOrientation(rot) followed by SetOrientation(MIRROR)).
        """
        a = math.radians(self.rot)
        c, s = round(math.cos(a), 9), round(math.sin(a), 9)
        x = px * c - py * s
        y = -px * s - py * c
        if self.mirror == "x":
            y = -y
        elif self.mirror == "y":
            x = -x
        return self.x + x, self.y + y

    def pins(self) -> list[tuple[str, str, float, float, LibPin]]:
        if not self.lib:
            return []
        out = []
        for p in self.lib.pins:
            if p.unit not in (0, self.unit):
                continue
            x, y = self.to_sheet(p.x, p.y)
            out.append((p.number, p.name, round(x, 4), round(y, 4), p))
        return out

    def body_box(self) -> Box | None:
        if not self.lib:
            return None
        pts = self.lib.body.get(0, []) + self.lib.body.get(self.unit, [])
        if not pts:
            return None
        return Box.around(self.to_sheet(x, y) for x, y in pts)


@dataclass
class Wire:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)

    @property
    def orthogonal(self) -> bool:
        return abs(self.x1 - self.x2) < 1e-6 or abs(self.y1 - self.y2) < 1e-6


@dataclass
class Label:
    kind: str      # local | global | hierarchical
    text: str
    x: float
    y: float
    angle: float
    size: float
    shape: str = ""

    def box(self) -> Box:
        w = max(1, len(self.text)) * self.size * CHAR_W + (self.size if self.kind != "local" else 0)
        h = self.size * (1.4 if self.kind != "local" else 1.0)
        a = int(round(self.angle)) % 360
        if a == 0:
            return Box(self.x, self.y - h, self.x + w, self.y)
        if a == 180:
            return Box(self.x - w, self.y - h / 2, self.x, self.y + h / 2)
        if a == 90:
            return Box(self.x - h, self.y - w, self.x, self.y)
        return Box(self.x - h / 2, self.y, self.x + h / 2, self.y + w)


@dataclass
class Text:
    text: str
    x: float
    y: float
    angle: float
    size: float
    justify: tuple[str, ...] = ()
    w: float = 0.0     # text boxes carry an explicit size
    h: float = 0.0

    def box(self) -> Box:
        lines = self.text.split("\n")
        w = self.w or max(len(l) for l in lines) * self.size * CHAR_W
        h = self.h or len(lines) * self.size * 1.6
        if self.w:
            return Box(self.x, self.y, self.x + w, self.y + h)
        if int(round(self.angle)) % 180 == 90:
            w, h = h, w
        x0 = self.x if "left" in self.justify else self.x - w if "right" in self.justify else self.x - w / 2
        y0 = self.y if "top" in self.justify else self.y - h if "bottom" in self.justify else self.y - h / 2
        return Box(x0, y0, x0 + w, y0 + h)


@dataclass
class SheetPin:
    name: str
    x: float
    y: float
    angle: float
    shape: str


@dataclass
class SheetSymbol:
    name: str
    file: str
    x: float
    y: float
    w: float
    h: float
    pins: list[SheetPin]

    def box(self) -> Box:
        return Box(self.x, self.y, self.x + self.w, self.y + self.h)


@dataclass
class Sheet:
    path: Path
    name: str                  # instance name, "/" for the root
    depth: int
    paper: tuple[float, float]
    title_block: dict[str, str]
    symbols: list[Symbol] = field(default_factory=list)
    wires: list[Wire] = field(default_factory=list)
    buses: int = 0
    labels: list[Label] = field(default_factory=list)
    junctions: list[tuple[float, float]] = field(default_factory=list)
    no_connects: list[tuple[float, float]] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    sheets: list[SheetSymbol] = field(default_factory=list)
    graphics: int = 0
    page: str = ""

    @property
    def real_symbols(self) -> list[Symbol]:
        return [s for s in self.symbols if not s.is_virtual]


@dataclass
class Schematic:
    root: Path
    sheets: list[Sheet]
    errors: list[str] = field(default_factory=list)

    def symbols(self) -> list[Symbol]:
        return [s for sh in self.sheets for s in sh.symbols]


# ---------------------------------------------------------------- parsing helpers

def _hidden(node) -> bool:
    if sexpr.flag(node, "hide"):
        return True
    eff = first(node, "effects")
    return bool(eff is not None and sexpr.flag(eff, "hide"))


def _font_size(node, default=1.27) -> float:
    eff = first(node, "effects")
    font = first(eff, "font") if eff is not None else None
    sz = first(font, "size") if font is not None else None
    return floats(sz, 1, default)[0] if sz is not None else default


def _justify(node) -> tuple[str, ...]:
    eff = first(node, "effects")
    j = first(eff, "justify") if eff is not None else None
    return tuple(x for x in j[1:] if isinstance(x, str)) if j else ()


def _lib_points(node) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    kind = node[0]
    if kind == "rectangle":
        pts += [floats(first(node, "start"), 2), floats(first(node, "end"), 2)]
    elif kind in ("polyline", "bezier"):
        p = first(node, "pts")
        if p:
            pts += [floats(xy, 2) for xy in children(p, "xy")]
    elif kind == "circle":
        cx, cy = floats(first(node, "center"), 2)
        r = floats(first(node, "radius"), 1)[0]
        pts += [(cx - r, cy - r), (cx + r, cy + r)]
    elif kind == "arc":
        for k in ("start", "mid", "end"):
            if first(node, k) is not None:
                pts.append(floats(first(node, k), 2))
    return pts


def parse_lib_symbol(node) -> LibSymbol:
    lib_id = node[1]
    pins: list[LibPin] = []
    body: dict[int, list] = {}
    units = {0}
    for sub in [node] + children(node, "symbol"):
        unit = 0
        if sub is not node:
            parts = sub[1].rsplit("_", 2)
            try:
                unit = int(parts[-2])
            except (ValueError, IndexError):
                unit = 0
            units.add(unit)
        for g in sub:
            if not isinstance(g, list) or not g:
                continue
            if g[0] in ("rectangle", "polyline", "bezier", "circle", "arc"):
                body.setdefault(unit, []).extend(_lib_points(g))
            elif g[0] == "pin":
                x, y, a = floats(first(g, "at"), 3)
                name = first(g, "name")
                num = first(g, "number")
                pins.append(LibPin(number=str(num[1]) if num else "", name=str(name[1]) if name else "",
                                   x=x, y=y, angle=a, length=floats(first(g, "length"), 1)[0],
                                   etype=str(g[1]) if len(g) > 1 else "", hidden=sexpr.flag(g, "hide"),
                                   unit=unit))
    is_power = first(node, "power") is not None
    return LibSymbol(lib_id=lib_id, is_power=is_power, pins=pins, body=body,
                     unit_count=max(1, len(units - {0})))


def _paper(tree) -> tuple[float, float]:
    p = first(tree, "paper")
    if not p:
        return PAPER_MM["A4"]
    if p[1] == "User":
        w, h = floats(p, 2, 297)
        size = (w, h)
    else:
        size = PAPER_MM.get(p[1], PAPER_MM["A4"])
    if "portrait" in p:
        size = (size[1], size[0])
    return size


def _title_block(tree) -> dict[str, str]:
    tb = first(tree, "title_block")
    out: dict[str, str] = {}
    if not tb:
        return out
    for c in tb[1:]:
        if isinstance(c, list) and c:
            if c[0] == "comment" and len(c) > 2:
                out[f"comment{c[1]}"] = c[2]
            elif len(c) > 1:
                out[c[0]] = c[1]
    return out


def _instance_ref(sym_node, sheet_uuid_path: str | None) -> str | None:
    inst = first(sym_node, "instances")
    if not inst:
        return None
    refs = []
    for proj in children(inst, "project"):
        for p in children(proj, "path"):
            r = value(p, "reference")
            refs.append((p[1] if len(p) > 1 else "", r))
    if sheet_uuid_path is not None:
        for path, r in refs:
            if path == sheet_uuid_path:
                return r
    return refs[0][1] if refs else None


def parse_sheet_file(path: Path, name: str, depth: int, uuid_path: str | None = None) -> tuple[Sheet, list]:
    tree = sexpr.parse_file(path)
    libs = {}
    ls = first(tree, "lib_symbols")
    if ls:
        for n in children(ls, "symbol"):
            lib = parse_lib_symbol(n)
            libs[lib.lib_id] = lib
    sh = Sheet(path=path, name=name, depth=depth, paper=_paper(tree), title_block=_title_block(tree))
    for n in children(tree, "symbol"):
        x, y, rot = floats(first(n, "at"), 3)
        m = first(n, "mirror")
        fields = {}
        for p in children(n, "property"):
            if len(p) < 3:
                continue
            fx, fy, fa = floats(first(p, "at"), 3)
            fields[p[1]] = Field(p[1], p[2], fx, fy, fa, _hidden(p), _font_size(p), _justify(p))
        lib_id = value(n, "lib_id", "")
        lib_name = value(n, "lib_name")
        sym = Symbol(lib_id=lib_id, x=x, y=y, rot=rot % 360, mirror=str(m[1]) if m and len(m) > 1 else "",
                     unit=int(floats(first(n, "unit"), 1, 1)[0]),
                     in_bom=sexpr.flag(n, "in_bom") if first(n, "in_bom") is not None else True,
                     on_board=sexpr.flag(n, "on_board") if first(n, "on_board") is not None else True,
                     dnp=sexpr.flag(n, "dnp"), fields=fields, lib=libs.get(lib_name or lib_id), sheet=sh)
        ref = _instance_ref(n, uuid_path)
        sym.ref = ref or (fields["Reference"].value if "Reference" in fields else "")
        sh.symbols.append(sym)
    for n in children(tree, "wire"):
        pts = first(n, "pts")
        xy = [floats(c, 2) for c in children(pts, "xy")] if pts else []
        if len(xy) >= 2:
            for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
                sh.wires.append(Wire(x1, y1, x2, y2))
    sh.buses = len(children(tree, "bus"))
    for kind, key in (("local", "label"), ("global", "global_label"), ("hierarchical", "hierarchical_label")):
        for n in children(tree, key):
            x, y, a = floats(first(n, "at"), 3)
            sh.labels.append(Label(kind, n[1] if len(n) > 1 and isinstance(n[1], str) else "", x, y, a,
                                   _font_size(n), str(value(n, "shape", ""))))
    sh.junctions = [floats(first(n, "at"), 2) for n in children(tree, "junction")]
    sh.no_connects = [floats(first(n, "at"), 2) for n in children(tree, "no_connect")]
    for n in children(tree, "text"):
        x, y, a = floats(first(n, "at"), 3)
        sh.texts.append(Text(n[1] if isinstance(n[1], str) else "", x, y, a, _font_size(n), _justify(n)))
    for n in children(tree, "text_box"):
        x, y, a = floats(first(n, "at"), 3)
        w, h = floats(first(n, "size"), 2)
        sh.texts.append(Text(n[1] if isinstance(n[1], str) else "", x, y, a, _font_size(n), _justify(n), w, h))
    sh.graphics = sum(len(children(tree, k)) for k in ("polyline", "rectangle", "circle", "arc", "bezier"))
    subs = []
    for n in children(tree, "sheet"):
        x, y = floats(first(n, "at"), 2)
        w, h = floats(first(n, "size"), 2)
        props = {p[1]: p[2] for p in children(n, "property") if len(p) > 2}
        sname = props.get("Sheetname", props.get("Sheet name", ""))
        sfile = props.get("Sheetfile", props.get("Sheet file", ""))
        pins = []
        for p in children(n, "pin"):
            px, py, pa = floats(first(p, "at"), 3)
            pins.append(SheetPin(p[1], px, py, pa, str(p[2]) if len(p) > 2 and isinstance(p[2], str) else ""))
        sh.sheets.append(SheetSymbol(sname, sfile, x, y, w, h, pins))
        uuid = value(n, "uuid", "")
        subs.append((sname, sfile, f"{uuid_path or ''}/{uuid}" if uuid else None))
    return sh, subs


def load(root_sch: str | Path) -> Schematic:
    root_sch = Path(root_sch)
    sch = Schematic(root=root_sch, sheets=[])
    root_tree_uuid = value(sexpr.parse_file(root_sch), "uuid", "")
    queue = [(root_sch, "/", 0, f"/{root_tree_uuid}" if root_tree_uuid else None)]
    seen = 0
    while queue:
        path, name, depth, uuid_path = queue.pop(0)
        seen += 1
        if seen > 500:
            sch.errors.append("more than 500 sheet instances, stopped (recursive hierarchy?)")
            break
        try:
            sheet, subs = parse_sheet_file(path, name, depth, uuid_path)
        except OSError as e:
            sch.errors.append(f"cannot read {path}: {e}")
            continue
        sch.sheets.append(sheet)
        for sname, sfile, sub_uuid in subs:
            queue.append((path.parent / sfile, f"{name.rstrip('/')}/{sname}", depth + 1, sub_uuid))
    return sch
