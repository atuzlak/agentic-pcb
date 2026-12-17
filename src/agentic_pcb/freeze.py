"""Frozen files: "never weaken a check" enforced by the tool, not by an agent's good will.

When a run starts, the spec and the project config are hashed; when a phase is done, the files
it froze (e.g. sim/limits.json after the schematic phase) are hashed. Every later ``done``
verifies the hashes. A frozen limits file may be re-frozen automatically only if every change
tightens it; anything else needs a person at a terminal.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Frozen:
    def __init__(self, state_dir: Path, root: Path):
        self.file = state_dir / "frozen.json"
        self.root = root
        try:
            self.data = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(self.data, indent=1) + "\n")

    def freeze(self, rel: str, phase: str, when: str) -> dict:
        p = self.root / rel
        entry = {"sha256": sha256(p) if p.is_file() else None, "phase": phase, "frozen_at": when}
        if p.is_file() and rel.endswith(".json"):
            entry["content"] = json.loads(p.read_text())      # needed to judge later changes
        self.data[rel] = entry
        self.save()
        return entry

    def changed(self) -> list[str]:
        out = []
        for rel, e in self.data.items():
            p = self.root / rel
            cur = sha256(p) if p.is_file() else None
            if cur != e["sha256"]:
                out.append(rel)
        return out


def limits_changes(old: dict, new: dict) -> tuple[list[str], list[str]]:
    """Compare two limits files {deck: {meas: {min, max}}} -> (tightened/added, loosened/removed)."""
    tight, loose = [], []
    for deck, meas in old.items():
        if deck not in new:
            loose.append(f"{deck} removed")
            continue
        for name, lim in meas.items():
            nl = new[deck].get(name)
            if nl is None:
                loose.append(f"{deck}:{name} removed")
                continue
            for bound, worse in (("min", lambda a, b: b is None or (a is not None and b < a)),
                                 ("max", lambda a, b: b is None or (a is not None and b > a))):
                a, b = lim.get(bound), nl.get(bound)
                if a == b:
                    continue
                (loose if worse(a, b) else tight).append(f"{deck}:{name} {bound} {a} -> {b}")
    for deck, meas in new.items():
        for name in meas:
            if name not in old.get(deck, {}):
                tight.append(f"{deck}:{name} added")
    return tight, loose


def human_confirms(question: str) -> bool:
    """Only a person at a terminal can confirm; agents run commands without a TTY."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    return input(f"{question} Type 'yes' to confirm: ").strip() == "yes"
