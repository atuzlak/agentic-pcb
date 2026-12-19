"""Order package for any board house (``design.fab`` of the project file, docs/manufacturing_and_scope.md).

fab_package     the files of the package for the house and the assembly mode: a Gerber zip with drill files and
                the outline; a BOM for ``assembly: house | hand``; a position file (CPL) for ``assembly: house``.
                For JLCPCB assembly the profiles use ``jlcpcb_package`` instead: the same file checks plus the
                LCSC numbers, the stock check and the Extended parts.
package_agrees  the package belongs to the board as it is now, for every house: the copper layers, the outline
                and the drill holes in the Gerbers are the board's (and within ``design.board``); the BOM lists
                exactly the parts that KiCad puts in the BOM, on the board and in the schematic; every part in
                the CPL is on the board, on the side the CPL names.

Both only read the package and the KiCad files; the netlist of the schematic goes to ``build/fab/``.
"""
from __future__ import annotations

import math
import re
import zipfile

from . import register
from .jlcpcb import bom_cpl_files, col, expand_designators, gerber_files, read_csv
from .. import sexpr
from ..sexpr import children, first, node_layers

DESIGNATOR = ("Designator", "Designators", "Reference", "References", "Ref", "Refs")
SIDE = ("Layer", "Side")
DRILL = (".drl", ".xln", ".exc", ".txt")


# ------------------------------------------------------------------ the board

def _flags(fp) -> set[str]:
    """Attributes of a footprint: smd, through_hole, board_only, exclude_from_bom, exclude_from_pos_files, dnp
    (KiCad writes them as words of ``(attr ...)``; ``(dnp yes)`` style children are read too)."""
    out = set()
    a = first(fp, "attr")
    if a:
        out |= {x for x in a[1:] if isinstance(x, str)}
    for k in ("dnp", "exclude_from_bom", "exclude_from_pos_files", "board_only"):
        n = first(fp, k)
        if n is not None and (len(n) < 2 or n[1] in ("yes", "true")):
            out.add(k)
    return out


def _ref(fp) -> str:
    for p in children(fp, "property"):
        if len(p) > 2 and p[1] == "Reference":
            return str(p[2])
    for t in children(fp, "fp_text"):
        if len(t) > 2 and t[1] == "reference":
            return str(t[2])
    return ""


def _arc_points(sx, sy, mx, my, ex, ey) -> list[tuple[float, float]]:
    """Start, end and the extreme points of the arc through start, mid and end."""
    d = 2 * (sx * (my - ey) + mx * (ey - sy) + ex * (sy - my))
    if abs(d) < 1e-12:
        return [(sx, sy), (mx, my), (ex, ey)]
    ux = ((sx * sx + sy * sy) * (my - ey) + (mx * mx + my * my) * (ey - sy) + (ex * ex + ey * ey) * (sy - my)) / d
    uy = ((sx * sx + sy * sy) * (ex - mx) + (mx * mx + my * my) * (sx - ex) + (ex * ex + ey * ey) * (mx - sx)) / d
    r = math.hypot(sx - ux, sy - uy)
    a0, am, a1 = (math.atan2(y - uy, x - ux) for x, y in ((sx, sy), (mx, my), (ex, ey)))
    ccw = (am - a0) % (2 * math.pi) < (a1 - a0) % (2 * math.pi)
    return [(sx, sy), (ex, ey)] + [(ux + r * math.cos(t), uy + r * math.sin(t))
                                   for t in _quadrants(a0, a1, ccw)]


def _quadrants(a0: float, a1: float, ccw: bool) -> list[float]:
    """Angles k * 90 degrees that an arc from a0 to a1 passes (counter-clockwise if ``ccw``)."""
    sweep = (a1 - a0) % (2 * math.pi) if ccw else (a0 - a1) % (2 * math.pi)
    if sweep < 1e-9:
        sweep = 2 * math.pi
    out = []
    for k in range(4):
        t = k * math.pi / 2
        off = (t - a0) % (2 * math.pi) if ccw else (a0 - t) % (2 * math.pi)
        if off <= sweep + 1e-9:
            out.append(t)
    return out


def _shape_points(g, xf) -> list[tuple[float, float]]:
    kind = g[0]
    if kind.endswith("_circle"):
        c, e = first(g, "center"), first(g, "end")
        if not (c and e):
            return []
        cx, cy = xf(float(c[1]), float(c[2]))
        ex, ey = xf(float(e[1]), float(e[2]))
        r = math.hypot(ex - cx, ey - cy)
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if kind.endswith("_arc") and first(g, "mid"):
        s, m, e = first(g, "start"), first(g, "mid"), first(g, "end")
        return _arc_points(*xf(float(s[1]), float(s[2])), *xf(float(m[1]), float(m[2])), *xf(float(e[1]), float(e[2])))
    pts = []
    for n in sexpr.walk(g):
        if n and n[0] in ("start", "end", "xy", "mid") and len(n) > 2:
            try:
                pts.append(xf(float(n[1]), float(n[2])))
            except ValueError:
                pass
    return pts


def board_facts(path) -> dict:
    """Copper layers, outline size (w, h) in mm, number of drilled holes, parts {ref: (layer, flags)}."""
    tree = sexpr.parse_file(path)
    copper = []
    lay = first(tree, "layers")
    if lay:
        for l in lay[1:]:
            if isinstance(l, list):
                copper += [x for x in l if isinstance(x, str) and x.endswith(".Cu")][:1]
    pts = []
    for kind in ("gr_line", "gr_rect", "gr_arc", "gr_circle", "gr_poly", "gr_curve"):
        for g in children(tree, kind):
            if "Edge.Cuts" in node_layers(g):
                pts += _shape_points(g, lambda x, y: (x, y))
    holes = len(children(tree, "via"))
    parts = {}
    for fp in children(tree, "footprint"):
        at = first(fp, "at")
        fx, fy = (float(at[1]), float(at[2])) if at else (0.0, 0.0)
        rot = math.radians(float(at[3])) if at and len(at) > 3 and at[3] not in ("unlocked",) else 0.0

        def xf(px, py, fx=fx, fy=fy, a=rot):            # footprint coordinates -> board (as kicad/board.py)
            return fx + px * math.cos(a) + py * math.sin(a), fy - px * math.sin(a) + py * math.cos(a)
        for kind in ("fp_line", "fp_rect", "fp_arc", "fp_circle", "fp_poly", "fp_curve"):
            for g in children(fp, kind):
                if "Edge.Cuts" in node_layers(g):
                    pts += _shape_points(g, xf)
        for pad in children(fp, "pad"):
            if len(pad) > 2 and pad[2] in ("thru_hole", "np_thru_hole") and first(pad, "drill") is not None:
                holes += 1
        ref = _ref(fp)
        if ref and not ref.startswith("#"):
            ls = node_layers(fp)
            parts[ref] = (ls[0] if ls else "", _flags(fp))
    outline = None
    if pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        outline = (max(xs) - min(xs), max(ys) - min(ys))
    return {"copper": copper, "outline": outline, "holes": holes, "parts": parts}


# ------------------------------------------------------------------ the Gerbers and drill files

def _text(z: zipfile.ZipFile, name: str, limit: int | None = None) -> str:
    with z.open(name) as f:
        data = f.read(limit) if limit else f.read()
    return data.decode("ascii", errors="replace")


def copper_files(z: zipfile.ZipFile) -> dict[str, str]:
    """{copper layer: file} from the X2 attributes (%TF.FileFunction,Copper,L<n>,...); KiCad's file names
    (F_Cu, In1_Cu, B_Cu) or Protel extensions (.gtl, .gbl, .g<n>) where a file has no attributes."""
    out = {}
    for n in z.namelist():
        low = n.lower()
        if low.endswith(DRILL + (".gbrjob", "/")):
            continue
        m = re.search(r"TF\.FileFunction,Copper,L(\d+)", _text(z, n, 4096))
        if m:
            out[f"L{m.group(1)}"] = n
            continue
        m = re.search(r"(?:^|[-_./])(f|b|in\d+)[._]cu\b", low)
        if m:
            out[m.group(1)] = n
        elif low.endswith((".gtl", ".gbl")) or re.search(r"\.g\d+$", low):
            out[low.rsplit(".", 1)[1]] = n
    return out


def profile_file(z: zipfile.ZipFile) -> str | None:
    names = [n for n in z.namelist() if not n.lower().endswith(DRILL + (".gbrjob", "/"))]
    for n in names:
        if re.search(r"TF\.FileFunction,Profile", _text(z, n, 4096)):
            return n
    return next((n for n in names if "edge" in n.lower() or n.lower().endswith((".gm1", ".gko", ".gm"))), None)


def gerber_extent(text: str) -> tuple[float, float] | None:
    """(w, h) in mm of everything drawn in a Gerber file (lines, arcs with their extreme points, flashes)."""
    unit, xd, yd, mode = 1.0, 6, 6, 1
    x = y = 0.0
    pts: list[tuple[float, float]] = []
    for stmt in text.replace("\n", "").replace("\r", "").split("*"):
        st = stmt.strip().strip("%")
        if not st:
            continue
        if st.startswith("FS"):
            m = re.search(r"X(\d)(\d)Y(\d)(\d)", st)
            if m:
                xd, yd = int(m.group(2)), int(m.group(4))
            continue
        if st.startswith("MO"):
            unit = 25.4 if st.startswith("MOIN") else 1.0
            continue
        if st.startswith(("G04", "TF", "TA", "TO", "TD", "AD", "AM", "LP", "LM", "LR", "LS", "SR", "AB", "IP")):
            continue
        g = re.match(r"G0?([123])(?!\d)", st)
        if g:
            mode = int(g.group(1))
        c = dict(re.findall(r"([XYIJ])([+-]?\d+)", st))
        d = re.search(r"D0?([123])$", st)
        nx = int(c["X"]) / 10 ** xd * unit if "X" in c else x
        ny = int(c["Y"]) / 10 ** yd * unit if "Y" in c else y
        if d and d.group(1) == "1":
            if mode == 1:
                pts += [(x, y), (nx, ny)]
            else:
                cx = x + (int(c.get("I", 0)) / 10 ** xd * unit)
                cy = y + (int(c.get("J", 0)) / 10 ** yd * unit)
                r = math.hypot(x - cx, y - cy)
                a0, a1 = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
                pts += [(x, y), (nx, ny)] + [(cx + r * math.cos(t), cy + r * math.sin(t))
                                             for t in _quadrants(a0, a1, ccw=mode == 3)]
        elif d and d.group(1) == "3":
            pts.append((nx, ny))
        if "X" in c or "Y" in c:
            x, y = nx, ny
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return max(xs) - min(xs), max(ys) - min(ys)


def drill_hits(z: zipfile.ZipFile) -> tuple[int, list[str]]:
    """(holes in all drill files, the files): one per drill hit, one per routed or G85 slot."""
    files = []
    for f in z.namelist():
        low = f.lower()
        if not low.endswith(DRILL):
            continue
        text = _text(z, f)
        if low.endswith(".txt") and not re.search(r"^(M48|T\d+)", text, re.M):
            continue                                          # a text file that is not an Excellon file
        files.append(f)
    n = 0
    for f in files:
        for line in _text(z, f).splitlines():
            s = line.strip().upper()
            if re.match(r"^(X[+-]?[\d.]+(Y[+-]?[\d.]+)?|Y[+-]?[\d.]+)", s) or re.match(r"^G00[XY]", s):
                n += 1
    return n, files


# ------------------------------------------------------------------ checks

def _bom_refs(rows: list[dict]) -> list[list[str]]:
    return [expand_designators(col(r, *DESIGNATOR)) for r in rows]


def _side(v: str) -> str:
    v = (v or "").strip().lower()
    return "top" if v in ("top", "t", "f", "front", "f.cu") else "bottom" if v in ("bottom", "bot", "b", "back",
                                                                                     "b.cu") else v


@register("fab_package")
def fab_package(ctx, dir: str = "{fab_dir}", house: str = "generic", assembly: str = "house", inner_layers="auto",
                pcb: str = "{pcb}", **_ignored):
    """The files of the order package for ``assembly`` (house | hand | none); the parameters come from
    ``design.fab`` (``from:`` in phases.yaml). The names of the results are those of ``jlcpcb_package``."""
    d = ctx.fmt(dir).rstrip("/")
    if not gerber_files(ctx, d, inner_layers, pcb) or assembly == "none":
        return
    files = bom_cpl_files(ctx, d, cpl=assembly == "house")
    if files is None:
        return
    bom, cpl = files
    refs = _bom_refs(bom)
    ctx.check(len(bom) > 0, "BOM has lines", f"{len(bom)} lines")
    blank = [i + 2 for i, r in enumerate(refs) if not r]
    ctx.check(not blank, "every BOM line names its designators (column Designator)",
              f"lines without a designator: {blank[:15]}" if blank else "")
    if cpl is not None:
        bom_refs = {r for rs in refs for r in rs}
        cpl_refs = {col(r, *DESIGNATOR) for r in cpl}
        ctx.check(bom_refs == cpl_refs, "BOM and CPL designators match",
                  f"only BOM: {sorted(bom_refs - cpl_refs)[:15]} only CPL: {sorted(cpl_refs - bom_refs)[:15]}")


def left_out(ctx, assembly: str, refs: list[str], where: str) -> None:
    """Parts that KiCad puts in the BOM but bom.csv leaves out. With house assembly they may be fitted by hand
    (bass-interface: through-hole parts bought loose), so it is a warning that the order notes must explain;
    with hand assembly bom.csv is the whole list of parts to buy and fit, so it fails."""
    name = f"BOM lists every part that the {where} puts in the BOM"
    if not refs:
        ctx.ok(name)
    elif assembly == "hand":
        ctx.fail(name, f"missing: {refs[:15]}")
    else:
        ctx.warn(f"{len(refs)} part(s) of the {where} are not in the house's BOM: fitted by hand or bought "
                 "separately? order_settings.md must say so", ", ".join(refs[:20]))


@register("package_agrees")
def package_agrees(ctx, dir: str = "{fab_dir}", assembly: str = "house", pcb: str = "{pcb}",
                   schematic: str = "{schematic}", copper_layers=None, max_outline_mm=None,
                   tolerance_mm: float = 0.1, **_ignored):
    """The order package belongs to the board as it is now (see the module text). ``copper_layers`` and
    ``max_outline_mm`` come from ``design.board``; ``assembly`` from ``design.fab``."""
    d = ctx.fmt(dir).rstrip("/")
    board = ctx.path(pcb)
    if not ctx.check(board.is_file(), "board file exists (the package is compared with it)", ctx.fmt(pcb)):
        return
    b = board_facts(board)
    gz = ctx.path(f"{d}/gerbers.zip")
    try:
        z = zipfile.ZipFile(gz)
    except (OSError, zipfile.BadZipFile):
        ctx.fail("Gerbers can be compared with the board", f"{d}/gerbers.zip missing or not a zip")
        z = None
    if z is not None:
        cu = copper_files(z)
        ctx.check(len(cu) == len(b["copper"]), f"Gerbers have the board's {len(b['copper'])} copper layers",
                  f"copper layers in the Gerbers: {', '.join(sorted(cu.values())) or 'none'}")
        if copper_layers is not None:
            allowed = [int(n) for n in (copper_layers if isinstance(copper_layers, (list, tuple)) else [copper_layers])]
            ctx.check(len(cu) in allowed, f"Gerber copper layers: one of {', '.join(map(str, allowed))} "
                      "(design.board)", f"found {len(cu)}")
        prof = profile_file(z)
        ext = gerber_extent(_text(z, prof)) if prof else None
        if ctx.check(ext is not None, "Gerbers have the board outline (profile layer)", prof or "no outline file"):
            bo = b["outline"]
            ctx.check(bo is not None and abs(ext[0] - bo[0]) <= tolerance_mm and abs(ext[1] - bo[1]) <= tolerance_mm,
                      "Gerber outline matches the board outline",
                      f"Gerbers {ext[0]:.2f} x {ext[1]:.2f} mm, board "
                      + (f"{bo[0]:.2f} x {bo[1]:.2f} mm" if bo else "without an Edge.Cuts outline"))
            if max_outline_mm:
                w, h = max_outline_mm
                ctx.check(ext[0] <= w + 0.01 and ext[1] <= h + 0.01, f"Gerber outline <= {w:g} x {h:g} mm "
                          "(design.board)", f"{ext[0]:.1f} x {ext[1]:.1f} mm")
        hits, drills = drill_hits(z)
        ctx.check(bool(drills) and hits == b["holes"], f"drill files have the board's {b['holes']} holes",
                  f"{hits} in {', '.join(drills) or 'no drill file'}")
    if assembly not in ("house", "hand"):
        return
    need = ["bom.csv"] + (["cpl.csv"] if assembly == "house" else [])
    missing = [f for f in need if not ctx.path(f"{d}/{f}").is_file()]
    if missing:                    # the package check names the missing file; here only: nothing was compared
        ctx.fail("BOM and CPL can be compared with the board and the schematic", f"missing in {d}/: {missing}")
        return
    bom = read_csv(ctx.path(f"{d}/bom.csv"))
    cpl = read_csv(ctx.path(f"{d}/cpl.csv")) if assembly == "house" else None
    bom_refs = {r for rs in _bom_refs(bom) for r in rs}
    parts = b["parts"]
    in_bom = {r for r, (_, f) in parts.items() if not f & {"board_only", "exclude_from_bom", "dnp"}}
    held = sorted(r for r in bom_refs & set(parts) if r not in in_bom)
    ctx.check(bom_refs <= in_bom, "every part in the BOM is on the board, and not DNP or excluded from the BOM there",
              f"not on the board: {sorted(bom_refs - set(parts))[:15]}" + (f"; marked DNP or excluded from the BOM on "
                                                                         f"the board: {held[:15]}" if held else ""))
    left_out(ctx, assembly, sorted(in_bom - bom_refs), "board")
    sch = ctx.path(schematic)
    if ctx.check(sch.is_file(), "schematic file exists (the BOM is compared with it)", ctx.fmt(schematic)):
        from ..kicad import netlist
        out = ctx.out("fab", "netlist.xml")
        code, msg = netlist.export_xml(sch, out)
        if ctx.check(code == 0, "netlist of the schematic exported (kicad-cli)", msg[-300:] if code else ""):
            comps = netlist.read_xml(out).components
            want = {r for r, c in comps.items() if not set(c.flags) & {"dnp", "exclude_from_bom", "exclude_from_board"}}
            held = sorted(r for r in bom_refs & set(comps) if r not in want)
            ctx.check(bom_refs <= want, "every part in the BOM is in the schematic, and not DNP or excluded from the "
                      "BOM there", f"not in the schematic: {sorted(bom_refs - set(comps))[:15]}"
                      + (f"; marked DNP or excluded there: {held[:15]}" if held else ""))
            left_out(ctx, assembly, sorted(want - bom_refs), "schematic")
    if cpl is not None:
        bad = []
        for r in cpl:
            ref, side = col(r, *DESIGNATOR), _side(col(r, *SIDE))
            if ref not in parts:
                bad.append(f"{ref}: not on the board")
            elif side and side != ("bottom" if parts[ref][0] == "B.Cu" else "top"):
                bad.append(f"{ref}: {side} in the CPL, {parts[ref][0]} on the board")
        ctx.check(not bad, "every part in the CPL is on the board, on the side the CPL names", "; ".join(bad[:15]))
