"""Simulation phase (profile general-fine): the simulation limits are those of the frozen spec, or tighter.

``ngspice_meas`` runs the decks and compares every ``.meas`` result with ``sim/limits.json``; this check holds
``sim/limits.json`` itself to the spec:

* every limit names the SPEC requirement it verifies (``req``, starting with its number: ``"5.2 (...)"``), and
  that number exists in SPEC.md;
* every limit has a bound (``min`` or ``max``);
* ``spec/sim_limits.json`` (a spec's own simulation limits, deck -> .meas -> bounds): every one of its limits is in
  ``sim/limits.json``, with the same or tighter bounds;
* ``spec/limits.json`` (a spec's measurable limits, requirement number -> min/max/unit): a simulation limit that
  cites a requirement is not looser than the requirement's bound of the same kind. Units are converted when both
  sides give one (``mV`` against ``V``); a simulation limit without ``unit`` is read in the spec's unit;
* a requirement that the spec (``"verify": "simulation"``) or the requirements file (``Verification`` names a
  simulation) verifies by simulation is cited by at least one simulation limit.

The spec files are read as they were frozen when the run started (``.agentic-pcb/frozen.json``), so a changed
spec file cannot move the bar; a spec file that is not frozen is read from disk, with a warning."""
from __future__ import annotations

import json
import re

from . import register
from .requirements import read_requirements, req_numbers, spec_requirements

PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6, "G": 1e9}
BASES = ("Vpp", "Vrms", "Vpk", "V", "App", "Arms", "A", "Hz", "s", "W", "ohm", "Ω", "F", "H", "dB", "K", "°C",
         "%", "ppm")


def unit_scale(u: str | None) -> tuple[float, str] | None:
    """'mV' -> (1e-3, 'V'), 'kHz' -> (1e3, 'Hz'), '%' -> (1, '%'); None if not understood."""
    s = str(u or "").strip().replace("ohms", "ohm")
    if not s:
        return None
    for base in BASES:
        if s.endswith(base) and s[: -len(base)] in PREFIX:
            if base in ("dB", "%", "ppm", "°C", "K") and s != base:
                return None
            return PREFIX[s[: -len(base)]], base
    return None


def _load(ctx, rel: str) -> tuple[dict | None, str]:
    """(content, how it was read): the frozen content if the file is frozen, else the file, else None."""
    from ..freeze import Frozen
    if ctx.state_dir is not None:
        e = Frozen(ctx.state_dir, ctx.root).data.get(rel)
        if e and isinstance(e.get("content"), dict):
            return e["content"], "frozen"
    p = ctx.path(rel)
    if not p.is_file():
        return None, "absent"
    try:
        return json.loads(p.read_text()), "file"
    except ValueError:
        return None, "invalid"


@register("sim_limits_spec")
def sim_limits_spec(ctx, limits: str = "{sim}/limits.json", spec: str = "SPEC.md",
                    spec_limits: str = "spec/limits.json", spec_sim_limits: str = "spec/sim_limits.json",
                    requirements: str = "docs/00_requirements.md"):
    lrel = ctx.fmt(limits)
    lp = ctx.path(limits)
    if not ctx.check(lp.is_file(), f"{lrel} exists"):
        return
    try:
        lim = json.loads(lp.read_text())
        assert isinstance(lim, dict) and all(isinstance(v, dict) for v in lim.values())
    except (ValueError, AssertionError):
        ctx.fail(f"{lrel} is a limits file (deck -> .meas name -> min/max)")
        return
    entries = [(deck, name, l if isinstance(l, dict) else {}) for deck, meas in lim.items() for name, l in meas.items()]
    sp = ctx.path(spec)
    known = spec_requirements(sp.read_text(encoding="utf-8", errors="replace")) if sp.is_file() else {}
    no_req, unknown, no_bound = [], [], []
    cites: dict[str, list] = {}
    for deck, name, l in entries:
        nums = req_numbers(l.get("req", ""))
        if not nums:
            no_req.append(f"{deck}:{name}")
        for n in nums:
            if known and n not in known:
                unknown.append(f"{deck}:{name} -> {n}")
            cites.setdefault(n, []).append((deck, name, l))
        if not isinstance(l.get("min"), (int, float)) and not isinstance(l.get("max"), (int, float)):
            no_bound.append(f"{deck}:{name}")
    ctx.check(not no_req and not unknown, f"{lrel}: every limit names the SPEC requirement it verifies (req)",
              "; ".join(([f"no requirement number at the start of req: {', '.join(no_req[:10])}"] if no_req else [])
                        + ([f"not a requirement of SPEC.md: {', '.join(unknown[:10])}"] if unknown else [])))
    ctx.check(not no_bound, f"{lrel}: every limit has a min or a max", ", ".join(no_bound[:10]))

    # ---- the spec's own simulation limits: present and not loosened
    srel = ctx.fmt(spec_sim_limits)
    ssim, how = _load(ctx, srel)
    if ssim is not None:
        if how == "file":
            ctx.warn(f"{srel} is not frozen", "it is read from disk; freeze the spec files when the run starts")
        from ..freeze import limits_changes
        _, loose = limits_changes(ssim, lim)
        ctx.check(not loose, f"{lrel}: every limit of {srel} is there, the same or tighter", "; ".join(loose[:12]))
    elif how == "invalid":
        ctx.fail(f"{srel} is valid JSON")

    # ---- the spec's measurable limits: a simulation limit that cites one is not looser
    rrel = ctx.fmt(spec_limits)
    slim, how = _load(ctx, rrel)
    looser, units_bad, compared = [], [], 0
    sim_verified = set()
    if slim is not None:
        if how == "file":
            ctx.warn(f"{rrel} is not frozen", "it is read from disk; freeze the spec files when the run starts")
        for num, s in slim.items():
            if not isinstance(s, dict):
                continue
            if "sim" in str(s.get("verify", "")).lower():
                sim_verified.add(str(num))
            for deck, name, l in cites.get(str(num), []):
                su, lu = unit_scale(s.get("unit")), unit_scale(l.get("unit"))
                if l.get("unit") and s.get("unit") and str(l["unit"]).strip() != str(s["unit"]).strip():
                    if not su or not lu or su[1] != lu[1]:
                        units_bad.append(f"{deck}:{name} in {l['unit']}, {num} in {s['unit']}")
                        continue
                    k = lu[0] / su[0]                  # simulation value -> spec unit
                else:
                    k = 1.0
                for bound, worse in (("min", lambda a, b: a < b), ("max", lambda a, b: a > b)):
                    sv, lv = s.get(bound), l.get(bound)
                    if isinstance(sv, (int, float)) and isinstance(lv, (int, float)):
                        compared += 1
                        if worse(lv * k, sv) and abs(lv * k - sv) > 1e-9 * max(1.0, abs(sv)):
                            looser.append(f"{deck}:{name} {bound} {lv:g}{' ' + l['unit'] if l.get('unit') else ''} "
                                          f"is looser than {num} {bound} {sv:g} {s.get('unit', '')}".rstrip()
                                          + ("" if l.get("unit") else " (give `unit` if the units differ)"))
        ctx.check(not looser and not units_bad, f"{lrel}: no limit is looser than the requirement it cites in {rrel}",
                  "; ".join(looser[:10] + units_bad[:10]) if (looser or units_bad) else f"{compared} bounds compared")
    elif how == "invalid":
        ctx.fail(f"{rrel} is valid JSON")

    # ---- requirements verified by simulation have a limit
    qp = ctx.path(requirements)
    if qp.is_file():
        rows, _ = read_requirements(qp)
        for r in rows:
            if "simulation" in r["methods"]:
                sim_verified.update(r["numbers"])
    if sim_verified:
        open_ = sorted(n for n in sim_verified if n not in cites)
        ctx.check(not open_, f"{lrel}: every requirement verified by simulation has a limit",
                  f"no limit cites: {', '.join(open_)}" if open_ else f"{len(sim_verified)} requirement(s)")
