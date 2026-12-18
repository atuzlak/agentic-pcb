"""API cost control: price table, usage -> USD, per-run cap, calendar-month ledger.

Usage comes from the agents' own reports (Claude Code JSON results and session transcripts;
other agents' usage blocks can be mapped the same way). When the run or the month reaches its
cap, the run is paused: the state is saved, no new session is started, the stop guard lets the
agent stop, and ``agentic-pcb resume`` continues once there is budget again.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from .config import PKG

TOKEN_KEYS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")


@dataclass
class Price:
    model: str
    input: float
    output: float
    cache_read: float
    cache_write_5m: float
    cache_write_1h: float
    web_search: float = 0.0


def load_prices(path: str | Path | None = None) -> dict[str, Price]:
    p = Path(path) if path else PKG / "data" / "token_prices.csv"
    out: dict[str, Price] = {}
    with open(p, newline="") as f:
        for r in csv.DictReader(f):
            def num(k, default=0.0):
                return float(r[k]) if r.get(k) not in (None, "") else default
            pr = Price(r["model"], num("input"), num("output"), num("cache_read", num("input") * 0.1),
                       num("cache_write_5m", num("input") * 1.25), num("cache_write_1h", num("input") * 2),
                       num("web_search_per_request"))
            out[r["model"]] = pr
            for a in (r.get("aliases") or "").split():
                out[a] = pr
    return out


def resolve(prices: dict[str, Price], model: str | None) -> Price | None:
    if not model:
        return None
    if model in prices:
        return prices[model]
    for k, v in prices.items():          # dated ids such as claude-opus-5-5-20261101
        if model.startswith(k):
            return v
    if "/" in model:                     # harness ids such as anthropic/claude-sonnet-5-5
        return resolve(prices, model.split("/", 1)[1])
    return None


def normalise_usage(u: dict) -> dict:
    """Anthropic-style usage block -> {input, output, cache_read, cache_write_5m, cache_write_1h, web_search}."""
    cc = u.get("cache_creation") or {}
    w5 = cc.get("ephemeral_5m_input_tokens")
    w1 = cc.get("ephemeral_1h_input_tokens", 0)
    if w5 is None:                       # only the total is reported: count it as 5-minute writes
        w5 = u.get("cache_creation_input_tokens", 0) - (w1 or 0)
    stu = u.get("server_tool_use") or {}
    return {"input": u.get("input_tokens", u.get("inputTokens", 0)) or 0,
            "output": u.get("output_tokens", u.get("outputTokens", 0)) or 0,
            "cache_read": u.get("cache_read_input_tokens", u.get("cacheReadInputTokens", 0)) or 0,
            "cache_write_5m": max(0, w5 or u.get("cacheCreationInputTokens", 0) or 0),
            "cache_write_1h": w1 or 0,
            "web_search": stu.get("web_search_requests", u.get("webSearchRequests", 0)) or 0}


def cost(price: Price, usage: dict) -> float:
    n = normalise_usage(usage) if "input_tokens" in usage or "inputTokens" in usage else usage
    usd = sum(n.get(k, 0) * getattr(price, k) for k in TOKEN_KEYS) / 1e6
    return usd + n.get("web_search", 0) * price.web_search


def usage_from_claude_json(result: dict) -> list[tuple[str, dict]]:
    """`claude -p --output-format json` result -> [(model, usage)] (per model when reported)."""
    mu = result.get("modelUsage") or {}
    if mu:
        return [(m, u) for m, u in mu.items()]
    return [(result.get("model", ""), result.get("usage", {}))]


def usage_from_transcript(path: Path, start_line: int = 0) -> tuple[list[tuple[str, dict]], int]:
    """Claude Code session transcript (JSONL) -> [(model, usage)] per assistant message, next line."""
    out, seen, n = [], set(), start_line
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    for line in lines[start_line:]:
        n += 1
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        msg = ev.get("message") or {}
        if ev.get("type") != "assistant" or not msg.get("usage"):
            continue
        mid = msg.get("id") or ev.get("uuid")
        if mid in seen:                  # streamed messages repeat their usage
            continue
        seen.add(mid)
        out.append((msg.get("model", ""), msg["usage"]))
    return out, n


class Ledger:
    """Month ledger in build/ledger/<YYYY-MM>.jsonl: one line per recorded usage. With ``shared`` (a folder
    outside the project) several projects and benchmark workspaces add to the same month, so the month and
    provider caps hold across all of them; lines are appended, one short write each."""

    def __init__(self, build: Path, shared: str | Path | None = None):
        self.dir = Path(shared).expanduser() if shared else build / "ledger"

    def month_file(self, when: dt.date | None = None) -> Path:
        d = when or dt.date.today()
        return self.dir / f"{d:%Y-%m}.jsonl"

    def add(self, entry: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.month_file(), "a") as f:
            f.write(json.dumps(entry) + "\n")

    def entries(self, when: dt.date | None = None) -> list[dict]:
        p = self.month_file(when)
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.is_file() else []

    def month_usd(self, when: dt.date | None = None) -> float:
        return sum(e.get("usd", 0.0) for e in self.entries(when))

    def run_usd(self, run_id: str) -> float:
        return sum(e.get("usd", 0.0) for p in sorted(self.dir.glob("*.jsonl")) for e in
                   (json.loads(l) for l in p.read_text().splitlines() if l.strip()) if e.get("run") == run_id)


PROVIDER_PREFIXES = [("claude", "anthropic"), ("anthropic/", "anthropic"), ("gpt", "openai"), ("o3", "openai"),
                     ("o4", "openai"), ("codex", "openai"), ("openai/", "openai"), ("gemini", "google"),
                     ("google/", "google"), ("grok", "xai"), ("xai/", "xai"), ("vllm/", "local"),
                     ("local/", "local"), ("hosted_vllm/", "local"), ("ollama/", "local")]


def provider_of(model: str | None) -> str:
    """Provider of a model id (for per-provider caps). Unknown ids count as 'other'."""
    m = (model or "").lower()
    for pre, prov in PROVIDER_PREFIXES:
        if m.startswith(pre):
            return prov
    if "/" in m:
        return m.split("/", 1)[0]
    return "other"


def provider_month_usd(ledger: "Ledger", provider: str) -> float:
    return sum(e.get("usd", 0.0) for e in ledger.entries() if provider_of(e.get("model")) == provider)


def headroom(run_usd: float, month_usd: float, per_run: float | None, per_month: float | None) -> tuple[bool, str]:
    if per_run is not None and run_usd >= per_run:
        return False, f"run budget reached: USD {run_usd:.2f} of {per_run:g}"
    if per_month is not None and month_usd >= per_month:
        return False, f"monthly budget reached: USD {month_usd:.2f} of {per_month:g}"
    return True, ""
