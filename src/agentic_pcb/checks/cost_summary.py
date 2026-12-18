"""Cost gate: per-unit cost of the finished device from docs/cost_summary.json."""
from __future__ import annotations

import json

from . import register


@register("cost_summary")
def cost_summary(ctx, file: str = "docs/cost_summary.json", units: int = 5, hard_limit: float = 80.0,
                 target: float = 60.0, currency: str = "CHF"):
    rel = ctx.fmt(file)
    cs = ctx.path(rel)
    if ctx.check(cs.is_file(), f"{rel} exists"):
        try:
            d = json.loads(cs.read_text())
            if currency == "CHF":
                per = float(d["per_unit_chf"])
            else:                       # per_unit_usd, per_unit_eur, ...; or per_unit with a matching "currency"
                key = f"per_unit_{currency.lower()}"
                if key not in d and str(d.get("currency", "")).upper() != currency.upper():
                    raise KeyError(f"{key} (or per_unit together with \"currency\": \"{currency}\")")
                per = float(d[key] if key in d else d["per_unit"])
            ctx.check(int(d.get("units", 0)) == units, f"cost summary is for {units} units", f"units = {d.get('units')}")
            ctx.check(per <= hard_limit, f"cost per finished unit <= {currency} {hard_limit:g} (hard limit)",
                      f"{currency} {per:.2f} per unit")
            if per > target:
                ctx.warn(f"{currency} {per:.2f} per unit is above the {currency} {target:g} target")
        except (ValueError, KeyError, TypeError) as e:
            ctx.fail(f"{rel} is valid", repr(e))
