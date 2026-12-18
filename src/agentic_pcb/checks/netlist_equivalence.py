"""Gate: the schematic is electrically the same circuit as a reference.

``reference`` is a KiCad schematic or an exported XML netlist (``kicad-cli sch export netlist
--format kicadxml``): the circuit as it was decided, before it was (re)drawn. Any difference in
components, fields or pin-to-net connectivity fails; net renames are listed, and fail only
with ``strict_names``.
"""
from __future__ import annotations

import json

from . import register
from .. import netlist_equivalence as ne
from ..kicad import netlist as knl


@register("netlist_equivalence")
def netlist_equivalence(ctx, reference: str, schematic: str = "{schematic}", strict_names: bool = False,
                        compare_net_classes: bool = True, name: str = "netlist equivalent to the reference"):
    sch, ref = ctx.path(schematic), ctx.path(reference)
    if not ctx.check(ref.is_file(), "reference netlist or schematic found", ctx.fmt(reference)):
        return
    if not ctx.check(sch.is_file(), "schematic found for the netlist comparison", ctx.fmt(schematic)):
        return
    work = ctx.build / "netlist_equivalence"
    try:
        a, b = knl.load(ref, work / "reference"), knl.load(sch, work / "schematic")
    except RuntimeError as e:
        ctx.fail(name, str(e))
        return
    c = ne.compare(a, b, strict_names=strict_names, compare_net_classes=compare_net_classes)
    work.mkdir(parents=True, exist_ok=True)
    (work / "report.json").write_text(json.dumps(c.as_dict(), indent=1) + "\n")
    (work / "report.md").write_text(ne.markdown(c, ref.name, sch.name))
    ctx.check(c.equivalent, name, c.summary() + ("" if c.equivalent else "\n      " + "\n      ".join(
        str(d) for d in c.differences[:12])))
