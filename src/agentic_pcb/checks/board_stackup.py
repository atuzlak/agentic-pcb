"""Board rules: outline size, copper layer count, solid ground plane, split power plane, one-sided assembly."""
from __future__ import annotations

from . import register
from ..kicad.board import board_info


def _is_gnd(net: str) -> bool:
    return net.upper() in ("GND", "/GND", "AGND") or net.upper().endswith("GND")


@register("board_stackup")
def board_stackup(ctx, pcb: str = "{pcb}", max_outline_mm=(100, 100), copper_layers=4,
                  gnd_plane_layer: str | None = "In1.Cu", split_plane_layer: str | None = "In2.Cu",
                  min_split_nets: int = 2, top_side_only: bool = True,
                  top_side_reason: str = "Economic PCBA", gnd_plane_min_layers: int | None = None):
    """``copper_layers``: one number, or a list of allowed numbers (e.g. [2, 4] when the SPEC leaves the
    choice to the architecture). ``gnd_plane_min_layers``: require the ground plane only on boards with
    at least that many copper layers (default: always)."""
    board = ctx.path(pcb)
    if not ctx.check(board.is_file(), "PCB file exists"):
        return False
    copper, zones, tracks, fps, bbox = board_info(board)
    w, h = max_outline_mm
    ctx.check(bbox is not None and bbox[0] <= w + 0.01 and bbox[1] <= h + 0.01,
              f"single board outline <= {w:g} x {h:g} mm",
              f"outline {bbox[0]:.1f} x {bbox[1]:.1f} mm" if bbox else "no Edge.Cuts outline found")
    if isinstance(copper_layers, (list, tuple)):
        ctx.check(len(copper) in [int(n) for n in copper_layers],
                  f"copper layers: one of {', '.join(str(n) for n in copper_layers)}", f"found {copper}")
    else:
        ctx.check(len(copper) == copper_layers, f"{copper_layers} copper layers", f"found {copper}")
    if gnd_plane_layer and gnd_plane_min_layers and len(copper) < int(gnd_plane_min_layers):
        gnd_plane_layer = None             # e.g. a 2-layer board: no inner plane to require
    if gnd_plane_layer:
        g = gnd_plane_layer
        on = [n for n, ls in zones if g in ls or "*.Cu" in ls]
        ctx.check(len(on) >= 1 and all(_is_gnd(n) for n in on), f"{g}: only GND zone(s)", f"zones on {g}: {on}")
        ctx.check(len(set(on)) <= 1, f"{g}: one single ground net (uninterrupted plane)", f"{set(on)}")
        ctx.check(tracks.get(g, 0) == 0, f"{g}: no tracks", f"{tracks.get(g, 0)} track segments")
    if split_plane_layer:
        s = split_plane_layer
        on = [n for n, ls in zones if s in ls]
        ctx.check(len(set(on)) >= min_split_nets, f"{s}: split power plane with >= {min_split_nets} supply nets",
                  f"{sorted(set(on))}")
    if top_side_only:
        bottom = [r for r, l in fps if l == "B.Cu"]
        ctx.check(not bottom, f"all components on the top side ({top_side_reason})", ", ".join(bottom[:20]))
    return True
