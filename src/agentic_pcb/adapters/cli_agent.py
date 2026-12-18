"""Headless coding-agent CLIs as adapters: one fresh process per session.

The command comes from ``data/launchers.yaml`` (``launcher.plan``); this module starts it, keeps its
output in ``build/sessions/`` and reads the final message, the token usage and the cost the agent
reports. One parser per output format:

=================  ==========================================================================
``claude_json``    ``claude -p --output-format json`` and the Agent SDK runner (same shape)
``codex_jsonl``    ``codex exec --json`` (JSONL events; ``turn.completed`` carries the usage)
``gemini_json``    ``gemini -p --output-format json`` (``response`` and ``stats.models``)
``opencode_jsonl`` ``opencode run --format json`` (``text`` parts, ``step_finish`` with cost and tokens)
=================  ==========================================================================

Which of these were checked against an installed CLI and which only against the vendor's source or
documentation is recorded in docs/agent_adapters.md.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .. import launcher
from . import Agent, Request, Result


def _lines(text: str):
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except ValueError:
                continue


def parse_claude_json(stdout: str, output: Path | None = None) -> dict:
    """Result message of Claude Code in print mode (also written by adapters/claude_sdk_runner.py)."""
    try:
        d = json.loads(stdout)
    except ValueError:
        d = next((x for x in reversed(list(_lines(stdout))) if x.get("type") == "result" or "result" in x), None)
    if not isinstance(d, dict):
        return {"parsed": False}
    usage = [(m, u) for m, u in (d.get("modelUsage") or {}).items()]
    if not usage and d.get("usage"):
        usage = [(d.get("model", ""), d["usage"])]
    return {"parsed": True, "text": str(d.get("result") or ""), "usage": usage,
            "reported_usd": d.get("total_cost_usd"), "is_error": bool(d.get("is_error")),
            "detail": {k: d.get(k) for k in ("subtype", "num_turns", "duration_ms", "session_id", "terminal_reason",
                                             "api_error_status", "error") if d.get(k) is not None}}


def parse_codex_jsonl(stdout: str, output: Path | None = None) -> dict:
    """``codex exec --json``: thread.started, turn.*, item.*, error. The last agent message is also in the
    ``-o`` file. Cached input tokens are part of ``input_tokens`` and are split off here."""
    events = list(_lines(stdout))
    if not events:
        return {"parsed": False}
    text, usage, errors, model = "", [], [], ""
    for e in events:
        t = e.get("type")
        if t == "item.completed" and (e.get("item") or {}).get("type") == "agent_message":
            text = (e["item"].get("text") or "")
        elif t == "turn.completed":
            u = e.get("usage") or {}
            cached = u.get("cached_input_tokens", 0) or 0
            usage.append((model, {"input_tokens": max(0, (u.get("input_tokens", 0) or 0) - cached),
                                  "cache_read_input_tokens": cached,
                                  "cache_creation_input_tokens": u.get("cache_write_input_tokens", 0) or 0,
                                  "output_tokens": u.get("output_tokens", 0) or 0}))
        elif t in ("turn.failed", "error"):
            errors.append(str((e.get("error") or {}).get("message") or e.get("message") or e)[:300])
    if output and output.is_file() and output.read_text().strip():
        text = output.read_text()
    return {"parsed": True, "text": text, "usage": usage, "reported_usd": None, "is_error": bool(errors),
            "detail": {"errors": errors[:5], "turns": len(usage)}}


def parse_gemini_json(stdout: str, output: Path | None = None) -> dict:
    try:
        d = json.loads(stdout)
    except ValueError:
        return {"parsed": False}
    usage = []
    for model, m in ((d.get("stats") or {}).get("models") or {}).items():
        tok = m.get("tokens") or {}
        cached = tok.get("cached", 0) or 0
        usage.append((model, {"input_tokens": max(0, (tok.get("prompt", 0) or 0) - cached),
                              "cache_read_input_tokens": cached,
                              "output_tokens": (tok.get("candidates", 0) or 0) + (tok.get("thoughts", 0) or 0)}))
    return {"parsed": True, "text": str(d.get("response") or ""), "usage": usage, "reported_usd": None,
            "is_error": bool(d.get("error")), "detail": {"error": d.get("error")} if d.get("error") else {}}


def parse_opencode_jsonl(stdout: str, output: Path | None = None) -> dict:
    """``opencode run --format json``: one event per line. ``text`` events carry chunks of a part (keyed by
    the part id); the final message is the text of the last assistant message. ``step_finish`` carries the
    cost opencode computed and the tokens of the step."""
    events = list(_lines(stdout))
    if not events:
        return {"parsed": False}
    parts: dict[str, list] = {}          # part id -> [message id, text]
    order, cost, errors = [], 0.0, []
    tok = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    steps = 0
    for e in events:
        t, part = e.get("type"), e.get("part") or {}
        if t == "text":
            pid = part.get("id") or f"p{len(order)}"
            if pid not in parts:
                parts[pid] = [part.get("messageID"), ""]
                order.append(pid)
            parts[pid][1] += part.get("text") or ""
        elif t == "step_finish":
            steps += 1
            cost += float(part.get("cost") or 0)
            k = part.get("tokens") or {}
            cache = k.get("cache") or {}
            tok["input_tokens"] += k.get("input", 0) or 0
            tok["output_tokens"] += (k.get("output", 0) or 0) + (k.get("reasoning", 0) or 0)
            tok["cache_read_input_tokens"] += cache.get("read", 0) or 0
            tok["cache_creation_input_tokens"] += cache.get("write", 0) or 0
        elif t == "error":
            errors.append(str((e.get("error") or {}).get("message") or e)[:300])
    last = parts[order[-1]][0] if order else None
    text = "".join(parts[p][1] for p in order if parts[p][0] == last)
    return {"parsed": True, "text": text, "usage": [("", tok)] if steps else [], "reported_usd": cost if steps else None,
            "is_error": bool(errors), "detail": {"errors": errors[:5], "steps": steps}}


def spent(d: dict) -> bool:
    """Did the session use a model at all (any cost or token count reported)?"""
    if d.get("reported_usd"):
        return True
    return any(isinstance(v, (int, float)) and v for _, u in d.get("usage") or [] for v in u.values())


PARSERS = {"claude_json": parse_claude_json, "codex_jsonl": parse_codex_jsonl, "gemini_json": parse_gemini_json,
           "opencode_jsonl": parse_opencode_jsonl}


class CliAgent(Agent):
    def __init__(self, project, role: str):
        self.project, self.role = project, role
        r = project.variant.role(role)
        self.name, self.model = r["agent"], r.get("model")
        spec = launcher.launchers(project).get(self.name) or {}
        self.provider = r.get("provider") or spec.get("provider") or launcher.provider_of(self.model)
        self.parser = spec.get("usage", "")

    def plan(self, req: Request) -> launcher.Launch:
        return launcher.plan(self.project, self.role, req.phase, req.prompt, kind=req.kind,
                             budget_usd=req.budget_usd, tag=req.tag or None)

    def describe(self, req: Request) -> str:
        return self.plan(req).shell()

    def run(self, req: Request) -> Result:
        plan = self.plan(req)
        log = plan.prompt_file.with_name(plan.prompt_file.name.replace(".prompt.md", ".stdout.txt"))
        if plan.output.exists():
            plan.output.unlink()
        # sessions find `agentic-pcb` (this installation) on PATH and know that the run driver started them
        env = {**os.environ, **(plan.env or {}), "AGENTIC_PCB_DRIVER": "1",
               "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")}
        t0 = time.time()
        try:
            proc = subprocess.run(plan.command, cwd=self.project.root, capture_output=True, text=True,
                                  timeout=req.timeout_s, env=env, stdin=subprocess.DEVNULL)
            code, out, err, timed_out = proc.returncode, proc.stdout, proc.stderr, False
        except FileNotFoundError:
            return Result(ok=False, produced=False, returncode=127, error=f"agent '{self.name}' is not installed "
                          f"(command not found: {plan.command[0]})", meta={"agent": self.name})
        except subprocess.TimeoutExpired as ex:
            code, timed_out = 124, True
            out = ex.stdout.decode(errors="replace") if isinstance(ex.stdout, bytes) else (ex.stdout or "")
            err = ex.stderr.decode(errors="replace") if isinstance(ex.stderr, bytes) else (ex.stderr or "")
        dur = round(time.time() - t0, 1)
        log.write_text(out)
        if err.strip():
            log.with_suffix(".stderr.txt").write_text(err[-20000:])
        parse = PARSERS.get(plan.parser)
        d = parse(out, plan.output) if parse else {"parsed": False}
        meta = {"agent": self.name, "model": self.model, "parser": plan.parser or None, "log": log.name,
                "stderr_tail": err[-400:], **(d.get("detail") or {})}
        if d.get("parsed"):
            text = d["text"]
        elif plan.result.startswith("file:") and plan.output.is_file():
            text = plan.output.read_text()
        else:
            text = out
        usage = [(m or self.model or "", u) for m, u in d.get("usage") or []]
        if timed_out:
            return Result(ok=False, text=text, usage=usage, reported_usd=d.get("reported_usd"), returncode=code,
                          duration_s=dur, error=f"session timed out after {req.timeout_s} s", meta=meta)
        if not d.get("parsed") and code != 0:
            return Result(ok=False, produced=False, text=text, returncode=code, duration_s=dur,
                          error=f"{self.name} exited with code {code}: {(err or out).strip()[-300:]}", meta=meta)
        if d.get("is_error") and not spent(d):
            # an error before any model use (no credentials, rate limit, not started): not an attempt
            return Result(ok=False, produced=False, text=text, returncode=code, duration_s=dur,
                          error=f"{self.name} did not run: {json.dumps(d.get('detail'), default=str)[:400]}", meta=meta)
        ok = code == 0 and not d.get("is_error")
        why = "" if ok else f"{self.name} ended with an error (exit code {code}, {d.get('detail')})"
        if not parse:
            meta["usage_unknown"] = True       # no parser for this agent: the cost of the session is not known
        return Result(ok=ok, text=text, usage=usage, reported_usd=d.get("reported_usd"), returncode=code,
                      duration_s=dur, error=why, produced=bool(d.get("parsed")) or code == 0, meta=meta)
