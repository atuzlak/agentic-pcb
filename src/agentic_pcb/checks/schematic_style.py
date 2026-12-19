"""Schematic drawing settings that decide whether a person can read the drawing at all.

pilot-01 (2026-12-19): the agent wrote the .kicad_pro by hand and its Default net class had no
`wire_width`. KiCad then draws every wire at width 0: invisible in the SVG export, a hairline in the PDF.
ERC, DRC and parity all passed, because the connections exist; only the drawing lost them."""
from __future__ import annotations

import json

from . import register


@register("wire_width")
def wire_width(ctx, project: str = "{kicad_project}", min_mil: float = 4,
               name: str = "Schematic: wires and buses have a visible width"):
    pro = ctx.path(project)
    if not pro.is_file():
        ctx.fail(name, f"project file not found: {ctx.fmt(project)}")
        return
    try:
        classes = json.loads(pro.read_text()).get("net_settings", {}).get("classes", [])
    except ValueError as e:
        ctx.fail(name, f"project file is not valid JSON: {e}")
        return
    bad = []
    for c in classes or [{"name": "Default"}]:
        for key in ("wire_width", "bus_width"):
            w = c.get(key)
            if not isinstance(w, (int, float)) or w < min_mil:
                bad.append(f"net class {c.get('name', '?')}: {key} = {w!r} (KiCad default: "
                           f"{6 if key == 'wire_width' else 12} mil)")
    ctx.check(not bad, name, "\n".join(bad) + ("\nwithout it KiCad draws wires at width 0, invisible in exports"
                                               if bad else ""))
