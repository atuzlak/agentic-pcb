"""Drawing items of the redraw engine and groups of them.

Everything is in grid units (1 unit = 1.27 mm), x right, y down. A ``Group`` is a piece of
drawing with its own origin: the layout builds small groups (a part with its stub, a trunk with
its hanging parts, a hub with everything grown from its pins), moves them as a whole and merges
them. ``rects`` are the areas a group occupies (bodies, texts, wires), used to keep groups from
overlapping.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import CHAR, D, L, R, U, Net, Part, Pin

TEXT_H = 1.3


@dataclass(eq=False)
class FieldPos:
    name: str
    x: float
    y: float
    just: str = "c"            # l | c | r as it should look on the sheet; text is always horizontal


@dataclass(eq=False)
class Sym:
    part: Part
    x: int
    y: int
    rot: int = 0
    mirror: str = ""
    fields: list[FieldPos] = field(default_factory=list)

    def pin_at(self, pin: Pin) -> tuple[int, int]:
        dx, dy = pin.at(self.rot, self.mirror)
        return self.x + dx, self.y + dy

    def pin_exit(self, pin: Pin) -> tuple[int, int]:
        return pin.exit(self.rot, self.mirror)


@dataclass(eq=False)
class Pwr:
    net: Net
    x: int
    y: int
    flag: bool = False         # a PWR_FLAG instead of a rail symbol
    side: int = 0              # 1 / -1: turned to point right / left (a pin in a tight column of pins)


@dataclass(eq=False)
class Wire:
    x1: int
    y1: int
    x2: int
    y2: int
    net: Net | None = None

    def points(self):
        if self.x1 == self.x2:
            s = 1 if self.y2 >= self.y1 else -1
            return [(self.x1, y) for y in range(self.y1, self.y2 + s, s)]
        s = 1 if self.x2 >= self.x1 else -1
        return [(x, self.y1) for x in range(self.x1, self.x2 + s, s)]


@dataclass(eq=False)
class Label:
    net: Net
    x: int
    y: int
    d: tuple[int, int] = R     # direction the text runs away from the anchor
    kind: str = "local"        # local | hier
    tag: bool = False          # sits on a wire as its name (not at a wire end)
    text: str = ""             # what is written; the short net name unless that would be ambiguous


@dataclass(eq=False)
class NoConn:
    x: int
    y: int


@dataclass(eq=False)
class Pend:
    """A point that still has to be joined to the rest of its net: by a routed wire or by a label."""
    net: Net
    x: int
    y: int
    d: tuple[int, int]
    key: object = None         # the pin (or trunk) whose cluster this point belongs to
    rect: list | None = None   # space kept free for the label
    block: object = None
    limit: float = 1e9         # a routed wire from or to this point may cost at most this much


@dataclass(eq=False)
class Note:
    text: str
    x: float
    y: float
    size: float = 1.27
    bold: bool = False


@dataclass(eq=False)
class Frame:
    x0: float
    y0: float
    x1: float
    y1: float


class WRect(list):
    """The area of a wire (the router treats wires separately from bodies and texts)."""


class LRect(list):
    """The area of a net name on its wire. Names of neighbouring pins stand one grid row apart,
    so a name may come closer to the next wire or name above and below than other text."""


class Group:
    def __init__(self):
        self.syms: list[Sym] = []
        self.pwrs: list[Pwr] = []
        self.wires: list[Wire] = []
        self.labels: list[Label] = []
        self.ncs: list[NoConn] = []
        self.pends: list[Pend] = []
        self.notes: list[Note] = []
        self.frames: list[Frame] = []
        self.rects: list[list[float]] = []
        self.entry: tuple[int, int] = (0, 0)
        self.fixed_box: tuple | None = None        # set while a place is searched around this group: it does not change

    # -- building
    def wire(self, x1, y1, x2, y2, net=None) -> None:
        if (x1, y1) == (x2, y2):
            return
        assert x1 == x2 or y1 == y2, "wires are horizontal or vertical"
        self.wires.append(Wire(x1, y1, x2, y2, net))
        self.rects.append(WRect([min(x1, x2) - 0.4, min(y1, y2) - 0.4, max(x1, x2) + 0.4, max(y1, y2) + 0.4]))

    def rect(self, x0, y0, x1, y1) -> list:
        r = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        self.rects.append(r)
        return r

    def text_rect(self, x, y, text: str, just: str = "l", size: float = 1.0) -> list:
        w = max(1, len(text)) * CHAR * size
        x0 = x if just == "l" else x - w if just == "r" else x - w / 2
        return self.rect(x0, y - TEXT_H / 2 * size, x0 + w, y + TEXT_H / 2 * size)

    # -- moving and merging
    def shift(self, dx, dy) -> "Group":
        if not dx and not dy:
            return self
        for s in self.syms:
            s.x += dx
            s.y += dy
            for f in s.fields:
                f.x += dx
                f.y += dy
        for it in self.pwrs + self.labels + self.ncs + self.pends + self.notes:
            it.x += dx
            it.y += dy
        for w in self.wires:
            w.x1 += dx
            w.x2 += dx
            w.y1 += dy
            w.y2 += dy
        for f in self.frames:
            f.x0 += dx
            f.x1 += dx
            f.y0 += dy
            f.y1 += dy
        for r in self.rects:           # pend.rect objects are in this list too
            r[0] += dx
            r[2] += dx
            r[1] += dy
            r[3] += dy
        self.entry = (self.entry[0] + dx, self.entry[1] + dy)
        return self

    def add(self, o: "Group") -> "Group":
        self.syms += o.syms
        self.pwrs += o.pwrs
        self.wires += o.wires
        self.labels += o.labels
        self.ncs += o.ncs
        self.pends += o.pends
        self.notes += o.notes
        self.frames += o.frames
        self.rects += o.rects
        return self

    def bbox(self) -> tuple[float, float, float, float]:
        if self.fixed_box is not None:
            return self.fixed_box
        if not self.rects:
            return (0.0, 0.0, 0.0, 0.0)
        x0 = y0 = 1e9
        x1 = y1 = -1e9
        for r in self.rects:
            if r[0] < x0:
                x0 = r[0]
            if r[1] < y0:
                y0 = r[1]
            if r[2] > x1:
                x1 = r[2]
            if r[3] > y1:
                y1 = r[3]
        return (x0, y0, x1, y1)

    def hits(self, o: "Group", dx: float = 0, dy: float = 0, margin: float = 0.6, at=None) -> bool:
        """Would ``o``, moved by (dx, dy), touch this group? Two areas that both contain the
        joining point ``at`` may touch: that is where the groups are connected."""
        if not self.rects or not o.rects:
            return False
        a0, a1, a2, a3 = self.bbox()
        b0, b1, b2, b3 = o.bbox()
        if b0 + dx > a2 + margin or b2 + dx < a0 - margin or b1 + dy > a3 + margin or b3 + dy < a1 - margin:
            return False
        e = 0.45

        def holds(r, x0, y0, x1, y1) -> bool:
            """Does the area take part in the joint at ``at``? A wire only with one of its ends."""
            if isinstance(r, WRect):
                if x1 - x0 > y1 - y0:
                    return abs(at[1] - (y0 + y1) / 2) <= e and min(abs(at[0] - x0 - 0.4), abs(at[0] - x1 + 0.4)) <= e
                return abs(at[0] - (x0 + x1) / 2) <= e and min(abs(at[1] - y0 - 0.4), abs(at[1] - y1 + 0.4)) <= e
            return x0 - e <= at[0] <= x1 + e and y0 - e <= at[1] <= y1 + e

        for q in o.rects:
            q0, q1, q2, q3 = q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy
            q_at = at is not None and holds(q, q0, q1, q2, q3)
            qw, ql = isinstance(q, WRect), isinstance(q, LRect)
            for r in self.rects:
                mx = my = 0.0 if qw else margin
                if ql and isinstance(r, WRect):
                    mx = my = 0.0                      # a name and the wire of the next row
                elif ql and isinstance(r, LRect):
                    my = 0.0                           # the names of two rows
                if q0 - mx < r[2] and q2 + mx > r[0] and q1 - my < r[3] and q3 + my > r[1]:
                    if q_at and holds(r, r[0], r[1], r[2], r[3]):
                        continue
                    return True
        return False


def label_rect(x, y, d, text: str, kind: str) -> list[float]:
    """Area of a label whose anchor is at (x, y) and whose text runs in direction d."""
    w = max(1, len(text)) * CHAR + (2.2 if kind == "hier" else 0.4)
    lo, hi = (0.95, 0.95) if kind == "hier" else (1.7, 0.2)        # a local label sits on top of its wire
    if d == R:
        return [x, y - lo, x + w, y + hi]
    if d == L:
        return [x - w, y - lo, x, y + hi]
    if d == U:
        return [x - lo, y - w, x + hi, y]
    return [x - lo, y, x + hi, y + w]
