"""Silkscreen gates: every part carries a visible reference designator, the silkscreen is legible, and the
board carries the required marking (e.g. "agentic-pcb").

Assembly, repair and review need the reference designators on the board; an agent that moves them to the
fabrication layer or hides them to get past overlap warnings fails here (pilot-01, 2026-12-19)."""
from __future__ import annotations

from . import register
from .. import sexpr
from .drc import describe, forced_drc

SILK = ("F.SilkS", "B.SilkS")
LEGIBILITY_RULES = ("silk_overlap", "silk_over_copper", "text_height", "text_thickness")


def _hidden(node) -> bool:
    eff = sexpr.first(node, "effects")
    return sexpr.flag(node, "hide") or (eff is not None and sexpr.flag(eff, "hide"))


def footprint_labels(board):
    """[(reference, visible_on_silk, n_pads)] for every footprint of the board."""
    out = []
    for fp in sexpr.children(sexpr.parse_file(board), "footprint"):
        ref, ok = "?", False
        for p in sexpr.children(fp, "property"):
            if len(p) > 2 and p[1] == "Reference":
                ref = p[2]
                ok = any(l in SILK for l in sexpr.node_layers(p)) and not _hidden(p)
        for ft in sexpr.children(fp, "fp_text"):
            on_silk = any(l in SILK for l in sexpr.node_layers(ft)) and not _hidden(ft)
            if len(ft) > 2 and ft[1] == "reference":                  # KiCad 6/7 boards
                ref, ok = ft[2], on_silk
            elif len(ft) > 2 and ft[1] == "user" and "${REFERENCE}" in str(ft[2]) and on_silk:
                ok = True                                             # a ${REFERENCE} text on the silkscreen
        out.append((ref, ok, len(sexpr.children(fp, "pad"))))
    return out


def silk_texts(board) -> list[str]:
    """All text that ends up on a silkscreen layer: board texts, footprint texts and visible properties."""
    texts = []
    for n in sexpr.walk(sexpr.parse_file(board)):
        if not n or not isinstance(n[0], str):
            continue
        if n[0] in ("gr_text", "fp_text", "gr_text_box", "fp_text_box", "property") and len(n) > 1:
            if not any(l in SILK for l in sexpr.node_layers(n)) or _hidden(n):
                continue
            txt = n[2] if n[0] in ("fp_text", "property") and len(n) > 2 else n[1]
            if isinstance(txt, str):
                texts.append(txt)
    return texts


@register("silkscreen_refs")
def silkscreen_refs(ctx, pcb: str = "{pcb}", exempt: list | None = None,
                    name: str = "Silkscreen: every part has a visible reference designator"):
    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    exempt = tuple(exempt or ())
    missing = [r for r, ok, pads in footprint_labels(board) if pads and not ok and not r.startswith(exempt)]
    ctx.check(not missing, name, (f"{len(missing)} part(s) without a visible reference on F.SilkS/B.SilkS "
                                  f"(hidden or on another layer): {', '.join(sorted(missing))}") if missing else "")


@register("silkscreen_legible")
def silkscreen_legible(ctx, pcb: str = "{pcb}", rules: list | None = None,
                       name: str = "Silkscreen: no overlapping text, none over pads, text not too small"):
    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    res = forced_drc(ctx, board, list(rules or LEGIBILITY_RULES), "silkscreen_legible.json")
    if res is None:
        ctx.fail(name, "DRC did not write a report")
        return
    hits, notes = res
    ctx.check(not hits, name, "\n".join(describe(hits) + notes))


@register("board_marking")
def board_marking(ctx, pcb: str = "{pcb}", text: list | None = None,
                  name: str = "Board marking: required text on the silkscreen"):
    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    want = list(text or ["agentic-pcb"])
    have = " ".join(silk_texts(board)).lower()
    missing = [w for w in want if w.lower() not in have]
    ctx.check(not missing, f"{name} ({', '.join(want)})",
              f"not found on F.SilkS/B.SilkS: {', '.join(repr(m) for m in missing)}" if missing else "")
