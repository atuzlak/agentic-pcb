import json

from conftest import REPO

PLUGIN = REPO / "integrations/claude-code"


def test_manifests_parse_and_hooks_call_cli_events():
    from agentic_pcb import cli
    assert json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["name"] == "agentic-pcb"
    mk = json.loads((REPO / ".claude-plugin/marketplace.json").read_text())
    assert mk["plugins"][0]["source"] == "./integrations/claude-code"
    hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]
    events = {h["command"].split()[-1] for v in hooks.values() for m in v for h in m["hooks"]}
    assert events == {"pretooluse", "posttooluse", "stop", "subagent-stop", "prompt"}
    src = (REPO / "src/agentic_pcb/cli.py").read_text()
    assert all(f'"{e}"' in src for e in events)


def test_plugin_agents_in_sync_with_templates():
    for f in (REPO / "agents").glob("*.md"):
        assert (PLUGIN / "agents" / f.name).read_text() == f.read_text(), f"run sync_agents.py ({f.name})"


def test_mcp_server_tools(tmp_path, monkeypatch):
    import argparse
    import asyncio
    import pytest
    pytest.importorskip("mcp")
    from conftest import make_project
    from agentic_pcb.mcp_server import build_server
    cfg = make_project(tmp_path, "phases:\n  a: {deps: []}\n")
    srv = build_server(argparse.Namespace(config=str(cfg), root=None, variant=None, build=None))

    async def go():
        names = [t.name for t in await srv.list_tools()]
        ready = await srv.call_tool("ready", {})
        return names, ready
    names, ready = asyncio.run(go())
    assert names == ["status", "ready", "check", "done", "review", "readability", "budget", "route"]
    assert ready.structured_content == {"result": ["a"]}
