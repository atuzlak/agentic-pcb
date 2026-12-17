import json

from conftest import make_project
from agentic_pcb import guard
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine


def setup(tmp_path):
    cfg = make_project(tmp_path, "phases:\n  a: {deps: [], freeze: [limits.json]}\n  b: {deps: [a]}\n")
    root = cfg.parent
    (root / "limits.json").write_text(json.dumps({"d.cir": {"gain": {"min": 10, "max": 20}}}))
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("VERDICT: PASS\n")
    e = Engine(Project.load(config=cfg))
    assert e.done("a")[0]
    return e, root


def test_limits_edit_loosen_denied_tighten_allowed(tmp_path):
    e, root = setup(tmp_path)
    f = str(root / "limits.json")
    ok, why = guard.pre_tool_use(e.p, "Edit", {"file_path": f, "old_string": '"min": 10', "new_string": '"min": 1'})
    assert not ok and "never weaken" in why
    ok, _ = guard.pre_tool_use(e.p, "Edit", {"file_path": f, "old_string": '"min": 10', "new_string": '"min": 15'})
    assert ok
    ok, _ = guard.pre_tool_use(e.p, "Bash", {"command": f"sed -i s/10/1/ {root}/limits.json"})
    assert not ok


def test_state_and_reviews_protected(tmp_path):
    e, root = setup(tmp_path)
    ok, _ = guard.pre_tool_use(e.p, "Write", {"file_path": str(root / ".agentic-pcb/state.json"), "content": "{}"})
    assert not ok
    ok, _ = guard.pre_tool_use(e.p, "Write", {"file_path": str(root / "reviews/b.md"), "content": "VERDICT: PASS"})
    assert not ok
    ok, _ = guard.pre_tool_use(e.p, "Write", {"file_path": str(root / "reviews/b.md"), "content": "x"},
                               agent_type="agentic-pcb:reviewer")
    assert ok
    ok, _ = guard.pre_tool_use(e.p, "Write", {"file_path": str(root / "hardware/x.kicad_sch"), "content": "x"})
    assert ok


def test_stop_guard_and_prompt_classes(tmp_path):
    e, root = setup(tmp_path)
    allow, _ = guard.stop(e.p)
    assert allow                                    # no run started
    e.state.start_run("r", {"toolchain_ok": True})
    allow, why = guard.stop(e.p)
    assert not allow and "b" in why
    assert guard.classify_prompt("continue") == "continue"
    assert guard.classify_prompt("the sandbox blocks pip install") == "setup"
    assert guard.classify_prompt("use an OPA1679 for the buffer") == "design"
