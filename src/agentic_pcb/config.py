"""Project configuration = project file + profile + workflow variant, merged into one object.

``agentic-pcb.yaml`` (in the project root, or passed with ``--config`` for a project that must
stay read-only) names the profile and the variant and maps the profile's path placeholders to
the project's files. Relative paths in it are relative to the config file.
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import fab as fab_mod
from . import scope as scope_mod

PKG = Path(__file__).resolve().parent
REPO = PKG.parent.parent                       # source checkout: <repo>/src/agentic_pcb
SEARCH = [Path(p) for p in os.environ.get("AGENTIC_PCB_PATH", "").split(os.pathsep) if p] + [REPO, PKG / "data"]


def find_resource(kind: str, name: str) -> Path:
    """profiles/<name>, variants/<name>.yaml, agents/<name>.md in AGENTIC_PCB_PATH, the checkout, package data."""
    p = Path(name)
    if p.is_file() or (kind == "profiles" and p.is_dir()):      # an explicit path; only a profile is a folder
        return p.resolve()                                      # (a role 'docs' is not the project's docs/ folder)
    for base in SEARCH:
        for cand in (base / kind / name, base / kind / f"{name}.yaml", base / kind / f"{name}.md"):
            if cand.exists():
                return cand
    raise FileNotFoundError(f"{kind[:-1]} '{name}' not found in {[str(s / kind) for s in SEARCH]}")


def load_yaml(p: Path) -> dict:
    return yaml.safe_load(Path(p).read_text()) or {}


@dataclass
class Variant:
    name: str = "default"
    description: str = ""
    max_attempts: int = 5
    require_toolchain_gate: bool = True
    roles: dict = field(default_factory=dict)          # role -> {agent, model, ...}
    reviewer: dict = field(default_factory=dict)       # strictness, visual_schematic_review, ...
    prompt_fragments: list = field(default_factory=list)
    gates: dict = field(default_factory=dict)          # phase -> {add: [...], remove: [...], replace: [...]}
    check_options: dict = field(default_factory=dict)  # check name -> params merged into every use
    budget_usd_per_run: float | None = None            # the run pauses (resumable) when reached
    budget_usd_per_month: float | None = None          # calendar month, ledger in build/ledger/
    budget_usd_per_provider_month: dict = field(default_factory=dict)   # provider -> USD (0 = not allowed)
    price_table: str | None = None                     # CSV, USD per million tokens; default: package data
    # phase -> the role that reviews it, or "gates" (no review session: the gate checks decide alone);
    # "default" for every phase not named. Empty: the role "reviewer" reviews every phase (as before).
    review_policy: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @classmethod
    def load(cls, ref: str | dict | None) -> "Variant":
        if ref is None:
            return cls()
        data = ref if isinstance(ref, dict) else load_yaml(find_resource("variants", ref))
        base = {}
        if data.get("extends"):
            base = cls.load(data["extends"]).raw
        merged = deep_merge(base, data)
        if data.get("replace_roles"):          # do not inherit the parent's per-role settings
            merged["roles"] = copy.deepcopy(data.get("roles", {}))
        known = {k: merged[k] for k in cls.__dataclass_fields__ if k in merged and k != "raw"}
        return cls(**known, raw=merged)

    def role(self, role: str) -> dict:
        d = {"agent": "claude", "model": "inherit"}
        d.update(self.roles.get("default", {}))
        d.update(self.roles.get(role, {}))
        return d


def deep_merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        if k == "extends":
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def merge_phases(parent: dict, child: dict) -> dict:
    """Phases of a profile on top of the profile it extends. A phase the parent has keeps the parent's
    settings; the child's keys replace them (``checks`` too), and ``add_checks`` appends to the checks."""
    out = copy.deepcopy(parent)
    for name, ph in (child or {}).items():
        ph = copy.deepcopy(ph or {})
        add = ph.pop("add_checks", [])
        base = out.get(name, {})
        merged = {**base, **ph}
        merged["checks"] = list(merged.get("checks", [])) + list(add)
        if not merged["checks"]:
            merged.pop("checks")
        out[name] = merged
    return out


def reshape_phases(phases: dict, rename: dict, remove: list, who: str) -> dict:
    """Phases of the extended profile as the extending profile wants them: ``rename_phases: {old: new}`` gives a
    phase a new name (it keeps its gates and settings, the old name becomes an alias, and references in ``deps``
    and ``include`` follow), ``remove_phases: [...]`` drops phases. Unknown names are an error (a typo must not
    silently keep a phase)."""
    rename = {str(k): str(v) for k, v in (rename or {}).items()}
    for old in list(rename) + [str(r) for r in remove or []]:
        if old not in phases:
            raise ValueError(f"profile '{who}': '{old}' is not a phase of the profile it extends "
                             f"(phases: {', '.join(phases)})")
    out = {}
    for n, spec in phases.items():
        if n in (remove or []):
            continue
        s = copy.deepcopy(spec)
        for k in ("deps", "include"):
            if s.get(k):
                s[k] = [rename.get(x, x) for x in s[k]]
        if n in rename:
            s["aliases"] = [n] + [a for a in s.get("aliases") or [] if a not in (n, rename[n])]
        out[rename.get(n, n)] = s
    return out


def order_phases(phases: dict, order: list) -> dict:
    """``order: [...]`` in phases.yaml: the phases in this order (for status, AGENTS.md and the gallery); phases not
    named follow in their own order. The order of work is still decided by ``deps``."""
    first = [n for n in order or [] if n in phases]
    return {n: phases[n] for n in first + [n for n in phases if n not in first]}


def load_profile(name: str, _seen: tuple = ()) -> tuple[list[Path], dict, dict]:
    """A profile and the profiles it extends (``extends: general`` in profile.yaml):
    (folders, the profile itself first; merged profile.yaml; merged phases)."""
    d = find_resource("profiles", name)
    if d in _seen:
        raise ValueError(f"profile '{name}' extends itself: {[x.name for x in _seen]}")
    prof = load_yaml(d / "profile.yaml") if (d / "profile.yaml").is_file() else {}
    data = load_yaml(d / "phases.yaml") if (d / "phases.yaml").is_file() else {}
    phases = data.get("phases") or {}
    dirs = [d]
    if prof.get("extends"):
        pdirs, pprof, pphases = load_profile(prof["extends"], _seen + (d,))
        dirs += pdirs
        prof = {**deep_merge(pprof, prof), "extends": prof["extends"]}
        pphases = reshape_phases(pphases, data.get("rename_phases"), data.get("remove_phases"), name)
        phases = merge_phases(pphases, phases)
    elif data.get("rename_phases") or data.get("remove_phases"):
        raise ValueError(f"profile '{name}': rename_phases and remove_phases need a profile to extend")
    if data.get("order"):
        phases = order_phases(phases, data["order"])
    return dirs, prof, phases


def rename_phases(phases: dict, pinned: dict, state_dir: Path) -> tuple[dict, dict]:
    """Old phase names (``aliases:`` of a phase in phases.yaml, e.g. ``release`` was called ``jlcpcb`` until
    2026-12-19). A project keeps the old name when its run state already records the phase under it (a run that
    began before the rename), or when ``phase_names: {<phase>: <old name>}`` in the project file or the variant
    pins it. Returns (the phases under the names this project uses, {every name and old name: name used}).
    References in ``deps`` and ``include`` may use either name."""
    try:
        in_state = set((json.loads((state_dir / "state.json").read_text()) or {}).get("phases") or {})
    except (OSError, ValueError, AttributeError):
        in_state = set()
    use = {}
    for n, spec in phases.items():
        aliases = [str(a) for a in spec.get("aliases") or []]
        want = pinned.get(n)
        if want is not None and want != n and want not in aliases:
            raise ValueError(f"phase_names: '{n}: {want}': '{want}' is not an old name of phase '{n}' "
                             f"(old names: {', '.join(aliases) or 'none'})")
        if want is None and n not in in_state:
            want = next((a for a in aliases if a in in_state), None)
        use[n] = want or n
    resolve = {use[n]: use[n] for n in phases}
    for n, spec in phases.items():
        for a in [n] + [str(a) for a in spec.get("aliases") or []]:
            resolve.setdefault(a, use[n])
    out = {}
    for n, spec in phases.items():
        s = copy.deepcopy(spec)
        for k in ("deps", "include"):
            if s.get(k):
                s[k] = [resolve.get(d, d) for d in s[k]]
        old = [a for a in [n] + [str(a) for a in spec.get("aliases") or []] if a != use[n]]
        if old:
            s["aliases"] = old
        out[use[n]] = s
    return out, resolve


@dataclass
class Project:
    config_path: Path | None
    root: Path
    build: Path
    state_dir: Path
    reviews: Path
    python: str
    paths: dict
    profile_dir: Path
    profile: dict
    phases: dict                    # name -> {deps, agent, checks, include, freeze, max_attempts}
    variant: Variant
    raw: dict
    profile_dirs: list = field(default_factory=list)     # profile_dir and the profiles it extends
    design: dict = field(default_factory=dict)           # `design:` of the project file, fab/parts with defaults
    fab: dict = field(default_factory=dict)              # fab.settings(): house, assembly, source, dir
    scope: dict = field(default_factory=lambda: {"level": "full", "switches": {}})
    out_of_scope: list = field(default_factory=list)     # phases of the profile that this project does not do
    phase_alias: dict = field(default_factory=dict)      # every phase name and old name -> name used here

    @classmethod
    def load(cls, config: str | Path | None = None, root: str | Path | None = None,
             variant: str | None = None, build: str | Path | None = None) -> "Project":
        cfg_path = Path(config).resolve() if config else None
        if cfg_path is None:
            here = Path(root or Path.cwd()).resolve()
            for d in [here] + list(here.parents):
                if (d / "agentic-pcb.yaml").is_file():
                    cfg_path = d / "agentic-pcb.yaml"
                    break
        if cfg_path is None:
            raise FileNotFoundError("no agentic-pcb.yaml found (run `agentic-pcb init` or pass --config)")
        raw = load_yaml(cfg_path)
        base = cfg_path.parent

        def rel(key, default):
            p = Path(os.path.expandvars(os.path.expanduser(str(raw.get(key, default)))))
            return p if p.is_absolute() else (base / p).resolve()

        proj_root = Path(root).resolve() if root else rel("root", ".")
        prof_dirs, profile, phases = load_profile(raw.get("profile", "mixed-signal-audio"))
        prof_dir = prof_dirs[0]
        phases = deep_merge(phases, raw.get("extra_phases", {}))
        var = Variant.load(variant or raw.get("variant") or profile.get("default_variant"))
        var = Variant.load(deep_merge(var.raw, raw.get("variant_overrides", {}))) if raw.get("variant_overrides") else var
        state_dir = rel("state_dir", ".agentic-pcb")
        phases, alias = rename_phases(phases, {**(var.raw.get("phase_names") or {}), **(raw.get("phase_names") or {})},
                                      state_dir)
        # manufacturer, assembly and parts source (fab.py); a profile may support only some houses
        design = copy.deepcopy(raw.get("design")) if isinstance(raw.get("design"), dict) else {}
        try:
            fab = fab_mod.settings(design)
        except ValueError as ex:
            raise ValueError(f"{cfg_path}: {ex}") from None
        houses = profile.get("fab_houses")
        if houses and fab["house"] not in houses:
            raise ValueError(f"{cfg_path}: profile '{profile.get('name')}' supports design.fab.house "
                             f"{', '.join(houses)} only (found: {fab['house']})")
        design["fab"] = {**(design.get("fab") or {}), "house": fab["house"], "assembly": fab["assembly"]}
        design["parts"] = {**(design.get("parts") or {}), "source": fab["source"]}
        unknown = sorted(k for k in (raw.get("gates") or {}) if alias.get(k, k) not in phases)
        if unknown:
            raise ValueError(f"{cfg_path}: gates for unknown phase(s) {', '.join(unknown)} (phases: {', '.join(phases)})")
        # scope (scope.py): phases outside it are not part of this project at all
        try:
            scope = scope_mod.parse(raw.get("scope"))
            phases, outside = scope_mod.apply(phases, scope, profile, lambda n: alias.get(n, n))
        except ValueError as ex:
            raise ValueError(f"{cfg_path}: {ex}") from None
        python = str(raw.get("python", "python3"))
        if "/" in python and not os.path.isabs(python):
            python = str(proj_root / python)
        paths = {**profile.get("paths", {}), "fab_dir": fab["dir"], **raw.get("paths", {})}
        fab["dir"] = str(paths["fab_dir"])
        b = Path(build).resolve() if build else rel("build", "build")
        proj = cls(config_path=cfg_path, root=proj_root, build=b, state_dir=state_dir,
                   reviews=(proj_root / raw.get("reviews", "reviews")), python=python, paths=paths,
                   profile_dir=prof_dir, profile=profile, phases=phases, variant=var, raw=raw,
                   profile_dirs=prof_dirs, design=design, fab=fab, scope=scope, out_of_scope=outside,
                   phase_alias=alias)
        for n, spec in phases.items():          # a phase that is only a review (final) cannot drop its review
            if proj.review_role(n) is None and (spec.get("agent") == "reviewer" or spec.get("work") is False):
                raise ValueError(f"{cfg_path}: review_policy of variant '{var.name}': phase '{n}' has no work of "
                                 "its own, it is a review; it cannot be reviewed by its gates only")
        return proj

    # -- phase names: the name this project uses for a phase, also when an old name is given
    def resolve_phase(self, name: str) -> str:
        return self.phase_alias.get(name, name)

    def phase_key(self, name: str) -> str:
        """The phase's name in this project; KeyError for an unknown phase or one outside the scope."""
        n = self.resolve_phase(name)
        if n in self.phases:
            return n
        if n in self.out_of_scope:
            raise KeyError(f"phase '{name}' is outside the scope of this project (scope: "
                           f"{scope_mod.label(self.scope)}; phases: {', '.join(self.phases)})")
        raise KeyError(f"unknown phase '{name}' (known: {', '.join(self.phases)})")

    def _phase_entry(self, table: dict | None, phase: str) -> dict:
        """Entry of a per-phase table (variant or project gates) under the phase's name or an old name."""
        for k, v in (table or {}).items():
            if self.resolve_phase(k) == phase:
                return v or {}
        return {}

    # -- values of the `design:` block (with the defaults of fab.py), and conditions on them
    def design_value(self, dotted: str):
        v = self.design
        for k in str(dotted).split("."):
            v = v.get(k) if isinstance(v, dict) else None
        return v

    def applies(self, c: dict) -> bool:
        """``when: {fab.house: jlcpcb}`` keeps a check only if every key has the value (or one of a list);
        ``unless:`` drops it if every key has. Keys are paths below ``design``. Removes both keys from ``c``."""
        when, unless = c.pop("when", None), c.pop("unless", None)

        def holds(cond: dict) -> bool:
            return all(self.design_value(k) in (v if isinstance(v, list) else [v]) for k, v in cond.items())
        return (not when or holds(when)) and not (unless and holds(unless))

    # -- files of the profile: its own folder first, then the profiles it extends
    def profile_file(self, rel: str) -> Path:
        for d in self.profile_dirs or [self.profile_dir]:
            if (d / rel).is_file():
                return d / rel
        return self.profile_dir / rel

    def profile_files(self, rel: str) -> list[Path]:
        """Every profile in the chain that has the file, the most general first (rules add up)."""
        return [d / rel for d in reversed(self.profile_dirs or [self.profile_dir]) if (d / rel).is_file()]

    # -- gates of a phase after the variant is applied
    def gate_checks(self, phase: str, _seen=None) -> list[dict]:
        _seen = _seen or set()
        phase = self.phase_key(phase)
        if phase in _seen:
            raise ValueError(f"include cycle at phase '{phase}'")
        _seen = _seen | {phase}
        p = self.phases[phase]
        checks: list[dict] = []
        for inc in p.get("include", []):
            checks += self.gate_checks(inc, _seen)
        checks += [dict(c) for c in p.get("checks", [])]
        g = self._phase_entry(self.variant.gates, phase)
        if "replace" in g:
            checks = [dict(c) for c in g["replace"]]
        remove = set(g.get("remove", []))
        checks = [c for c in checks if c.get("check") not in remove and c.get("id") not in remove]
        checks += [dict(c) for c in g.get("add", [])]
        # gates of this device from the project file (e.g. the simulation limits of its spec): added only,
        # after the variant, so a variant cannot drop them; the project file is frozen when the run starts
        checks += [dict(c) for c in self._phase_entry(self.raw.get("gates"), phase).get("add", [])]
        checks = [self.with_project_values(c) for c in checks if self.applies(c)]
        for c in checks:                    # the variant is the experiment knob: its options win
            c.update({k: v for k, v in self.variant.check_options.get(c.get("check"), {}).items() if k != "check"})
        return checks

    def with_project_values(self, c: dict) -> dict:
        """``from: design.cost`` in a check entry: the values under that key of the project file become
        parameters of the check (they override the entry's own). ``require: [...]`` names the parameters that
        must have a value; if one has none, the check is replaced by one that fails and says what to add."""
        src, req = c.pop("from", None), c.pop("require", [])
        if not src:
            return c
        for one in (src if isinstance(src, list) else [src]):
            keys = str(one).split(".")
            vals = self.design if keys[0] == "design" else self.raw     # design: with the defaults of fab.py
            for key in keys[1:] if keys[0] == "design" else keys:
                vals = vals.get(key) if isinstance(vals, dict) else None
            if isinstance(vals, dict):
                c.update({k: v for k, v in vals.items() if v is not None})
        missing = [k for k in req if c.get(k) is None]
        if missing:
            src = src if isinstance(src, str) else ", ".join(src)
            return {"check": "project_parameters", "needed_by": c.get("check"), "source": src, "missing": missing}
        return c

    def missing_parameters(self) -> list[dict]:
        """Checks of any phase that cannot run because the project file lacks a required value."""
        out = []
        for ph in self.phases:
            for c in self.gate_checks(ph):
                if c.get("check") == "project_parameters" and c not in out:
                    out.append(c)
        return out

    def max_attempts(self, phase: str) -> int:
        return int(self.phases[self.phase_key(phase)].get("max_attempts", self.variant.max_attempts))

    def review_role(self, phase: str) -> str | None:
        """The role that reviews a phase (``review_policy`` of the variant, under the phase's name or an old name;
        ``default`` for the others; without a policy: ``reviewer``), or None when the variant has the phase judged
        by its gate checks alone (``gates``)."""
        phase = self.phase_key(phase)
        pol = self.variant.review_policy or {}
        val = next((v for k, v in pol.items() if k != "default" and self.resolve_phase(str(k)) == phase), None)
        if val is None:
            val = pol.get("default", "reviewer")
        val = str(val or "reviewer").strip()
        return None if val.lower() in GATES_ONLY else val


GATES_ONLY = ("gates", "gates-only", "none")
