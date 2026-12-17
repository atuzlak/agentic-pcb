import pytest

from conftest import make_project
from agentic_pcb import budget
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

USAGE = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_input_tokens": 2_000_000,
         "cache_creation": {"ephemeral_5m_input_tokens": 400_000, "ephemeral_1h_input_tokens": 100_000}}


def test_price_table_and_cost():
    p = budget.load_prices()
    son = budget.resolve(p, "sonnet")
    assert (son.input, son.output, son.cache_read, son.cache_write_5m, son.cache_write_1h) == (2, 10, 0.1, 2.5, 4)
    # 1M in * 2 + 0.1M out * 10 + 2M cache read * 0.1 + 0.4M * 2.5 + 0.1M * 4 = 2 + 1 + 0.2 + 1 + 0.4
    assert budget.cost(son, USAGE) == pytest.approx(4.6)
    assert budget.resolve(p, "claude-opus-5-5-20261101").model == "claude-opus-5-5"
    assert budget.resolve(p, "gpt-unknown") is None


def test_run_pauses_at_cap_and_resume_needs_budget(tmp_path):
    var = "name: b\nrequire_toolchain_gate: false\nbudget_usd_per_run: 5\nbudget_usd_per_month: 100\n"
    cfg = make_project(tmp_path, "phases:\n  a: {deps: []}\n", variant=var)
    e = Engine(Project.load(config=cfg))
    e.state.start_run("r1", {"toolchain_ok": True})
    e.rec.run_id = "r1"
    r = e.record_usage("schematic", "sonnet", USAGE)
    assert r["ok"] and r["run_usd"] == pytest.approx(4.6)
    r = e.record_usage("reviewer", "sonnet", USAGE)
    assert not r["ok"]
    e2 = Engine(Project.load(config=cfg))                       # state survives: resumable
    assert e2.state.data["run"]["paused"].startswith("run budget reached")
    ok, why = e2.can_start_session()
    assert not ok
    ok, msg = e2.resume()
    assert not ok and "still no budget" in msg
    assert (cfg.parent / "build" / "ledger").is_dir()
    s = e2.summary()
    assert s["cost_usd"] == pytest.approx(9.2) and s["cost_per_completed_board"] is None
