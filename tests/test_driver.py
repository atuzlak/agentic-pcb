"""Run driver (`agentic-pcb run`) end to end with the replay agent: no model, no network.

The "recorded design" here is a handful of small text files made up for the test (synthetic); the gates
are the generic file checks. The reference replay of a real design is tests/test_replay_reference.py.
"""
import json
import subprocess
import sys

import pytest
import yaml

from conftest import make_project
from agentic_pcb import driver, launcher
from agentic_pcb.adapters import replay as replay_mod
from agentic_pcb.cli import main
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

PHASES = """
phases:
  architecture:
    agent: architect
    deps: []
    checks:
      - {check: nonempty, paths: [docs/arch.md], min_bytes: 10}
  schematic:
    agent: schematic
    deps: [architecture]
    requirements: "R1-R3"
    checks:
      - {check: exists, paths: [hw/board.sch]}
      - {check: nonempty, paths: [docs/sch_notes.md], min_bytes: 10}
  pcb:
    agent: layout
    deps: [schematic]
    checks:
      - {check: exists, paths: [hw/board.pcb]}
  firmware:
    agent: firmware
    deps: [schematic]
    checks:
      - {check: exists, paths: [fw/NOT_NEEDED.md]}
  docs:
    agent: docs
    deps: [pcb, firmware]
    checks:
      - {check: nonempty, paths: [docs/guide.md], min_bytes: 10}
  final:
    agent: reviewer
    deps: [docs]
    include: [architecture, schematic, pcb, firmware, docs]
"""

FILES = {
    "architecture": {"docs/arch.md": "architecture of the synthetic test design\n"},
    "schematic": {"hw/board.sch": "(sch)\n", "docs/sch_notes.md": "notes on the synthetic schematic\n"},
    "pcb": {"hw/board.pcb": "(pcb)\n"},
    "firmware": {"fw/NOT_NEEDED.md": "no firmware in the synthetic design\n"},
    "docs": {"docs/guide.md": "assembly guide of the synthetic design\n"},
}


def variant(source, inject=(), usd=0.0, cap=None, max_attempts=3, snapshots=False, extra=None):
    v = {"name": "replay-test", "require_toolchain_gate": False, "git_snapshots": snapshots,
         "max_attempts": max_attempts, "roles": {"default": {"agent": "replay"}},
         "replay": {"source": str(source), "inject": list(inject), "synthetic_usd_per_session": usd,
                    "manifest": {"name": "synthetic test design",
                                 "phases": {p: {"copy": list(f)} for p, f in FILES.items()}}}}
    if cap is not None:
        v["budget_usd_per_run"] = cap
    v.update(extra or {})
    return yaml.safe_dump(v)


def project(tmp_path, **kw):
    src = tmp_path / "recorded"
    for files in FILES.values():
        for rel, text in files.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text)
    return make_project(tmp_path, PHASES, variant(src, **kw))


def engine(cfg):
    return Engine(Project.load(config=cfg))


def run(cfg, **kw):
    lines = []
    e = engine(cfg)
    res = driver.Driver(e, execute=True, out=lines.append, **kw).run()
    return e, res, "\n".join(lines)


def events(e, type_):
    return [ev for ev in e.rec.events() if ev["type"] == type_]


def test_dry_run_starts_nothing(tmp_path, capsys):
    cfg = project(tmp_path)
    assert main(["--config", str(cfg), "run"]) == 0
    out = capsys.readouterr().out
    assert "dry run: nothing was started" in out
    assert "replay (no model): copy 1 recorded path(s) of phase 'architecture'" in out
    assert "none (the phase is checked and reviewed" in out          # final has no work session
    e = engine(cfg)
    assert e.state.data["run"] is None and not events(e, "session_start")
    assert not (cfg.parent / "docs").exists()


def test_full_loop_with_injected_failures(tmp_path):
    """All phases to done; one attempt fails its gate, one fails its review, both are retried with findings."""
    cfg = project(tmp_path, inject=[{"phase": "schematic", "attempt": 1, "omit": ["docs/sch_notes.md"]},
                                    {"phase": "pcb", "attempt": 1, "review": "FAIL"}])
    e, res, out = run(cfg)
    assert res["status"] == "complete" and res["exit"] == 0, out
    ph = e.state.data["phases"]
    assert {p: s["status"] for p, s in ph.items()} == dict.fromkeys(ph, "done")
    assert {p: s["attempts"] for p, s in ph.items()} == {"architecture": 1, "schematic": 2, "pcb": 2, "firmware": 1,
                                                        "docs": 1, "final": 1}
    # the gate failure went back to the role as findings, and counted as an attempt
    failed = events(e, "attempt_checks_failed")
    assert [(f["phase"], f["attempt"]) for f in failed] == [("schematic", 1)]
    sess = events(e, "session_start")
    kinds = [(s["phase"], s["kind"], s["attempt"]) for s in sess]
    assert ("schematic", "work", 2) in kinds and ("pcb", "work", 2) in kinds
    assert ("final", "work", 1) not in kinds and ("final", "review", 1) in kinds
    assert len(sess) == 14             # 5 work + 2 repeated work; 7 reviews (schematic's 1st attempt had none)
    verdicts = [(v["phase"], v["verdict"]) for v in events(e, "review_verdict")]
    assert verdicts.count(("pcb", "FAIL")) == 1 and verdicts.count(("pcb", "PASS")) == 1
    assert "injected by the replay configuration" not in (cfg.parent / "reviews" / "pcb.md").read_text()
    assert (cfg.parent / "reviews" / "final.md").read_text().rstrip().endswith("VERDICT: PASS")
    assert "not a design review" in (cfg.parent / "reviews" / "final.md").read_text()
    # order: a phase starts only after its dependencies are done
    done = [d["phase"] for d in events(e, "phase_done")]
    assert done.index("architecture") < done.index("schematic") < min(done.index("pcb"), done.index("firmware"))
    assert done[-2:] == ["docs", "final"]
    stop = events(e, "driver_stop")[-1]
    assert stop["status"] == "complete" and stop["sessions"] == 14
    assert events(e, "run_complete")
    summary = json.loads((e.p.build / "runs" / e.rec.run_id / "summary.json").read_text())
    assert summary["completed"] is True and summary["cost_usd"] == 0
    assert not (e.p.build / "driver" / "schematic.findings.md").exists()     # cleared when the phase is done


def test_findings_reach_the_next_work_session(tmp_path, monkeypatch):
    cfg = project(tmp_path, inject=[{"phase": "architecture", "attempt": 1, "review": "FAIL"}])
    seen = []
    real = replay_mod.ReplayAgent.run

    def spy(self, req):
        seen.append((req.kind, req.phase, req.attempt, req.findings, req.prompt))
        return real(self, req)

    monkeypatch.setattr(replay_mod.ReplayAgent, "run", spy)
    e, res, _ = run(cfg, until="architecture")
    assert res["status"] == "target-reached" and e.state.status("schematic") == "pending"
    work = [s for s in seen if s[0] == "work"]
    assert [w[2] for w in work] == [1, 2]
    assert work[0][3] == "" and "VERDICT: FAIL" in work[1][3] and "injected" in work[1][3]
    assert "## Findings to resolve (from attempt 1)" in work[1][4] and "attempt 2 of at most 3" in work[1][4]


def test_parallel_phases_run_at_the_same_time(tmp_path, monkeypatch):
    import threading
    import time
    cfg = project(tmp_path)
    live, peak, lock = set(), [], threading.Lock()
    real = replay_mod.ReplayAgent.work

    def slow(self, req):
        with lock:
            live.add(req.phase)
            peak.append(set(live))
        time.sleep(0.15)
        res = real(self, req)
        with lock:
            live.discard(req.phase)
        return res

    monkeypatch.setattr(replay_mod.ReplayAgent, "work", slow)
    e, res, _ = run(cfg, max_parallel=2)
    assert res["status"] == "complete"
    assert {"pcb", "firmware"} in peak                       # the two independent phases overlapped
    assert all(len(p) <= 2 for p in peak)
    peak.clear()
    (tmp_path / "serial").mkdir()
    _, res, _ = run(project(tmp_path / "serial"), max_parallel=1)
    assert res["status"] == "complete" and all(len(p) == 1 for p in peak)


def test_blocked_phase_does_not_stop_independent_phases(tmp_path):
    """firmware never passes its gate: blocked after the attempt limit; pcb is finished, docs cannot start."""
    cfg = project(tmp_path, max_attempts=2,
                  inject=[{"phase": "firmware", "attempt": n, "omit": ["fw/NOT_NEEDED.md"]} for n in (1, 2, 3)])
    e, res, out = run(cfg)
    assert res["status"] == "blocked" and res["exit"] == 4, out
    st = {p: s["status"] for p, s in e.state.data["phases"].items()}
    assert st == {"architecture": "done", "schematic": "done", "pcb": "done", "firmware": "blocked",
                  "docs": "pending", "final": "pending"}
    assert e.state.data["phases"]["firmware"]["attempts"] == 2
    assert len([s for s in events(e, "session_start") if s["phase"] == "firmware"]) == 2      # bounded
    blocked = events(e, "phase_blocked")
    assert blocked and blocked[0]["phase"] == "firmware" and "CHECKS FAIL" in blocked[0]["reason"]
    # a later invocation does not start it again
    e, res, _ = run(cfg)
    assert res["status"] == "blocked" and res["sessions"] == 0


def test_budget_pause_and_resume(tmp_path):
    """Synthetic cost of USD 1 per session against a cap of USD 4.5: the run pauses with its state saved,
    `resume` refuses until there is budget again, then the run continues where it stopped."""
    cfg = project(tmp_path, usd=1.0, cap=4.5)
    e, res, out = run(cfg, max_parallel=1)
    assert res["status"] == "paused" and res["exit"] == 3, out
    assert res["sessions"] == 5 and "monthly" not in res["reason"]
    assert e.state.data["run"]["paused"]
    assert e.spend_status()["run_usd"] == 5.0
    st1 = {p: s["status"] for p, s in e.state.data["phases"].items()}
    assert st1["architecture"] == "done" and st1["schematic"] == "done" and st1["final"] == "pending"
    assert events(e, "budget_pause")
    usage = events(e, "usage")
    assert len(usage) == 5 and all(u["synthetic"] and "synthetic" in u["source"] for u in usage)
    assert all(u["priced"] is False and u["priced_by"] == "agent report" for u in usage)
    # paused: another invocation starts nothing
    e, res, _ = run(cfg)
    assert res["status"] == "paused" and res["sessions"] == 0
    assert main(["--config", str(cfg), "resume"]) == 1            # still no budget
    # raise the cap (a person's decision), resume, continue
    var = cfg.parent.parent / "variant.yaml"
    v = yaml.safe_load(var.read_text())
    v["budget_usd_per_run"] = 50
    var.write_text(yaml.safe_dump(v))
    assert main(["--config", str(cfg), "resume"]) == 0
    e, res, out = run(cfg, max_parallel=1)
    assert res["status"] == "complete", out
    total = events(e, "session_start")
    assert len(total) == 11                     # 5 work + 6 reviews: no session was repeated after the pause
    assert e.spend_status()["run_usd"] == 11.0
    assert len({ev["run"] for ev in events(e, "usage")}) == 1     # one run, before and after the pause
    summary = json.loads((e.p.build / "runs" / e.rec.run_id / "summary.json").read_text())
    assert summary["budget_pauses"] >= 1 and summary["cost_per_completed_board"] == 11.0


def test_pause_between_gate_and_review_does_not_repeat_the_work(tmp_path):
    cfg = project(tmp_path, usd=1.0, cap=0.5)            # the first work session already exceeds the cap
    e, res, _ = run(cfg)
    assert res["status"] == "paused" and res["sessions"] == 1
    assert e.state.data["phases"]["architecture"]["driver"] == {"stage": "review", "begun": 1}
    assert len(events(e, "attempt")) == 1
    var = cfg.parent.parent / "variant.yaml"
    v = yaml.safe_load(var.read_text())
    v["budget_usd_per_run"] = 100
    var.write_text(yaml.safe_dump(v))
    assert engine(cfg).resume()[0]
    e, res, _ = run(cfg, until="architecture")
    assert res["status"] == "target-reached" and res["sessions"] == 1          # only the review
    assert len([a for a in events(e, "attempt") if a["phase"] == "architecture"]) == 1


def test_session_limit_stops_and_a_later_call_continues(tmp_path):
    cfg = project(tmp_path)
    e, res, _ = run(cfg, max_sessions=3)
    assert res["status"] == "stopped" and res["exit"] == 6 and res["sessions"] == 3
    e, res, _ = run(cfg)
    assert res["status"] == "complete" and res["sessions"] == 8


def test_commit_per_attempt_and_per_phase(tmp_path):
    cfg = project(tmp_path, snapshots=True, inject=[{"phase": "architecture", "attempt": 1, "review": "FAIL"}])
    root = cfg.parent
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@localhost"]
    subprocess.run(git + ["init", "-q"], check=True)
    (root / ".gitignore").write_text("build/\n.agentic-pcb/\n")
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "init"], check=True)
    e, res, out = run(cfg, until="schematic")
    assert res["status"] == "target-reached", out
    log = subprocess.run(git + ["log", "--format=%s"], capture_output=True, text=True).stdout.splitlines()
    assert [l for l in log if l.startswith("architecture: done after 2 attempts")]
    assert [l for l in log if l.startswith("schematic: done after 1 attempt ")]
    assert "agentic-pcb: architecture attempt 1" in log and "agentic-pcb: architecture attempt 2" in log
    commits = events(e, "phase_commit")
    assert {c["kind"] for c in commits} == {"attempt", "done"} and all(len(c["commit"]) == 40 for c in commits)
    head = subprocess.run(git + ["show", "--stat", "--format=", "HEAD"], capture_output=True, text=True).stdout
    assert "reviews/schematic.md" in head
    assert subprocess.run(git + ["status", "--porcelain"], capture_output=True, text=True).stdout.strip() == ""


# ---------------------------------------------------------------- agents that are real processes
FAKE_AGENT = r'''
import json, os, pathlib, sys
kind, phase, root = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
budget = sys.argv[4] if len(sys.argv) > 4 else ""
assert os.environ.get("AGENTIC_PCB_DRIVER") == "1"
if kind == "work":
    (root / "out").mkdir(exist_ok=True)
    (root / "out" / (phase + ".md")).write_text("work of the fake agent, budget " + budget + "\n")
    text = "done"
else:
    text = "# review by the fake agent\n\nVERDICT: PASS"
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text, "num_turns": 3,
                  "total_cost_usd": 0.5,
                  "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 1000000, "outputTokens": 100000,
                                                       "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                                                       "costUSD": 0.5}}}))
'''


def fake_cli_project(tmp_path, command=None, cap=None):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT)
    phases = "phases:\n  a:\n    agent: architect\n    deps: []\n    checks:\n      - {check: exists, paths: [out/a.md]}\n"
    var = {"name": "fake", "require_toolchain_gate": False, "git_snapshots": False, "max_attempts": 2,
           "roles": {"default": {"agent": "fake", "model": "claude-sonnet-5-5"}}}
    if cap:
        var["budget_usd_per_run"] = cap
    base = command or [sys.executable, str(script)]
    extra = yaml.safe_dump({"launchers": {"fake": {
        "provider": "anthropic", "usage": "claude_json", "result": "stdout_json:result",
        "command": base + ["review", "a", "{root}"],
        "work": base + ["work", "a", "{root}", ["{budget_usd}"]]}}})
    return make_project(tmp_path, phases, yaml.safe_dump(var), extra)


def test_cli_agent_session_usage_and_budget_argument(tmp_path):
    cfg = fake_cli_project(tmp_path, cap=20)
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    assert (cfg.parent / "out" / "a.md").read_text() == "work of the fake agent, budget 20.00\n"
    usage = events(e, "usage")
    # priced from the table (sonnet: USD 2 in, 10 out per million tokens), not from the agent's own figure
    assert [u["usd"] for u in usage] == [3.0, 3.0] and all(u["priced"] for u in usage)
    assert {u["phase"] for u in usage} == {"a"} and [u["kind"] for u in usage] == ["work", "review"]
    ms = events(e, "model_session")
    assert [m["reported_cost_usd"] for m in ms] == [0.5, 0.5] and all(m["ok"] and m["num_turns"] == 3 for m in ms)
    assert (e.p.build / "sessions" / "a-a01-work.stdout.txt").is_file()
    assert "VERDICT: PASS" in (e.p.build / "sessions" / "a-a01-review.prompt.md").read_text()


def test_agent_that_is_not_installed_stops_the_run_without_burning_attempts(tmp_path):
    cfg = fake_cli_project(tmp_path, command=["agentic-pcb-no-such-agent-binary"])
    e, res, out = run(cfg)
    assert res["status"] == "error" and res["exit"] == 5, out
    assert "is not installed" in res["reason"]
    assert e.state.data["phases"]["a"]["attempts"] == 0
    assert len(events(e, "session_start")) == 2            # one retry, then stop
    assert events(e, "driver_error")


def test_reviewer_without_verdict_is_an_error_not_a_pass(tmp_path):
    cfg = fake_cli_project(tmp_path)
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT.replace("VERDICT: PASS", "looks fine to me"))
    e, res, out = run(cfg)
    assert res["status"] == "error" and "no verdict" in res["reason"], out
    assert e.state.status("a") == "active" and e.state.data["phases"]["a"]["attempts"] == 0


def test_work_prompt_and_plan_for_real_agents(tmp_path):
    """The commands the driver would start for the Agent SDK and the CLIs (nothing is started here)."""
    cfg = project(tmp_path, extra={"roles": {"default": {"agent": "claude-sdk", "model": "claude-sonnet-5-5",
                                                         "effort": "medium", "max_turns": 80},
                                             "reviewer": {"agent": "codex", "model": "gpt-5.2-codex"}}})
    p = Project.load(config=cfg)
    prompt = launcher.work_prompt(p, "schematic", "schematic", 2, "- blocker: R1 missing")
    assert "SPEC.md requirements that this phase must cover: R1-R3" in prompt
    assert "Do not write `reviews/`" in prompt and "- blocker: R1 missing" in prompt
    plan = launcher.plan(p, "schematic", "schematic", prompt, kind="work", budget_usd=12.5, tag="t-work")
    c = plan.command
    assert c[:3] == [sys.executable, "-m", "agentic_pcb.adapters.claude_sdk_runner"]
    assert c[c.index("--model") + 1] == "claude-sonnet-5-5" and c[c.index("--effort") + 1] == "medium"
    assert c[c.index("--permission-mode") + 1] == "acceptEdits" and c[c.index("--max-budget-usd") + 1] == "12.50"
    assert c[c.index("--max-turns") + 1] == "80" and c[c.index("--prompt-file") + 1].endswith("t-work.prompt.md")
    assert plan.provider == "anthropic" and plan.parser == "claude_json"
    rev = launcher.plan(p, "reviewer", "schematic", "review it", kind="review", tag="t-review")
    assert rev.command[:2] == ["codex", "exec"] and "read-only" in rev.command and "--json" in rev.command
    assert rev.provider == "openai" and rev.parser == "codex_jsonl"
    lines = []
    assert driver.Driver(Engine(p), out=lines.append).run()["status"] == "dry-run"
    text = "\n".join(lines)
    assert "claude_sdk_runner" in text and "codex exec" in text and "billed to anthropic" in text
    with pytest.raises(KeyError):
        driver.Driver(Engine(p), until="nope")


def test_error_result_without_any_model_use_is_not_an_attempt(tmp_path):
    cfg = fake_cli_project(tmp_path)
    (tmp_path / "fake_agent.py").write_text(
        'import json\nprint(json.dumps({"type": "result", "subtype": "success", "is_error": True, '
        '"api_error_status": 401, "result": "Invalid API key", "total_cost_usd": 0, "num_turns": 1}))\n')
    e, res, out = run(cfg)
    assert res["status"] == "error" and "did not run" in res["reason"] and "401" in res["reason"], out
    assert e.state.data["phases"]["a"]["attempts"] == 0 and not events(e, "usage")


def test_agent_sdk_runner_without_credentials_stops_the_run(tmp_path, monkeypatch):
    """The real runner module as a subprocess, with no API key: it refuses, nothing is started or spent."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AGENTIC_PCB_CLAUDE_AUTH", raising=False)
    phases = "phases:\n  a:\n    agent: architect\n    deps: []\n    checks:\n      - {check: exists, paths: [out/a.md]}\n"
    var = {"name": "sdk", "require_toolchain_gate": False, "git_snapshots": False, "max_attempts": 2,
           "roles": {"default": {"agent": "sdk-nowhere", "model": "claude-haiku-5-5"}}}
    runner = [sys.executable, "-m", "agentic_pcb.adapters.claude_sdk_runner", "--prompt-file", "{prompt_file}",
              "--cwd", "{root}", "--cli-path", "/nonexistent/claude"]      # could not start even with a key
    extra = yaml.safe_dump({"launchers": {"sdk-nowhere": {"provider": "anthropic", "usage": "claude_json",
                                                          "result": "stdout_json:result", "command": runner,
                                                          "work": runner}}})
    cfg = make_project(tmp_path, phases, yaml.safe_dump(var), extra)
    e, res, out = run(cfg)
    assert res["status"] == "error" and res["exit"] == 5, out
    assert "ANTHROPIC_API_KEY is not set" in res["reason"]
    assert e.state.data["phases"]["a"]["attempts"] == 0 and e.spend_status()["run_usd"] == 0


def test_shipped_variants_for_the_driver(tmp_path):
    """`pilot` (first real run: capped, readability reported only) and `redraw-auto` (redraw step) load
    and say what their headers say; the plan of a general-profile project shows the step."""
    from agentic_pcb.config import Variant
    pilot = Variant.load("pilot")
    assert (pilot.budget_usd_per_run, pilot.max_attempts) == (35, 3)       # raised by the user on 2026-12-19
    assert pilot.role("schematic")["agent"] == "claude-sdk" and pilot.role("reviewer")["model"] == "opus"
    assert pilot.raw["check_options"]["schematic_readability"]["min_score"] == 0
    assert pilot.raw["driver"]["max_parallel"] == 1
    auto = Variant.load("redraw-auto")
    assert auto.raw["driver"]["post_work"]["schematic"] == [{"step": "redraw", "adopt": "if_better"}]
    added = [c["check"] for c in auto.raw["gates"]["schematic"]["add"]]
    assert {"netlist_equivalence", "erc_baseline", "schematic_readability"} <= set(added)
    root = tmp_path / "board"
    assert main(["init", str(root), "--variant-name", "redraw-auto"]) == 0
    plan = driver.Driver(engine(root / "agentic-pcb.yaml")).plan_text()
    assert "then:   redraw" in plan and "netlist_equivalence, erc_baseline" in plan
