"""Mechanical fit: the PCB STEP must not intersect the enclosure STEP.

CadQuery is heavy and only the project's environment needs it, so the computation runs in the
project's interpreter (``{python}``) and returns JSON.
"""
from __future__ import annotations

import json

from . import register
from ..kicad.cli import run

HELPER = r"""
import json, sys
try:
    import cadquery as cq
except ImportError:
    print(json.dumps({"error": "import"})); sys.exit(0)
try:
    a = cq.importers.importStep(sys.argv[1]).val()
    b = cq.importers.importStep(sys.argv[2]).val()
    bb = a.BoundingBox()
    print(json.dumps({"volume": a.intersect(b).Volume(), "bbox": [bb.xlen, bb.ylen, bb.zlen]}))
except Exception as e:
    print(json.dumps({"error": repr(e)[:300]}))
"""


@register("enclosure_fit")
def enclosure_fit(ctx, enclosure: str = "enclosure/out/enclosure.step", pcb: str = "enclosure/out/pcb_placed.step",
                  max_intersection_mm3: float = 1.0):
    enc, brd = ctx.path(enclosure), ctx.path(pcb)
    ctx.check(enc.is_file(), f"{ctx.fmt(enclosure)} exists")
    ctx.check(brd.is_file(), f"{ctx.fmt(pcb)} exists")
    if not (enc.is_file() and brd.is_file()):
        return
    code, out = run([ctx.python, "-c", HELPER, str(enc), str(brd)], timeout=1800)
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        ctx.fail("fit check ran", out[-300:])
        return
    if res.get("error") == "import":
        ctx.fail("cadquery available for fit check", "pip install cadquery")
    elif "error" in res:
        ctx.fail("fit check ran", res["error"])
    else:
        vol = res["volume"]
        ctx.check(vol < max_intersection_mm3, f"PCB fits enclosure (intersection < {max_intersection_mm3:g} mm³)",
                  f"intersection {vol:.2f} mm³")
        x, y, z = res["bbox"]
        ctx.ok("enclosure bounding box", f"{x:.1f} × {y:.1f} × {z:.1f} mm")
