"""Structure metrics for score v0.3 (added 2026-12-18 after rating set 2).

Two things decided the blind ratings beyond "wires vs labels":

1. Small parts (2 or 3 visible pins: resistors, capacitors, diodes, transistors) connected
   only through labels, with no wire to another part, are the real anti-pattern. Labels at
   MCU and connector pins (pin-mapping style) were accepted.
2. Sheets organised into framed, titled functional blocks were rated well even when they use
   many labels.

These metrics are measured only; they do not change score v0.1 or v0.2.
Frames are found from sheet-level graphics: ``rectangle`` items (KiCad 7+), closed
polylines, and rectangles assembled from separate straight line segments (KiCad 6 style).
"""
from __future__ import annotations

from collections import Counter

from .. import sexpr
from ..kicad.schematic import Box, Sheet
from ..sexpr import children, first, floats

TOL = 0.6          # mm, for matching frame corners drawn from separate lines
MIN_SIDE = 10.0    # mm, smaller rectangles are decoration, not blocks


def _segments_and_rects(path) -> tuple[list[tuple[float, float, float, float]], list[Box]]:
    tree = sexpr.parse_file(path)
    segs, rects = [], []
    for n in children(tree, "rectangle"):
        x1, y1 = floats(first(n, "start"), 2)
        x2, y2 = floats(first(n, "end"), 2)
        rects.append(Box(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
    for n in children(tree, "polyline"):
        pts = first(n, "pts")
        xy = [floats(c, 2) for c in children(pts, "xy")] if pts else []
        if len(xy) >= 4 and abs(xy[0][0] - xy[-1][0]) < TOL and abs(xy[0][1] - xy[-1][1]) < TOL:
            xs, ys = [p[0] for p in xy], [p[1] for p in xy]
            rects.append(Box(min(xs), min(ys), max(xs), max(ys)))
        else:
            for (a, b), (c, d) in zip(xy, xy[1:]):
                segs.append((a, b, c, d))
    return segs, rects


def _rects_from_segments(segs) -> list[Box]:
    H = [(min(x1, x2), max(x1, x2), y1) for x1, y1, x2, y2 in segs if abs(y1 - y2) < 1e-6 and abs(x1 - x2) > 1e-6]
    V = [(min(y1, y2), max(y1, y2), x1) for x1, y1, x2, y2 in segs if abs(x1 - x2) < 1e-6 and abs(y1 - y2) > 1e-6]
    out = []
    for i, (ax0, ax1, ay) in enumerate(H):
        for bx0, bx1, by in H[i + 1:]:
            if abs(ax0 - bx0) > TOL or abs(ax1 - bx1) > TOL or abs(ay - by) < MIN_SIDE:
                continue
            top, bot = min(ay, by), max(ay, by)
            left = any(abs(x - ax0) < TOL and y0 < top + TOL and y1 > bot - TOL for y0, y1, x in V)
            right = any(abs(x - ax1) < TOL and y0 < top + TOL and y1 > bot - TOL for y0, y1, x in V)
            if left and right:
                out.append(Box(ax0, top, ax1, bot))
    return out


def frames(sh: Sheet) -> list[Box]:
    try:
        segs, rects = _segments_and_rects(sh.path)
    except Exception:
        return []
    boxes = [b for b in rects + _rects_from_segments(segs) if b.x1 - b.x0 >= MIN_SIDE and b.y1 - b.y0 >= MIN_SIDE]
    uniq = []
    for b in boxes:
        if not any(abs(b.x0 - u.x0) < TOL and abs(b.y0 - u.y0) < TOL and abs(b.x1 - u.x1) < TOL
                   and abs(b.y1 - u.y1) < TOL for u in uniq):
            uniq.append(b)
    return uniq


def _titled(frame: Box, sh: Sheet) -> bool:
    """A text note inside the frame near its top, or just above it, within its width."""
    h = frame.y1 - frame.y0
    for t in sh.texts:
        if not t.text.strip():
            continue
        tb = t.box()
        cx, cy = (tb.x0 + tb.x1) / 2, (tb.y0 + tb.y1) / 2
        if not (frame.x0 - 1 <= cx <= frame.x1 + 1):
            continue
        if frame.y0 - 6 <= cy <= frame.y0 + max(8.0, 0.2 * h):
            return True
    return False


def sheet_structure(sh: Sheet, pin_classes: dict[int, Counter]) -> dict:
    """pin_classes: id(symbol) -> Counter of pin classes from metrics.analyse_sheet."""
    m = Counter()
    for s in sh.real_symbols:
        c = pin_classes.get(id(s), Counter())
        visible = sum(1 for p in s.pins() if not p[4].hidden)
        small = 2 <= visible <= 3
        if small:
            m["small_parts"] += 1
            if c["wired"] == 0 and c["label_only"] > 0:
                m["small_parts_label_only"] += 1
            m["pins_label_only_small"] += c["label_only"]
        else:
            m["pins_label_only_large"] += c["label_only"]
    fr = frames(sh)
    titled = [f for f in fr if _titled(f, sh)]
    m["frames"] = len(fr)
    m["frames_titled"] = len(titled)
    inside = titled_inside = 0
    for s in sh.real_symbols:
        if any(f.contains_point(s.x, s.y) for f in fr):
            inside += 1
            if any(f.contains_point(s.x, s.y) for f in titled):
                titled_inside += 1
    m["parts_in_frames"] = inside
    m["parts_in_titled_frames"] = titled_inside
    return dict(m)


STRUCTURE_SUMMED = ("small_parts", "small_parts_label_only", "pins_label_only_small", "pins_label_only_large",
                    "frames", "frames_titled", "parts_in_frames", "parts_in_titled_frames")


def derived(M: dict) -> dict:
    sym = M.get("symbols", 0) or 0
    sp = M.get("small_parts", 0) or 0
    n_s = max(1, M.get("sheets_with_parts", 1) or 1)
    return {
        "small_label_only_share": M.get("small_parts_label_only", 0) / sp if sp else 0.0,
        "label_only_small_per_sheet": M.get("pins_label_only_small", 0) / n_s,
        "label_only_large_per_sheet": M.get("pins_label_only_large", 0) / n_s,
        "parts_in_frames_ratio": M.get("parts_in_frames", 0) / sym if sym else 0.0,
        "parts_in_titled_frames_ratio": M.get("parts_in_titled_frames", 0) / sym if sym else 0.0,
    }
