"""Layout: named decoupling capacitors must sit within a distance of their IC pin (board coordinates).

Generalised from the bass-interface pcb_fix gate (RP2040 C641 -> pin 45, C643 -> pin 23).
"""
from __future__ import annotations

import math

from . import register
from ..kicad.board import footprints_with_pads


@register("decoupling_distance")
def decoupling_distance(ctx, ic_value: str, pairs: list, max_mm: float = 3.0, pcb: str = "{pcb}"):
    """pairs: [[cap_ref, ic_pin], ...]; the IC is the footprint whose value contains ic_value."""
    board = ctx.path(pcb)
    if not board.is_file():
        return
    fps = footprints_with_pads(board)
    ic = [f for f in fps if ic_value.upper() in f[1].upper()]
    if not ctx.check(len(ic) == 1, f"{ic_value} found on the board", f"{len(ic)} found"):
        return
    pads = ic[0][3]
    for ref, pin in pairs:
        pin = str(pin)
        cap = [f for f in fps if f[0] == ref]
        if not ctx.check(len(cap) == 1 and pin in pads, f"{ref} and {ic_value} pin {pin} found"):
            continue
        cx, cy, _ = cap[0][2]
        d = math.dist((cx, cy), pads[pin])
        ctx.check(d <= max_mm, f"{ref} centre within {max_mm:g} mm of {ic_value} pin {pin}", f"{d:.2f} mm")
