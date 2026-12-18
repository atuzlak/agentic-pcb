"""Project configuration = project file + profile + workflow variant, merged into one object.

``agentic-pcb.yaml`` (in the project root, or passed with ``--config`` for a project that must
stay read-only) names the profile and the variant and maps the profile's path placeholders to
the project's files. Relative paths in it are relative to the config file.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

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


def load_profile(name: str, _seen: tuple = ()) -> tuple[list[Path], dict, dict]:
    """A profile and the profiles it extends (``extends: general`` in profile.yaml):
    (folders, the profile itself first; merged profile.yaml; merged phases)."""
    d = find_resource("profiles", name)
    if d in _seen:
        raise ValueError(f"profile '{name}' extends itself: {[x.name for x in _seen]}")
    prof = load_yaml(d / "profile.yaml") if (d / "profile.yaml").is_file() else {}
    phases = (load_yaml(d / "phases.yaml").get("phases") or {}) if (d / "phases.yaml").is_file() else {}
    dirs = [d]
    if prof.get("extends"):
        pdirs, pprof, pphases = load_profile(prof["extends"], _seen + (d,))
        dirs += pdirs
        prof = {**deep_merge(pprof, prof), "extends": prof["extends"]}
        phases = merge_phases(pphases, phases)
    return dirs, prof, phases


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
        python = str(raw.get("python", "python3"))
        if "/" in python and not os.path.isabs(python):
            python = str(proj_root / python)
        paths = {**profile.get("paths", {}), **raw.get("paths", {})}
        b = Path(build).resolve() if build else rel("build", "build")
        unknown = sorted(set(raw.get("gates") or {}) - set(phases))
        if unknown:
            raise ValueError(f"{cfg_path}: gates for unknown phase(s) {', '.join(unknown)} (phases: {', '.join(phases)})")
        return cls(config_path=cfg_path, root=proj_root, build=b, state_dir=rel("state_dir", ".agentic-pcb"),
                   reviews=(proj_root / raw.get("reviews", "reviews")), python=python, paths=paths,
                   profile_dir=prof_dir, profile=profile, phases=phases, variant=var, raw=raw,
                   profile_dirs=prof_dirs)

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
        if phase in _seen:
            raise ValueError(f"include cycle at phase '{phase}'")
        _seen = _seen | {phase}
        p = self.phases[phase]
        checks: list[dict] = []
        for inc in p.get("include", []):
            checks += self.gate_checks(inc, _seen)
        checks += [dict(c) for c in p.get("checks", [])]
        g = self.variant.gates.get(phase, {})
        if "replace" in g:
            checks = [dict(c) for c in g["replace"]]
        remove = set(g.get("remove", []))
        checks = [c for c in checks if c.get("check") not in remove and c.get("id") not in remove]
        checks += [dict(c) for c in g.get("add", [])]
        # gates of this device from the project file (e.g. the simulation limits of its spec): added only,
        # after the variant, so a variant cannot drop them; the project file is frozen when the run starts
        checks += [dict(c) for c in ((self.raw.get("gates") or {}).get(phase) or {}).get("add", [])]
        checks = [self.with_project_values(c) for c in checks]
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
        vals = self.raw
        for key in str(src).split("."):
            vals = vals.get(key) if isinstance(vals, dict) else None
        if isinstance(vals, dict):
            c.update({k: v for k, v in vals.items() if v is not None})
        missing = [k for k in req if c.get(k) is None]
        if missing:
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
        return int(self.phases[phase].get("max_attempts", self.variant.max_attempts))
