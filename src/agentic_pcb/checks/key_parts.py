"""Parts phase (profile general-fine): the key parts are chosen, exist and can be bought in the build quantity.

The key-parts table (default ``docs/03_key_parts.csv``) lists the parts that decide the design: ICs, regulators,
connectors, inductors, crystals, protection parts, and every part that is Extended at JLCPCB or hard to source.
Columns (case does not matter)::

    Ref, Function, MPN, Manufacturer, Catalogue, Qty, Datasheet, Fitted, Source, Checked

``Catalogue`` is the LCSC number (C123456) when the project's parts come from JLCPCB or LCSC (``design.parts.source``),
the distributor's order number otherwise; ``Qty`` is per board; ``Fitted`` is ``house`` (the board house fits it,
the default with house assembly), ``hand`` or ``none``; ``Source`` and ``Checked`` are the product page and the
date (YYYY-MM-DD) its stock was read, or ``unverified``, for parts that are not looked up in the local catalogue.

The gate, for every row: an MPN, a quantity, a datasheet link (http(s) URL or a file in the project);
* parts source ``jlcpcb`` or ``lcsc``: the LCSC number exists in the local catalogue (``agentic-pcb parts``), its
  MPN is the one in the table, its stock is at least quantity x build quantity (``design.cost.units``) x
  ``stock_margin``; Basic/Extended is taken from the catalogue, not the table; with JLCPCB assembly at most
  ``design.jlcpcb.max_extended`` Extended types are fitted by the house. A part fitted by hand may instead be
  bought elsewhere (``Source`` and ``Checked`` as below). Without the catalogue the gate fails: nothing is verified.
* any other source: ``Source`` is a URL and ``Checked`` a date with ``Stock`` covering the same quantity, or
  ``Checked`` says ``unverified`` (reported as a warning; never invent stock).
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path

from . import register

CATALOGUE_SOURCES = ("jlcpcb", "lcsc")
NAMES = {"ref": ("ref", "refs", "reference", "references", "designator", "designators"),
         "function": ("function", "role", "purpose", "description", "part"),
         "mpn": ("mpn", "manufacturer part", "manufacturer part number", "mfr part", "mfr.part", "part number"),
         "catalogue": ("catalogue", "catalog", "lcsc", "lcsc part", "lcsc part #", "lcsc number", "catalogue number",
                       "order number", "distributor part", "distributor part number", "supplier part"),
         "qty": ("qty", "quantity", "qty per board", "quantity per board", "per board"),
         "datasheet": ("datasheet", "data sheet", "datasheet url"),
         "fitted": ("fitted", "fitted by", "assembly", "fit"),
         "library": ("library", "library type", "class", "basic/extended"),
         "source": ("source", "source url", "url", "product page", "stock source"),
         "checked": ("checked", "checked at", "date", "stock date", "checked on"),
         "stock": ("stock", "stock checked")}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def read_table(path: Path) -> tuple[list[dict], list[str]]:
    """Rows of the key-parts CSV with normalised keys, and the keys whose column is missing."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    header = list(rows[0]) if rows else []
    if not rows:
        with open(path, encoding="utf-8-sig") as f:
            header = next(csv.reader(f), [])
    low = {h: re.sub(r"\s+", " ", str(h or "").strip().lower()) for h in header}
    pick = {}
    for key, names in NAMES.items():
        hit = next((h for h, l in low.items() if l in names and h not in pick.values()), None)
        if hit is not None:
            pick[key] = hit
    out = [{k: str(r.get(h) or "").strip() for k, h in pick.items()} for r in rows
           if any(str(v or "").strip() for v in r.values())]
    return out, [k for k in NAMES if k not in pick]


def _is_url(s: str) -> bool:
    return bool(re.match(r"https?://\S+\.\S+", s or ""))


def _date(s: str):
    try:
        return dt.date.fromisoformat(str(s).strip()[:10])
    except ValueError:
        return None


def _qty(s: str):
    try:
        q = float(str(s).strip())
        return q if q > 0 else None
    except ValueError:
        return None


def _label(r: dict) -> str:
    return r.get("ref") or r.get("function") or r.get("mpn") or "?"


@register("key_parts")
def key_parts(ctx, file: str = "docs/03_key_parts.csv", units: int | None = None, stock_margin: float = 5,
              source: str = "jlcpcb", house: str = "jlcpcb", assembly: str = "house", max_extended: int | None = None,
              db: str | None = None, max_snapshot_age_days: int = 60, **_):
    """``units``, ``source``, ``house``, ``assembly`` and ``max_extended`` come from the project file
    (``from: [design.cost, design.fab, design.parts, design.jlcpcb]`` in phases.yaml)."""
    rel = ctx.fmt(file)
    p = ctx.path(file)
    if not ctx.check(p.is_file(), f"key-parts table {rel} exists"):
        return
    rows, missing_cols = read_table(p)
    need = ["mpn", "catalogue", "qty", "datasheet"] + (["ref"] if "function" in missing_cols else [])
    if source not in CATALOGUE_SOURCES:
        need += ["source", "checked"]
    absent = [k for k in need if k in missing_cols]
    if not ctx.check(not absent and rows, f"{rel}: a table of key parts with the columns Ref or Function, MPN, "
                     "Catalogue, Qty, Datasheet" + ("" if source in CATALOGUE_SOURCES else ", Source, Checked"),
                     (f"missing columns: {', '.join(absent)}" if absent else "no rows" if not rows else
                      f"{len(rows)} key parts")):
        return
    build = int(units or 1)
    if units is None:
        ctx.warn("build quantity not set (design.cost.units): stock checked for 1 unit")
    ctx.check(all(r.get("mpn") for r in rows), f"{rel}: every key part has an MPN",
              ", ".join(_label(r) for r in rows if not r.get("mpn"))[:300])
    bad_qty = [_label(r) for r in rows if _qty(r.get("qty")) is None]
    ctx.check(not bad_qty, f"{rel}: every key part has a quantity per board", ", ".join(bad_qty)[:300])
    no_ds = [_label(r) for r in rows if not (_is_url(r.get("datasheet")) or
                                             (r.get("datasheet") and ctx.path(r["datasheet"]).is_file()))]
    ctx.check(not no_ds, f"{rel}: every key part has a datasheet link (URL or a file in the project)",
              ", ".join(no_ds)[:300])

    def fitted(r: dict) -> str:
        f = (r.get("fitted") or "").strip().lower()
        if f.startswith(("hand", "manual", "self")):
            return "hand"
        if f.startswith(("none", "dnp", "not")):
            return "none"
        return "house" if assembly == "house" else assembly

    in_cat, outside = [], []
    for r in rows:
        num = (r.get("catalogue") or "").strip().upper()
        if source in CATALOGUE_SOURCES and (re.fullmatch(r"C\d+", num) or fitted(r) == "house"):
            in_cat.append(r)
        else:
            outside.append(r)
    # ---- parts looked up in the local JLCPCB/LCSC catalogue
    if in_cat:
        _catalogue_rows(ctx, rel, in_cat, build, stock_margin, fitted, house, assembly, max_extended, db,
                        max_snapshot_age_days)
    # ---- parts whose stock is read on a supplier's page
    if outside:
        bad, unverified, short = [], [], []
        for r in outside:
            chk = (r.get("checked") or "").strip()
            if chk.lower().startswith("unverified"):
                unverified.append(_label(r))
                continue
            if not _is_url(r.get("source")) or _date(chk) is None:
                bad.append(_label(r))
                continue
            q, stock = _qty(r.get("qty")) or 1, _qty((r.get("stock") or "").replace(",", "").replace("'", ""))
            if stock is None or stock < q * build * stock_margin:
                short.append(f"{_label(r)} ({r.get('stock') or 'no stock figure'})")
        ctx.check(not bad, f"{rel}: parts not taken from the catalogue name their product page (Source URL) and the "
                  "date it was read (Checked), or say unverified", ", ".join(bad)[:300])
        ctx.check(not short, f"{rel}: stock on the product page >= qty x {build} units x {stock_margin:g}",
                  "; ".join(short)[:300])
        if unverified:
            ctx.warn("key parts whose stock is unverified", ", ".join(unverified)[:300])


def _catalogue_rows(ctx, rel, rows, build, margin, fitted, house, assembly, max_extended, db, max_age):
    from .. import parts as P
    try:
        path = P.find_db(db)
        con = P.connect(path)
        meta = P.meta(con)
    except Exception as ex:  # noqa: BLE001  no catalogue: nothing can be verified
        ctx.fail("local parts catalogue found (agentic-pcb parts)", str(ex)[:400])
        return
    snap = meta.get("date") or "?"
    nums = [(r.get("catalogue") or "").strip().upper() for r in rows]
    bad_num = [f"{_label(r)} ({n or 'none'})" for r, n in zip(rows, nums) if not re.fullmatch(r"C\d+", n)]
    ctx.check(not bad_num, f"{rel}: every part fitted by the house has an LCSC number (C123456)", ", ".join(bad_num)[:300])
    found = {d["lcsc"]: d for d in P.show(con, [n for n in nums if re.fullmatch(r"C\d+", n)])}
    absent = [f"{_label(r)} ({n})" for r, n in zip(rows, nums) if n in found and found[n].get("missing")]
    ctx.check(not absent, f"{rel}: every LCSC number exists in the catalogue (snapshot {snap})", ", ".join(absent)[:300])
    wrong_mpn, short, cls_diff, ext = [], [], [], []
    for r, n in zip(rows, nums):
        d = found.get(n)
        if not d or d.get("missing"):
            continue
        a, b = _norm(r.get("mpn")), _norm(d.get("mfr_part"))
        if a and b and a not in b and b not in a:
            wrong_mpn.append(f"{_label(r)}: table {r.get('mpn')}, {n} is {d.get('mfr_part')}")
        need = (_qty(r.get("qty")) or 1) * build * margin
        if not isinstance(d.get("stock"), int) or d["stock"] < need:
            short.append(f"{_label(r)} {n}: stock {d.get('stock')} < {need:g}")
        lib = str(d.get("library_type") or "")
        stated = (r.get("library") or "").strip().lower()
        if stated and stated not in lib.lower():
            cls_diff.append(f"{_label(r)} {n}: table {r.get('library')}, catalogue {lib}")
        if lib not in ("Basic", "Preferred") and fitted(r) == "house" and n not in ext:
            ext.append(n)
    ctx.check(not wrong_mpn, f"{rel}: the LCSC number is the part named by the MPN", "; ".join(wrong_mpn)[:400])
    ctx.check(not short, f"{rel}: catalogue stock >= qty x {build} units x {margin:g} (snapshot {snap})",
              "; ".join(short)[:400])
    ctx.check(not cls_diff, f"{rel}: Basic/Extended as stated matches the catalogue", "; ".join(cls_diff)[:400])
    if house == "jlcpcb" and assembly == "house" and max_extended is not None:
        ctx.check(len(ext) <= int(max_extended), f"{rel}: at most {max_extended} Extended part types fitted by JLCPCB "
                  f"(catalogue snapshot {snap})", f"{len(ext)} Extended: {', '.join(ext)}")
    d = _date(snap)
    if d and max_age and (dt.date.today() - d).days > max_age:
        ctx.warn(f"parts catalogue snapshot {snap} is older than {max_age} days", "stock and prices may have changed")
