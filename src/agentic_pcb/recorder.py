"""Run recorder: one JSONL event log per run, the data behind workflow comparisons.

Events (``type``): run_start (profile, variant, roles, toolchain versions, git commit), check
(phase, passed/failed counts, failed names), review_launch (agent, model, command, dry run),
review_verdict, phase_done, phase_blocked, freeze/refreeze, guard_block, stop_block,
human_input (kind: design | setup | continue | other), usage (tokens, cost, wall time).
"""
from __future__ import annotations

import datetime as dt
import json
import uuid
from collections import Counter
from pathlib import Path


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Recorder:
    def __init__(self, state_dir: Path, run_id: str | None = None):
        self.dir = state_dir / "runs"
        self.run_id = run_id

    @staticmethod
    def new_id() -> str:
        return dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    @property
    def path(self) -> Path | None:
        return self.dir / f"{self.run_id}.jsonl" if self.run_id else None

    def log(self, type_: str, **data) -> dict:
        ev = {"t": now(), "type": type_, **data}
        if self.path is None:          # no run started: keep a session log so nothing is lost
            self.run_id = "no-run"
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, default=str) + "\n")
        return ev

    def events(self) -> list[dict]:
        if not self.path or not self.path.is_file():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def summary(self) -> dict:
        ev = self.events()
        types = Counter(e["type"] for e in ev)
        human = Counter(e.get("kind", "other") for e in ev if e["type"] == "human_input")
        verdicts = Counter((e.get("phase"), e.get("verdict")) for e in ev if e["type"] == "review_verdict")
        start = ev[0]["t"] if ev else None
        end = ev[-1]["t"] if ev else None
        return {"run_id": self.run_id, "events": dict(types), "human_inputs": dict(human),
                "review_verdicts": {f"{p}:{v}": n for (p, v), n in verdicts.items()},
                "phases_done": [e["phase"] for e in ev if e["type"] == "phase_done"],
                "started": start, "last_event": end}
