"""kicad-splitplane report: first line EXIT_CODE: 0 means the tool finished without warnings."""
from __future__ import annotations

import re

from . import register


@register("splitplane_report")
def splitplane_report(ctx, report: str = "hardware/splitplane_report.md"):
    rel = ctx.fmt(report)
    p = ctx.path(rel)
    if ctx.check(p.is_file(), f"{rel} exists"):
        text = p.read_text()
        m = re.match(r"\s*EXIT_CODE:\s*(\d+)", text)
        ctx.check(m is not None and m.group(1) == "0", "kicad-splitplane finished without warnings", text[:300])
