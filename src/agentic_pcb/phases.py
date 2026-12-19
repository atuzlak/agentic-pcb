"""Phase graph (from the profile's phases.yaml) and the run state (JSON in the state folder).

Generalises bass-interface's scripts/phase.py + state/phases.json: same ready/check/done
semantics, plus attempts, a blocked state after the attempt limit, and a recorded run.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .recorder import now


class GraphError(ValueError):
    pass


def validate(phases: dict) -> list[str]:
    """Unknown dependencies or includes, cycles -> list of problems (empty = fine)."""
    errs = []
    for n, p in phases.items():
        for d in p.get("deps", []) + p.get("include", []):
            if d not in phases:
                errs.append(f"{n}: unknown phase '{d}'")
    seen, stack = set(), set()

    def visit(n):
        if n in stack:
            errs.append(f"dependency cycle through '{n}'")
            return
        if n in seen or n not in phases:
            return
        stack.add(n)
        for d in phases[n].get("deps", []):
            visit(d)
        stack.discard(n)
        seen.add(n)

    for n in phases:
        visit(n)
    return errs


def topo_order(phases: dict) -> list[str]:
    out, done = [], set()
    while len(out) < len(phases):
        progress = False
        for n, p in phases.items():
            if n not in done and all(d in done for d in p.get("deps", [])):
                out.append(n)
                done.add(n)
                progress = True
        if not progress:
            raise GraphError("cycle in phase graph")
    return out


@dataclass
class State:
    path: Path
    data: dict
    names: list = field(default_factory=list)      # the phases of the project (inside its scope)

    @classmethod
    def load(cls, state_dir: Path, phases: dict) -> "State":
        p = state_dir / "state.json"
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            data = {}
        data.setdefault("run", None)
        data.setdefault("phases", {})
        for n in phases:
            data["phases"].setdefault(n, {"status": "pending", "attempts": 0})
        return cls(p, data, list(phases))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2) + "\n")

    def status(self, phase: str) -> str:
        return self.data["phases"][phase]["status"]

    def set(self, phase: str, **kv):
        self.data["phases"][phase].update(kv)
        self.save()

    def ready(self, phases: dict) -> list[str]:
        return [n for n in topo_order(phases)
                if self.status(n) not in ("done", "blocked")
                and all(self.status(d) == "done" for d in phases[n].get("deps", []))]

    def all_done(self) -> bool:
        """Every phase of the project is done. A phase that the state file still holds but the project no longer
        has (outside a changed scope) does not count."""
        names = self.names or list(self.data["phases"])
        return all(self.data["phases"][n]["status"] == "done" for n in names)

    def start_run(self, run_id: str, info: dict):
        self.data["run"] = {"id": run_id, "started": now(), **info}
        self.save()
