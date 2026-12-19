"""Scope of a project: which parts of the design it does (``scope:`` in agentic-pcb.yaml).

    scope: schematic                  # schematic | pcb | release | full (the default)
    scope: {level: release, firmware: true}
    scope: {level: full, firmware: false, docs: false}

Each level adds phases to the one before (the profile's ``scope_levels``); ``full`` is every phase. A switch
``<phase>: true|false`` adds or removes one phase. The profile's ``scope_always`` phases (the final review)
are always part of it. Phases outside the scope are not part of the project at all: not in the state, the
status, the run or the gallery. A phase that depended on one outside the scope now depends on that phase's own
dependencies inside the scope, so the order of work stays the same.

``agentic-pcb run --only`` is different: it limits one invocation of the driver; the scope says what the
project is.
"""
from __future__ import annotations

import copy

LEVELS = ("schematic", "pcb", "release", "full")


def parse(value) -> dict:
    """``scope:`` of the project file -> {"level": ..., "switches": {phase: bool}}."""
    if value in (None, "", {}):
        return {"level": "full", "switches": {}}
    if isinstance(value, str):
        level, switches = value.strip().lower(), {}
    elif isinstance(value, dict):
        level = str(value.get("level") or "full").strip().lower()
        switches = {}
        for k, v in value.items():
            if k == "level":
                continue
            if not isinstance(v, bool):
                raise ValueError(f"scope: '{k}: {v}' must be true or false")
            switches[str(k)] = v
    else:
        raise ValueError(f"scope: expected a level ({', '.join(LEVELS)}) or a mapping, got {value!r}")
    if level not in LEVELS:
        raise ValueError(f"scope level '{level}' is not known (known: {', '.join(LEVELS)})")
    return {"level": level, "switches": switches}


def is_full(scope: dict | None) -> bool:
    return not scope or (scope.get("level", "full") == "full" and not scope.get("switches"))


def label(scope: dict | None) -> str:
    """'full', 'schematic', 'release, firmware on, docs off', ..."""
    if not scope:
        return "full"
    sw = ", ".join(f"{k} {'on' if v else 'off'}" for k, v in (scope.get("switches") or {}).items())
    return scope.get("level", "full") + (f", {sw}" if sw else "")


def apply(phases: dict, scope: dict, profile: dict, resolve=lambda n: n) -> tuple[dict, list[str]]:
    """(phases inside the scope with dependencies and includes adjusted, names of the phases outside it).
    ``resolve`` maps a phase name of the profile (or an old name) to the name the project uses."""
    level, switches = scope["level"], {}
    for k, v in (scope.get("switches") or {}).items():
        n = resolve(k)
        if n not in phases:
            raise ValueError(f"scope: '{k}' is not a phase of this project (phases: {', '.join(phases)})")
        switches[n] = v
    if level == "full":
        keep = set(phases)
    else:
        levels = profile.get("scope_levels") or {}
        if not levels:
            raise ValueError(f"profile '{profile.get('name')}' defines no scope levels; use scope: full "
                             "with switches")
        keep = set()
        for lv in LEVELS[: LEVELS.index(level) + 1]:
            keep |= {resolve(n) for n in levels.get(lv) or []}
        keep |= {resolve(n) for n in profile.get("scope_always") or []}
    keep |= {n for n, on in switches.items() if on}
    keep -= {n for n, on in switches.items() if not on}
    keep &= set(phases)
    if keep == set(phases):
        return phases, []

    def deps_in(n: str, seen: set) -> list[str]:
        out = []
        for d in phases[n].get("deps") or []:
            if d in keep:
                out.append(d)
            elif d not in seen and d in phases:
                seen.add(d)
                out += deps_in(d, seen)
        return out

    kept = {}
    for n, spec in phases.items():
        if n not in keep:
            continue
        s = copy.deepcopy(spec)
        s["deps"] = list(dict.fromkeys(deps_in(n, set())))
        if s.get("include"):
            s["include"] = [i for i in s["include"] if i in keep]
        kept[n] = s
    return kept, [n for n in phases if n not in keep]
