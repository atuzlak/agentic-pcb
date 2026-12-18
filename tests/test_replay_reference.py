"""Replay of the bass-interface reference design through the run driver (no model, no network).

Needs a bass-interface checkout (AGENTIC_PCB_REFERENCE). By default the replay runs up to the schematic
phase (about 4 minutes: ERC and 14 ngspice decks, twice, plus one injected failing attempt). With
AGENTIC_PCB_REPLAY_FULL=1 it runs all ten phases (about 25 minutes; the firmware gate then builds in the
replay project and uses the dependency cache of the checkout, firmware/.deps).
"""
import os
import subprocess

import pytest

from conftest import REPO
from agentic_pcb import driver
from agentic_pcb.adapters import replay
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

pytestmark = pytest.mark.reference


def test_replay_of_the_reference_design(reference, tmp_path):
    full = os.environ.get("AGENTIC_PCB_REPLAY_FULL") == "1"
    cfg = replay.init_project(REPO / "bench" / "replay" / "bass-interface.yaml", reference, tmp_path / "proj")
    assert (cfg.parent / "SPEC.md").read_bytes() == (reference / "SPEC.md").read_bytes()
    e = Engine(Project.load(config=cfg))
    assert e.p.variant.name == "replay-bass-interface" and e.p.variant.role("schematic")["agent"] == "replay"
    lines = []
    res = driver.Driver(e, execute=True, offline=True, until=None if full else "schematic", out=lines.append).run()
    assert res["status"] == ("complete" if full else "target-reached"), "\n".join(lines[-40:])
    ph = e.state.data["phases"]
    assert (ph["architecture"]["status"], ph["architecture"]["attempts"]) == ("done", 1)
    assert (ph["schematic"]["status"], ph["schematic"]["attempts"]) == ("done", 2)      # one injected gate failure
    ev = e.rec.events()
    failed = [x for x in ev if x["type"] == "attempt_checks_failed"]
    assert [(f["phase"], f["attempt"]) for f in failed] == [("schematic", 1)]
    assert failed[0]["failed"] == ["file docs/04_schematic_notes.md"]
    log = subprocess.run(["git", "-C", str(cfg.parent), "log", "--format=%s"], capture_output=True, text=True).stdout
    assert "schematic: done after 2 attempts" in log and "agentic-pcb: schematic attempt 1 (checks fail)" in log
    assert (cfg.parent / "sim" / "limits.json").read_bytes() == (reference / "sim" / "limits.json").read_bytes()
    assert "sim/limits.json" in e.frozen.data                    # frozen when the schematic phase was done
    if full:
        assert all(p["status"] == "done" for p in ph.values())
        assert ph["jlcpcb"]["attempts"] == 2                     # one injected review failure
        assert any(x["type"] == "run_complete" for x in ev)
