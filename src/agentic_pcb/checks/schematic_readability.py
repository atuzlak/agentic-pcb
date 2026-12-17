"""Schematic readability gate: deterministic metrics + score, and a render for the visual review.

Writes build/readability/{report.json, report.md, schematic.pdf, png/}. The reviewer agent reads
report.md and looks at the PNGs; the deterministic part gates through ``min_score`` and the
per-metric limits (``max``: metric <= value, ``min``: metric >= value).
"""
from __future__ import annotations

from . import register
from ..readability import report as rr


@register("schematic_readability")
def schematic_readability(ctx, schematic: str = "{schematic}", min_score: float | None = None,
                          max: dict | None = None, min: dict | None = None, render: bool = True,
                          dpi: int = 100, tiles: int = 2, config: dict | None = None):
    sch = ctx.path(schematic)
    if not ctx.check(sch.is_file(), "schematic found for the readability check", ctx.fmt(schematic)):
        return
    out = ctx.build / "readability"
    data = rr.run(sch, out, render=render, dpi=dpi, tiles=tiles, cfg=config)
    rel = out.relative_to(ctx.build) if out.is_relative_to(ctx.build) else out
    ctx.ok("schematic readability report written", f"score {data['score']} / 100, build/{rel}/report.md")
    if min_score is not None:
        ctx.check(data["score"] >= min_score, f"schematic readability score >= {min_score:g}",
                  f"score {data['score']}: " + ", ".join(f"{c} {s}" for c, s in data["categories"].items()))
    M = data["metrics"]
    for k, lim in (max or {}).items():
        v = M.get(k)
        ctx.check(v is not None and v <= lim, f"readability: {k} <= {lim:g}", f"{k} = {v}")
    for k, lim in (min or {}).items():
        v = M.get(k)
        ctx.check(v is not None and v >= lim, f"readability: {k} >= {lim:g}", f"{k} = {v}")
    if render:
        ctx.check(bool(data["renders"]), "schematic rendered for the visual review",
                  f"{len(data['renders'])} PNG files in build/{rel}/png" if data["renders"]
                  else "kicad-cli sch export pdf or pdftoppm failed")
