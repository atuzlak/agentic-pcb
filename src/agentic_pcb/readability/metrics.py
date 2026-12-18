"""Deterministic schematic readability metrics.

Input: the geometric model from ``kicad.schematic`` plus (optionally) KiCad's own netlist.
Output: raw metrics, a 0-100 score with per-category sub-scores, and findings with sheet and
position so that a reviewer (human or agent) can look at the exact spot in the rendered PDF.

The criteria and their reasons are documented in docs/schematic_readability.md. Text extents
are estimated from the font size (KiCad does not store them), so text-overlap counts are
approximate; the thresholds leave room for that.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..kicad.schematic import Box, Schematic, Sheet, Symbol
from . import structure

GRID = 1.27
SUPPLY_RE = re.compile(r"^(\+|-)?\d+V\d*[A-Z]*$|^(\+|-)?V(CC|DD|EE|SS|BUS|IN|BAT|REF)\w*$|^[AD]?GND\w*$", re.I)
GROUND_RE = re.compile(r"GND|^VSS|^0V$", re.I)
HIDDEN_FIELDS = ("Footprint", "Datasheet", "Description")


@dataclass
class Finding:
    sheet: str
    kind: str
    message: str
    x: float | None = None
    y: float | None = None

    def as_dict(self):
        return {"sheet": self.sheet, "kind": self.kind, "message": self.message,
                "at_mm": [round(self.x, 2), round(self.y, 2)] if self.x is not None else None}


@dataclass
class Report:
    metrics: dict = field(default_factory=dict)
    per_sheet: dict = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    score: float = 0.0
    categories: dict = field(default_factory=dict)
    subscores: dict = field(default_factory=dict)


# ------------------------------------------------------------------ small helpers

def on_grid(v: float, grid: float = GRID, tol: float = 0.01) -> bool:
    r = v / grid
    return abs(r - round(r)) * grid <= tol


def key(x: float, y: float) -> tuple[int, int]:
    return (round(x * 100), round(y * 100))


class UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def on_interior(w, x, y, tol=0.005) -> bool:
    """Point strictly inside the segment (not at an end)."""
    if abs(w.x1 - w.x2) < 1e-6:  # vertical
        return abs(x - w.x1) <= tol and min(w.y1, w.y2) + tol < y < max(w.y1, w.y2) - tol
    if abs(w.y1 - w.y2) < 1e-6:  # horizontal
        return abs(y - w.y1) <= tol and min(w.x1, w.x2) + tol < x < max(w.x1, w.x2) - tol
    L = w.length
    if L == 0:
        return False
    t = ((x - w.x1) * (w.x2 - w.x1) + (y - w.y1) * (w.y2 - w.y1)) / L ** 2
    px, py = w.x1 + t * (w.x2 - w.x1), w.y1 + t * (w.y2 - w.y1)
    return 0 < t < 1 and math.hypot(px - x, py - y) <= tol and min(t, 1 - t) * L > tol


def field_box(sym: Symbol, f) -> Box:
    w = max(1, len(f.value)) * f.size * 0.6
    h = f.size
    vertical = int(round(f.angle + sym.rot)) % 180 == 90
    if vertical:
        w, h = h, w
    j = f.justify
    if vertical:
        x0 = f.x - w / 2
        y0 = f.y - h if "left" in j else f.y if "right" in j else f.y - h / 2
    else:
        x0 = f.x if "left" in j else f.x - w if "right" in j else f.x - w / 2
        y0 = f.y - h / 2
    return Box(x0, y0, x0 + w, y0 + h)


def ref_number(ref: str) -> int | None:
    m = re.search(r"(\d+)$", ref)
    return int(m.group(1)) if m else None


def spearman(a: list[float], b: list[float]) -> float:
    n = len(a)
    if n < 3:
        return 1.0
    ra = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: b[i]))}
    d2 = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d2 / (n * (n * n - 1))


# ------------------------------------------------------------------ per-sheet analysis

class SheetNet:
    """Geometric connectivity of one sheet: wires joined at ends and T-points, items attached."""

    def __init__(self, sh: Sheet):
        self.sh = sh
        self.uf = UF()
        self.ends = defaultdict(list)
        self.horiz, self.vert, self.diag = defaultdict(list), defaultdict(list), []
        for i, w in enumerate(sh.wires):
            self.uf.find(("w", i))
            self.ends[key(w.x1, w.y1)].append(i)
            self.ends[key(w.x2, w.y2)].append(i)
            if abs(w.y1 - w.y2) < 1e-6:
                self.horiz[round(w.y1 * 100)].append(i)
            elif abs(w.x1 - w.x2) < 1e-6:
                self.vert[round(w.x1 * 100)].append(i)
            else:
                self.diag.append(i)
        for ids in self.ends.values():
            for i in ids[1:]:
                self.uf.union(("w", ids[0]), ("w", i))
        for i, w in enumerate(sh.wires):       # wire end on another wire's interior (T connection)
            for x, y in ((w.x1, w.y1), (w.x2, w.y2)):
                for j in self.interior(x, y):
                    self.uf.union(("w", i), ("w", j))
        self.items = []                        # (id, kind, x, y, payload)
        for si, s in enumerate(sh.symbols):
            for num, pname, x, y, p in s.pins():
                if not p.hidden:
                    self.items.append((("p", si, num), "power" if s.is_power else "pin", x, y, (s, num, p)))
        for li, l in enumerate(sh.labels):
            self.items.append((("l", li), "label", l.x, l.y, l))
        for ni, (x, y) in enumerate(sh.no_connects):
            self.items.append((("n", ni), "nc", x, y, None))
        for qi, ss in enumerate(sh.sheets):
            for pi, p in enumerate(ss.pins):
                self.items.append((("s", qi, pi), "sheetpin", p.x, p.y, p))
        for ji, (x, y) in enumerate(sh.junctions):
            self.items.append((("j", ji), "junction", x, y, None))
        self.at_point = defaultdict(list)
        for it in self.items:
            self.uf.find(it[0])
            self.at_point[key(it[2], it[3])].append(it[0])
            for j in self.ends.get(key(it[2], it[3]), []) + self.interior(it[2], it[3]):
                self.uf.union(it[0], ("w", j))
        for ids in self.at_point.values():
            for i in ids[1:]:
                self.uf.union(ids[0], i)

    def interior(self, x, y) -> list[int]:
        w = self.sh.wires
        hit = [i for i in self.horiz.get(round(y * 100), []) + self.vert.get(round(x * 100), [])
               if on_interior(w[i], x, y)]
        return hit + [i for i in self.diag if on_interior(w[i], x, y)]

    def groups(self):
        g = defaultdict(list)
        for it in self.items:
            g[self.uf.find(it[0])].append(it)
        return g.values()


def analyse_sheet(sh: Sheet, rep: Report, cfg: dict) -> dict:
    F = rep.findings
    name = sh.name
    m: dict = {}
    real = sh.real_symbols
    power = [s for s in sh.symbols if s.is_power]
    m["symbols"] = len(real)
    m["power_symbols"] = len(power)
    m["wires"] = len(sh.wires)
    m["labels_local"] = sum(l.kind == "local" for l in sh.labels)
    m["labels_global"] = sum(l.kind == "global" for l in sh.labels)
    m["labels_hierarchical"] = sum(l.kind == "hierarchical" for l in sh.labels)
    m["texts"] = len(sh.texts)
    m["sheet_symbols"] = len(sh.sheets)
    m["sheet_pins"] = sum(len(s.pins) for s in sh.sheets)

    # ---- grid
    pts = []
    for s in sh.symbols:
        pts.append(("symbol " + (s.ref or s.lib_id), s.x, s.y))
        for num, pname, x, y, p in s.pins():
            if not p.hidden:
                pts.append((f"pin {s.ref}.{num}", x, y))
    for w in sh.wires:
        pts += [("wire end", w.x1, w.y1), ("wire end", w.x2, w.y2)]
    pts += [("junction", x, y) for x, y in sh.junctions]
    pts += [("no-connect", x, y) for x, y in sh.no_connects]
    pts += [(f"label {l.text}", l.x, l.y) for l in sh.labels]
    for ss in sh.sheets:
        pts += [(f"sheet pin {p.name}", p.x, p.y) for p in ss.pins]
    off = [(n, x, y) for n, x, y in pts if not (on_grid(x) and on_grid(y))]
    m["grid_items"], m["off_grid"] = len(pts), len(off)
    for n, x, y in off[:200]:
        F.append(Finding(name, "off_grid", f"{n} not on the {GRID} mm grid", x, y))

    # ---- wire geometry
    m["zero_length_wires"] = sum(1 for w in sh.wires if w.length < 0.01)
    diag = [w for w in sh.wires if not w.orthogonal]
    m["diagonal_wires"] = len(diag)
    for w in diag:
        F.append(Finding(name, "diagonal_wire", "diagonal wire", w.x1, w.y1))

    # ---- connectivity on this sheet (geometric)
    net = SheetNet(sh)
    cls = Counter()
    per_sym = defaultdict(Counter)            # id(symbol) -> pin classes, for structure metrics (v0.3)
    for g in net.groups():
        syms_in = {id(it[4][0]) for it in g if it[1] == "pin"}
        has = {k: any(it[1] == k for it in g) for k in ("power", "label", "sheetpin", "nc")}
        for it in g:
            if it[1] != "pin":
                continue
            s, num, p = it[4]
            if p.etype in ("no_connect", "unconnected") or has["nc"]:
                c = "nc"
            elif syms_in - {id(s)}:
                c = "wired"
            elif has["power"]:
                c = "power"
            elif has["sheetpin"]:
                c = "sheet"
            elif has["label"]:
                c = "label_only"
            else:
                c = "unconnected"
            cls[c] += 1
            per_sym[id(s)][c] += 1
    m["pins_wired_to_part"] = cls["wired"]
    m["pins_label_only"] = cls["label_only"]
    m["pins_power_symbol"] = cls["power"]
    m["pins_unconnected"] = cls["unconnected"]
    m.update(structure.sheet_structure(sh, per_sym))

    dangling = 0
    for i, w in enumerate(sh.wires):
        for x, y in ((w.x1, w.y1), (w.x2, w.y2)):
            others = [j for j in net.ends.get(key(x, y), []) if j != i] + net.interior(x, y)
            if not others and not net.at_point.get(key(x, y)):
                dangling += 1
                F.append(Finding(name, "dangling_wire_end", "wire end connects to nothing", x, y))
    m["dangling_wire_ends"] = dangling

    # crossings and four-way junctions
    jset = {key(x, y) for x, y in sh.junctions}
    crossings = 0
    H = [w for w in sh.wires if abs(w.y1 - w.y2) < 1e-6 and w.length > 0]
    V = [w for w in sh.wires if abs(w.x1 - w.x2) < 1e-6 and w.length > 0]
    for h in H:
        hx0, hx1 = sorted((h.x1, h.x2))
        for v in V:
            vy0, vy1 = sorted((v.y1, v.y2))
            if hx0 + 0.005 < v.x1 < hx1 - 0.005 and vy0 + 0.005 < h.y1 < vy1 - 0.005 and key(v.x1, h.y1) not in jset:
                crossings += 1
                F.append(Finding(name, "wire_crossing", "wires cross (no junction)", v.x1, h.y1))
    m["wire_crossings"] = crossings
    four = 0
    for k in set(net.ends) | jset:
        x, y = k[0] / 100, k[1] / 100
        arms = len(net.ends.get(k, [])) + 2 * len(net.interior(x, y))
        arms += sum(1 for i in net.at_point.get(k, []) if i[0] in ("p", "s"))
        if arms >= 4:
            four += 1
            F.append(Finding(name, "four_way_junction", "four or more connections meet in one point", x, y))
    m["four_way_junctions"] = four

    # labels: short hops that could be wires, supply names on labels
    by_text = defaultdict(list)
    for l in sh.labels:
        if l.kind == "local":
            by_text[l.text].append(l)
    short = 0
    for t, ls in by_text.items():
        if len(ls) >= 2:
            span = max(math.hypot(a.x - b.x, a.y - b.y) for a in ls for b in ls)
            if span <= cfg.get("short_hop_mm", 25.4):
                short += 1
                F.append(Finding(name, "short_hop_label", f"label '{t}' joins points {span:.1f} mm apart: "
                                 "a wire would show the connection", ls[0].x, ls[0].y))
    m["label_nets_local"] = sum(1 for ls in by_text.values() if len(ls) >= 2)
    m["short_hop_label_nets"] = short
    sup = [l for l in sh.labels if SUPPLY_RE.match(l.text)]
    m["supply_labels"] = len(sup)
    for l in sup[:50]:
        F.append(Finding(name, "supply_label", f"supply '{l.text}' drawn as a label, not a power symbol", l.x, l.y))

    # ---- overlaps
    bodies = [(s, s.body_box()) for s in sh.symbols]
    bodies = [(s, b) for s, b in bodies if b is not None]
    overl = Counter()
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            if bodies[i][1].shrink(0.2).intersection(bodies[j][1].shrink(0.2)) > 0:
                overl["body_body"] += 1
                F.append(Finding(name, "overlap", f"symbols {bodies[i][0].ref} and {bodies[j][0].ref} overlap",
                                 bodies[i][0].x, bodies[i][0].y))
    texts = []                                    # (owner, box, description)
    for s in sh.symbols:
        if s.is_power:
            continue
        for f in s.fields.values():
            if not f.hidden and f.value and f.name not in HIDDEN_FIELDS:
                texts.append((id(s), field_box(s, f), f"{s.ref} {f.name} '{f.value[:20]}'"))
    for l in sh.labels:
        texts.append((("l", id(l)), l.box(), f"label '{l.text}'"))
    for t in sh.texts:
        texts.append((("t", id(t)), t.box(), "text note"))
    for i in range(len(texts)):
        oi, bi, di = texts[i]
        for j in range(i + 1, len(texts)):
            oj, bj, dj = texts[j]
            if oi == oj:
                continue
            inter = bi.intersection(bj)
            if inter > 0.15 * min(bi.area, bj.area) and inter > 0.2:
                overl["text_text"] += 1
                F.append(Finding(name, "overlap", f"{di} overlaps {dj}", bi.x0, bi.y0))
        for s, b in bodies:
            inter = bi.intersection(b.shrink(0.2))
            if id(s) == oi:                       # own field drawn across the symbol body
                small_part = s.lib is not None and len(s.lib.pins) <= 3   # tight body box: stricter test
                if (inter > 0.05 * bi.area and inter > 0.25) if small_part else inter > 0.3 * bi.area:
                    overl["field_own_symbol"] += 1
                    F.append(Finding(name, "overlap", f"{di} is drawn across its own symbol", bi.x0, bi.y0))
            elif inter > 0.15 * bi.area and inter > 0.2:
                overl["text_symbol"] += 1
                F.append(Finding(name, "overlap", f"{di} overlaps symbol {s.ref}", bi.x0, bi.y0))
    for ss in sh.sheets:
        sb = ss.box()
        for oi, bi, di in texts:
            inside = sb.x0 <= bi.x0 and bi.x1 <= sb.x1 and sb.y0 <= bi.y0 and bi.y1 <= sb.y1
            if sb.intersection(bi) > 0.2 and not inside:
                overl["text_sheet"] += 1
                F.append(Finding(name, "overlap", f"{di} overlaps sheet symbol '{ss.name}'", bi.x0, bi.y0))
    m["overlaps"] = sum(overl.values())
    m["overlaps_by_type"] = dict(overl)
    through = 0
    for w in sh.wires:
        for s, b in bodies:
            if b.shrink(0.3).hits_segment(w.x1, w.y1, w.x2, w.y2):
                through += 1
                F.append(Finding(name, "wire_through_symbol", f"wire runs through symbol {s.ref}", w.x1, w.y1))
    m["wires_through_symbols"] = through

    # ---- page frame (KiCad's default frame is inset 10 mm)
    W, Hh = sh.paper
    fx0, fy0, fx1, fy1 = 9.5, 9.5, W - 9.5, Hh - 9.5
    outside = 0
    boxes = [b for _, b in bodies] + [b for _, b, _ in texts] + [ss.box() for ss in sh.sheets]
    boxes += [Box.around([(w.x1, w.y1), (w.x2, w.y2)]) for w in sh.wires]
    for b in boxes:
        if b.x0 < fx0 or b.y0 < fy0 or b.x1 > fx1 or b.y1 > fy1:
            outside += 1
            F.append(Finding(name, "outside_frame", "item outside the drawing frame", b.x0, b.y0))
    m["outside_frame"] = outside

    # ---- orientation
    bad_pwr = 0
    for s in power:
        ok = (s.rot == 0 and not s.mirror) or (s.value.startswith("-") and s.rot == 180 and not s.mirror)
        if not ok:
            bad_pwr += 1
            F.append(Finding(name, "power_orientation",
                             f"power symbol {s.value} rotated {s.rot:g}{' mirrored' if s.mirror else ''}: "
                             "supplies point up, ground points down", s.x, s.y))
    m["power_symbols_misoriented"] = bad_pwr
    ics = [s for s in real if s.prefix in ("U", "IC")]
    not_up = [s for s in ics if s.rot % 180 != 0 or s.mirror == "y"]
    m["ics"], m["ics_not_upright"] = len(ics), len(not_up)
    for s in not_up:
        F.append(Finding(name, "ic_orientation", f"{s.ref} rotated {s.rot:g}{' mirrored' if s.mirror else ''}: "
                         "inputs left, outputs right", s.x, s.y))
    m["odd_rotations"] = sum(1 for s in sh.symbols if s.rot % 90 != 0)

    # ---- fields and text size
    m["values_hidden"] = m["references_hidden"] = 0
    min_txt = cfg.get("min_text_mm", 1.0)
    small = 0
    for s in real:
        v, r = s.fields.get("Value"), s.fields.get("Reference")
        if not v or v.hidden or not v.value:
            m["values_hidden"] += 1
            F.append(Finding(name, "value_hidden", f"{s.ref}: value not visible", s.x, s.y))
        if not r or r.hidden:
            m["references_hidden"] += 1
        small += sum(1 for f in s.fields.values() if not f.hidden and f.size < min_txt)
    small += sum(1 for l in sh.labels if l.size < min_txt) + sum(1 for t in sh.texts if t.size < min_txt)
    m["small_text"] = small

    # ---- title block
    tb = sh.title_block
    m["title_block_complete"] = all(tb.get(k) for k in ("title", "date", "rev"))
    m["title_too_long"] = len(tb.get("title", "")) > cfg.get("max_title_chars", 60)
    if not m["title_block_complete"]:
        F.append(Finding(name, "title_block", "title block incomplete (title, date, rev)"))
    if m["title_too_long"]:
        F.append(Finding(name, "title_block", f"title has {len(tb.get('title', ''))} characters and overflows "
                         "the title block"))
    return m


# ------------------------------------------------------------------ whole design

SUMMED = ("symbols", "power_symbols", "wires", "labels_local", "labels_global", "labels_hierarchical", "texts",
          "sheet_pins", "off_grid", "grid_items", "zero_length_wires", "diagonal_wires", "dangling_wire_ends",
          "wire_crossings", "four_way_junctions", "overlaps", "wires_through_symbols", "outside_frame",
          "pins_wired_to_part", "pins_label_only", "pins_power_symbol", "pins_unconnected", "label_nets_local",
          "short_hop_label_nets", "supply_labels", "power_symbols_misoriented", "ics", "ics_not_upright",
          "odd_rotations", "values_hidden", "references_hidden", "small_text")


def analyse(sch: Schematic, netlist: dict | None = None, cfg: dict | None = None) -> Report:
    cfg = cfg or {}
    rep = Report()
    for sh in sch.sheets:
        rep.per_sheet[sh.name] = analyse_sheet(sh, rep, cfg)
    ps, M = rep.per_sheet, rep.metrics
    M["sheets"] = len(sch.sheets)
    M["hierarchy_depth"] = max((s.depth for s in sch.sheets), default=0)
    for k in SUMMED + structure.STRUCTURE_SUMMED:
        M[k] = sum(v.get(k, 0) for v in ps.values())
    M["max_symbols_per_sheet"] = max((v["symbols"] for v in ps.values()), default=0)
    M["sheets_with_parts"] = sum(1 for v in ps.values() if v["symbols"] > 0)
    M["title_blocks_complete"] = sum(1 for v in ps.values() if v["title_block_complete"])
    M["titles_too_long"] = sum(1 for v in ps.values() if v["title_too_long"])

    # global labels: used on one sheet only (should be local); cross-sheet interfaces hidden from the parent
    gl_sheets = defaultdict(set)
    for sh in sch.sheets:
        for l in sh.labels:
            if l.kind == "global":
                gl_sheets[l.text].add(sh.name)
    M["global_label_names"] = len(gl_sheets)
    M["global_labels_single_sheet"] = sum(1 for v in gl_sheets.values() if len(v) == 1)
    for t, v in gl_sheets.items():
        if len(v) == 1:
            rep.findings.append(Finding(next(iter(v)), "single_sheet_global_label",
                                        f"global label '{t}' is used on one sheet only: a local label is enough"))
    hidden_if = sorted(t for t, v in gl_sheets.items() if len(v) > 1 and not SUPPLY_RE.match(t))
    M["cross_sheet_signals_global"] = len(hidden_if)
    M["cross_sheet_signals_sheet_pins"] = len({p.name for sh in sch.sheets for ss in sh.sheets for p in ss.pins})
    if len(sch.sheets) > 1 and hidden_if:
        rep.findings.append(Finding("/", "hidden_interface",
                                    f"{len(hidden_if)} signals cross sheets through global labels, so the top sheet "
                                    f"does not show them. Examples: {', '.join(hidden_if[:8])}"))

    # annotation
    all_real = [s for s in sch.symbols() if not s.is_virtual]
    M["unannotated"] = sum(1 for s in all_real if not s.ref or s.ref.endswith("?"))
    blocks = {}
    for sh in sch.sheets:
        nums = [n for n in (ref_number(s.ref) for s in sh.real_symbols) if n is not None]
        if nums:
            blocks[sh.name] = {n // 100 for n in nums}
    owners = Counter(b for bs in blocks.values() for b in bs)
    M["sheets_numbered_by_block"] = sum(1 for bs in blocks.values() if len(bs) == 1 and owners[next(iter(bs))] == 1)
    M["sheets_with_numbered_parts"] = len(blocks)
    corr = []
    for sh in sch.sheets:
        groups = defaultdict(list)
        for s in sh.real_symbols:
            n = ref_number(s.ref)
            if n is not None:
                groups[s.prefix].append((n, s.x, s.y))
        for g in groups.values():
            if len(g) >= 3:
                nums = [a[0] for a in g]
                corr.append(max(spearman(nums, [a[1] * 1e4 + a[2] for a in g]),
                                spearman(nums, [a[2] * 1e4 + a[1] for a in g])))
    M["annotation_position_correlation"] = round(sum(corr) / len(corr), 3) if corr else None

    M.update(decoupling(sch, netlist, rep, cfg) if netlist else {"decoupling_caps": None})

    # derived ratios used by the score
    M["off_grid_ratio"] = M["off_grid"] / M["grid_items"] if M["grid_items"] else 0.0
    sig = M["pins_wired_to_part"] + M["pins_label_only"]
    M["wired_ratio"] = M["pins_wired_to_part"] / sig if sig else 1.0
    M["short_hop_ratio"] = M["short_hop_label_nets"] / M["label_nets_local"] if M["label_nets_local"] else 0.0
    M["single_sheet_global_ratio"] = (M["global_labels_single_sheet"] / M["global_label_names"]
                                      if M["global_label_names"] else 0.0)
    cross = M["cross_sheet_signals_global"] + M["cross_sheet_signals_sheet_pins"]
    M["interface_visibility"] = M["cross_sheet_signals_sheet_pins"] / cross if cross else 1.0
    n_s = max(1, M["sheets_with_parts"])
    M["crossings_per_sheet"] = M["wire_crossings"] / n_s
    M["dangling_per_sheet"] = M["dangling_wire_ends"] / n_s
    M["overlaps_per_10_symbols"] = 10 * M["overlaps"] / max(1, M["symbols"])
    M["power_orientation_ok"] = 1 - M["power_symbols_misoriented"] / M["power_symbols"] if M["power_symbols"] else 1.0
    M["ic_upright_ratio"] = 1 - M["ics_not_upright"] / M["ics"] if M["ics"] else 1.0
    M["annotation_by_sheet"] = (M["sheets_numbered_by_block"] / M["sheets_with_numbered_parts"]
                                if M["sheets_with_numbered_parts"] > 1 else 1.0)
    M["values_visible_ratio"] = 1 - M["values_hidden"] / M["symbols"] if M["symbols"] else 1.0
    M["title_block_ratio"] = M["title_blocks_complete"] / M["sheets"] if M["sheets"] else 0.0
    if M.get("decoupling_caps") is not None:
        M["decoupling_near_ratio"] = M["decoupling_near_ic"] / M["decoupling_caps"] if M["decoupling_caps"] else 1.0
    M.update(structure.derived(M))
    score(rep)
    return rep


def _power_nets(sch: Schematic, netlist: dict) -> tuple[set, set]:
    pvals = {s.value for s in sch.symbols() if s.is_power}
    power, ground = set(), set()
    for name in netlist["nets"]:
        base = name.rsplit("/", 1)[-1]
        if base in pvals or SUPPLY_RE.match(base):
            (ground if GROUND_RE.search(base) else power).add(name)
    return power, ground


def decoupling(sch: Schematic, netlist: dict, rep: Report, cfg: dict) -> dict:
    """Capacitors between a supply and ground should be drawn next to the supply pin of their IC."""
    power, ground = _power_nets(sch, netlist)
    pins_of = defaultdict(list)                 # ref -> [(net, pin)]
    for net, nodes in netlist["nets"].items():
        for ref, pin, _ in nodes:
            pins_of[ref].append((net, pin))
    where = defaultdict(list)                   # ref -> [Symbol] (all units)
    for s in sch.symbols():
        if not s.is_virtual:
            where[s.ref].append(s)
    supply_pins = defaultdict(list)             # net -> [(ic ref, pin)]
    for ref, pins in pins_of.items():
        if ref.startswith("U"):
            for net, pin in pins:
                if net in power:
                    supply_pins[net].append((ref, pin))
    near_mm = cfg.get("decoupling_near_mm", 20.32)
    caps = near = other_sheet = 0
    for ref, pins in pins_of.items():
        if not ref.startswith("C") or len(pins) != 2 or ref not in where:
            continue
        nets = {n for n, _ in pins}
        pnet = sorted(n for n in nets if n in power)
        if not (nets & ground and pnet):
            continue
        caps += 1
        cap = where[ref][0]
        best = None
        for iref, pin in supply_pins.get(pnet[0], []):
            for u in where.get(iref, []):
                if u.sheet is not cap.sheet:
                    continue
                for num, _, x, y, p in u.pins():
                    if num == pin:
                        d = math.hypot(x - cap.x, y - cap.y)
                        if best is None or d < best[0]:
                            best = (d, iref)
        if best and best[0] <= near_mm:
            near += 1
        elif best is None:
            other_sheet += 1
            rep.findings.append(Finding(cap.sheet.name, "decoupling_far",
                                        f"{ref} ({pnet[0]}): no IC with that supply pin on the same sheet",
                                        cap.x, cap.y))
        else:
            rep.findings.append(Finding(cap.sheet.name, "decoupling_far",
                                        f"{ref} is {best[0]:.0f} mm from the {pnet[0]} pin of {best[1]}", cap.x, cap.y))
    return {"decoupling_caps": caps, "decoupling_near_ic": near, "decoupling_other_sheet": other_sheet}


# ------------------------------------------------------------------ score

# metric, category, weight, good, bad  (sub-score 1 at good, 0 at bad, linear in between)
SCORING = [
    ("off_grid_ratio", "grid & geometry", 6, 0.0, 0.05),
    ("dangling_per_sheet", "grid & geometry", 3, 0, 2),
    ("diagonal_wires", "grid & geometry", 1, 0, 5),
    ("crossings_per_sheet", "clutter", 6, 0, 4),
    ("four_way_junctions", "clutter", 2, 0, 3),
    ("overlaps_per_10_symbols", "clutter", 10, 0, 2),
    ("wires_through_symbols", "clutter", 3, 0, 5),
    ("outside_frame", "clutter", 3, 0, 3),
    ("wired_ratio", "connections", 12, 0.6, 0.15),
    ("short_hop_ratio", "connections", 4, 0.0, 0.3),
    ("single_sheet_global_ratio", "connections", 3, 0.0, 0.3),
    ("supply_labels", "connections", 2, 0, 5),
    ("interface_visibility", "hierarchy", 9, 1.0, 0.0),
    ("max_symbols_per_sheet", "hierarchy", 4, 40, 80),
    ("power_orientation_ok", "orientation", 5, 1.0, 0.8),
    ("ic_upright_ratio", "orientation", 4, 1.0, 0.6),
    ("annotation_by_sheet", "annotation & fields", 4, 1.0, 0.5),
    ("unannotated", "annotation & fields", 3, 0, 1),
    ("values_visible_ratio", "annotation & fields", 3, 1.0, 0.9),
    ("small_text", "annotation & fields", 1, 0, 10),
    ("decoupling_near_ratio", "placement", 6, 0.9, 0.4),
    ("title_block_ratio", "documentation", 3, 1.0, 0.5),
    ("titles_too_long", "documentation", 3, 0, 1),
]


def subscore(v: float, good: float, bad: float) -> float:
    if good == bad:
        return 1.0 if v == good else 0.0
    return max(0.0, min(1.0, (v - bad) / (good - bad)))


def score(rep: Report) -> None:
    tot_w = got = 0.0
    cats = defaultdict(lambda: [0.0, 0.0])
    for k, cat, w, good, bad in SCORING:
        v = rep.metrics.get(k)
        if v is None:
            continue
        s = subscore(float(v), good, bad)
        rep.subscores[k] = round(s, 3)
        tot_w += w
        got += w * s
        cats[cat][0] += w * s
        cats[cat][1] += w
    rep.score = round(100 * got / tot_w, 1) if tot_w else 0.0
    rep.categories = {c: round(100 * a / b, 1) for c, (a, b) in cats.items()}
