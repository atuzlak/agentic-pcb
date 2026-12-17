import json

import pytest

from conftest import make_project
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine
from agentic_pcb.phases import validate

PHASES = """
phases:
  a:
    deps: []
    freeze: [limits.json]
    checks:
      - {check: nonempty, paths: [a.md], min_bytes: 1}
  b:
    deps: [a]
    checks:
      - {check: exists, paths: [b.md]}
  final:
    deps: [b]
    include: [a, b]
"""


def engine(cfg):
    return Engine(Project.load(config=cfg))


def test_graph_validation():
    assert validate({"a": {"deps": ["b"]}, "b": {"deps": ["a"]}})
    assert validate({"a": {"deps": ["zzz"]}})
    assert not validate({"a": {}, "b": {"deps": ["a"]}})


def test_ready_check_done_cycle(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    e = engine(cfg)
    assert e.state.ready(e.p.phases) == ["a"]
    ok, msg = e.done("a")
    assert not ok and "checks fail" in msg
    (root / "a.md").write_text("x")
    (root / "limits.json").write_text(json.dumps({"d.cir": {"gain": {"min": 10, "max": 20}}}))
    ok, msg = e.done("a")
    assert not ok and "VERDICT: PASS" in msg
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("review\n\nVERDICT: PASS\n")
    ok, msg = e.done("a")
    assert ok, msg
    assert e.state.ready(e.p.phases) == ["b"]
    # final includes the checks of a and b
    names = [c["check"] for c in e.p.gate_checks("final")]
    assert names == ["nonempty", "exists"]


def test_frozen_limits_tighten_ok_loosen_refused(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    (root / "a.md").write_text("x")
    lim = root / "limits.json"
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 10, "max": 20}}}))
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("VERDICT: PASS\n")
    (root / "b.md").write_text("b")
    (root / "reviews" / "b.md").write_text("VERDICT: PASS\n")
    e = engine(cfg)
    assert e.done("a")[0]
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 5, "max": 20}}}))      # loosened
    ok, msg = e.done("b")
    assert not ok and "frozen files changed" in msg
    ok, msg = e.refreeze("limits.json")                                          # no TTY in tests
    assert not ok and "loosens" in msg
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 12, "max": 18}, "noise": {"max": 1}}}))  # tightened
    ok, msg = e.refreeze("limits.json")
    assert ok, msg
    assert e.done("b")[0]


def test_blocked_after_attempt_limit(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    (root / "a.md").write_text("x")
    (root / "limits.json").write_text("{}")
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("major: broken\nVERDICT: FAIL\n")
    e = engine(cfg)
    for _ in range(2):
        e.record_verdict("a")
    ok, msg = e.done("a")
    assert not ok and "blocked" in msg
    assert e.state.status("a") == "blocked"
    ev = [x for x in e.rec.events() if x["type"] == "review_verdict"]
    assert ev and ev[0]["findings"][0]["severity"] == "major"


def test_toolchain_gate_required_by_default_variant(tmp_path):
    cfg = make_project(tmp_path, PHASES, variant="name: strict\nrequire_toolchain_gate: true\n")
    ok, msg = engine(cfg).done("a")
    assert not ok and "agentic-pcb start" in msg


def test_variant_gates_add_remove_and_options(tmp_path):
    var = ("name: v\nrequire_toolchain_gate: false\ngates:\n  a:\n    remove: [nonempty]\n    add:\n"
           "      - {check: exists, paths: [z.md]}\ncheck_options:\n  exists: {kind: any}\n")
    e = engine(make_project(tmp_path, PHASES, variant=var))
    assert e.p.gate_checks("a") == [{"check": "exists", "paths": ["z.md"], "kind": "any"}]


def test_unknown_phase_raises(tmp_path):
    e = engine(make_project(tmp_path, PHASES))
    with pytest.raises(KeyError):
        e.run_checks("nope")
