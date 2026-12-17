"""ERC with kicad-cli. The JSON report goes to build/; violations are summarised by type."""
from __future__ import annotations

import json
from collections import Counter

from . import register
from ..kicad import cli as kcli


def summarise(report_path) -> str:
    try:
        data = json.loads(report_path.read_text())
    except (OSError, ValueError):
        return ""
    c = Counter()
    for sheet in data.get("sheets", []):
        for v in sheet.get("violations", []):
            c[v.get("type", "?")] += 1
    for v in data.get("violations", []) + data.get("unconnected_items", []) + data.get("schematic_parity", []):
        c[v.get("type", "?")] += 1
    return ", ".join(f"{k} x{n}" for k, n in c.most_common())


@register("erc")
def erc(ctx, schematic: str = "{schematic}", name: str = "ERC: no errors", severity: str = "error"):
    sch = ctx.path(schematic)
    if not sch.is_file():
        ctx.fail(name, f"schematic not found: {ctx.fmt(schematic)}")
        return
    out = ctx.out("erc.json")
    code, text = kcli.erc(sch, out)
    ctx.check(code == 0, name, text.strip()[-1500:] + (f"\n      by type: {summarise(out)}" if code else ""))
