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
