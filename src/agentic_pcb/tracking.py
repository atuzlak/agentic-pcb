"""Tracking: run configuration, session-log ingestion, time statistics, summary and SQLite export.

Everything stays on the local disk. ``mask`` removes private paths, user and host names from
anything meant for publication. Session-log formats are documented in docs/tracking.md.
"""
from __future__ import annotations

import datetime as dt
import getpass
import hashlib
import json
import os
import platform
import socket
import sqlite3
import subprocess
from pathlib import Path

from . import __version__
from .config import REPO, find_resource

GAP_MIN = 15          # active time: gaps between events shorter than this count (bass-interface paper)


# ------------------------------------------------------------------ privacy

def _private_tokens() -> list[tuple[str, str]]:
    home = str(Path.home())
    pairs = [(home, "~")]
    try:
        pairs.append((getpass.getuser(), "<user>"))
    except Exception:  # noqa: BLE001
        pass
    pairs.append((socket.gethostname(), "<host>"))
    return [(a, b) for a, b in pairs if a and len(a) > 2]


def mask(obj):
    """Recursively replace home paths, user and host names (for anything meant for publication)."""
    toks = _private_tokens()
    if isinstance(obj, str):
        for a, b in toks:
            obj = obj.replace(a, b)
        return obj
    if isinstance(obj, dict):
        return {mask(k): mask(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v) for v in obj]
    return obj


def sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


# ------------------------------------------------------------------ run configuration

def machine() -> dict:
    mem = None
    try:
        mem = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    except (ValueError, OSError, AttributeError):
        pass
    return {"os": platform.platform(), "python": platform.python_version(), "cpus": os.cpu_count(),
            "ram_gb": mem, "host_id": sha(socket.gethostname())[:12]}


def framework_commit() -> str | None:
    if not (REPO / ".git").exists():
        return None
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True)
    return r.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")


def run_config(engine) -> dict:
    p = engine.p
    prompts = {}
    for role in set(p.profile.get("roles", [])) | {"reviewer"}:
        try:
            prompts[f"agents/{role}.md"] = sha(find_resource("agents", role).read_bytes())
        except FileNotFoundError:
            pass
    for frag in p.variant.prompt_fragments:
        f = p.profile_dir / "prompts" / f"{frag}.md"
        if f.is_file():
            prompts[f"prompts/{frag}.md"] = sha(f.read_bytes())
    for name in ("AGENTS.md", "CLAUDE.md"):
        if (p.root / name).is_file():
            prompts[name] = sha((p.root / name).read_bytes())
    hashed = {}
    for rel in ["SPEC.md", f"{p.paths.get('sim', 'sim')}/limits.json"] + list(engine.frozen.data):
        f = p.root / rel
        if f.is_file():
            hashed[rel] = sha(f.read_bytes())
    tc = p.build / "toolchain.json"
    return {"agentic_pcb": __version__, "framework_commit": framework_commit(), "profile": p.profile.get("name"),
            "variant": p.variant.raw, "roles": {r: p.variant.role(r) for r in set(p.variant.roles) | {"reviewer"}},
            "prompt_sha256": prompts, "input_sha256": hashed,
            "toolchain": json.loads(tc.read_text()) if tc.is_file() else None,
            "project_commit": engine.git_commit(), "machine": machine()}


# ------------------------------------------------------------------ tool calls from hooks

def _short_args(tool: str, inp: dict) -> str:
    if tool == "Bash":
        return (inp.get("command") or "")[:160]
    for k in ("file_path", "notebook_path", "path", "pattern", "url", "query"):
        if inp.get(k):
            return f"{k}={str(inp[k])[:160]}"
    return ",".join(sorted(inp))[:160]


def tool_start(engine, data: dict) -> None:
    f = engine.p.state_dir / "pending_tools.json"
    try:
        pend = json.loads(f.read_text())
    except (OSError, ValueError):
        pend = {}
    if data.get("tool_use_id"):
        pend[data["tool_use_id"]] = dt.datetime.now().timestamp()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(pend))


def tool_end(engine, data: dict) -> None:
    f = engine.p.state_dir / "pending_tools.json"
    try:
        pend = json.loads(f.read_text())
    except (OSError, ValueError):
        pend = {}
    t0 = pend.pop(data.get("tool_use_id"), None)
    f.write_text(json.dumps(pend)) if f.parent.exists() else None
    resp = data.get("tool_response") or {}
    code = resp.get("exit_code", resp.get("returnCode")) if isinstance(resp, dict) else None
    err = resp.get("is_error") or resp.get("interrupted") if isinstance(resp, dict) else None
    engine.rec.log("tool_call", tool=data.get("tool_name"), args=_short_args(data.get("tool_name", ""),
                   data.get("tool_input") or {}), duration_s=round(dt.datetime.now().timestamp() - t0, 2) if t0 else None,
                   exit_code=code, error=bool(err), agent=data.get("agent_type") or "main", source="hook")


# ------------------------------------------------------------------ session-log ingestion

def _ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _seen(engine) -> tuple[Path, set]:
    f = engine.p.state_dir / "ingested_ids.json"
    try:
        return f, set(json.loads(f.read_text()))
    except (OSError, ValueError):
        return f, set()


def parse_claude_transcript(lines: list[str]) -> list[dict]:
    """Claude Code session JSONL -> normalised events (model_call, tool_call, api_error)."""
    out, last_user_t, tool_t = [], None, {}
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        t = _ts(ev.get("timestamp"))
        msg = ev.get("message") or {}
        if ev.get("type") == "user":
            for b in msg.get("content") if isinstance(msg.get("content"), list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    start = tool_t.pop(b.get("tool_use_id"), None)
                    out.append({"type": "tool_call", "id": b.get("tool_use_id"), "t": ev.get("timestamp"),
                                "tool": start[1] if start else None, "args": start[2] if start else None,
                                "duration_s": round(t - start[0], 2) if (start and t and start[0]) else None,
                                "error": bool(b.get("is_error")), "source": "claude transcript"})
            last_user_t = t
        elif ev.get("type") == "assistant":
            if ev.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":
                out.append({"type": "api_error", "t": ev.get("timestamp"), "text": str(msg.get("content"))[:300]})
                continue
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tool_t[b.get("id")] = (t, b.get("name"), _short_args(b.get("name", ""), b.get("input") or {}))
            if msg.get("usage"):
                mid = msg.get("id") or ev.get("uuid")
                prev = next((o for o in out if o["type"] == "model_call" and o["id"] == mid), None)
                if prev:        # one API response is written as several lines with the same message id
                    if msg["usage"].get("output_tokens", 0) > prev["usage"].get("output_tokens", 0):
                        prev["usage"] = msg["usage"]
                    continue
                out.append({"type": "model_call", "id": mid, "t": ev.get("timestamp"),
                            "model": msg.get("model"), "usage": msg["usage"], "stop_reason": msg.get("stop_reason"),
                            "latency_s": round(t - last_user_t, 2) if (t and last_user_t) else None,
                            "sidechain": ev.get("isSidechain", False), "session": ev.get("sessionId"),
                            "refusal": msg.get("stop_reason") == "refusal", "source": "claude transcript"})
    return out


def parse_codex_rollout(lines: list[str]) -> list[dict]:
    """Codex CLI rollout JSONL (~/.codex/sessions/...) -> model_call events from token_count records."""
    out, model = [], None
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        p = ev.get("payload") or {}
        if ev.get("type") == "turn_context":
            model = p.get("model", model)
        if ev.get("type") == "event_msg" and p.get("type") == "token_count":
            info = p.get("info") or {}
            u = info.get("last_token_usage") or {}
            if u:
                out.append({"type": "model_call", "t": ev.get("timestamp"), "model": model, "source": "codex rollout",
                            "usage": {"input_tokens": u.get("input_tokens", 0) - u.get("cached_input_tokens", 0),
                                      "cache_read_input_tokens": u.get("cached_input_tokens", 0),
                                      "output_tokens": u.get("output_tokens", 0)},
                            "reasoning_tokens": u.get("reasoning_output_tokens", 0),
                            "rate_limits": p.get("rate_limits")})
        if ev.get("type") == "response_item" and p.get("type") in ("function_call", "local_shell_call", "custom_tool_call"):
            out.append({"type": "tool_call", "t": ev.get("timestamp"), "tool": p.get("name") or p.get("type"),
                        "args": str(p.get("arguments") or p.get("action") or "")[:160], "source": "codex rollout"})
    return out


def parse_gemini_json(data: dict) -> list[dict]:
    """`gemini -p --output-format json` result (stats.models.<model>.tokens) -> model_call events."""
    out = []
    for model, m in ((data.get("stats") or {}).get("models") or {}).items():
        tok = m.get("tokens") or {}
        api = m.get("api") or {}
        out.append({"type": "model_call", "model": model, "source": "gemini json",
                    "usage": {"input_tokens": tok.get("prompt", 0) - tok.get("cached", 0),
                              "cache_read_input_tokens": tok.get("cached", 0),
                              "output_tokens": tok.get("candidates", 0) + tok.get("thoughts", 0)},
                    "requests": api.get("totalRequests"), "errors": api.get("totalErrors"),
                    "latency_s": (api.get("totalLatencyMs") or 0) / 1000 or None})
    return out


def _json_docs(text: str):
    """JSON Lines or concatenated pretty-printed JSON documents (Gemini CLI telemetry outfile)."""
    dec, i, n = json.JSONDecoder(), 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        try:
            doc, i = dec.raw_decode(text, i)
        except ValueError:
            nl = text.find("\n", i)
            i = n if nl < 0 else nl + 1
            continue
        yield doc


def _otel_records(doc: dict):
    if "resourceLogs" in doc:
        for rl in doc["resourceLogs"]:
            for sl in rl.get("scopeLogs", []):
                for rec in sl.get("logRecords", []):
                    yield {a["key"]: next(iter(a.get("value", {}).values()), None)
                           for a in rec.get("attributes", [])}, rec
    elif isinstance(doc.get("attributes"), dict):           # single SDK log record (Gemini outfile)
        yield doc["attributes"], doc


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _secs(v) -> float | None:
    try:
        return float(v) / 1000 if v else None
    except (TypeError, ValueError):
        return None


def parse_otel_file(lines: list[str]) -> list[dict]:
    """OTLP/JSON log records (local collector file exporter, or the Gemini CLI outfile) -> events.
    Event names: claude_code.api_request, gemini_cli.api_response, *.tool_result, gemini_cli.tool_call,
    *.api_error, claude_code.api_refusal (see docs/tracking.md)."""
    out = []
    for doc in _json_docs("\n".join(lines)):
        if not isinstance(doc, dict):
            continue
        for attrs, rec in _otel_records(doc):
            name = str(attrs.get("event.name") or (rec.get("body") or {}).get("stringValue", "") or "")
            if name.endswith("api_request") and "input_tokens" in attrs:
                out.append({"type": "model_call", "model": attrs.get("model"), "source": "otel",
                            "id": attrs.get("request_id"),
                            "usage": {"input_tokens": _int(attrs.get("input_tokens")),
                                      "output_tokens": _int(attrs.get("output_tokens")),
                                      "cache_read_input_tokens": _int(attrs.get("cache_read_tokens")),
                                      "cache_creation_input_tokens": _int(attrs.get("cache_creation_tokens"))},
                            "latency_s": _secs(attrs.get("duration_ms")),
                            "reported_cost_usd": attrs.get("cost_usd")})
            elif name.endswith("api_response") and "input_token_count" in attrs:
                cached = _int(attrs.get("cached_content_token_count"))
                out.append({"type": "model_call", "model": attrs.get("model"), "source": "otel",
                            "usage": {"input_tokens": _int(attrs.get("input_token_count")) - cached,
                                      "cache_read_input_tokens": cached,
                                      "output_tokens": _int(attrs.get("output_token_count"))
                                      + _int(attrs.get("thoughts_token_count"))},
                            "latency_s": _secs(attrs.get("duration_ms"))})
            elif name.endswith("tool_result") or name.endswith("tool_call"):
                out.append({"type": "tool_call", "tool": attrs.get("tool_name") or attrs.get("function_name"),
                            "source": "otel", "id": attrs.get("tool_use_id"),
                            "duration_s": _secs(attrs.get("duration_ms")),
                            "error": str(attrs.get("success")).lower() == "false"})
            elif name.endswith("api_refusal"):
                out.append({"type": "api_error", "source": "otel", "refusal": True, "text": str(attrs)[:300]})
            elif name.endswith("api_error"):
                out.append({"type": "api_error", "source": "otel", "text": str(attrs.get("error"))[:300],
                            "status": attrs.get("status_code")})
    return out


def ingest(engine, kind: str, path: Path, role: str = "orchestrator", start_line: int = 0) -> int:
    text = path.read_text(encoding="utf-8", errors="replace")
    if kind == "claude":
        evs = parse_claude_transcript(text.splitlines()[start_line:])
    elif kind == "codex":
        evs = parse_codex_rollout(text.splitlines()[start_line:])
    elif kind == "gemini":
        evs = parse_gemini_json(json.loads(text))
    elif kind == "otel":
        evs = parse_otel_file(text.splitlines()[start_line:])
    else:
        raise ValueError(f"unknown session log kind {kind}")
    seen_f, seen = _seen(engine)
    n = 0
    for ev in evs:
        key = ev.get("id") and f"{kind}:{ev['id']}"
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        if ev["type"] == "model_call":
            engine.record_usage(role if not ev.get("sidechain") else "subagent", ev.get("model") or "",
                                ev["usage"], source=ev.get("source", kind))
        engine.rec.log(ev.pop("type"), role=role, **{k: v for k, v in ev.items() if k != "usage"})
        n += 1
    seen_f.parent.mkdir(parents=True, exist_ok=True)
    seen_f.write_text(json.dumps(sorted(seen)))
    return n


def ingest_transcript_incremental(engine, data: dict) -> None:
    """Stop/SubagentStop hook: ingest the new part of the session transcript."""
    path = data.get("agent_transcript_path") or data.get("transcript_path")
    if not path or not Path(path).is_file():
        return
    offs = engine.state.data.setdefault("transcript_offsets", {})
    start = offs.get(path, 0)
    n_lines = sum(1 for _ in open(path, encoding="utf-8", errors="replace"))
    ingest(engine, "claude", Path(path), role=data.get("agent_type") or "orchestrator", start_line=start)
    offs[path] = n_lines
    engine.state.save()


# ------------------------------------------------------------------ times, summary, export

def time_stats(events: list[dict], gap_min: float = GAP_MIN) -> dict:
    ts = sorted(t for t in (_ts(e.get("t")) for e in events) if t)
    if len(ts) < 2:
        return {"wall_s": 0, "active_s": 0}
    active = sum(b - a for a, b in zip(ts, ts[1:]) if b - a < gap_min * 60)
    return {"wall_s": round(ts[-1] - ts[0]), "active_s": round(active), "gap_min": gap_min}


def summarise_events(events: list[dict]) -> dict:
    from collections import Counter
    usage = [e for e in events if e["type"] == "usage"]
    by_role, by_model = Counter(), Counter()
    for e in usage:
        by_role[e.get("role")] += e.get("usd", 0)
        by_model[e.get("model")] += e.get("usd", 0)
    checks = [e for e in events if e["type"] == "check"]
    return {"events": dict(Counter(e["type"] for e in events)), **time_stats(events),
            "cost_usd": round(sum(e.get("usd", 0) for e in usage), 4),
            "cost_by_role": {k: round(v, 4) for k, v in by_role.items()},
            "cost_by_model": {k: round(v, 4) for k, v in by_model.items()},
            "model_calls": sum(1 for e in events if e["type"] == "model_call"),
            "tool_calls": sum(1 for e in events if e["type"] == "tool_call"),
            "api_errors": sum(1 for e in events if e["type"] == "api_error"),
            "human_inputs": dict(Counter(e.get("kind") for e in events if e["type"] == "human_input")),
            "check_runs": len(checks), "failed_check_runs": sum(1 for e in checks if not e.get("ok")),
            "review_verdicts": dict(Counter(f"{e.get('phase')}:{e.get('verdict')}" for e in events
                                            if e["type"] == "review_verdict")),
            "phases_done": [e.get("phase") for e in events if e["type"] == "phase_done"],
            "budget_pauses": sum(1 for e in events if e["type"] == "budget_pause")}


def finish_summary(engine) -> dict:
    s = {**engine.summary(), **summarise_events(engine.rec.events())}
    s["cost_per_completed_board"] = s["cost_usd"] if s.get("completed") else None
    out = engine.p.build / "runs" / str(engine.rec.run_id) / "summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(s, indent=1, default=str) + "\n")
    engine.rec.log("summary_written", path=str(out.relative_to(engine.p.build)))
    return s


def export_sqlite(runs_dir: Path, db: Path, public: bool = False) -> int:
    """All run logs -> one SQLite file (tables runs, events) for analysis across runs and variants."""
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.execute("create table runs (run_id text primary key, variant text, profile text, started text, wall_s real, "
                "active_s real, cost_usd real, completed integer, cost_per_completed_board real, model_calls integer, "
                "tool_calls integer, human_inputs integer, human_setup integer, human_continue integer, "
                "review_fail integer, review_pass integer, phases_done integer, summary_json text)")
    con.execute("create table events (run_id text, t text, type text, phase text, role text, model text, usd real, "
                "data_json text)")
    n = 0
    for f in sorted(runs_dir.glob("*.jsonl")):
        evs = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        if public:
            evs = [mask({k: v for k, v in e.items() if not (e["type"] == "human_input" and k == "text")}) for e in evs]
        s = summarise_events(evs)
        start = next((e for e in evs if e["type"] == "run_start"), {})
        var = start.get("variant") or {}
        completed = bool(s["phases_done"]) and any(e["type"] == "run_complete" for e in evs)
        rv = s["review_verdicts"]
        con.execute("insert into runs values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            f.stem, var.get("name") if isinstance(var, dict) else var, start.get("profile"), evs[0]["t"] if evs else None,
            s["wall_s"], s["active_s"], s["cost_usd"], int(completed), s["cost_usd"] if completed else None,
            s["model_calls"], s["tool_calls"], sum(s["human_inputs"].values()), s["human_inputs"].get("setup", 0),
            s["human_inputs"].get("continue", 0), sum(v for k, v in rv.items() if k.endswith(":FAIL")),
            sum(v for k, v in rv.items() if k.endswith(":PASS")), len(s["phases_done"]), json.dumps(s)))
        con.executemany("insert into events values (?,?,?,?,?,?,?,?)", [
            (f.stem, e.get("t"), e.get("type"), e.get("phase"), e.get("role"), e.get("model"), e.get("usd"),
             json.dumps(e, default=str)) for e in evs])
        n += 1
    con.commit()
    con.close()
    return n
