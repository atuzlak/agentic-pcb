"""3D models: every physical part has a 3D model file that exists.

KiCad's footprint library names a model for most footprints, but the installed 3D library does not always
ship it (pilot-01, 2026-12-19: the USB-C receptacle HRO TYPE-C-31-M-12 has a footprint but no model in
kicad-packages3d 10.0.9). The board then renders with bare pads, and fit checks against an enclosure miss
the part. The fix is a model in the project (`${KIPRJMOD}/...`) with its licence noted."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import register
from .. import sexpr

VAR = re.compile(r"\$\{([^}]+)\}")
USUAL = ["/usr/share/kicad/3dmodels", "/usr/local/share/kicad/3dmodels",
         "/var/lib/flatpak/app/org.kicad.KiCad/current/active/files/share/kicad/3dmodels",
         "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"]
EXEMPT = ("MountingHole:", "Fiducial:", "NetTie:", "TestPoint:")


def resolve(model: str, board_dir: Path) -> list[Path]:
    """Candidate files for a model path as KiCad would expand it."""
    m = VAR.match(model)
    if not m:
        p = Path(model)
        return [p if p.is_absolute() else board_dir / p]
    var, rest = m.group(1), model[m.end():].lstrip("/")
    if var == "KIPRJMOD":
        bases = [str(board_dir)]
    elif re.fullmatch(r"KICAD\d*_3DMODEL_DIR", var):
        bases = [v for k, v in os.environ.items() if re.fullmatch(r"KICAD\d*_3DMODEL_DIR", k)] + USUAL
    else:
        bases = [os.environ[var]] if var in os.environ else []
    return [Path(b) / rest for b in bases]


def exists(cands: list[Path]) -> bool:
    for c in cands:
        if c.is_file():
            return True
        if c.parent.is_dir():                         # KiCad accepts .STEP for .step and the like
            low = c.name.lower()
            if any(f.lower() == low for f in os.listdir(c.parent)):
                return True
    return False


def missing_models(board: Path, exempt=EXEMPT) -> list[tuple[str, str, str]]:
    """[(reference, footprint, reason)] for every part with pads whose 3D model is absent or not found."""
    out = []
    for fp in sexpr.children(sexpr.parse_file(board), "footprint"):
        lib_id = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else "?"
        attr = sexpr.first(fp, "attr")
        if (not sexpr.children(fp, "pad") or lib_id.startswith(tuple(exempt))
                or (attr is not None and "board_only" in attr) or sexpr.first(fp, "net_tie_pad_groups") is not None):
            continue
        ref = next((p[2] for p in sexpr.children(fp, "property") if len(p) > 2 and p[1] == "Reference"), "?")
        models = [m for m in sexpr.children(fp, "model") if len(m) > 1 and not sexpr.flag(m, "hide")]
        if not models:
            out.append((ref, lib_id, "no 3D model named"))
            continue
        if not any(exists(resolve(m[1], board.parent)) for m in models):
            out.append((ref, lib_id, "model file not found: " + ", ".join(m[1] for m in models)))
    return out


@register("models_3d")
def models_3d(ctx, pcb: str = "{pcb}", exempt: list | None = None,
              name: str = "3D models: every part has a model file that exists"):
    board = ctx.path(pcb)
    if not board.is_file():
        ctx.fail(name, f"board not found: {ctx.fmt(pcb)}")
        return
    miss = missing_models(board, tuple(exempt) if exempt else EXEMPT)
    ctx.check(not miss, name, "\n".join(f"{r} ({f}): {why}" for r, f, why in miss[:20])
              + (f"\n... and {len(miss) - 20} more" if len(miss) > 20 else "")
              + ("\nput a model into the project (e.g. ${KIPRJMOD}/lib/3d/), point the footprint at it and note "
                 "its source and licence" if miss else ""))
