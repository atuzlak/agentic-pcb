"""JLCPCB PCBA order package: Gerber zip, BOM/CPL consistency, LCSC numbers, stock, Extended parts.

The Gerber and BOM/CPL part of it (``gerber_files``, ``bom_cpl_files``) is shared with the generic order
package of every other house (``fab_package.py``); ``jlcpcb_package`` gives the same results, in the same
order, as before the split (tests/test_fab_scope.py holds it to that)."""
from __future__ import annotations

import csv
import re
import zipfile

from . import register


def expand_designators(s: str) -> list[str]:
    return [d.strip() for d in re.split(r"[,\s]+", s) if d.strip()]


def read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def col(row: dict, *names: str) -> str:
    low = [n.lower() for n in names]
    for k, v in row.items():
        if k and k.strip().lower() in low:
            return (v or "").strip()
    return ""


def gerber_files(ctx, d: str, inner_layers=("in1", "in2"), pcb: str = "{pcb}") -> bool:
    """Gerber zip of the package ``d``: exists, is a zip, has the inner layers, a drill file and the outline.
    False only when the board file needed for ``inner_layers: auto`` is missing (the caller stops then)."""
    if inner_layers == "auto":
        from ..kicad.board import board_info
        board = ctx.path(pcb)
        if not ctx.check(board.is_file(), "PCB file exists (inner layers of the Gerbers are taken from it)"):
            return False
        inner_layers = tuple(f"in{i}" for i in range(1, len(board_info(board)[0]) - 1))
    gz = ctx.path(f"{d}/gerbers.zip")
    if ctx.check(gz.is_file(), f"{d}/gerbers.zip exists"):
        try:
            names = zipfile.ZipFile(gz).namelist()
            low = " ".join(names).lower()
            if inner_layers:
                ctx.check(all(l in low for l in inner_layers),
                          f"gerbers contain inner layers {'/'.join(l.capitalize() for l in inner_layers)}")
            ctx.check(any(n.lower().endswith((".drl", ".xln")) for n in names), "gerbers contain drill file")
            ctx.check(any("edge" in n.lower() or n.lower().endswith(".gm1") for n in names),
                      "gerbers contain board outline")
        except zipfile.BadZipFile:
            ctx.fail("gerbers.zip is a valid zip")
    return True


def bom_cpl_files(ctx, d: str, cpl: bool = True):
    """(BOM rows, CPL rows or None) of the package ``d``, or None if a file that is needed is missing."""
    bom_p, cpl_p = ctx.path(f"{d}/bom.csv"), ctx.path(f"{d}/cpl.csv")
    have = ctx.check(bom_p.is_file(), f"{d}/bom.csv exists")
    if cpl:
        have &= ctx.check(cpl_p.is_file(), f"{d}/cpl.csv exists")
    if not have:
        return None
    return read_csv(bom_p), (read_csv(cpl_p) if cpl else None)


@register("jlcpcb_package")
def jlcpcb_package(ctx, dir: str = "jlcpcb", max_extended: int = 15, inner_layers=("in1", "in2"),
                   pcb: str = "{pcb}"):
    """``inner_layers``: names that must appear in the Gerber zip; ``auto`` takes them from the board
    (a 2-layer board has none, a 4-layer board In1 and In2), for profiles that leave the layer count open."""
    d = ctx.fmt(dir).rstrip("/")
    if not gerber_files(ctx, d, inner_layers, pcb):
        return
    files = bom_cpl_files(ctx, d)
    if files is None:
        return
    bom, cpl = files
    gs = set()
    gs_p = ctx.path(f"{d}/global_sourcing.csv")
    if gs_p.is_file():
        for r in read_csv(gs_p):
            gs.update(expand_designators(col(r, "Designator", "Designators")))
    bom_refs, missing_lcsc, lcsc_parts = set(), [], set()
    for r in bom:
        refs = expand_designators(col(r, "Designator"))
        bom_refs.update(refs)
        lcsc = col(r, "LCSC", "LCSC Part #", "JLCPCB Part #", "LCSC Part Number")
        if re.fullmatch(r"C\d+", lcsc):
            lcsc_parts.add(lcsc)
        elif not set(refs) <= gs:
            missing_lcsc.append(",".join(refs))
    ctx.check(len(bom) > 0, "BOM has lines", f"{len(bom)} lines")
    ctx.check(not missing_lcsc, "every BOM line has an LCSC number or is in global_sourcing.csv",
              "; ".join(missing_lcsc[:15]))
    cpl_refs = {col(r, "Designator") for r in cpl}
    ctx.check(bom_refs == cpl_refs, "BOM and CPL designators match",
              f"only BOM: {sorted(bom_refs - cpl_refs)[:15]} only CPL: {sorted(cpl_refs - bom_refs)[:15]}")
    sc_p = ctx.path(f"{d}/stock_check.csv")
    if ctx.check(sc_p.is_file(), f"{d}/stock_check.csv exists"):
        rows = {col(r, "LCSC"): r for r in read_csv(sc_p)}
        ctx.check(lcsc_parts <= set(rows), "stock check covers every LCSC part",
                  f"missing: {sorted(lcsc_parts - set(rows))[:15]}")
        short = []
        for p, r in rows.items():
            try:
                if float(col(r, "stock") or 0) < float(col(r, "qty_needed") or 1):
                    short.append(p)
            except ValueError:
                short.append(p)
        ctx.check(not short, "all parts in stock in the needed quantity", f"short: {short[:15]}")
        ext = [p for p, r in rows.items()
               if "extended" in col(r, "library_type", "library type", "type").lower()
               and "preferred" not in col(r, "library_type", "library type", "type").lower()]
        ctx.check(len(ext) <= max_extended, f"at most {max_extended} Extended part types",
                  f"{len(ext)} Extended: {ext[:20]}")
