"""Gate: ERC shows no error that the reference does not have.

``reference`` is a KiCad schematic (ERC is run on it) or an ERC report in JSON written by
``kicad-cli sch erc --format json --severity-all``. For every error type the schematic may have
at most as many violations as the reference. Used when a schematic is redrawn or refactored:
the redraw must not introduce errors, and old findings are judged by the plain ``erc`` gate.
"""
from __future__ import annotations

from . import register
from ..redraw import proof


@register("erc_baseline")
def erc_baseline(ctx, reference: str, schematic: str = "{schematic}",
                 name: str = "ERC: no errors beyond the reference"):
    sch, ref = ctx.path(schematic), ctx.path(reference)
    if not ctx.check(ref.is_file(), "reference for the ERC comparison found", ctx.fmt(reference)):
        return
    if not ctx.check(sch.is_file(), "schematic found for the ERC comparison", ctx.fmt(schematic)):
        return
    try:
        before = proof.read_erc(ref) if ref.suffix == ".json" else proof.erc_counts(ref, ctx.out("erc_baseline", "reference.json"))
        after = proof.erc_counts(sch, ctx.out("erc_baseline", "schematic.json"))
    except (RuntimeError, ValueError, OSError) as e:
        ctx.fail(name, str(e))
        return
    new = proof.new_errors(before, after)
    ctx.check(not new, name, ", ".join(f"{t} +{n}" for t, n in sorted(new.items())) or
              f"{sum(after['error'].values())} error(s), reference {sum(before['error'].values())}")
