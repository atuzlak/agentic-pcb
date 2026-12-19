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


# DRC rules that keep footprints from overlapping. KiCad checks them itself; this gate runs them on a copy of
# the project with their severity forced to "error", so a project that lowers or ignores them (or footprints
# without a courtyard) cannot pass by configuration.
FOOTPRINT_RULES = ("courtyards_overlap", "missing_courtyard", "malformed_courtyard")


@register("footprint_overlap")
def footprint_overlap(ctx, pcb: str = "{pcb}", rules: list | None = None,
                      name: str = "Footprints: every part has a courtyard and no courtyards overlap"):
    import json
    import re
    import shutil
    import tempfile
    from pathlib import Path

    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    rules = list(rules or FOOTPRINT_RULES)
    notes = []
    with tempfile.TemporaryDirectory(prefix="agentic-pcb-fp-") as tmp:
        tmpd = Path(tmp)
        copy = tmpd / board.name
        shutil.copy2(board, copy)
        for ext in (".kicad_dru",):
            side = board.with_suffix(ext)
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
        out = ctx.out("footprint_overlap.json")
        kcli.drc(copy, out, parity=False, refill=False)
    try:
        report = json.loads(out.read_text())
    except (OSError, ValueError):
        ctx.fail(name, "DRC did not write a report")
        return
    hits = [v for v in report.get("violations", []) if v.get("type") in rules]
    exempt = re.findall(r'\(property "Reference" "([^"]+)"[^\n]*\n(?:(?!\(footprint ).)*?allow_missing_courtyard',
                        board.read_text(errors="replace"), flags=re.S)
    if exempt:
        notes.append(f"{len(exempt)} footprint(s) exempt from the courtyard rule: {', '.join(sorted(set(exempt))[:12])}")
    lines = []
    for v in hits[:15]:
        refs = "; ".join(i.get("description", "") for i in v.get("items", []))[:200]
        lines.append(f"{v.get('type')}: {v.get('description', '')}  [{refs}]")
    detail = "\n".join(lines + ([f"... and {len(hits) - 15} more"] if len(hits) > 15 else []) + notes)
    ctx.check(not hits, name, detail)
