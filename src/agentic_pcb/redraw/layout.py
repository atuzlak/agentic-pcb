"""Placement of one sheet: deterministic, grown from the pins outward.

The drawing rules it follows (the ETH PCB course rules the project works to):

- every functional block of the sheet is laid out on its own and framed with its title and notes;
- a block is drawn around its *hubs* (ICs, op-amp units, transistors, connectors): a hub stands
  upright, and what is connected to a pin is drawn on that pin's side, so inputs end up left and
  outputs right;
- a net leaves a pin as a straight *trunk*. Parts that connect the net to a supply or to ground
  hang from the trunk (ground down, supplies up), parts in series continue it, and where the
  net divides, the branches are stacked below;
- feedback parts (between an input and an output of the same hub) are drawn as loops over or
  under the hub;
- supplies and ground are power symbols at the pin; decoupling capacitors hang on the supply
  pin of their IC;
- what cannot be reached this way is left as a *pending* point: the router wires it if the way
  is short, otherwise it gets a label. A net that leaves the sheet ends in a hierarchical label.

Nothing here knows about a particular circuit. The geometry is integer grid units (50 mil).
"""
from __future__ import annotations

import math
from collections import defaultdict

from . import sx
from .draw import Group, Label, LRect, NoConn, Pend, Pwr, Sym, FieldPos, WRect, label_rect
from .model import CHAR, D, G, L, R, U, Block, Design, Net, Part, Pin, SheetModel, xform

HUB_ORDER = {"U": 0, "IC": 0, "Q": 1, "T": 1, "D": 2, "RV": 3, "SW": 4, "S": 4, "K": 4, "J": 5, "P": 5, "X": 2, "Y": 2}
NO_MIRROR = ("U", "IC")
PIN_STYLE_MIN = 7             # hubs with at least this many signal pins on a side get labels at the pins
ROW_STYLE_MIN = 3    # so many connected pins on one side of a part are laid out as rows
ELBOW_LANES = 20              # a wire that leaves a pin and turns may do so this far out, past the names of its neighbours
TAP_MAX = 3                   # so many decoupling capacitors are drawn at a supply pin; more go in a row of their own
NAME_REACH = 30               # a pin of a pin-mapped part that shows a name is wired to its net only this far


def neg(d):
    return (-d[0], -d[1])


def perp(d):
    return (0, 1) if d[0] else (1, 0)


class UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] is not a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra is not rb:
            self.p[ra] = rb


class SheetLayout:
    def __init__(self, design: Design, sheet: SheetModel, opts: dict | None = None):
        self.design = design
        self.sheet = sheet
        self.opts = opts or {}
        self.placed: set[Part] = set()
        self.owned: set[tuple[Net, Block]] = set()
        self.uf = UF()
        self.decaps: dict[Pin, list[Part]] = defaultdict(list)
        self.flags_done: set[str] = set()
        self.feedback_of: dict[Part, Part] = {}
        self.banks: dict[Part, list] = defaultdict(list)
        self.detached: list[Group] = []
        self.block: Block | None = None
        self.reach: dict[str, float] = {}

    # ------------------------------------------------------------------ classification
    def is_hub(self, p: Part) -> bool:
        return len(p.signal_nets()) >= 3 or len(p.connected_pins()) > 3 or p.prefix in ("U", "IC") \
            or (p.prefix in ("J", "P", "SW", "RV") and len(p.pins) > 2)

    def cross_sheet(self, net: Net) -> bool:
        return len(net.sheets()) > 1

    def label_kind(self, net: Net) -> str:
        # on the top sheet a net that goes into a sheet meets its sheet pin by wire or by name
        return "hier" if self.cross_sheet(net) and self.sheet is not self.design.root else "local"

    def local_pins(self, net: Net, block: Block) -> list[Pin]:
        return [p for p in net.pins if p.part.block is block]

    def can_mirror(self, p: Part) -> bool:
        return p.prefix not in NO_MIRROR

    def decoupling_of(self, p: Part) -> Net | None:
        """A two-pin part between a supply and ground decouples that supply."""
        if len(p.pins) != 2 or p.signal_nets() or len(p.rails()) != 2 or self.is_hub(p):
            return None                                # (the supply unit of an IC has two pins too)
        sup = [n for n in p.rails() if n.rail.up or n.name.startswith("-")]
        gnd = [n for n in p.rails() if not n.rail.up and not n.name.startswith("-")]
        return sup[0] if len(sup) == 1 and len(gnd) == 1 else None

    # ------------------------------------------------------------------ symbols and fields
    def sym(self, g: Group, part: Part, x: int, y: int, rot: int, mirror: str, style: str) -> Sym:
        s = Sym(part, x, y, rot, mirror)
        g.syms.append(s)
        bx0, by0, bx1, by1 = part.body(rot, mirror)
        g.rect(x + bx0 - 0.2, y + by0 - 0.2, x + bx1 + 0.2, y + by1 + 0.2)
        ref, val = part.ref if part.units_total <= 1 else part.name, part.value
        vis = lambda n: n in part.lib_fields and not part.lib_fields[n][4]      # noqa: E731
        if style == "v":                                   # two-pin part standing: text to the right
            gx0, _, gx1, _ = self.graphics(part, rot, mirror)
            tx = x + gx1 + 0.8
            s.fields = [FieldPos("Reference", tx, y - 1.0, "l"), FieldPos("Value", tx, y + 1.0, "l")]
        elif style == "h":                                 # two-pin part lying: reference above, value below
            _, gy0, _, gy1 = self.graphics(part, rot, mirror)
            s.fields = [FieldPos("Reference", x, y + gy0 - 1.3, "c"), FieldPos("Value", x, y + gy1 + 1.3, "c")]
        elif style in ("tr", "tl"):                        # at the end of a line: both on one line beyond the part
            gx0, gy0, gx1, gy1 = self.graphics(part, rot, mirror)
            cy = y + (gy0 + gy1) / 2
            if style == "tr":
                tx = x + gx1 + 0.8
                s.fields = [FieldPos("Reference", tx, cy, "l"),
                            FieldPos("Value", tx + ((len(ref) + 1) * CHAR if vis("Reference") else 0), cy, "l")]
            else:
                tx = x + gx0 - 0.8
                s.fields = [FieldPos("Reference", tx - ((len(val) + 1) * CHAR if vis("Value") and val else 0), cy, "r"),
                            FieldPos("Value", tx, cy, "r")]
        else:                                              # hub: where the library puts them
            for name in ("Reference", "Value"):
                lx, ly, _, just, hidden = part.lib_fields.get(name, (0, 0, 0, (), False))
                fx, fy = xform(lx, ly, rot, mirror)
                j = "l" if "left" in just else "r" if "right" in just else "c"
                if mirror == "y" or rot == 180:
                    j = {"l": "r", "r": "l"}.get(j, j)
                s.fields.append(FieldPos(name, x + fx / G, y + fy / G, j))
            self.fix_hub_fields(g, s)
        for f in s.fields:
            text = ref if f.name == "Reference" else val
            if vis(f.name):
                g.text_rect(f.x, f.y, text, f.just)
        # other fields the drawing shows (a footprint, a part number): one line each below the value
        last = s.fields[-1] if s.fields else None
        fy = last.y + 1.0 if last else 0.0
        for name, text, size in self.shown_fields(part):
            if last is None:
                break
            f = FieldPos(name, last.x, fy + 0.85 * size, last.just)
            fy += 1.7 * size
            s.fields.append(f)
            g.text_rect(f.x, f.y, text, f.just, size)
        return s

    @staticmethod
    def shown_fields(part: Part) -> list[tuple[str, str, float]]:
        """Name, text and font size (1 = the default 1.27 mm) of the fields a part shows besides reference and value."""
        out = []
        for p in sx.children(part.raw, "property") if part.raw else []:
            name, text = str(p[1]), str(p[2]) if len(p) > 2 else ""
            eff = sx.first(p, "effects")
            hidden = sx.value(p, "hide") == "yes" or bool(eff and sx.value(eff, "hide") == "yes")
            if name not in ("Reference", "Value") and text.strip() and not hidden:
                font = sx.first(eff, "font") if eff else None
                size = sx.first(font, "size") if font else None
                try:
                    scale = float(size[1]) / 1.27 if size else 1.0
                except (ValueError, IndexError):
                    scale = 1.0
                out.append((name, text, max(0.2, scale)))
        return out

    def graphics(self, part: Part, rot: int, mirror: str):
        pts = [xform(x, y, rot, mirror) for x, y in part.body_mm] or [(0, 0)]
        return (min(p[0] for p in pts) / G, min(p[1] for p in pts) / G,
                max(p[0] for p in pts) / G, max(p[1] for p in pts) / G)

    def fix_hub_fields(self, g: Group, s: Sym) -> None:
        """Library positions assume nothing is wired above or below; move text off the pins."""
        part = s.part
        gx0, gy0, gx1, gy1 = self.graphics(part, s.rot, s.mirror)
        exits = {p.exit(s.rot, s.mirror) for p in part.pins}
        ref, val = s.fields
        rtext = part.ref if part.units_total <= 1 else part.name
        if U in exits and D in exits or s.rot not in (0,):
            # pins on top and bottom: text beside the body, on the side without pins if there is one
            side = 1 if R not in exits or L in exits and R in exits else -1
            if L in exits and R not in exits:
                side = 1
            elif R in exits and L not in exits:
                side = -1
            tx = s.x + (gx1 + 0.8 if side > 0 else gx0 - 0.8)
            ref.x, ref.y, ref.just = tx, s.y + gy0 + 0.2, "l" if side > 0 else "r"
            val.x, val.y, val.just = tx, s.y + gy0 + 1.9, "l" if side > 0 else "r"
            if L in exits and R in exits:          # pins all round: above the top left corner
                top_pins = [p.at(s.rot, s.mirror)[0] for p in part.pins if p.exit(s.rot, s.mirror) == U]
                x0 = s.x + gx0
                vis = lambda n: n in part.lib_fields and not part.lib_fields[n][4]      # noqa: E731
                wide = max(len(rtext) if vis("Reference") else 0, len(part.value) if vis("Value") else 0) * CHAR
                if top_pins and min(top_pins) <= gx0 + wide + 0.6:
                    x0 = s.x + gx0 - 0.5
                    ref.x, ref.y, ref.just = x0, s.y + gy0 - 2.6, "r"
                    val.x, val.y, val.just = x0, s.y + gy0 - 1.0, "r"
                else:
                    ref.x, ref.y, ref.just = x0, s.y + gy0 - 2.6, "l"
                    val.x, val.y, val.just = x0, s.y + gy0 - 1.0, "l"
        elif U in exits and ref.y < s.y + gy0 and abs(ref.x - s.x) < 3:
            ref.x, ref.y, ref.just = s.x + gx1 + 0.8, s.y + gy0 + 0.2, "l"
        elif D in exits and val.y > s.y + gy1 and abs(val.x - s.x) < 3:
            val.x, val.y, val.just = s.x + gx1 + 0.8, s.y + gy1 - 0.2, "l"

    def orient(self, part: Part, want: dict, rotate: bool = True, mirror: bool = True):
        """The orientation in which each pin of ``want`` leaves the body in the given direction."""
        best = None
        for m in ("", "y") if mirror else ("",):
            for r in (0, 90, 180, 270) if rotate else (0,):
                if all(p.exit(r, m) == d for p, d in want.items()):
                    cost = (m != "") * 2 + (r != 0)
                    if best is None or cost < best[0]:
                        best = (cost, r, m)
        return (best[1], best[2]) if best else None

    # ------------------------------------------------------------------ small pieces
    def rail(self, g: Group, x: int, y: int, d, net: Net) -> None:
        """Power symbol for a pin at (x, y) whose wire leaves in direction d."""
        up = net.rail.up
        want = U if up else D
        if d == want:
            px, py = x, y
        elif d[0]:                                   # sideways: a short wire, then the symbol
            px, py = x + 2 * d[0], y
            g.wire(x, y, px, py, net)
        else:                                        # the wrong way round: out, across, then the symbol
            px, py = x + 2, y + d[1]
            g.wire(x, y, x, py, net)
            g.wire(x, py, px, py, net)
        self.power(g, px, py, net)

    def power(self, g: Group, x: int, y: int, net: Net, flag: bool = False, side: int = 0) -> None:
        g.pwrs.append(Pwr(net, x, y, flag, side))
        up = True if flag else net.rail.up
        w = max(2.6, len("PWR_FLAG" if flag else net.rail.value) * CHAR)
        h = self.symbol_reach(self.design.flag_lib[0] if flag and self.design.flag_lib else None if flag else net.rail.lib_id)
        if side:                                     # on its side: one line, the name behind the symbol
            n = h - 0.7 + len(net.rail.value) * CHAR
            g.rects.append(LRect([min(x, x + side * n), y - 0.95, max(x, x + side * n), y + 0.95]))
        elif up:
            g.rect(x - w / 2, y - h, x + w / 2, y)
        else:
            g.rect(x - w / 2, y, x + w / 2, y + h)

    def symbol_reach(self, lib_id: str | None) -> float:
        """How far a power symbol reaches from its pin, its text included (grid units): the
        position of the value text in the library symbol plus half a line."""
        if lib_id not in self.reach:
            h = 4.3
            lib = self.design.all_libs.get(lib_id) if lib_id else None
            for c in sx.children(lib, "property") if lib is not None else []:
                at = sx.first(c, "at")
                if str(c[1]) == "Value" and at:
                    h = max(2.6, abs(float(at[2])) / G + 0.55)
            self.reach[lib_id] = h
        return self.reach[lib_id]

    def pend(self, g: Group, x: int, y: int, d, net: Net, key, reserve: bool = True) -> Pend:
        p = Pend(net, x, y, d, key, block=self.block)
        if reserve:
            p.rect = self.name_room(x, y, d, net)
            g.rects.append(p.rect)
        g.pends.append(p)
        return p

    def name_room(self, x: int, y: int, d, net: Net) -> list:
        """The room the name of a net takes at a point where a wire of two units leaves in direction d."""
        r = label_rect(x + 2 * d[0], y + 2 * d[1], d, net.short, self.label_kind(net))
        r = [min(r[0], x - 0.4), min(r[1], y - 0.4), max(r[2], x + 0.4), max(r[3], y + 0.4)]
        return LRect(r) if d[0] else r

    def flag_gap(self, net: Net) -> int:
        """Distance between a PWR_FLAG and the supply symbol next to it on one line, so that their names stay apart."""
        if net.rail is None or not net.rail.up:
            return 4
        return math.ceil(3.8 + max(2.6, len(net.rail.value) * CHAR) / 2 + 0.6)

    def flag_here(self, net: Net) -> bool:
        if net.name in self.sheet.flags and net.name not in self.flags_done:
            self.flags_done.add(net.name)
            return True
        return False

    # ------------------------------------------------------------------ what is on a net
    def elements(self, net: Net, pin: Pin | None, block: Block, d):
        """Unplaced parts of the block on this net: (hangers, series, hubs)."""
        hang, series, hubs = [], [], []
        seen = set()
        for q in self.local_pins(net, block):
            p = q.part
            if p in self.placed or p in seen or (pin is not None and p is pin.part):
                continue
            seen.add(p)
            sig = p.signal_nets()
            if self.is_hub(p):
                hubs.append(q)
            elif len(sig) == 1:
                hang.append(q)
            elif len(sig) == 2:
                series.append(q)
            else:
                hubs.append(q)
        key = lambda q: (q.part.order,)                    # noqa: E731
        return sorted(hang, key=key), sorted(series, key=key), sorted(hubs, key=key)

    def other_net(self, part: Part, net: Net) -> Net | None:
        for n in part.signal_nets():
            if n is not net:
                return n
        return None

    def other_pin(self, part: Part, pin: Pin) -> Pin | None:
        cands = [q for q in part.pins if q is not pin and q.net is not pin.net and q.net is not None]
        sig = [q for q in cands if q.net.rail is None]
        return (sig or cands or [None])[0]

    def complete_here(self, net: Net, block: Block, parts: set) -> bool:
        return all(q.part in parts for q in net.pins)

    # ------------------------------------------------------------------ hangers
    def hanger(self, q: Pin, block: Block) -> tuple[Group, bool]:
        """A part that hangs from a trunk by pin q. Entry (0, 0) is the tap on the trunk."""
        part = q.part
        self.placed.add(part)
        g = Group()
        rails = [p.net for p in part.pins if p is not q and p.net is not None and p.net.rail is not None]
        up = bool(rails) and all(n.rail.up for n in rails)
        hang = U if up else D
        o = None
        two = [p for p in part.pins if p is not q]
        if len(part.pins) == 2:
            o = self.orient(part, {q: neg(hang), two[0]: hang})
        if o is None:
            o = self.orient(part, {q: neg(hang)}, mirror=self.can_mirror(part))
        if o is None:                                   # pin cannot point at the trunk: reach it with a pending stub
            o = (0, "")
        rot, mir = o
        ax, ay = q.at(rot, mir)
        ex = q.exit(rot, mir)
        if ex == neg(hang):
            sx_, sy_ = -ax, hang[1] * 1 - ay
            g.wire(0, 0, 0, hang[1], q.net)
            s = self.sym(g, part, sx_, sy_, rot, mir, "v" if len(part.pins) <= 2 else "hub")
        else:
            bx0, by0, bx1, by1 = part.body(rot, mir)
            sy_ = math.ceil(4 - by0) if not up else math.floor(-4 - by1)
            s = self.sym(g, part, 0, sy_, rot, mir, "hub")
            px, py = s.pin_at(q)
            self.pend(g, px, py, ex, q.net, q)
            self.pend(g, 0, 0, hang, q.net, ("tap", q), reserve=False)
        for p in part.pins:
            if p is q:
                continue
            px, py = s.pin_at(p)
            d = s.pin_exit(p)
            if p.net is None:
                if p.nc:
                    g.ncs.append(NoConn(px, py))
            elif p.net.rail is not None:
                self.rail(g, px, py, d, p.net)
            elif p.net is q.net:
                self.pend(g, px, py, d, p.net, p)
                if ex == neg(hang):
                    self.uf.union(p, p)
            else:
                sub = self.pin_group(p, d, block)
                if sub is not None:
                    self.attach(g, sub, px, py, d, net=p.net)
        if ex == neg(hang):
            self.uf.union(q, q)
        return g, up

    def terminal(self, q: Pin, d) -> Group | None:
        """A one-pin part at the end of a line running in direction d; its pin is at (0, 0)."""
        part = q.part
        o = self.orient(part, {q: neg(d)})
        if o is None:
            return None
        self.placed.add(part)
        g = Group()
        ax, ay = q.at(*o)
        self.sym(g, part, -ax, -ay, o[0], o[1], "tr" if d == R else "tl" if d == L else "v")
        return g

    # ------------------------------------------------------------------ series parts
    def series(self, q: Pin, d, block: Block) -> Group | None:
        """A part continuing a trunk in direction d, entered by pin q at (0, 0)."""
        part = q.part
        o_pin = self.other_pin(part, q)
        if o_pin is None:
            return None
        o = self.orient(part, {q: neg(d), o_pin: d}, mirror=self.can_mirror(part))
        if o is None:
            o = self.orient(part, {q: neg(d)}, mirror=self.can_mirror(part))
        if o is None:
            return None
        self.placed.add(part)
        rot, mir = o
        g = Group()
        ax, ay = q.at(rot, mir)
        style = ("h" if d[0] else "v") if len(part.pins) == 2 else "hub"
        s = self.sym(g, part, -ax, -ay, rot, mir, style)
        for p in part.pins:
            if p is q:
                continue
            px, py = s.pin_at(p)
            pd = s.pin_exit(p)
            if p.net is None:
                if p.nc:
                    g.ncs.append(NoConn(px, py))
            elif p.net.rail is not None:
                self.rail(g, px, py, pd, p.net)
            elif p.net is q.net:
                self.pend(g, px, py, pd, p.net, p)
            else:
                sub = self.pin_group(p, pd, block)
                if sub is not None:
                    self.attach(g, sub, px, py, pd, slide=False, net=p.net)
        return g

    # ------------------------------------------------------------------ nets leaving a pin
    def pin_group(self, pin: Pin, d, block: Block, start: int = 0) -> Group | None:
        """Everything drawn for one pin: flag, power symbol, trunk or pending point."""
        net = pin.net
        g = Group()
        if net is None:
            if pin.nc:
                g.ncs.append(NoConn(0, 0))
                g.rect(-0.6, -0.6, 0.6, 0.6)
                return g
            return None
        if net.rail is not None:
            return self.rail_trunk(pin, d, block)
        if (net, block) in self.owned:
            if start:
                g.wire(0, 0, start * d[0], start * d[1], net)
            self.pend(g, start * d[0], start * d[1], d, net, pin)
            return g
        hang, series, hubs = self.elements(net, pin, block, d)
        if not hang and not series and not hubs and not (pin.net.name in self.sheet.flags
                                                         and pin.net.name not in self.flags_done):
            others = [q for q in net.pins if q is not pin]
            if not others:
                return None
            if start:
                g.wire(0, 0, start * d[0], start * d[1], net)
            self.pend(g, start * d[0], start * d[1], d, net, pin)
            return g
        self.owned.add((net, block))
        return self.trunk(net, pin, d, block, start)

    def follow(self, q: Pin, net: Net, origin: Part | None, d) -> bool:
        """May the trunk of ``net`` continue through the series part of pin q?"""
        other = self.other_net(q.part, net)
        if other is None:
            return True
        if (other, q.part.block) in self.owned:
            return False
        if origin is not None and d == L:
            # growing towards the sources: do not pull in what hangs on the hub's own outputs
            outs = {p.net for p in origin.pins if p.net is not None and p.exit(0, "") == R}
            if other in outs:
                return False
        return True

    def trunk(self, net: Net, pin: Pin | None, d, block: Block, start: int = 0) -> Group:
        """The net drawn from (0, 0) in direction d: name, hanging parts, then what continues it."""
        if d[1]:
            return self.trunk_vertical(net, pin, d, block, start)
        g = Group()
        s = d[0]
        hang, series, hubs = self.elements(net, pin, block, d)
        origin = pin.part if pin is not None and self.is_hub(pin.part) else None
        series = [q for q in series if self.follow(q, net, origin, d)]
        cross = self.cross_sheet(net)
        cur = max(1, start)
        # a part with one pin only (a test point, a pad) ends the line instead of hanging from it
        tail = None
        ones = [q for q in hang if len(q.part.pins) == 1]
        if ones and not cross and not series and not hubs:
            tail = self.terminal(ones[-1], d)
            if tail is not None:
                hang = [q for q in hang if q is not ones[-1]]
                self.uf.union(ones[-1], pin if pin is not None else ("trunk", net, block))

        if not cross and self.opts.get("net_names", True) and not net.name.startswith("Net-("):
            w = math.ceil(len(net.short) * CHAR) + 1
            lx = cur if s > 0 else cur + w
            g.labels.append(Label(net, s * lx, 0, R, "local", tag=True))
            g.rects.append(LRect([min(s * cur, s * (cur + w)), -1.55, max(s * cur, s * (cur + w)), -0.2]))
            cur += w + 1
        if self.flag_here(net):
            self.power(g, s * (cur + 4), 0, net, flag=True)
            cur += 8
        last = cur - 1 if cur > 1 else 0
        # hanging parts
        for q in hang:
            if q.part in self.placed:
                continue
            h, up = self.hanger(q, block)
            b = h.bbox()
            x = cur + (-b[0] if s > 0 else b[2])
            x = math.ceil(x)
            h.shift(s * x, 0)
            g.add(h)
            cur = x + math.ceil(b[2] if s > 0 else -b[0]) + 1
            last = x
            self.uf.union(q, pin if pin is not None else ("trunk", net, block))
        # what continues the net
        conts: list[Group] = []
        for q in series:
            if q.part in self.placed:
                continue
            sub = self.series(q, d, block)
            if sub is not None:
                conts.append(sub)
                self.uf.union(q, pin if pin is not None else ("trunk", net, block))
        for q in hubs:
            if q.part in self.placed or q.part is (pin.part if pin else None):
                continue
            if not self.joins(origin, q.part):
                continue                                  # big hubs are anchors of their own
            sub = self.hub(q.part, q, d)
            if sub is not None:
                conts.append(sub)
                self.uf.union(q, pin if pin is not None else ("trunk", net, block))
        if tail is not None:
            conts.append(tail)
        me = pin if pin is not None else ("trunk", net, block)
        root = self.uf.find(me)
        complete = all(self.uf.find(q) is root for q in net.pins)
        port = None
        if cross or (not complete and not any(l.net is net for l in g.labels)):
            port = Group()
            port.wire(0, 0, 2 * s, 0, net)
            port.labels.append(Label(net, 2 * s, 0, d, self.label_kind(net)))
            port.rects.append(label_rect(2 * s, 0, d, net.short, self.label_kind(net)))
        main = port if port is not None else (conts.pop(0) if conts else None)
        rows = conts
        end = last
        riser = cur
        left_of = lambda grp: math.ceil(-grp.bbox()[0] if s > 0 else grp.bbox()[2])      # noqa: E731
        if main is not None:
            x = max(cur - 1, last, start, 1)
            if rows:
                x = riser + max(2, left_of(main) + 1)
            while g.hits(main, s * x, 0, at=(s * x, 0)):
                x += 1
            main.shift(s * x, 0)
            g.add(main)
            end = x
        if rows:
            y, bottom = 4, 0
            for sub in rows:
                lead = max(2, left_of(sub) + 1)
                row = Group()
                row.wire(0, 0, s * lead, 0, net)
                sub.shift(s * lead, 0)
                row.add(sub)
                while g.hits(row, s * riser, y, at=(s * riser, y)):
                    y += 1
                row.shift(s * riser, y)
                g.add(row)
                bottom = y
                y = math.ceil(row.bbox()[3]) + 2
            g.wire(s * riser, 0, s * riser, bottom, net)
            end = max(end, riser)
        if end > 0:
            g.wire(0, 0, s * end, 0, net)
        return g

    def trunk_vertical(self, net: Net, pin: Pin | None, d, block: Block, start: int = 0) -> Group:
        hang, series, hubs = self.elements(net, pin, block, d)
        g = Group()
        # a single two-pin part straight on the pin: resistor to a rail, LED in a collector, ...
        if not hubs and len(hang) + len(series) == 1 and not self.cross_sheet(net) and pin is not None:
            q = (hang + series)[0]
            if len(q.part.pins) == 2:
                o = self.other_pin(q.part, q)
                sub = self.series(q, d, block) if o is not None else None
                if sub is None:
                    other = [p for p in q.part.pins if p is not q][0]
                    o2 = self.orient(q.part, {q: neg(d), other: d})
                    if o2 is not None:
                        self.placed.add(q.part)
                        sub = Group()
                        ax, ay = q.at(*o2)
                        sy_ = self.sym(sub, q.part, -ax, -ay, o2[0], o2[1], "v")
                        px, py = sy_.pin_at(other)
                        if other.net is None:
                            if other.nc:
                                sub.ncs.append(NoConn(px, py))
                        elif other.net.rail is not None:
                            self.rail(sub, px, py, d, other.net)
                if sub is not None:
                    self.uf.union(q, pin)
                    w = math.ceil(len(net.short) * CHAR) + 1 if self.opts.get("net_names", True) else 0
                    n = max(2, start)
                    if w:
                        n = max(n, 3)
                        ly = (n - 1) * d[1]
                        g.labels.append(Label(net, 0, ly if d[1] < 0 else ly, R, "local", tag=True))
                        g.rect(0.2, ly - 1.7, w + 0.2, ly - 0.2)
                    g.wire(0, 0, 0, n * d[1], net)
                    sub.shift(0, n * d[1])
                    g.add(sub)
                    return g
        # otherwise: a short stub, then a horizontal trunk to the right
        n = max(2, start)
        sub = self.trunk(net, pin, R, block)
        ext = n
        probe = Group()
        probe.rects = []
        g.wire(0, 0, 0, ext * d[1], net)
        sub.shift(0, ext * d[1])
        g.add(sub)
        return g

    # ------------------------------------------------------------------ supplies
    def rail_trunk(self, pin: Pin, d, block: Block) -> Group:
        net = pin.net
        g = Group()
        caps = [c for c in self.decaps.get(pin, []) if c not in self.placed]
        if d[1]:
            if caps:
                self.banks[pin.part].append((net, caps))
                for c in caps:
                    self.placed.add(c)
            self.rail(g, 0, 0, d, net)
            return g
        flag = self.flag_here(net)
        if not caps and not flag:
            self.rail(g, 0, 0, d, net)
            return g
        ox, oy, s = 0, 0, d[0]
        cur = 1
        if flag:
            self.power(g, ox + s * 4, oy, net, flag=True)
            cur = 5 if caps or not net.rail.up else math.ceil(7.8 + max(2.6, len(net.rail.value) * CHAR) / 2 + 0.6) - 1
        for c in caps:
            q = next(p for p in c.pins if p.net is net)
            h, _ = self.hanger(q, block)
            b = h.bbox()
            x = math.ceil(cur + (-b[0] if s > 0 else b[2]))
            h.shift(ox + s * x, oy)
            g.add(h)
            cur = x + math.ceil(b[2] if s > 0 else -b[0]) + 1
        end = cur + 1
        g.wire(ox, oy, ox + s * end, oy, net)
        self.power(g, ox + s * end, oy, net)
        return g

    # ------------------------------------------------------------------ hubs
    def feedback_parts(self, part: Part) -> list[tuple[Part, Pin, Pin]]:
        """Two-pin parts between an input-side and an output-side net of the hub."""
        ins = {p.net: p for p in part.pins if p.net is not None and p.net.rail is None and p.exit(0, "") == L}
        outs = {p.net: p for p in part.pins if p.net is not None and p.net.rail is None and p.exit(0, "") == R}
        res = []
        if not ins or not outs:
            return res
        seen = set()
        for n_in, p_in in ins.items():
            for q in self.local_pins(n_in, part.block):
                c = q.part
                if c in self.placed or c in seen or c is part or len(c.pins) != 2 or self.is_hub(c):
                    continue
                o = self.other_net(c, n_in)
                if o in outs and n_in not in outs:
                    seen.add(c)
                    res.append((c, p_in, outs[o]))
        return sorted(res, key=lambda t: t[0].order)

    def hub(self, part: Part, entry: Pin | None = None, d_in=None) -> Group | None:
        """A hub with everything grown from its pins. With ``entry``, pin entry sits at (0, 0)
        facing the trunk that arrives in direction d_in."""
        rot, mir = 0, ""
        if entry is not None:
            o = self.entry_orient(part, entry, d_in)
            if o is None:
                return None
            rot, mir = o
        elif self.can_mirror(part) and part.prefix in ("J", "P") and self.connector_faces_left(part):
            mir = "y"
        self.placed.add(part)
        g = Group()
        s = self.sym(g, part, 0, 0, rot, mir, "hub")
        block = part.block
        pin_style = self.pin_mapped(part)

        fb = [] if (rot, mir) != (0, "") else self.feedback_parts(part)
        loops: dict[tuple[Pin, Pin], list[Part]] = defaultdict(list)
        for c, p_in, p_out in fb:
            loops[(p_in, p_out)].append(c)
            self.placed.add(c)
        # a pin wired straight to the output on the other side is a loop without parts (a follower)
        for p in part.pins:
            if (rot, mir) == (0, "") and p.net is not None and p.net.rail is None and p.exit(0, "") == L:
                for o in part.pins:
                    if o is not p and o.net is p.net and o.exit(0, "") == R and (p, o) not in loops:
                        loops[(p, o)] = []
        taps: dict[Pin, int] = defaultdict(int)
        gx0, gy0, gx1, gy1 = part.body(rot, mir)
        rows_up = rows_dn = 0
        next_dn, next_up = -10 ** 6, 10 ** 6
        for (p_in, p_out), parts in sorted(loops.items(), key=lambda kv: kv[0][0].at(0, "")[1]):
            ix, iy = s.pin_at(p_in)
            ox, oy = s.pin_at(p_out)
            below = iy > 0 or (iy == 0 and rows_up > rows_dn)
            for c in parts or [None]:
                k_in, k_out = taps[p_in], taps[p_out]
                taps[p_in] += 1
                taps[p_out] += 1
                tx_in, tx_out = ix - 1 - 2 * k_in, ox + 1 + 2 * k_out
                if below:
                    ry = max(math.ceil(gy1) + 3, next_dn)
                    rows_dn += 1
                else:
                    ry = min(math.floor(gy0) - 3, next_up)
                    rows_up += 1
                if c is not None:                         # the row keeps clear of the texts of the part
                    probe = Group()
                    self.sym(probe, c, round((ix + ox) / 2), ry, *(self.orient(c, {q: (L if q.net is p_in.net else R)
                                                                             for q in c.pins}) or (90, "")), "h")
                    while g.hits(probe, 0, 0) and abs(ry) < 60:
                        ry += 1 if below else -1
                        probe.shift(0, 1 if below else -1)
                if below:
                    next_dn = ry + 4
                else:
                    next_up = ry - 4
                if c is None:
                    g.wire(tx_in, iy, tx_in, ry, p_in.net)
                    g.wire(tx_in, ry, tx_out, ry, p_in.net)
                    g.wire(tx_out, ry, tx_out, oy, p_in.net)
                    self.uf.union(p_in, p_out)
                    continue
                a = next(q for q in c.pins if q.net is p_in.net)
                b = next(q for q in c.pins if q is not a)
                o = self.orient(c, {a: L, b: R}) or (90, "")
                cs = Sym(c, 0, 0, o[0], o[1])
                ax, _ = a.at(*o)
                bx, _ = b.at(*o)
                cx = round((ix + ox) / 2 - (ax + bx) / 2)
                sub = Group()
                cs = self.sym(sub, c, cx, ry, o[0], o[1], "h")
                g.add(sub)
                pa, pb = cs.pin_at(a), cs.pin_at(b)
                g.wire(tx_in, iy, tx_in, ry, p_in.net)
                g.wire(tx_in, ry, pa[0], ry, p_in.net)
                g.wire(pb[0], ry, tx_out, ry, p_out.net)
                g.wire(tx_out, ry, tx_out, oy, p_out.net)
                self.uf.union(a, p_in)
                self.uf.union(b, p_out)
        # the pins, side by side
        by_side = defaultdict(list)
        for p in part.pins:
            by_side[s.pin_exit(p)].append(p)
        for d in (L, R, U, D):
            pins = sorted(by_side.get(d, []), key=lambda p: (s.pin_at(p)[1], s.pin_at(p)[0]))
            if d in (L, R):
                # the lowest pin first: what hangs from it has free room below
                pins = sorted(pins, key=lambda p: -s.pin_at(p)[1])
            if d[0] and (pin_style or sum(1 for p in pins if p.net is not None) >= ROW_STYLE_MIN):
                self.pin_rows(g, s, pins, d, entry, taps)     # a column of pins: room for every name first
                continue
            runs = self.rail_runs(s, pins) if len(pins) > 1 else []
            first = {run[0]: run for run in runs}
            joined = {p for run in runs for p in run}
            many = len([p for p in pins if p.net is not None]) > 1
            cx = (gx0 + gx1) / 2
            for p in pins:
                px, py = s.pin_at(p)
                side = -1 if px - s.x <= cx else 1
                if p is entry:
                    continue
                if p in joined:
                    if p in first and d[0]:                  # joined pins: the group belongs exactly here
                        g.add(self.rail_bus(s, first[p], d).shift(px, py))
                    elif p in first:
                        self.supply_bus(g, s, first[p], d, side)
                    continue
                if p.net is None:                           # nothing to draw but the no-connect flag
                    if p.nc:
                        g.ncs.append(NoConn(px, py))
                    continue
                if p.net.rail is not None and d[1]:         # a supply pin on top or at the bottom
                    self.supply_pin(g, s, p, px, py, d, side)
                    continue
                if taps[p]:                                 # feedback taps sit on a stub; the net goes on behind it
                    n = 2 * taps[p] + 1
                    g.wire(px, py, px + n * d[0], py + n * d[1], p.net)
                    sub = self.pin_group(p, d, block, 0)
                    if sub is not None:
                        self.attach(g, sub, px + n * d[0], py + n * d[1], d, slide=False, net=p.net)
                    continue
                if pin_style and p.net.rail is None:
                    self.pend(g, px, py, d, p.net, p).limit = NAME_REACH
                    continue
                sub = self.pin_group(p, d, block, 2 if many and d[0] else 0)
                if sub is not None:
                    self.attach(g, sub, px, py, d, slide=bool(d[0]), net=p.net)
        rows: dict = {}
        for net, caps in self.banks.pop(part, []):       # one row for each supply
            rows.setdefault(net, []).extend(caps)
        for net, caps in rows.items():
            row = self.cap_row(net, caps, block)
            b, rb = g.bbox(), row.bbox()
            row.shift(math.floor(s.x + gx0 - rb[0]), math.ceil(b[3] - rb[1]) + 2)
            g.add(row)
        if entry is not None:
            ex, ey = s.pin_at(entry)
            g.shift(-ex, -ey)
        return g

    def pin_mapped(self, part: Part) -> bool:
        """A part with many signal pins: its pins show the names of their nets (MCU, codec, big connector)."""
        return sum(1 for p in part.pins if p.net is not None and p.net.rail is None) >= PIN_STYLE_MIN

    def entry_orient(self, part: Part, entry: Pin, d_in):
        """The orientation in which pin ``entry`` faces a line arriving in direction d_in, or None."""
        want = neg(d_in)
        if entry.exit(0, "") == want:
            return 0, ""
        if self.can_mirror(part) and entry.exit(0, "y") == want:
            return 0, "y"
        if self.can_mirror(part) and not self.is_ic(part):
            return self.orient(part, {entry: want})
        return None

    def grows(self, p: Pin, d, block: Block) -> bool:
        """Is there something to draw at this pin: small parts on its net that nothing else has drawn yet?"""
        if (p.net, block) in self.owned:
            return False
        if p.net.name in self.sheet.flags and p.net.name not in self.flags_done:
            return True
        hang, series, hubs = self.elements(p.net, p, block, d)
        return bool(hang or series) or any(self.joins(p.part, q.part) and self.entry_orient(q.part, q, d) is not None
                                            for q in hubs)

    def joins(self, origin: Part | None, hub: Part) -> bool:
        """May ``hub`` be drawn at the end of a line that starts at ``origin``? Not a pin-mapped
        part, and not a part that shares several nets with a pin-mapped origin: those are joined by names."""
        if self.pin_mapped(hub):
            return False
        if origin is None or not self.pin_mapped(origin):
            return True
        mine = {p.net for p in origin.pins if p.net is not None and p.net.rail is None}
        return sum(1 for n in {p.net for p in hub.pins if p.net is not None and p.net.rail is None} if n in mine) <= 1

    def pin_rows(self, g: Group, s: Sym, pins: list[Pin], d, entry: Pin | None, taps: dict) -> None:
        """One side of a pin-mapped part. A pin whose net has small parts in the block (series
        resistor, pull-up, crystal, test point) gets them drawn at the pin; a supply pin gets its
        symbol and its decoupling at the pin; every other pin gets the name of its net.

        The room for a name is kept at every pin first, so that what is drawn at one pin keeps
        clear of its neighbours. Then the groups are placed, the flat ones first (they stay near
        the part) and the tall ones after them (they go further out, past the ends of the others)."""
        part, block = s.part, s.part.block
        mapped = self.pin_mapped(part)
        hold: dict = {}
        grow = []
        for p in pins:                                    # from the lowest pin up
            px, py = s.pin_at(p)
            if p is entry:
                continue
            if p.net is None:
                if p.nc:
                    g.ncs.append(NoConn(px, py))
            elif p.net.rail is not None:
                grow.append(p)
                hold[p] = g.rect(px, py - 0.4, px + 2 * d[0], py + 0.4)
            elif taps[p] or self.grows(p, d, block):
                grow.append(p)
                hold[p] = self.name_room(px, py, d, p.net)
                g.rects.append(hold[p])
            else:
                pend = self.pend(g, px, py, d, p.net, p)
                if mapped:
                    pend.limit = NAME_REACH

        def release(p):
            r = hold.pop(p, None)
            if r is not None:
                g.rects[:] = [x for x in g.rects if x is not r]

        # neighbouring pins on one rail share a symbol, if it fits next to the names
        for run in self.rail_runs(s, [p for p in pins if p is not entry]) if len(pins) > 1 else []:
            px, py = s.pin_at(run[0])
            kept = {q: hold[q] for q in run}
            for q in run:
                release(q)
            caps = [c for q in run for c in self.decaps.get(q, []) if c not in self.placed]
            done_bus = False
            for hang in ((True, False) if caps else (False,)):
                bus = self.rail_bus(s, run, d, hang=hang)
                probe = Group()                           # the stubs touch the part at its pins: not part of the test
                probe.rects = [r for r in bus.rects if not (isinstance(r, WRect) and r[0] <= 0.0 <= r[2] and r[3] - r[1] < 1)]
                if not g.hits(probe, px, py):
                    g.add(bus.shift(px, py))
                    done_bus = True
                    break
                for c in caps:                            # no room: taken back
                    self.placed.discard(c)
                if not hang:
                    self.banks[part] = [(n, [c for c in cs if c not in caps]) for n, cs in self.banks[part]]
                    self.banks[part] = [(n, cs) for n, cs in self.banks[part] if cs]
            if done_bus:
                grow = [q for q in grow if q not in run]
            else:
                for q in run:
                    hold[q] = kept[q]
                    g.rects.append(kept[q])

        built = []                                        # (pin, group or None, capacitors at a supply pin)
        for p in grow:
            if p.net.rail is not None:
                caps = [c for c in self.decaps.get(p, []) if c not in self.placed]
                flagged = p.net.name in self.flags_done
                built.append((p, self.rail_trunk(p, d, block), (caps, flagged)))
            elif not taps[p] and (p.net, block) in self.owned:
                built.append((p, None, None))             # drawn from another pin in the meantime
            else:
                built.append((p, self.pin_group(p, d, block, 0 if taps[p] else 2), None))

        def rank(item):
            """Flat groups first. Among equals, what rises above its pin from the top pin down and
            what hangs below from the bottom pin up, so that each passes the ends of those before it."""
            b = item[1].bbox()
            y = s.pin_at(item[0])[1]
            return (round(b[3] - b[1]), y if -b[1] > b[3] else -y)

        done: set = set()
        todo = [it for it in built if it[1] is not None]
        for p, sub, supply in sorted(todo, key=rank):
            if p in done:
                continue
            px, py = s.pin_at(p)
            release(p)
            n = 2 * taps[p] + 1 if taps[p] else 0         # feedback taps sit on a stub; the net goes on behind it
            if n:
                g.wire(px, py, px + n * d[0], py, p.net)
            ok = self.attach(g, sub, px + n * d[0], py, d, slide=not n, net=p.net, force=False)
            if not ok and supply is not None:
                caps, flagged = supply
                if caps or (not flagged and p.net.name in self.flags_done):
                    # no room for the decoupling at the pin: the symbol alone, the capacitors in a row below the part
                    if not flagged:
                        self.flags_done.discard(p.net.name)
                    if caps:
                        self.banks[part].append((p.net, caps))
                    sub = Group()
                    self.rail(sub, 0, 0, d, p.net)
                    ok = self.attach(g, sub, px, py, d, slide=True, net=p.net, force=False)
                if not ok:                                # no room above or below: the symbol on its side, in the pin's own row
                    alt = Group()
                    alt.wire(0, 0, d[0], 0, p.net)
                    self.power(alt, d[0], 0, p.net, side=d[0])
                    if not g.hits(alt, px, py, at=(px, py)):
                        g.add(alt.shift(px, py))
                        ok = True
                if not ok:
                    self.design.warnings.append(f"{part.ref}: no free place for the {p.net.short} symbol at pin "
                                                f"{p.number}; it may touch its neighbours")
                    g.add(sub.shift(px, py))
                continue
            if not ok:
                continue
            for q, other, _ in built:
                if other is None and q not in done:
                    kept = hold.get(q)
                    release(q)
                    if self.close_loop(g, sub, s, q, d):
                        done.add(q)
                    elif kept is not None:
                        hold[q] = kept
                        g.rects.append(kept)
        for p, sub, _ in built:
            if sub is None and p not in done:
                release(p)
                px, py = s.pin_at(p)
                pend = self.pend(g, px, py, d, p.net, p)
                if mapped:
                    pend.limit = NAME_REACH
        for p in list(hold):
            release(p)

    def close_loop(self, g: Group, sub: Group, s: Sym, p2: Pin, d) -> bool:
        """What was drawn at one pin has reached the net of another pin on the same side (a crystal,
        a capacitor between two pins): that pin is wired to the end of the net's line, along its own
        row and round the end."""
        net = p2.net
        if net is None or net.rail is not None or any(l.net is net and not l.tag for l in sub.labels):
            return False
        rows = [w for w in sub.wires if w.net is net and w.y1 == w.y2]
        if not rows:
            return False
        far = lambda w: d[0] * (max(w.x1, w.x2) if d[0] > 0 else min(w.x1, w.x2))      # noqa: E731
        w = max(rows, key=far)
        xe, ye = d[0] * far(w), w.y1
        px, py = s.pin_at(p2)
        if py == ye:
            return False
        away = 1 if py > ye else -1
        for off in (1, 2, 3):
            xt = xe + off * d[0]
            ways = [[(px, py, xt, py), (xt, py, xt, ye), (xt, ye, xe, ye)]]
            for k in range(1, 9):                        # the pin's own row is taken: a row further out
                for c in (1, 2, 3, 4):
                    xc, r = px + c * d[0], py + k * away
                    ways.append([(px, py, xc, py), (xc, py, xc, r), (xc, r, xt, r), (xt, r, xt, ye), (xt, ye, xe, ye)])
            for segs in ways:
                ok = True
                for i, seg in enumerate(segs):
                    t = Group()
                    t.wire(*seg)
                    at = (px, py) if i == 0 else (xe, ye) if i == len(segs) - 1 else None
                    if g.hits(t, 0, 0, at=at):
                        ok = False
                        break
                if ok:
                    for seg in segs:
                        g.wire(*seg, net)
                    return True
        return False

    def cap_row(self, net: Net, caps: list[Part], block: Block) -> Group:
        """Capacitors of one supply in a row: supply symbol, a line, the capacitors hanging from it."""
        g = Group()
        cur = 2                                        # a symbol that hangs below the line: its name clear of the first capacitor
        if not net.rail.up:
            cur = max(2, math.ceil(max(2.6, len(net.rail.value) * CHAR) / 2 + 0.6))
        for c in caps:
            self.placed.discard(c)
            q = next(pp for pp in c.pins if pp.net is net)
            h, _ = self.hanger(q, block)
            b = h.bbox()
            x = math.ceil(cur - b[0])
            h.shift(x, 0)
            g.add(h)
            cur = x + math.ceil(b[2]) + 1
        g.wire(0, 0, cur - 1, 0, net)
        if net.rail.up:
            self.power(g, 0, 0, net)
        else:
            g.wire(0, 0, 0, 1, net)
            self.power(g, 0, 1, net)
        return g

    def is_ic(self, part: Part) -> bool:
        return part.prefix in NO_MIRROR or len(part.pins) > 6

    def connector_faces_left(self, part: Part) -> bool:
        """A connector that is driven from the sheet (an output) is drawn on the right, pins to the left."""
        exits = [p.exit(0, "") for p in part.pins if p.net is not None and p.net.rail is None]
        if not exits or any(e != R for e in exits):
            return False
        # pins on the right by default: keep (input on the left) unless the nets come from an output pin
        for p in part.pins:
            if p.net is None or p.net.rail is not None:
                continue
            for q in p.net.pins:
                if q.part is not part and q.etype in ("output",) and q.part.block is part.block:
                    return True
        return False

    def rail_runs(self, s: Sym, pins: list[Pin]) -> list[list[Pin]]:
        """Neighbouring pins on the same rail: they share one power symbol (and its decoupling)."""
        runs, run = [], []
        prev = None
        for p in sorted(pins, key=lambda p: s.pin_at(p)):
            pos = s.pin_at(p)
            ok = p.net is not None and p.net.rail is not None
            adj = prev is not None and abs(pos[0] - prev[0]) + abs(pos[1] - prev[1]) <= 2
            if not (ok and run and run[0].net is p.net and adj):
                if len(run) >= 2:
                    runs.append(run)
                run = []
            if ok:
                run.append(p)
            prev = pos
        if len(run) >= 2:
            runs.append(run)
        return runs

    def rail_bus(self, s: Sym, run: list[Pin], d, hang: bool = True, symbol: bool = True) -> Group:
        """The joined pins of a run, relative to its first pin: stubs, the line across them, the
        power symbol. On a left or right side the decoupling hangs on the line's end (``hang``);
        otherwise it goes into a row below the part."""
        net = run[0].net
        g = Group()
        p0 = s.pin_at(run[0])
        pts = [s.pin_at(p) for p in run]
        o = 2
        caps = [c for p in run for c in self.decaps.get(p, []) if c not in self.placed]
        if d[0]:
            ys = [y - p0[1] for _, y in pts]
            for y in ys:
                g.wire(0, y, o * d[0], y, net)
            g.wire(o * d[0], min(ys), o * d[0], max(ys), net)
            tip = (o * d[0], min(ys) if net.rail.up else max(ys))
            if caps and hang:
                cur = 1
                for c in caps:
                    q = next(pp for pp in c.pins if pp.net is net)
                    h, _ = self.hanger(q, s.part.block)
                    b = h.bbox()
                    x = math.ceil(cur + (-b[0] if d[0] > 0 else b[2]))
                    h.shift(tip[0] + d[0] * x, tip[1])
                    g.add(h)
                    cur = x + math.ceil(b[2] if d[0] > 0 else -b[0]) + 1
                g.wire(tip[0], tip[1], tip[0] + d[0] * (cur + 1), tip[1], net)
                self.power(g, tip[0] + d[0] * (cur + 1), tip[1], net)
            else:
                self.bank(s.part, net, caps)
                self.rail(g, tip[0], tip[1], U if net.rail.up else D, net)
        else:
            xs = [x - p0[0] for x, _ in pts]
            for x in xs:
                g.wire(x, 0, x, o * d[1], net)
            g.wire(min(xs), o * d[1], max(xs), o * d[1], net)
            if not symbol:
                return g
            self.bank(s.part, net, caps)
            want = U if net.rail.up else D
            if want != d:
                g.wire(max(xs), o * d[1], max(xs) + 2, o * d[1], net)
                self.power(g, max(xs) + 2, o * d[1], net)
            else:
                self.power(g, self.bus_tee(xs), o * d[1], net)
        return g

    @staticmethod
    def bus_tee(xs: list) -> int:
        """Where the symbol stands on a line that joins pins: near the middle, but not straight
        above a pin that has the line on both sides (four wires in one point read badly)."""
        xs = sorted(xs)
        if len(xs) < 3:
            return xs[0]
        mid = xs[len(xs) // 2]
        return mid - 1 if mid - 1 > xs[len(xs) // 2 - 1] else xs[0]

    def bank(self, part: Part, net: Net, caps: list[Part]) -> None:
        """Decoupling capacitors that are not drawn at a pin: a row below the part."""
        if caps:
            self.banks[part].append((net, caps))
            for c in caps:
                self.placed.add(c)

    # ------------------------------------------------------------------ supplies at pins on top and bottom
    def supply_pin(self, g: Group, s: Sym, p: Pin, px: int, py: int, d, side: int) -> None:
        net = p.net
        caps = [c for c in self.decaps.get(p, []) if c not in self.placed]
        if self.tapped(g, s, net, caps, px, py, d, side):
            return
        self.bank(s.part, net, caps)
        sub = Group()
        if d == U and net.name in self.sheet.flags and self.flag_here(net):
            # a pin on top: the flag sits on it, the symbol beside it (below a part a flag would
            # stand in the pin; it then gets a row of its own)
            self.power(sub, 0, 0, net, flag=True)
            n = self.flag_gap(net)
            sub.wire(0, 0, 0, -1, net)
            sub.wire(0, -1, n, -1, net)
            self.rail(sub, n, -1, U if net.rail.up else D, net)
        else:
            self.rail(sub, 0, 0, d, net)
        self.attach(g, sub, px, py, d, slide=False, net=net)

    def supply_bus(self, g: Group, s: Sym, run: list[Pin], d, side: int) -> None:
        net = run[0].net
        px, py = s.pin_at(run[0])
        caps = [c for p in run for c in self.decaps.get(p, []) if c not in self.placed]
        xs = sorted(s.pin_at(p)[0] for p in run)
        want = U if net.rail.up else D
        if caps and len(caps) <= TAP_MAX and want == d:
            bar = self.rail_bus(s, run, d, symbol=False).shift(px, py)
            g.add(bar)
            for sd in (side, -side):
                if self.tapped(g, s, net, caps, xs[0] if sd < 0 else xs[-1], py + 2 * d[1], d, sd, riser=0):
                    return
            self.bank(s.part, net, caps)
            sub = Group()
            self.power(sub, 0, 0, net)
            g.add(sub.shift(self.bus_tee(xs), py + 2 * d[1]))
            return
        g.add(self.rail_bus(s, run, d).shift(px, py))

    def tapped(self, g: Group, s: Sym, net: Net, caps: list[Part], x: int, y: int, d, side: int, riser: int = 2) -> bool:
        """Decoupling at a supply pin that leaves the part upwards or downwards: a line to the side
        of the pin's wire with the capacitors hanging on it, the supply symbol where the line starts.
        False (and nothing drawn) if there are too many capacitors or no room."""
        want = U if net.rail.up else D
        if not caps or len(caps) > TAP_MAX or want != d:
            return False
        was_flagged = net.name in self.flags_done
        sub = Group()
        y0 = riser * d[1]
        sub.wire(0, 0, 0, y0, net)
        cur, last = 2, 2
        for c in caps:
            q = next(pp for pp in c.pins if pp.net is net)
            h, _ = self.hanger(q, s.part.block)
            b = h.bbox()
            last = math.ceil(cur + (-b[0] if side > 0 else b[2]))
            h.shift(side * last, y0)
            sub.add(h)
            cur = last + math.ceil(b[2] if side > 0 else -b[0]) + 1
        if riser:
            sub.wire(0, y0, side * last, y0, net)
            self.power(sub, 0, y0, net)
        else:                                          # on the end of a line that joins pins: the symbol behind the capacitors
            sub.wire(0, y0, side * (cur + 1), y0, net)
            self.power(sub, side * (cur + 1), y0, net)
        if self.attach(g, sub, x, y, d, slide=False, net=net, force=False):
            return True
        for c in caps:
            self.placed.discard(c)
        if not was_flagged:
            self.flags_done.discard(net.name)
        return False

    # ------------------------------------------------------------------ putting groups together
    def attach(self, g: Group, sub: Group, px: int, py: int, d, slide: bool = True, net: Net | None = None,
               force: bool = True) -> bool:
        """Join ``sub`` (entry at its origin) to the point (px, py) of g, in direction d. False if
        no place was found: the group is then drawn on its own and joined by name."""
        g.fixed_box, sub.fixed_box = None, None
        g.fixed_box, sub.fixed_box = g.bbox(), sub.bbox()      # neither changes while a place is searched
        try:
            best = self._attach_search(g, sub, px, py, d, slide, net)
        finally:
            g.fixed_box = sub.fixed_box = None
        return self._attach_place(g, sub, px, py, d, net, force, best)

    def _attach_search(self, g: Group, sub: Group, px: int, py: int, d, slide: bool, net: Net | None):
        if not sub.rects and not sub.pends:
            return (0, 0, 0, 1)
        if net is None:
            net = sub.wires[0].net if sub.wires else (sub.pends[0].net if sub.pends else None)
        q = perp(d)
        best = None
        slides = [0]
        if slide:
            for k in range(1, 40):
                slides += [k, -k]
        for sl in slides:
            base = 0 if sl == 0 else 2
            for ext in range(base, base + 40):
                dx = px + ext * d[0] + sl * q[0]
                dy = py + ext * d[1] + sl * q[1]
                if not sl and ext:
                    lead = Group()
                    lead.wire(px, py, dx, dy, net)
                    if g.hits(lead, 0, 0, at=(px, py)):
                        break                      # something stands in the way: straight on is closed
                if not g.hits(sub, dx, dy, at=(px, py)):
                    c = 1
                    if sl:
                        for c in range(1, max(2, min(ext, ELBOW_LANES))):      # where the wire turns: the first free place
                            elbow = Group()
                            self._elbow(elbow, px, py, d, ext, sl, net, c)
                            if not (g.hits(elbow, 0, 0, at=(px, py)) or sub.hits(elbow, -dx, -dy, at=(0, 0))):
                                break
                        else:
                            continue
                    cost = ext + 3 * abs(sl) + (4 if sl else 0)
                    if best is None or cost < best[0]:
                        best = (cost, ext, sl, c)
                    break
            if best is not None and abs(sl) * 3 > best[0]:
                break
        return best

    def _attach_place(self, g: Group, sub: Group, px: int, py: int, d, net: Net | None, force: bool, best) -> bool:
        if net is None:
            net = sub.wires[0].net if sub.wires else (sub.pends[0].net if sub.pends else None)
        q = perp(d)
        if best is None:
            if net is None or net.rail is not None:
                if not force:
                    return False
                sub.shift(px, py)
                g.add(sub)
                return True
            self.pend(g, px, py, d, net, ("pin", px, py, id(g)))
            self.pend(sub, 0, 0, neg(d), net, ("detached", id(sub)))
            self.detached.append(sub)
            return False
        _, ext, sl, c = best
        dx = px + ext * d[0] + sl * q[0]
        dy = py + ext * d[1] + sl * q[1]
        if sl:
            self._elbow(g, px, py, d, ext, sl, net, c)
        elif ext:
            g.wire(px, py, dx, dy, net)
        sub.shift(dx, dy)
        g.add(sub)
        return True

    def _elbow(self, g: Group, px, py, d, ext, sl, net, c: int = 1) -> None:
        q = perp(d)
        ax, ay = px + c * d[0], py + c * d[1]
        bx, by = ax + sl * q[0], ay + sl * q[1]
        ex, ey = px + ext * d[0] + sl * q[0], py + ext * d[1] + sl * q[1]
        g.wire(px, py, ax, ay, net)
        g.wire(ax, ay, bx, by, net)
        g.wire(bx, by, ex, ey, net)

    # ------------------------------------------------------------------ a block
    def assign_decaps(self, block: Block) -> None:
        caps = defaultdict(list)
        for p in block.parts:
            n = self.decoupling_of(p)
            if n is not None:
                caps[n].append(p)
        for net, cs in caps.items():
            pins = [q for q in net.pins if q.part.block is block and self.is_hub(q.part) and q.part not in cs]
            pins.sort(key=lambda q: (q.etype != "power_in", q.part.order, q.number))
            if not pins:
                continue
            for i, c in enumerate(sorted(cs, key=lambda c: c.order)):
                self.decaps[pins[i % len(pins)]].append(c)

    def layout_block(self, block: Block) -> list[Group]:
        self.block = block
        self.assign_decaps(block)
        reserved = {c for cs in self.decaps.values() for c in cs}
        trees: list[Group] = []
        hubs = sorted((p for p in block.parts if self.is_hub(p)),
                      key=lambda p: (0 if self.pin_mapped(p) else HUB_ORDER.get(p.prefix, 6), len(p.signal_nets()) == 0, p.order))
        for h in hubs:
            if h in self.placed:
                continue
            t = self.hub(h)
            if t is not None:
                trees.append(t)
        # parts no hub reached: floating networks, drawn from left to right
        rest = [p for p in sorted(block.parts, key=lambda p: p.order) if p not in self.placed and p not in reserved]
        for p in rest:
            if p in self.placed or not p.signal_nets():
                continue
            t = self.loose(p, block)
            if t is not None:
                trees.append(t)
        # supply-only parts: decoupling without an IC in the block, test points on rails, ...
        left = [p for p in sorted(block.parts, key=lambda p: p.order) if p not in self.placed]
        if left:
            trees += self.supply_rows(left, block)
        trees += self.detached
        self.detached = []
        return trees

    def loose(self, part: Part, block: Block) -> Group | None:
        sig = part.signal_nets()
        g = Group()
        if len(sig) == 1 or len(part.pins) == 1:
            net = sig[0]
            if (net, block) in self.owned:
                q = next(p for p in part.pins if p.net is net)
                h, up = self.hanger(q, block)
                top = Group()
                top.wire(-2, 0, 0, 0, net)
                self.pend(top, -2, 0, L, net, q)
                top.add(h)
                return top
            self.owned.add((net, block))
            return self.trunk(net, None, R, block)
        pins = [p for p in part.pins if p.net is not None and p.net.rail is None]
        a = pins[0]
        # start from the end that is nearer to a source: an owned net, or the net with more pins elsewhere
        sub = self.series(a, R, block)
        if sub is None:
            self.placed.add(part)
            s = self.sym(g, part, 0, 0, 0, "", "hub")
            for p in part.pins:
                px, py = s.pin_at(p)
                d = s.pin_exit(p)
                if p.net is None:
                    if p.nc:
                        g.ncs.append(NoConn(px, py))
                elif p.net.rail is not None:
                    self.rail(g, px, py, d, p.net)
                else:
                    self.pend(g, px, py, d, p.net, p)
            return g
        lead = self.pin_group(a, L, block)
        g.add(sub)
        if lead is not None:
            self.attach(g, lead, 0, 0, L, slide=False, net=a.net)
        return g

    def supply_rows(self, parts: list[Part], block: Block) -> list[Group]:
        rows: dict[Net, list[Part]] = defaultdict(list)
        other: list[Part] = []
        for p in parts:
            n = self.decoupling_of(p)
            if n is not None:
                rows[n].append(p)
            else:
                other.append(p)
        out = []
        for net, cs in rows.items():
            g = self.cap_row(net, cs, block)
            if self.flag_here(net):
                n = self.flag_gap(net)
                g.wire(-n, 0, 0, 0, net)
                self.power(g, -n, 0, net, flag=True)
            out.append(g)
        for p in other:
            self.placed.add(p)
            g = Group()
            rot, mir, style = 0, "", "hub"
            conn = [q for q in p.pins if q.net is not None]
            if len(p.pins) == 1 and conn and conn[0].net.rail is not None:
                # one pin on a supply (a test point): the pin points at the supply symbol
                o = self.orient(p, {conn[0]: U if conn[0].net.rail.up else D})
                if o is not None:
                    rot, mir, style = o[0], o[1], "v"
            elif len(p.pins) == 2:
                style = "h" if p.pins[0].exit(0, "")[0] else "v"
            s = self.sym(g, p, 0, 0, rot, mir, style)
            wide = max(len(p.name), len(p.value)) * CHAR / 2      # half the width of the texts above and below the part
            for q in p.pins:
                px, py = s.pin_at(q)
                d = s.pin_exit(q)
                if q.net is None:
                    if q.nc:
                        g.ncs.append(NoConn(px, py))
                elif q.net.rail is not None:
                    if style == "h" and d[0]:           # a part between two supplies (a net tie): symbols clear of its texts
                        n = max(2, math.ceil(wide + max(2.6, len(q.net.rail.value) * CHAR) / 2 + 0.6 - abs(px)))
                        g.wire(px, py, px + n * d[0], py, q.net)
                        self.power(g, px + n * d[0], py, q.net)
                    else:
                        self.rail(g, px, py, d, q.net)
                else:
                    self.pend(g, px, py, d, q.net, q)
            out.append(g)
        return out

    def flag_rows(self) -> list[Group]:
        """Power flags of nets whose trunks did not take them (rails, mostly)."""
        out = []
        for name in sorted(self.sheet.flags - self.flags_done):
            net = self.design.nets.get(name)
            if net is None:
                continue
            self.flags_done.add(name)
            out.append(self.flag_row(net))
        return out

    def flag_row(self, net: Net) -> Group:
        """A power flag on its own: beside the supply symbol of its net, or joined to the net by name."""
        g = Group()
        n = self.flag_gap(net)
        g.wire(0, 0, n, 0, net)
        self.power(g, 0, 0, net, flag=True)
        if net.rail is not None:
            self.rail(g, n, 0, U if net.rail.up else D, net)
        else:
            self.pend(g, n, 0, R, net, ("flag", net.name))
        return g
