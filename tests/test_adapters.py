"""Output parsers of the agent adapters and the Agent SDK runner.

The sample outputs below are written by hand in the shape the vendors document (docs/agent_adapters.md
names the sources). They are not captures of real sessions: no agent was started to make them.
"""
import json
import types

import pytest

from agentic_pcb import budget
from agentic_pcb.adapters import claude_sdk_runner, cli_agent


def jl(*events):
    return "\n".join(json.dumps(e) for e in events) + "\n"


def test_claude_json():
    out = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "all done\n\nVERDICT: PASS",
                      "num_turns": 12, "duration_ms": 61000, "total_cost_usd": 1.25, "session_id": "s1",
                      "usage": {"input_tokens": 10, "output_tokens": 20},
                      "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 1000, "outputTokens": 200,
                                                           "cacheReadInputTokens": 5000,
                                                           "cacheCreationInputTokens": 300, "costUSD": 1.2},
                                     "claude-haiku-5-5": {"inputTokens": 50, "outputTokens": 5, "costUSD": 0.05}}})
    d = cli_agent.parse_claude_json(out)
    assert d["parsed"] and d["text"].endswith("VERDICT: PASS") and d["reported_usd"] == 1.25 and not d["is_error"]
    assert [m for m, _ in d["usage"]] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    n = budget.normalise_usage(d["usage"][0][1])
    assert (n["input"], n["output"], n["cache_read"], n["cache_write_5m"]) == (1000, 200, 5000, 300)
    assert d["detail"]["num_turns"] == 12
    # an error result (budget of the session reached) is parsed, and flagged
    err = cli_agent.parse_claude_json(json.dumps({"type": "result", "subtype": "error_max_budget_usd",
                                                  "is_error": True, "total_cost_usd": 5.0}))
    assert err["parsed"] and err["is_error"] and err["detail"]["subtype"] == "error_max_budget_usd"
    assert cli_agent.parse_claude_json("claude: command failed")["parsed"] is False


def test_codex_jsonl(tmp_path):
    out = jl({"type": "thread.started", "thread_id": "t1"}, {"type": "turn.started"},
             {"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": "first"}},
             {"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "ls"}},
             {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "final answer"}},
             {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 400,
                                                  "output_tokens": 50, "reasoning_output_tokens": 20}})
    d = cli_agent.parse_codex_jsonl("some banner line\n" + out)
    assert d["parsed"] and d["text"] == "final answer" and not d["is_error"] and d["reported_usd"] is None
    assert d["usage"] == [("", {"input_tokens": 600, "cache_read_input_tokens": 400,
                                "cache_creation_input_tokens": 0, "output_tokens": 50})]
    last = tmp_path / "last.md"
    last.write_text("message from the -o file\n")
    assert cli_agent.parse_codex_jsonl(out, last)["text"] == "message from the -o file\n"
    bad = cli_agent.parse_codex_jsonl(jl({"type": "turn.failed", "error": {"message": "rate limit"}}))
    assert bad["is_error"] and bad["detail"]["errors"] == ["rate limit"]
    assert cli_agent.parse_codex_jsonl("")["parsed"] is False


def test_gemini_json():
    out = json.dumps({"response": "the review\n\nVERDICT: FAIL",
                      "stats": {"models": {"gemini-3-pro": {"tokens": {"prompt": 900, "candidates": 100,
                                                                         "cached": 300, "thoughts": 40}}}}})
    d = cli_agent.parse_gemini_json(out)
    assert d["parsed"] and d["text"].endswith("VERDICT: FAIL")
    assert d["usage"] == [("gemini-3-pro", {"input_tokens": 600, "cache_read_input_tokens": 300,
                                            "output_tokens": 140})]
    assert cli_agent.parse_gemini_json(json.dumps({"error": {"type": "AuthError", "message": "no key"}}))["is_error"]


def test_opencode_jsonl():
    out = jl({"type": "step_start", "sessionID": "s", "part": {"id": "p0"}},
             {"type": "text", "sessionID": "s", "part": {"id": "p1", "messageID": "m1", "type": "text", "text": "thinking aloud"}},
             {"type": "step_finish", "sessionID": "s", "part": {"reason": "tool-calls", "cost": 0.02,
              "tokens": {"input": 500, "output": 40, "reasoning": 10, "cache": {"read": 100, "write": 20}}}},
             {"type": "text", "sessionID": "s", "part": {"id": "p2", "messageID": "m2", "type": "text", "text": "final "}},
             {"type": "text", "sessionID": "s", "part": {"id": "p2", "messageID": "m2", "type": "text", "text": "message"}},
             {"type": "step_finish", "sessionID": "s", "part": {"reason": "stop", "cost": 0.03,
              "tokens": {"input": 700, "output": 60, "reasoning": 0, "cache": {"read": 300, "write": 0}}}})
    d = cli_agent.parse_opencode_jsonl(out)
    assert d["parsed"] and d["text"] == "final message" and d["reported_usd"] == pytest.approx(0.05)
    assert d["usage"] == [("", {"input_tokens": 1200, "output_tokens": 110, "cache_read_input_tokens": 400,
                                "cache_creation_input_tokens": 20})]
    assert cli_agent.parse_opencode_jsonl(jl({"type": "error", "error": {"message": "boom"}}))["is_error"]


def test_every_launcher_with_a_usage_parser_has_one():
    from agentic_pcb import launcher
    for name, spec in launcher.launchers().items():
        assert spec.get("usage", "") in ("", *cli_agent.PARSERS), name
    assert launcher.launchers()["claude-sdk"]["usage"] == "claude_json"


def test_price_lookup_for_harness_model_ids():
    prices = budget.load_prices(None)
    assert budget.resolve(prices, "anthropic/claude-sonnet-5-5") == budget.resolve(prices, "claude-sonnet-5-5")
    assert budget.resolve(prices, "local/replay-synthetic") is None


# ---------------------------------------------------------------- Agent SDK runner (no session is started)
class FakeSDK:
    """Stands in for claude_agent_sdk: same names, canned messages."""
    __version__ = "fake"

    class TextBlock:
        def __init__(self, text):
            self.text = text

    class AssistantMessage:
        def __init__(self, text, parent=None):
            self.content, self.parent_tool_use_id = [FakeSDK.TextBlock(text)], parent

    class ResultMessage:
        def __init__(self, **kw):
            self.__dict__.update({"subtype": "success", "is_error": False, "result": None, "total_cost_usd": 0.7,
                                  "usage": {"input_tokens": 5}, "num_turns": 4, "duration_ms": 9, "session_id": "s",
                                  "model_usage": {"claude-sonnet-5-5": {"inputTokens": 5, "outputTokens": 1,
                                                                        "costUSD": 0.7}},
                                  "errors": None, **kw})

    def __init__(self, messages=None, raises=None):
        self.messages, self.raises, self.seen = messages, raises, {}

    def ClaudeAgentOptions(self, **kw):
        self.seen["options"] = kw
        return types.SimpleNamespace(**kw)

    def query(self, *, prompt, options):
        self.seen["prompt"] = prompt
        sdk = self

        async def gen():
            if sdk.raises:
                raise sdk.raises
            for m in sdk.messages or [FakeSDK.AssistantMessage("subagent text", parent="tool1"),
                                      FakeSDK.AssistantMessage("review text\n\nVERDICT: PASS"),
                                      FakeSDK.ResultMessage()]:
                yield m
        return gen()


def runner_args(tmp_path, *more):
    pf = tmp_path / "prompt.md"
    pf.write_text("do the phase")
    return ["--prompt-file", str(pf), "--cwd", str(tmp_path), "--model", "claude-sonnet-5-5", "--effort", "medium",
            "--permission-mode", "acceptEdits", "--allowed-tools", "Read,Edit,Bash", "--max-turns", "50",
            "--max-budget-usd", "3.5", *more]


def test_sdk_runner_refuses_without_api_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AGENTIC_PCB_CLAUDE_AUTH", raising=False)
    sdk = FakeSDK()
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=sdk) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["is_error"] and out["subtype"] == "not_started" and "ANTHROPIC_API_KEY" in out["error"]
    assert not sdk.seen                                    # nothing was started
    d = cli_agent.parse_claude_json(json.dumps(out))
    assert d["parsed"] and d["is_error"]


def test_sdk_runner_output_has_the_shape_of_claude_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    sdk = FakeSDK()
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=sdk) == 0
    opts = sdk.seen["options"]
    assert opts["model"] == "claude-sonnet-5-5" and opts["effort"] == "medium" and opts["max_turns"] == 50
    assert opts["max_budget_usd"] == 3.5 and opts["permission_mode"] == "acceptEdits"
    assert opts["allowed_tools"] == ["Read", "Edit", "Bash"] and opts["setting_sources"] == ["project"]
    assert opts["cwd"] == str(tmp_path) and opts["env"] == {"AGENTIC_PCB_DRIVER": "1"}
    assert sdk.seen["prompt"] == "do the phase"
    d = cli_agent.parse_claude_json(capsys.readouterr().out)
    assert d["parsed"] and not d["is_error"] and d["reported_usd"] == 0.7
    assert d["text"] == "review text\n\nVERDICT: PASS"     # the last top-level message, not a subagent's
    assert d["usage"][0][0] == "claude-sonnet-5-5" and d["detail"]["num_turns"] == 4


def test_sdk_runner_login_opt_in_and_failures(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("AGENTIC_PCB_CLAUDE_AUTH", "login")
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=FakeSDK()) == 0
    capsys.readouterr()
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=FakeSDK(raises=RuntimeError("CLI not found"))) == 2
    assert "CLI not found" in json.loads(capsys.readouterr().out)["error"]
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=FakeSDK(messages=[FakeSDK.AssistantMessage("x")])) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["is_error"] and out["subtype"] == "no_result"
    over = FakeSDK(messages=[FakeSDK.ResultMessage(subtype="error_max_budget_usd", is_error=True)])
    assert claude_sdk_runner.main(runner_args(tmp_path), sdk=over) == 0
    assert json.loads(capsys.readouterr().out)["is_error"] is True


def test_sdk_runner_options_are_accepted_by_the_real_sdk(tmp_path):
    """Only when claude-agent-sdk is installed: the option names exist there. No session is started."""
    sdk = pytest.importorskip("claude_agent_sdk")
    import argparse
    a = argparse.Namespace(cwd=str(tmp_path), permission_mode="dontAsk", allowed_tools="Read,Grep",
                           setting_sources="project", model="claude-sonnet-5-5", effort="high", max_turns=10,
                           max_budget_usd=2.0, cli_path=None)
    o = claude_sdk_runner.build_options(a, sdk)
    assert o.permission_mode == "dontAsk" and o.max_budget_usd == 2.0 and o.effort == "high"
    assert o.allowed_tools == ["Read", "Grep"] and o.setting_sources == ["project"] and o.max_turns == 10
    for name in ("query", "AssistantMessage", "TextBlock", "ResultMessage"):
        assert hasattr(sdk, name)
    fields = sdk.ResultMessage.__dataclass_fields__
    assert {"total_cost_usd", "model_usage", "usage", "result", "is_error", "num_turns", "subtype"} <= set(fields)
