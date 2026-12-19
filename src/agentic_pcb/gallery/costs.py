"""Cost card of a device: what the design cost, how far the device got, what making it costs.

One card per device, the same on its gallery page, in the comparison table and from ``agentic-pcb costs``.
Nothing is estimated here: the design cost is the priced usage of the run's event log (the numbers of
``agentic-pcb summary``), the manufacturing cost is what ``docs/cost_summary.json`` states, an invoice is
what the owner entered, and amounts in different currencies are never added up or converted.

Status ladder, lowest to highest; the card shows the highest step reached:

* **in progress**       a run exists
* **designed**          every design phase passed its gate and review: the phases of the run's profile up to
                        its final review, without the release phase and docs (``general``: architecture,
                        schematic, pcb, firmware; ``general-fine``: requirements, architecture, parts, schematic,
                        simulation, placement, routing, firmware). Phases listed after ``final`` were added after
                        the design (bass-interface: its round-1 phases) and do not count
* **ready to order**    the phases ``release`` (``jlcpcb`` in runs that began before 2026-12-19) and ``final``
                        passed and the order package holds the files the house and assembly mode need (JLCPCB
                        assembly: Gerbers, BOM, CPL and stock check; ``fab.package_files``)
* **ordered**, **built**, **measured**   stated by the owner in the ``gallery:`` block, with a date

A project with a smaller scope (``scope: schematic`` or ``pcb``, scope.py) has a shorter ladder: in progress,
then **schematic done** or **layout done** when every phase of its scope passed (``pcb``: then the owner's
steps). Scope ``release`` keeps the full ladder: it ends with the order package.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path

LADDER = ("in progress", "designed", "ready to order", "ordered", "built", "measured")
OLD_STEP_NAMES = {"production-ready": "ready to order"}   # name used until 2026-12-19


def step_name(step: str) -> str:
    """Current name of a ladder step (entries written before 2026-12-19 say production-ready)."""
    return OLD_STEP_NAMES.get(step, step)
SCOPE_STEP = {"schematic": "schematic done", "pcb": "layout done"}       # last step of a smaller scope
RELEASE_PHASES = ("release", "jlcpcb")                                  # the manufacturing phase, old name second
NOT_DESIGN = (*RELEASE_PHASES, "docs", "final")                         # the rest up to final is design
PACKAGE = (("Gerbers", "gerbers.zip"), ("BOM", "bom.csv"), ("CPL", "cpl.csv"), ("stock check", "stock_check.csv"))
MANUAL = ("ordered", "built", "measured")
DATE_COLUMNS = ("checked_at", "checked", "snapshot", "snapshot_date", "date", "stock_date")


def flag(v) -> dict:
    """A step the owner states: false, true, or the date it was reached (a YAML date or a text)."""
    if isinstance(v, dict):
        return {"reached": bool(v.get("reached", True)), "date": str(v["date"]) if v.get("date") else None}
    if isinstance(v, (dt.datetime, dt.date)):
        return {"reached": True, "date": v.isoformat()[:10]}
    if v is True:
        return {"reached": True, "date": None}
    if v in (None, False, "", 0):
        return {"reached": False, "date": None}
    return {"reached": True, "date": str(v)}


def stock_snapshot(path: Path) -> str | None:
    """Date of the stock data in a stock check file: the newest value of its date column, if it has one."""
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as f:
            rows = list(csv.DictReader(f))
    except OSError:
        return None
    if not rows:
        return None
    col = next((c for c in rows[0] if c and c.strip().lower() in DATE_COLUMNS), None)
    if not col:
        return None
    dates = sorted(m.group(0) for r in rows for m in [re.match(r"\d{4}-\d{2}-\d{2}", str(r.get(col) or ""))] if m)
    return dates[-1] if dates else None


def package(root: Path | None, folder: str = "jlcpcb", need=None) -> dict | None:
    """Which files of the order package exist, and the date of its stock data. ``need``: [(label, file)] that
    the house and assembly mode require (``fab.package_files``); default: JLCPCB assembly."""
    if root is None:
        return None
    files = {label: (root / folder / name).is_file() for label, name in (need or PACKAGE)}
    return {"files": files, "complete": all(files.values()),
            "stock_snapshot": stock_snapshot(root / folder / "stock_check.csv") if files.get("stock check") else None}


def rank(step: str) -> int:
    """Position of a ladder step, for sorting (the last step of a smaller scope ranks with 'designed')."""
    step = step_name(step)
    return LADDER.index(step) if step in LADDER else 1 if step in SCOPE_STEP.values() else 0


def _and(items: list[str]) -> str:
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else "".join(items)


def design_phases(names: list[str]) -> list[str]:
    """The design phases of a run, from its own phase list (the profile's order): every phase before the final
    review except the release phase and docs. Without a final review: every phase except those."""
    upto = names[:names.index("final")] if "final" in names else names
    return [n for n in upto if n not in NOT_DESIGN] or list(names)


def ladder(phases: list[dict], pkg: dict | None, flags: dict, scope: dict | None = None) -> dict:
    """The status ladder of a device from its phases, its order package, the owner's flags and its scope."""
    status = {p["name"]: p["status"] for p in phases}
    level = (scope or {}).get("level", "full")
    if level in SCOPE_STEP:                     # a project that ends before the order package
        names = list(status)
        steps = [{"name": "in progress", "reached": True, "date": None, "rule": "a run exists"},
                 {"name": SCOPE_STEP[level], "reached": bool(names) and all(status[n] == "done" for n in names),
                  "date": None, "rule": f"every phase of the project's scope '{level}' passed its gate and review "
                                        f"({', '.join(names)}); the project does not go further"}]
        for name in (MANUAL if level == "pcb" else ()):
            f = flag(flags.get(name))
            steps.append({"name": name, "reached": f["reached"], "date": f["date"], "rule": "stated by the owner"})
        return {"step": [s["name"] for s in steps if s["reached"]][-1], "steps": steps}
    design = design_phases(list(status))
    designed = bool(design) and all(status[n] == "done" for n in design)
    rel = next((n for n in RELEASE_PHASES if n in status), RELEASE_PHASES[0])
    passed = all(status.get(n) == "done" for n in (rel, "final"))
    ready = passed and bool(pkg and pkg.get("complete"))
    missing = [k for k, v in ((pkg or {}).get("files") or {}).items() if not v]
    labels = list(((pkg or {}).get("files") or {})) or [label for label, _ in PACKAGE]
    steps = [
        {"name": "in progress", "reached": True, "date": None, "rule": "a run exists"},
        {"name": "designed", "reached": designed, "date": None,
         "rule": "every design phase passed its gate and review (" + ", ".join(design) + ")"},
        {"name": "ready to order", "reached": ready, "date": None,
         "rule": f"phases {rel} and final passed; {_and(labels)} are in the order package",
         "detail": ("stock data of " + pkg["stock_snapshot"] if ready and pkg.get("stock_snapshot") else
                    "date of the stock data not recorded" if ready and "stock check" in labels else
                    "" if ready else
                    f"phases {rel} and final have not both passed" if not passed else
                    "missing in the order package: " + ", ".join(missing))},
    ]
    for name in MANUAL:
        f = flag(flags.get(name))
        steps.append({"name": name, "reached": f["reached"], "date": f["date"], "rule": "stated by the owner"})
    step = [s["name"] for s in steps if s["reached"]][-1]
    return {"step": step, "steps": steps}


# ------------------------------------------------------------------ manufacturing cost

def _amount(d: dict, stem: str) -> tuple[float | None, str | None]:
    """(value, currency) of ``<stem>_<currency>`` or of ``<stem>`` with a ``currency`` key."""
    for k, v in d.items():
        if k.startswith(stem + "_") and isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v), k[len(stem) + 1:].upper()
    if isinstance(d.get(stem), (int, float)) and d.get("currency"):
        return float(d[stem]), str(d["currency"]).upper()
    return None, None


def manufacturing(root: Path | None, invoice=None, rel: str = "docs/cost_summary.json") -> dict | None:
    """What making the device costs: the estimate of ``docs/cost_summary.json`` (per unit, total at its
    quantity, its own breakdown and quantity breaks, if it has any) and the invoice the owner entered."""
    out = None
    try:
        d = json.loads((root / rel).read_text(encoding="utf-8")) if root is not None else None
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict):
        per, cur = _amount(d, "per_unit")
        total, cur2 = _amount(d, "total")
        if per is not None or total is not None:
            breaks = []
            for b in d.get("quantity_breaks") or []:
                if isinstance(b, dict) and b.get("units") is not None:
                    bp, _ = _amount({"currency": cur or cur2, **b}, "per_unit")
                    bt, _ = _amount({"currency": cur or cur2, **b}, "total")
                    breaks.append({"units": b["units"], "per_unit": bp, "total": bt})
            out = {"kind": "estimate", "source": rel, "currency": cur or cur2, "units": d.get("units"),
                   "per_unit": per, "total": total,
                   "items": {str(k): float(v) for k, v in (d.get("items") or {}).items()
                             if isinstance(v, (int, float)) and not isinstance(v, bool)},
                   "quantity_breaks": breaks, "invoice": None}
    if isinstance(invoice, dict) and isinstance(invoice.get("total"), (int, float)) and invoice.get("currency"):
        inv = {"total": float(invoice["total"]), "currency": str(invoice["currency"]).upper(),
               "units": invoice.get("units"), "date": flag(invoice.get("date"))["date"],
               "note": str(invoice.get("note") or ""), "source": str(invoice.get("source") or "")}
        out = out or {"kind": None, "source": None, "currency": None, "units": None, "per_unit": None,
                      "total": None, "items": {}, "quantity_breaks": [], "invoice": None}
        out["invoice"] = inv
    return out


# ------------------------------------------------------------------ the card

def attempts(phases: list[dict]) -> tuple[int | None, bool, int]:
    """(attempts over all phases, whether a phase's number is unknown, attempts that failed)."""
    total, unknown, failed, seen = 0, False, 0, False
    for p in phases:
        hist = p.get("history") or []
        failed += sum(1 for h in hist if h.get("result") in ("FAIL", "CHECKS FAIL"))
        if isinstance(p.get("attempts"), int):
            total += p["attempts"]
            seen = seen or p["attempts"] > 0
        elif hist:
            total += len(hist)
            unknown = seen = True
    return (total if seen else None), unknown, failed


def total_to_first_batch(api: dict | None, label: str, mfg: dict | None) -> dict:
    """Design cost plus manufacturing total (the invoice if there is one, else the estimate). Amounts in
    different currencies stay side by side: nothing is converted. A design cost that its source gives as a
    round figure (``approx``) makes the sum a round figure too."""
    api = api or {}
    design = api.get("usd") if isinstance(api.get("usd"), (int, float)) and not isinstance(api.get("usd"), bool) else None
    parts = []
    if design is not None:
        parts.append({"what": label, "amount": design, "currency": "USD"})
    inv = (mfg or {}).get("invoice")
    if inv:
        parts.append({"what": "manufacturing, invoice" + (f" of {inv['date']}" if inv.get("date") else ""),
                      "amount": inv["total"], "currency": inv["currency"]})
    elif mfg and mfg.get("total") is not None:
        parts.append({"what": f"manufacturing, estimate for {mfg.get('units')} units", "amount": mfg["total"],
                      "currency": mfg["currency"]})
    have_mfg = len(parts) > (1 if design is not None else 0)
    complete = design is not None and have_mfg
    cur = {p["currency"] for p in parts}
    one = complete and len(cur) == 1
    approx = bool(api.get("approx"))
    unbilled = design is not None and api.get("billed") is False   # e.g. a subscription: a notional figure is
    one = one and not unbilled                                      # never added to money that was paid
    total = sum(p["amount"] for p in parts) if one else None
    return {"parts": parts, "complete": complete,
            "sum": None if total is None else int(round(total)) if approx else round(float(total), 2),
            "approx": approx and one, "currency": cur.pop() if len(cur) == 1 else None,
            "missing": [w for w, ok in (("design cost", design is not None), ("manufacturing cost", have_mfg)) if not ok],
            "unbilled_design": unbilled,
            "note": "the design cost was not billed (it is the list-price equivalent): shown next to the "
                    "manufacturing cost, not added to it" if complete and unbilled else
                    "different currencies: shown side by side, not converted and not added up"
                    if complete and not one else ""}


def cost_card(entry: dict) -> dict:
    """The cost card of an entry (design cost, status ladder, manufacturing cost, total)."""
    n = entry.get("numbers") or {}
    api, t = n.get("api_cost") or {}, n.get("time") or {}
    total, unknown, failed = attempts(entry.get("phases") or [])
    hi = (entry.get("method") or {}).get("human_inputs")
    st = entry.get("status") or {}
    in_progress = st.get("run") not in ("complete",) and entry.get("workflow", {}).get("kind") == "agentic-pcb"
    label = api.get("label") or ("design, API cost" + (" so far" if in_progress else ""))
    return {
        "design": {"api_usd": api.get("usd"), "label": label, "note": api.get("note") or "",
                   "billed": api.get("billed", True) if api else None, "source": api.get("source") or "",
                   "by_role": api.get("by_role") or {}, "by_model": api.get("by_model") or {},
                   "by_phase": api.get("by_phase") or {}, "failed_attempts_usd": api.get("failed_attempts_usd"),
                   "sessions": n.get("sessions"), "attempts": total, "attempts_at_least": unknown,
                   "failed_attempts": failed, "wall_s": t.get("wall_s"), "wall_text": t.get("wall_text"),
                   "active_s": t.get("active_s"), "human_inputs": hi.get("total") if hi else None},
        "status": {"step": (st.get("ladder") or {}).get("step"), "steps": (st.get("ladder") or {}).get("steps") or [],
                   "phases_done": st.get("phases_done"), "phases_total": st.get("phases_total"),
                   "package": st.get("package")},
        "manufacturing": n.get("manufacturing"),
        "total": total_to_first_batch(api, label, n.get("manufacturing")),
    }


def outside_scope(entry: dict) -> bool:
    """The manufacturing cost is not part of this project: its scope has no docs phase (scope.py)."""
    sc = (entry.get("spec") or {}).get("scope") or {}
    full = sc.get("level", "full") == "full" and not sc.get("switches")
    return not full and "docs" not in {p.get("name") for p in entry.get("phases") or []}


# ------------------------------------------------------------------ text form (agentic-pcb costs)

def _amt(x) -> str:
    return f"{x:,}" if isinstance(x, int) else f"{x:,.2f}"


def _usd(x) -> str:
    return "not recorded" if not isinstance(x, (int, float)) else f"USD {_amt(x)}"


def _dur(s) -> str:
    if not isinstance(s, (int, float)):
        return "not recorded"
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.1f} h"


def format_card(entry: dict) -> str:
    c = entry.get("cost_card") or cost_card(entry)
    d, st, m, tot = c["design"], c["status"], c["manufacturing"], c["total"]
    sc = (entry.get("spec") or {}).get("scope_label")
    L = [f"Cost card: {entry.get('title')}  [{entry.get('slug')}]", "",
         f"Status: {st['step']}  ({st['phases_done']} of {st['phases_total']} phases done"
         + (f"; scope: {sc}" if sc and sc != "full" else "") + ")"]
    for s in st["steps"]:
        L.append(f"  [{'x' if s['reached'] else ' '}] {s['name']:17}" + (f" {s['date']}" if s.get("date") else "")
                 + (f"  ({s['detail']})" if s.get("detail") and s["name"] == "ready to order" else ""))
    L += ["", "Design cost", f"  {'API cost' if d.get('billed') is not False else 'Not billed':19} {_usd(d['api_usd'])}"
          + (f"  ({d['label']})" if d.get("billed") is False else "")
          + (f"  ({d['note']})" if d.get("note") else "")]
    if isinstance(d.get("failed_attempts_usd"), (int, float)) and d["failed_attempts"]:
        L.append(f"    in attempts that failed   USD {d['failed_attempts_usd']:,.2f}")
    for name, key in (("by role", "by_role"), ("by model", "by_model"), ("by phase", "by_phase")):
        if d[key]:
            L.append(f"    {name:9} " + ", ".join(f"{k} {v:,.2f}" for k, v in
                                                  sorted(d[key].items(), key=lambda kv: -kv[1])))
    s = d.get("sessions") or {}
    L.append("  Sessions            " + (f"{s['total']}" + (f" ({s['failed']} did not run or ended with an error)"
                                                           if s.get("failed") else "")
                                         if s.get("total") is not None else "not recorded"))
    L.append("  Attempts            " + ("not recorded" if d["attempts"] is None else
                                         ("at least " if d["attempts_at_least"] else "") + f"{d['attempts']}"
                                         f" ({d['failed_attempts']} failed the gate or the review)"))
    L.append(f"  Wall / active time  {d.get('wall_text') or _dur(d['wall_s'])} / {_dur(d['active_s'])}")
    L.append("  Human inputs        " + ("not recorded" if d["human_inputs"] is None else str(d["human_inputs"])))
    L += ["", "Manufacturing cost"]
    if m and m.get("total") is not None or m and m.get("per_unit") is not None:
        cur = m["currency"]
        L.append(f"  per unit            {cur} {m['per_unit']:,.2f}  (estimate, {m['source']})" if m["per_unit"] is not None
                 else "  per unit            not recorded")
        if m["total"] is not None:
            L.append(f"  total, {m['units']} units      {cur} {m['total']:,.2f}")
        for k, v in sorted(m["items"].items(), key=lambda kv: -kv[1]):
            L.append(f"    {v:10,.2f}  {k}")
        for b in m["quantity_breaks"]:
            L.append(f"  at {b['units']} units: " + (f"{cur} {b['per_unit']:,.2f} per unit" if b["per_unit"] is not None else "")
                     + (f", {cur} {b['total']:,.2f} total" if b["total"] is not None else ""))
    elif outside_scope(entry):
        L.append(f"  not in the scope of this project (scope: {(entry.get('spec') or {}).get('scope_label')}): "
                 "no docs phase, no docs/cost_summary.json")
    else:
        L.append("  not yet: docs/cost_summary.json is written in the docs phase")
    if m and m.get("invoice"):
        i = m["invoice"]
        L.append(f"  invoice             {i['currency']} {i['total']:,.2f}" + (f" on {i['date']}" if i.get("date") else "")
                 + (f"  ({i['note']})" if i.get("note") else ""))
    L += ["", "Total to first working batch"]
    line = " + ".join(f"{p['currency']} {_amt(p['amount'])} ({p['what']})" for p in tot["parts"]) or "nothing recorded yet"
    if tot["sum"] is not None:
        line += f" = {'about ' if tot.get('approx') else ''}{tot['currency']} {_amt(tot['sum'])}"
    L.append("  " + line)
    if tot["missing"]:
        L.append("  not known yet: " + ", ".join(tot["missing"]))
    if tot["note"]:
        L.append("  " + tot["note"])
    return "\n".join(L)
