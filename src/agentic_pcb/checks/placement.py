"""Placement phase (profile general-fine): the parts are placed well enough to start routing.

Read from the .kicad_pcb file alone (nothing is routed yet, KiCad is not needed):

* the board outline (Edge.Cuts) is closed;
* every footprint lies inside the outline: all its pads, and its courtyard, except that connectors may overhang
  the edge (a USB receptacle usually does);
* every connector (reference prefix ``J``, configurable) is within ``edge_mm`` of the board edge;
* every decoupling capacitor (prefix ``C``, one pad on ground, the other on a supply net that a pad of an IC
  (prefix ``U``) is on) has that pad within ``decoupling_mm`` of the IC's pad on the same net. Supply nets are
  recognised by name (``+3V3``, ``5V``, ``VCC``, ``VDD``, ``VBUS``, ``VIN``, ...) or by a pad of type power_in or
  power_out; where the board knows the pin types, only power pins count. Distances are between pad centres.

Courtyard overlaps and 3D models have their own gates (``footprint_overlap``, ``models_3d``)."""
from __future__ import annotations

import math
import re

from . import register
from .. import sexpr

SUPPLY = re.compile(r"(?:^|[^a-z0-9])(?:[+-]?\d+v\d*|[ad]?v(?:cc|dd|ee|bus|in|bat|sys|out|reg|io|core|dda|ddio|ref|sup|[+-])"
                    r"\w*|pwr\w*|supply\w*)(?:$|[^a-z0-9])", re.I)
POWER_TYPES = ("power_in", "power_out")
OUTLINE = ("gr_line", "gr_rect", "gr_poly", "gr_arc", "gr_circle")
CRTYD = ("F.CrtYd", "B.CrtYd")


def is_gnd(net: str) -> bool:
    last = net.rsplit("/", 1)[-1].upper()
    return last in ("GND", "AGND", "DGND", "PGND", "GNDA", "GNDD", "GNDPWR", "VSS") or last.endswith("GND")


def is_supply(net: str) -> bool:
    return bool(net) and not is_gnd(net) and bool(SUPPLY.search(net.rsplit("/", 1)[-1]))


def _xy(n) -> tuple[float, float] | None:
    try:
        return float(n[1]), float(n[2])
    except (TypeError, ValueError, IndexError):
        return None


def arc_points(s, m, e, n: int = 24) -> list[tuple[float, float]]:
    """Points along the arc from s through m to e."""
    (x1, y1), (x2, y2), (x3, y3) = s, m, e
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [s, e]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, a2, a3 = (math.atan2(y - uy, x - ux) for x, y in (s, m, e))
    span = (a3 - a1) % (2 * math.pi)
    if (a2 - a1) % (2 * math.pi) <= span:
        sweep = span
    else:
        sweep = -(2 * math.pi - span)
    pts = [(ux + r * math.cos(a1 + sweep * i / n), uy + r * math.sin(a1 + sweep * i / n)) for i in range(n + 1)]
    pts[0], pts[-1] = s, e
    return pts


def _shape_points(g) -> list[list[tuple[float, float]]]:
    """Polylines of one graphic item (line, rect, polygon, arc, circle), in its own coordinates."""
    kind = g[0]
    get = {k: _xy(sexpr.first(g, k)) for k in ("start", "end", "mid", "center")}
    if kind.endswith("_line") and get["start"] and get["end"]:
        return [[get["start"], get["end"]]]
    if kind.endswith("_rect") and get["start"] and get["end"]:
        (x1, y1), (x2, y2) = get["start"], get["end"]
        return [[(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]]
    if kind.endswith("_poly"):
        pts = [p for p in (_xy(x) for x in sexpr.children(sexpr.first(g, "pts") or [], "xy")) if p]
        return [pts + pts[:1]] if len(pts) > 2 else []
    if kind.endswith("_arc") and get["start"] and get["end"]:
        if get["mid"]:
            return [arc_points(get["start"], get["mid"], get["end"])]
        ang = sexpr.first(g, "angle")                          # KiCad 6: start = centre, end = start point
        if ang:
            (cx, cy), (sx, sy), a = get["start"], get["end"], math.radians(float(ang[1]))
            r, a0 = math.hypot(sx - cx, sy - cy), math.atan2(sy - cy, sx - cx)
            return [[(cx + r * math.cos(a0 + a * i / 24), cy + r * math.sin(a0 + a * i / 24)) for i in range(25)]]
    if kind.endswith("_circle") and get["center"] and get["end"]:
        (cx, cy), (ex, ey) = get["center"], get["end"]
        r = math.hypot(ex - cx, ey - cy)
        return [[(cx + r * math.cos(2 * math.pi * i / 48), cy + r * math.sin(2 * math.pi * i / 48)) for i in range(49)]]
    return []


def outline_segments(tree) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segs = []
    for kind in OUTLINE:
        for g in sexpr.children(tree, kind):
            if "Edge.Cuts" in sexpr.node_layers(g):
                for line in _shape_points(g):
                    segs += list(zip(line, line[1:]))
    return segs


def open_ends(segs, tol: float = 1e-3) -> list[tuple[float, float]]:
    """End points of the outline that only one segment reaches (a closed outline has none)."""
    count: dict = {}
    for a, b in segs:
        for p in (a, b):
            k = (round(p[0] / tol), round(p[1] / tol))
            count[k] = count.get(k, 0) + 1
    return [(k[0] * tol, k[1] * tol) for k, c in count.items() if c % 2]


def inside(pt, segs) -> bool:
    x, y = pt
    c = False
    for (x1, y1), (x2, y2) in segs:
        if (y1 > y) != (y2 > y):
            if x1 + (y - y1) * (x2 - x1) / (y2 - y1) > x:
                c = not c
    return c


def dist_to_outline(pt, segs) -> float:
    best = math.inf
    px, py = pt
    for (x1, y1), (x2, y2) in segs:
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L))
        best = min(best, math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))
    return best


def _net(node) -> str:
    n = sexpr.first(node, "net")
    if not n:
        return ""
    strs = [x for x in n[1:] if isinstance(x, str) and not x.isdigit()]
    return strs[-1] if strs else ""


def footprints(tree) -> list[dict]:
    """[{ref, layer, pads: [{name, xy, net, type}], courtyard: [xy]}] in board coordinates."""
    out = []
    for f in sexpr.children(tree, "footprint"):
        at = sexpr.first(f, "at")
        if not at:
            continue
        fx, fy, rot = sexpr.floats(at, 3)
        a = math.radians(rot)

        def board(p, fx=fx, fy=fy, a=a):
            return (fx + p[0] * math.cos(a) + p[1] * math.sin(a), fy - p[0] * math.sin(a) + p[1] * math.cos(a))
        ref = ""
        for p in sexpr.children(f, "property"):
            if len(p) > 2 and p[1] == "Reference":
                ref = p[2]
        for t in sexpr.children(f, "fp_text"):
            if len(t) > 2 and t[1] == "reference":
                ref = t[2]
        pads = []
        for pad in sexpr.children(f, "pad"):
            pat = _xy(sexpr.first(pad, "at"))
            if pat is None:
                continue
            pads.append({"name": str(pad[1]) if len(pad) > 1 else "", "xy": board(pat), "net": _net(pad),
                         "type": sexpr.value(pad, "pintype", "")})
        crt = []
        for kind in ("fp_line", "fp_rect", "fp_poly", "fp_arc", "fp_circle"):
            for g in sexpr.children(f, kind):
                if any(l in CRTYD for l in sexpr.node_layers(g)):
                    for line in _shape_points(g):
                        crt += [board(p) for p in line]
        layers = sexpr.node_layers(f)
        out.append({"ref": ref or "?", "layer": layers[0] if layers else "", "pads": pads, "courtyard": crt,
                    "xy": (fx, fy)})
    return out


def _prefix(ref: str) -> str:
    m = re.match(r"([A-Za-z]+)", ref or "")
    return m.group(1).upper() if m else ""


@register("placement")
def placement(ctx, pcb: str = "{pcb}", connector_prefixes=("J",), edge_mm: float = 3.0, ic_prefixes=("U",),
              cap_prefixes=("C",), decoupling_mm: float = 4.0, exempt=(), tolerance_mm: float = 0.05):
    board = ctx.path(pcb)
    if not ctx.check(board.is_file(), "PCB file exists", ctx.fmt(pcb)):
        return
    tree = sexpr.parse_file(board)
    segs = outline_segments(tree)
    ends = open_ends(segs) if segs else []
    if not ctx.check(bool(segs) and not ends, "board outline (Edge.Cuts) is closed",
                     "no outline on Edge.Cuts" if not segs else
                     "open at " + ", ".join(f"({x:.2f}, {y:.2f})" for x, y in ends[:6]) if ends else ""):
        return
    fps = footprints(tree)
    conn = {p.upper() for p in connector_prefixes}
    skip = set(exempt or ())

    def on_board(p) -> bool:
        return inside(p, segs) or dist_to_outline(p, segs) <= tolerance_mm

    outside = []
    for f in fps:
        if f["ref"] in skip or not (f["pads"] or f["courtyard"]):
            continue
        pads_out = [p["name"] for p in f["pads"] if not inside(p["xy"], segs)]
        crt_out = (not any(_prefix(f["ref"]) == c for c in conn)
                   and any(not on_board(p) for p in f["courtyard"]))
        if pads_out or crt_out:
            outside.append(f"{f['ref']} at ({f['xy'][0]:.2f}, {f['xy'][1]:.2f}): "
                           + (f"pads {', '.join(pads_out[:4])} outside" if pads_out else "courtyard crosses the edge"))
    ctx.check(not outside, "every footprint lies inside the board outline (connectors may overhang the edge)",
              "; ".join(outside[:12]) + (f"; ... and {len(outside) - 12} more" if len(outside) > 12 else ""))

    far = []
    connectors = [f for f in fps if _prefix(f["ref"]) in conn and f["ref"] not in skip]
    for f in connectors:
        pts = [p["xy"] for p in f["pads"]] + f["courtyard"]
        if not pts:
            continue
        d = min(0.0 if not inside(p, segs) else dist_to_outline(p, segs) for p in pts)
        if d > edge_mm:
            far.append(f"{f['ref']} {d:.2f} mm")
    ctx.check(not far, f"connectors ({', '.join(sorted(conn))}) within {edge_mm:g} mm of the board edge",
              "; ".join(far) if far else f"{len(connectors)} connector(s)")

    ics = [f for f in fps if _prefix(f["ref"]) in {p.upper() for p in ic_prefixes}]
    caps = [f for f in fps if _prefix(f["ref"]) in {p.upper() for p in cap_prefixes} and f["ref"] not in skip]
    typed = {p["net"] for f in ics for p in f["pads"] if p["type"] in POWER_TYPES}
    checked, far_caps = 0, []
    for c in caps:
        nets = {p["net"] for p in c["pads"] if p["net"]}
        if len(c["pads"]) != 2 or len(nets) != 2 or not any(is_gnd(n) for n in nets):
            continue
        supply = next(n for n in nets if not is_gnd(n))
        if not (is_supply(supply) or supply in typed):
            continue
        cands = []
        for ic in ics:
            on = [p for p in ic["pads"] if p["net"] == supply]
            power = [p for p in on if p["type"] in POWER_TYPES]
            cands += [(ic["ref"], p) for p in (power or on)]
        if not cands:
            continue                      # a capacitor on a supply that no IC is on (e.g. a bulk output capacitor)
        checked += 1
        cpad = next(p for p in c["pads"] if p["net"] == supply)
        d, ref, pin = min((math.dist(cpad["xy"], p["xy"]), r, p["name"]) for r, p in cands)
        if d > decoupling_mm:
            far_caps.append(f"{c['ref']} ({supply}) {d:.2f} mm from {ref} pin {pin}")
    ctx.check(not far_caps, f"decoupling capacitors within {decoupling_mm:g} mm of a supply pin of their IC",
              "; ".join(far_caps[:12]) if far_caps else f"{checked} capacitor(s) checked")
