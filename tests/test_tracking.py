import json

from conftest import make_project
from agentic_pcb import tracking
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

TRANSCRIPT = [
    {"type": "user", "timestamp": "2026-12-17T10:00:00Z", "message": {"role": "user", "content": "go"}},
    {"type": "assistant", "timestamp": "2026-12-17T10:00:05Z", "sessionId": "s",
     "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": {"input_tokens": 1000, "output_tokens": 200},
                 "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "kicad-cli version"}}]}},
    {"type": "assistant", "timestamp": "2026-12-17T10:00:05Z",          # second line of the same response
     "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": {"input_tokens": 1000, "output_tokens": 350},
                 "content": []}},
    {"type": "user", "timestamp": "2026-12-17T10:00:07Z",
     "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "10.0.9"}]}},
]


def test_claude_transcript_ingest_and_dedup(tmp_path):
    cfg = make_project(tmp_path, "phases:\n  a: {deps: []}\n")
    e = Engine(Project.load(config=cfg))
    e.state.start_run("r", {"toolchain_ok": True})
    e.rec.run_id = "r"
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in TRANSCRIPT))
    n = tracking.ingest(e, "claude", f)
    assert n == 2                                                       # one model call, one tool call
    assert tracking.ingest(e, "claude", f) == 0                         # ingesting again adds nothing
    calls = [x for x in e.rec.events() if x["type"] == "tool_call"]
    assert calls[0]["tool"] == "Bash" and calls[0]["duration_s"] == 2.0
    usage = [x for x in e.rec.events() if x["type"] == "usage"]
    assert len(usage) == 1 and usage[0]["usd"] > 0
    m = [x for x in e.rec.events() if x["type"] == "model_call"][0]
    assert m["latency_s"] == 5.0


def test_otel_jsonl_and_pretty_printed():
    rec = {"resourceLogs": [{"scopeLogs": [{"logRecords": [{"attributes": [
        {"key": "event.name", "value": {"stringValue": "api_request"}},
        {"key": "model", "value": {"stringValue": "claude-sonnet-5-5"}},
        {"key": "input_tokens", "value": {"stringValue": "100"}},
        {"key": "output_tokens", "value": {"intValue": "20"}},
        {"key": "duration_ms", "value": {"stringValue": "1500"}}]}]}]}]}
    gem = {"attributes": {"event.name": "gemini_cli.api_response", "model": "gemini-x", "input_token_count": 50,
                          "cached_content_token_count": 10, "output_token_count": 5, "thoughts_token_count": 2}}
    text = json.dumps(rec) + "\n" + json.dumps(gem, indent=2) + "\n"
    ev = tracking.parse_otel_file(text.splitlines())
    assert [e["usage"]["output_tokens"] for e in ev] == [20, 7]
    assert ev[0]["latency_s"] == 1.5 and ev[1]["usage"]["input_tokens"] == 40


def test_time_stats_active_gap():
    ev = [{"t": "2026-12-17T10:00:00Z"}, {"t": "2026-12-17T10:10:00Z"}, {"t": "2026-12-17T11:00:00Z"},
          {"t": "2026-12-17T11:05:00Z"}]
    s = tracking.time_stats(ev)
    assert s["wall_s"] == 3900 and s["active_s"] == 900                # the 50-minute gap does not count


def test_mask_and_sqlite(tmp_path):
    from pathlib import Path
    assert "~" in tracking.mask(f"{Path.home()}/x")
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "r1.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"t": "2026-12-17T10:00:00Z", "type": "run_start", "profile": "p", "variant": {"name": "v"}},
        {"t": "2026-12-17T10:01:00Z", "type": "human_input", "kind": "setup", "text": f"{Path.home()} secret"},
        {"t": "2026-12-17T10:02:00Z", "type": "usage", "usd": 1.5, "role": "reviewer", "model": "opus"}]))
    db = tmp_path / "runs.sqlite"
    assert tracking.export_sqlite(runs, db, public=True) == 1
    import sqlite3
    con = sqlite3.connect(db)
    assert con.execute("select cost_usd, human_setup from runs").fetchone() == (1.5, 1)
    assert "secret" not in "".join(r[0] for r in con.execute("select data_json from events"))
