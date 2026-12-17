"""Gate checks: one module per check, all registered by name.

A check is a function ``fn(ctx, **params)`` that appends results to ``ctx``. Phases list checks
by name with parameters (profile ``phases.yaml``); the workflow variant decides which checks
gate which phase. Checks never write into the design sources: every output goes to
``ctx.build``.
"""
from __future__ import annotations

import importlib
import pkgutil
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REGISTRY: dict[str, Callable] = {}


def register(name: str):
    def deco(fn):
        REGISTRY[name] = fn
        fn.check_name = name
        return fn
    return deco


@dataclass
class Result:
    ok: bool
    name: str
    detail: str = ""
    check: str = ""          # registry name of the check that produced it

    @property
    def warning(self) -> bool:
        return self.ok and self.name.startswith("WARNING")

    def as_dict(self) -> dict:
        return {"ok": self.ok, "name": self.name, "detail": self.detail, "check": self.check}


@dataclass
class Context:
    root: Path                         # project root (read-only for checks)
    build: Path                        # every generated file goes here
    paths: dict[str, str] = field(default_factory=dict)
    python: str = "python3"            # interpreter of the project's own scripts
    results: list[Result] = field(default_factory=list)
    current: str = ""
    state_dir: Path | None = None

    # -- helpers used by the check modules (same semantics as the bass-interface script)
    def fmt(self, s: str) -> str:
        for k, v in self.paths.items():
            s = s.replace("{" + k + "}", str(v))
        return s.replace("{python}", self.python)

    def path(self, rel: str) -> Path:
        p = Path(self.fmt(rel))
        return p if p.is_absolute() else self.root / p

    def ok(self, name: str, detail: str = "") -> None:
        self.results.append(Result(True, name, detail, self.current))

    def fail(self, name: str, detail: str = "") -> None:
        self.results.append(Result(False, name, detail, self.current))

    def check(self, cond, name: str, detail: str = "") -> bool:
        (self.ok if cond else self.fail)(name, detail)
        return bool(cond)

    def warn(self, name: str, detail: str = "") -> None:
        self.results.append(Result(True, f"WARNING: {name}", detail, self.current))

    def out(self, *parts: str) -> Path:
        p = self.build.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


def load_all() -> dict[str, Callable]:
    for m in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{m.name}")
    return REGISTRY


def run_check(ctx: Context, name: str, params: dict | None = None) -> list[Result]:
    load_all()
    start = len(ctx.results)
    ctx.current = name
    fn = REGISTRY.get(name)
    if fn is None:
        ctx.fail(f"unknown check '{name}'", f"known: {sorted(REGISTRY)}")
    else:
        try:
            fn(ctx, **(params or {}))
        except Exception:  # a crashing check is a failing check
            ctx.fail(f"check '{name}' ran", traceback.format_exc()[-1500:])
    return ctx.results[start:]


def format_results(results: list[Result], phase: str) -> str:
    """Same text layout as the bass-interface check script."""
    lines = []
    for r in results:
        lines.append(f"{'PASS' if r.ok else 'FAIL'}  {r.name}" + (
            f"\n      {r.detail}" if r.detail and not r.ok else (f"  ({r.detail})" if r.detail else "")))
    failed = [r for r in results if not r.ok]
    lines.append(f"\n{len(results) - len(failed)}/{len(results)} checks passed for phase '{phase}'.")
    return "\n".join(lines)
