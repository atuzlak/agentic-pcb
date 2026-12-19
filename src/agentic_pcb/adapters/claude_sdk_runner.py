"""One headless Claude session through the Claude Agent SDK (``pip install claude-agent-sdk``, MIT).

Started by the run driver as its own process (launcher ``claude-sdk`` in data/launchers.yaml):

    python -m agentic_pcb.adapters.claude_sdk_runner --prompt-file P --cwd ROOT [--model M] [--effort E]
        --permission-mode acceptEdits --allowed-tools Read,Grep,Glob,Edit,Write,Bash
        [--max-turns N] [--max-budget-usd X]

It prints one JSON object in the shape of ``claude -p --output-format json`` (``result``,
``total_cost_usd``, ``modelUsage``, ``usage``, ``num_turns``, ``is_error``, ``subtype``), so the same
parser reads both. Exit code 0: the session ran (``is_error`` says how it ended); 2: nothing was
started (SDK missing, no API key, CLI not found).

By default the runner refuses to start without ``ANTHROPIC_API_KEY``: without a key the session
runs on the Claude Code login of this machine, and what that is billed to depends on the account.
``--allow-login`` or ``AGENTIC_PCB_CLAUDE_AUTH=login`` in the environment lifts that on purpose.

Written against claude-agent-sdk 0.2.199 (``query``, ``ClaudeAgentOptions``, ``ResultMessage``); the
import and the option names were checked with that version installed. No session was started.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path


def build_options(a, sdk):
    kw = {"cwd": a.cwd, "permission_mode": a.permission_mode,
          "allowed_tools": [t.strip() for t in a.allowed_tools.split(",") if t.strip()],
          "setting_sources": [s.strip() for s in a.setting_sources.split(",") if s.strip()],
          "env": {"AGENTIC_PCB_DRIVER": "1"},
          # The SDK's default limit for one stream-json message is 1 MB; a tool result with a rendered schematic
          # page (base64 PNG) exceeds it and kills the session (pilot-01, schematic review, 2026-12-19).
          "max_buffer_size": 64 * 1024 * 1024}
    if a.model:
        kw["model"] = a.model
    if a.effort:
        kw["effort"] = a.effort
    if a.max_turns:
        kw["max_turns"] = a.max_turns
    if a.max_budget_usd:
        kw["max_budget_usd"] = a.max_budget_usd
    if a.cli_path:
        kw["cli_path"] = a.cli_path
    return sdk.ClaudeAgentOptions(**kw)


async def run(a, sdk) -> dict:
    prompt = Path(a.prompt_file).read_text()
    last_text, result = "", None
    async for msg in sdk.query(prompt=prompt, options=build_options(a, sdk)):
        if isinstance(msg, sdk.AssistantMessage) and getattr(msg, "parent_tool_use_id", None) is None:
            text = "".join(b.text for b in msg.content if isinstance(b, sdk.TextBlock))
            if text.strip():
                last_text = text
        elif isinstance(msg, sdk.ResultMessage):
            result = msg
    if result is None:
        return {"type": "result", "subtype": "no_result", "is_error": True, "result": last_text,
                "error": "the SDK stream ended without a result message"}
    return {"type": "result", "subtype": result.subtype, "is_error": bool(result.is_error),
            "result": result.result if result.result is not None else last_text,
            "total_cost_usd": result.total_cost_usd, "usage": result.usage, "modelUsage": result.model_usage,
            "num_turns": result.num_turns, "duration_ms": result.duration_ms, "session_id": result.session_id,
            "terminal_reason": getattr(result, "terminal_reason", None),
            "api_error_status": getattr(result, "api_error_status", None),
            "error": "; ".join(result.errors) if getattr(result, "errors", None) else None,
            "entrypoint": "claude-agent-sdk " + getattr(sdk, "__version__", "?")}


def fail(why: str) -> int:
    print(json.dumps({"type": "result", "subtype": "not_started", "is_error": True, "result": "", "error": why}))
    return 2


def main(argv=None, sdk=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--cwd", required=True)
    ap.add_argument("--model")
    ap.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--permission-mode", default="dontAsk",
                    choices=["default", "acceptEdits", "plan", "bypassPermissions", "dontAsk", "auto"])
    ap.add_argument("--allowed-tools", default="Read,Grep,Glob")
    ap.add_argument("--setting-sources", default="project",
                    help="which Claude Code settings to load (project: CLAUDE.md/AGENTS.md of the design repo)")
    ap.add_argument("--max-turns", type=int)
    ap.add_argument("--max-budget-usd", type=float)
    ap.add_argument("--cli-path", help="Claude Code binary (default: the one bundled with the SDK, else `claude` on PATH)")
    ap.add_argument("--allow-login", action="store_true",
                    help="start without ANTHROPIC_API_KEY (the session then runs on this machine's Claude Code login)")
    a = ap.parse_args(argv)
    login = a.allow_login or os.environ.get("AGENTIC_PCB_CLAUDE_AUTH", "").lower() == "login"
    if not login and not os.environ.get("ANTHROPIC_API_KEY"):
        return fail("ANTHROPIC_API_KEY is not set: the session would run on the Claude Code login of this machine. "
                    "Export the API key that the run is to be billed to, or set AGENTIC_PCB_CLAUDE_AUTH=login "
                    "to use the login on purpose.")
    if sdk is None:
        try:
            import claude_agent_sdk as sdk
        except ImportError:
            return fail("the Claude Agent SDK is not installed: pip install 'agentic-pcb[claude]' "
                        "(or: pip install claude-agent-sdk)")
    try:
        out = asyncio.run(run(a, sdk))
    except Exception as ex:  # noqa: BLE001  (CLINotFoundError, ProcessError, connection errors: nothing usable ran)
        return fail(f"{type(ex).__name__}: {str(ex)[:400]}")
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
