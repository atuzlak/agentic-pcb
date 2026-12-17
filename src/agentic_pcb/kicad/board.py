"""Board facts read from .kicad_pcb (ported from the bass-interface check script)."""
from __future__ import annotations

import math
from pathlib import Path

from .. import sexpr
from ..sexpr import children, first, node_layers


def zone_net(zone) -> str:
    """Net name of a zone, tolerant to KiCad 7-10 syntax differences."""
    nn = first(zone, "net_name")
    if nn and len(nn) > 1:
        return nn[1]
    n = first(zone, "net")
    if n:
        strs = [x for x in n[1:] if isinstance(x, str) and not x.isdigit()]
        if strs:
            return strs[-1]
    return ""


def outline_bbox(tree) -> tuple[float, float] | None:
    xs, ys = [], []

    def walk(n):
        for c in n:
            if isinstance(c, list) and c and c[0] in ("start", "end", "mid", "xy", "center"):
                try:
                    xs.append(float(c[1]))
                    ys.append(float(c[2]))
                except (ValueError, IndexError):
                    pass
            elif isinstance(c, list):
                walk(c)

    for kind in ("gr_line", "gr_rect", "gr_arc", "gr_poly", "gr_circle"):
        for g in children(tree, kind):
            if "Edge.Cuts" in node_layers(g):
                walk(g)
    if not xs:
        return None
    return max(xs) - min(xs), max(ys) - min(ys)


def _ref_value(fp) -> tuple[str, str]:
    ref = val = ""
    for p in children(fp, "property"):
        if len(p) > 2 and p[1] == "Reference":
            ref = p[2]
        if len(p) > 2 and p[1] == "Value":
            val = p[2]
    for t in children(fp, "fp_text"):
        if len(t) > 2 and t[1] == "reference":
            ref = t[2]
        if len(t) > 2 and t[1] == "value":
            val = t[2]
    return ref, val


def board_info(path: Path):
    """(copper layer names, [(zone net, layers)], {layer: track count}, [(ref, layer)], outline (w, h))"""
    tree = sexpr.parse_file(path)
    copper = []
    lay = first(tree, "layers")
    if lay:
        for l in lay[1:]:
            if isinstance(l, list):
                names = [x for x in l if isinstance(x, str) and x.endswith(".Cu")]
                copper += names[:1]
    zones = [(zone_net(z), node_layers(z)) for z in children(tree, "zone")]
    tracks: dict[str, int] = {}
    for kind in ("segment", "arc"):
        for s in children(tree, kind):
            for l in node_layers(s):
                tracks[l] = tracks.get(l, 0) + 1
    fps = []
    for f in children(tree, "footprint"):
        ls = node_layers(f)
        fps.append((_ref_value(f)[0], ls[0] if ls else ""))
    return copper, zones, tracks, fps, outline_bbox(tree)


def footprints_with_pads(path_or_tree):
    """[(ref, value, (x, y, rot), {pad_name: (abs_x, abs_y)})]"""
    tree = sexpr.parse_file(path_or_tree) if isinstance(path_or_tree, (str, Path)) else path_or_tree
    out = []
    for f in children(tree, "footprint"):
        at = first(f, "at")
        if not at:
            continue
        fx, fy = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 and at[3] not in ("unlocked",) else 0.0
        ref, val = _ref_value(f)
        pads = {}
        a = math.radians(rot)
        for pad in children(f, "pad"):
            pat = first(pad, "at")
            if not pat or len(pad) < 2:
                continue
            px, py = float(pat[1]), float(pat[2])
            # board = footprint origin + R(-rot) * pad offset (y axis down)
            pads[str(pad[1])] = (fx + px * math.cos(a) + py * math.sin(a),
                                 fy - px * math.sin(a) + py * math.cos(a))
        out.append((ref, val, (fx, fy, rot), pads))
    return out
