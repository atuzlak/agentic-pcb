"""Read-only look-ups in a local JLCPCB/LCSC parts catalogue, for the agents and the reviewer.

The catalogue is the parts database of kicad-jlcpcb-tools (Bouni/kicad-jlcpcb-tools, MIT): one SQLite file
``parts-fts5.db`` with an FTS5 table ``parts`` (trigram tokenizer) and a ``meta`` table with the snapshot date.
It is downloaded by that plugin (about 5 GB); this module never downloads or writes anything, it opens the file
read-only and immutable. Stock and prices are those of the snapshot date, which every output states.

Where the file is found, first match wins: ``--db``, ``$AGENTIC_PCB_PARTS_DB``, ``~/.cache/agentic-pcb/parts-fts5.db``.

    agentic-pcb parts info
    agentic-pcb parts search AP63203
    agentic-pcb parts search "buck 3.3V" --basic --in-stock 100
    agentic-pcb parts show C780769 C6186 --json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path.home() / ".cache" / "agentic-pcb" / "parts-fts5.db"
COLS = ["LCSC Part", "MFR.Part", "Package", "Manufacturer", "Library Type", "Stock", "Price",
        "First Category", "Second Category", "Description", "Datasheet"]
KEYS = ["lcsc", "mfr_part", "package", "manufacturer", "library_type", "stock", "price_tiers",
        "category", "subcategory", "description", "datasheet"]
SCAN_LIMIT = 5000          # matches read before sorting; broad queries are cut here (stated in the output)


class PartsError(Exception):
    pass


def find_db(explicit: str | None = None) -> Path:
    for cand in (explicit, os.environ.get("AGENTIC_PCB_PARTS_DB"), str(DEFAULT_DB)):
        if cand and Path(cand).expanduser().is_file():
            return Path(cand).expanduser()
    raise PartsError("no parts catalogue found: set AGENTIC_PCB_PARTS_DB to the parts-fts5.db of kicad-jlcpcb-tools "
                     f"(or pass --db, or put it at {DEFAULT_DB}). Without it, part stock, price and Basic/Extended "
                     "status cannot be checked; record them as unverified.")


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)


def meta(db: sqlite3.Connection) -> dict:
    try:
        row = db.execute("select partcount, date, last_update from meta").fetchone()
    except sqlite3.Error:
        row = None
    return {"parts": row[0], "date": row[1], "last_update": row[2]} if row else {}


def _row(r) -> dict:
    d = dict(zip(KEYS, r))
    try:
        d["stock"] = int(d["stock"])
    except (TypeError, ValueError):
        pass
    d["unit_price_usd_1"] = _first_price(d.get("price_tiers") or "")
    return d


def _first_price(tiers: str):
    # "1-9:1.346,10-29:1.202,..." -> 1.346
    try:
        return float(tiers.split(",")[0].split(":")[1])
    except (IndexError, ValueError):
        return None


def _fts_query(terms: list[str]) -> tuple[str, list[str]]:
    """FTS5 trigram MATCH needs terms of 3+ characters; shorter ones are filtered with LIKE afterwards."""
    long_ = [t for t in terms if len(t) >= 3]
    short = [t for t in terms if len(t) < 3]
    if not long_:
        raise PartsError("give at least one search term of 3 or more characters")
    return " AND ".join('"' + t.replace('"', '""') + '"' for t in long_), short


def search(db, terms, basic=False, in_stock=0, limit=20, package=None):
    match, short = _fts_query(terms)
    sel = ",".join(f'"{c}"' for c in COLS)
    rows = db.execute(f"select {sel} from parts where parts match ? limit {SCAN_LIMIT + 1}", [match]).fetchall()
    cut = len(rows) > SCAN_LIMIT
    out = []
    for r in rows[:SCAN_LIMIT]:
        d = _row(r)
        text = " ".join(str(d[k]) for k in ("mfr_part", "package", "description")).lower()
        if any(s.lower() not in text for s in short):
            continue
        if basic and d["library_type"] not in ("Basic", "Preferred"):
            continue
        if in_stock and not (isinstance(d["stock"], int) and d["stock"] >= in_stock):
            continue
        if package and package.lower() not in str(d["package"]).lower():
            continue
        out.append(d)
    rank = {"Basic": 0, "Preferred": 1}
    out.sort(key=lambda d: (rank.get(d["library_type"], 2), -(d["stock"] if isinstance(d["stock"], int) else 0)))
    return out[:limit], cut


def show(db, lcsc_ids):
    sel = ",".join(f'"{c}"' for c in COLS)
    found = {}
    for pid in lcsc_ids:
        pid = pid.strip().upper()
        for r in db.execute(f'select {sel} from parts where "LCSC Part" match ?', ['"' + pid + '"']):
            if r[0] == pid:
                found[pid] = _row(r)
    return [found.get(p.strip().upper(), {"lcsc": p.strip().upper(), "missing": True}) for p in lcsc_ids]


def _fmt(d: dict) -> str:
    if d.get("missing"):
        return f"{d['lcsc']}: not in the catalogue snapshot"
    p = d["unit_price_usd_1"]
    return (f"{d['lcsc']:<10} {d['mfr_part'][:28]:<28} {str(d['package'])[:16]:<16} {d['library_type']:<9} "
            f"stock {d['stock']!s:>8}  USD {p if p is not None else '?'} (qty 1)  {d['manufacturer'][:24]}\n"
            f"           {str(d['description'])[:150]}\n           datasheet: {d['datasheet']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agentic-pcb parts", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="path of parts-fts5.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="catalogue path, snapshot date and part count")
    s = sub.add_parser("search", help="full-text search (part number, value, package, description)")
    s.add_argument("terms", nargs="+")
    s.add_argument("--basic", action="store_true", help="only Basic/Preferred parts (no extended-part fee)")
    s.add_argument("--in-stock", type=int, default=0, metavar="N", help="only parts with at least N in stock")
    s.add_argument("--package", help="package must contain this text, e.g. 0402 or SOT-23")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--json", action="store_true")
    w = sub.add_parser("show", help="details of LCSC part numbers (C123456 ...)")
    w.add_argument("lcsc", nargs="+")
    w.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        path = find_db(a.db)
        db = connect(path)
        m = meta(db)
        head = (f"JLCPCB catalogue snapshot {m.get('date', '?')} ({m.get('parts', '?')} parts): stock, prices and "
                "Basic/Extended status as of that date; cite the snapshot date wherever you use them.")
        if a.cmd == "info":
            print(json.dumps({"path": str(path), **m}, indent=1))
            return 0
        if a.cmd == "search":
            rows, cut = search(db, a.terms, a.basic, a.in_stock, a.limit, a.package)
            if a.json:
                print(json.dumps({"snapshot": m, "truncated_scan": cut, "parts": rows}, indent=1, ensure_ascii=False))
                return 0
            print(head)
            if cut:
                print(f"(broad query: only the first {SCAN_LIMIT} matches were ranked; add terms to narrow it)")
            print("\n".join(_fmt(d) for d in rows) if rows else "no match")
            return 0
        rows = show(db, a.lcsc)
        if a.json:
            print(json.dumps({"snapshot": m, "parts": rows}, indent=1, ensure_ascii=False))
        else:
            print(head)
            print("\n".join(_fmt(d) for d in rows))
        return 0
    except (PartsError, sqlite3.Error) as ex:
        print(f"agentic-pcb parts: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
