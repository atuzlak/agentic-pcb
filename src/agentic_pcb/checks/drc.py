"""DRC with schematic parity and zone refill (in memory; the board file is not saved)."""
from __future__ import annotations

from . import register
from .erc import summarise
from ..kicad import cli as kcli


@register("drc")
def drc(ctx, pcb: str = "{pcb}", name: str = "DRC: no errors (incl. schematic parity)",
        parity: bool = True, refill: bool = True):
    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    out = ctx.out("drc.json")
    code, text = kcli.drc(board, out, parity=parity, refill=refill)
    ctx.check(code == 0, name, text.strip()[-1500:] + (f"\n      by type: {summarise(out)}" if code else ""))


@register("schematic_parity")
def schematic_parity(ctx, pcb: str = "{pcb}", name: str = "Board and schematic agree (parity at every severity)"):
    """KiCad reports some parity differences only as warnings (e.g. "exclude from BOM" set on a footprint but
    not on its symbol). The next "Update PCB from Schematic" would undo them silently, and a BOM taken from
    the schematic would differ from the board, so any parity entry fails this gate."""
    import json

    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    out = ctx.out("schematic_parity.json")
    kcli.drc(board, out, parity=True, refill=False, severity="all")
    try:
        items = json.loads(out.read_text()).get("schematic_parity", [])
    except (OSError, ValueError):
        ctx.fail(name, "DRC did not write a report")
        return
    lines = []
    for v in items[:15]:
        refs = "; ".join(i.get("description", "") for i in v.get("items", []))[:160]
        lines.append(f"{v.get('severity')} {v.get('type')}: {v.get('description', '')}  [{refs}]")
    if len(items) > 15:
        lines.append(f"... and {len(items) - 15} more")
    ctx.check(not items, name, "\n".join(lines))


# DRC rules that keep footprints from overlapping. KiCad checks them itself; this gate runs them on a copy of
# the project with their severity forced to "error", so a project that lowers or ignores them (or footprints
# without a courtyard) cannot pass by configuration.
FOOTPRINT_RULES = ("courtyards_overlap", "missing_courtyard", "malformed_courtyard")


def forced_drc(ctx, board, rules, outname):
    """Run KiCad's DRC on a copy of the board with `rules` forced to error -> (violations of those rules, notes),
    or None if DRC wrote no report. The project itself is never changed."""
    import json
    import shutil
    import tempfile
    from pathlib import Path

    notes = []
    with tempfile.TemporaryDirectory(prefix="agentic-pcb-drc-") as tmp:
        tmpd = Path(tmp)
        copy = tmpd / board.name
        shutil.copy2(board, copy)
        side = board.with_suffix(".kicad_dru")
        if side.is_file():
            shutil.copy2(side, tmpd / side.name)
        pro_src, pro = board.with_suffix(".kicad_pro"), copy.with_suffix(".kicad_pro")
        try:
            data = json.loads(pro_src.read_text()) if pro_src.is_file() else {}
        except ValueError:
            data = {}
        sev = data.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rule_severities", {})
        lowered = [f"{r}={sev[r]}" for r in rules if sev.get(r, "error") != "error"]
        if lowered:
            notes.append("the project sets " + ", ".join(lowered) + "; checked as errors anyway")
        for r in rules:
            sev[r] = "error"
        pro.write_text(json.dumps(data, indent=2))
        out = ctx.out(outname)
        kcli.drc(copy, out, parity=False, refill=False)
    try:
        report = json.loads(out.read_text())
    except (OSError, ValueError):
        return None
    return [v for v in report.get("violations", []) if v.get("type") in rules], notes


def describe(hits, limit=15):
    lines = []
    for v in hits[:limit]:
        refs = "; ".join(i.get("description", "") for i in v.get("items", []))[:200]
        lines.append(f"{v.get('type')}: {v.get('description', '')}  [{refs}]")
    return lines + ([f"... and {len(hits) - limit} more"] if len(hits) > limit else [])


@register("footprint_overlap")
def footprint_overlap(ctx, pcb: str = "{pcb}", rules: list | None = None,
                      name: str = "Footprints: every part has a courtyard and no courtyards overlap"):
    import re

    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    res = forced_drc(ctx, board, list(rules or FOOTPRINT_RULES), "footprint_overlap.json")
    if res is None:
        ctx.fail(name, "DRC did not write a report")
        return
    hits, notes = res
    exempt = re.findall(r'\(property "Reference" "([^"]+)"[^\n]*\n(?:(?!\(footprint ).)*?allow_missing_courtyard',
                        board.read_text(errors="replace"), flags=re.S)
    if exempt:
        notes.append(f"{len(exempt)} footprint(s) exempt from the courtyard rule: {', '.join(sorted(set(exempt))[:12])}")
    ctx.check(not hits, name, "\n".join(describe(hits) + notes))
