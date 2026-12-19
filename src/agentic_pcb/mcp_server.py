"""MCP server (stdio): the CLI's functions for any MCP-capable agent (Codex, Gemini CLI, Grok
Build/Cursor, Claude Code, ...). Built on the official MCP Python SDK (``pip install
agentic-pcb[mcp]``, SDK 2.x: ``MCPServer``). The gates stay in the core: ``done`` here is the
same function as ``agentic-pcb done``, and ``review`` is always a dry run over MCP.
"""
from __future__ import annotations

import json


def build_server(project_args):
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    from . import checks as C
    from .config import Project
    from .gates import Engine

    def engine() -> Engine:
        return Engine(Project.load(config=project_args.config, root=project_args.root,
                                   variant=project_args.variant, build=project_args.build))

    srv = MCPServer("agentic-pcb", instructions=(
        "Gated PCB design workflow. Use `ready` to see which phase to work on, `check` while working, "
        "`done` when the phase's checks pass and its independent review says PASS. Never edit limits or "
        "frozen files to make a check pass."))
    ro = ToolAnnotations(readOnlyHint=True)

    @srv.tool(annotations=ro)
    def status() -> dict:
        """Phases with status and attempts, run id, cost against the budget caps."""
        e = engine()
        from .scope import label
        return {"run": e.state.data.get("run"), "scope": label(e.p.scope), "fab": e.p.fab,
                "phases": {n: e.state.data["phases"][n] for n in e.p.phases}, "cost": e.spend_status()}

    @srv.tool(annotations=ro)
    def ready() -> list[str]:
        """Phases whose dependencies are done and that can start now (empty if the run is paused)."""
        e = engine()
        ok, _ = e.can_start_session()
        return e.state.ready(e.p.phases) if ok else []

    @srv.tool()
    def check(phase: str) -> dict:
        """Run the gate checks of one phase; outputs go to build/."""
        e = engine()
        phase = e.p.phase_key(phase)
        ok, results = e.run_checks(phase)
        return {"phase": phase, "ok": ok, "results": [r.as_dict() for r in results],
                "text": C.format_results(results, phase)}

    @srv.tool()
    def done(phase: str) -> dict:
        """Mark a phase done: re-runs the checks, verifies frozen files and needs VERDICT: PASS."""
        ok, msg = engine().done(phase)
        return {"ok": ok, "message": msg}

    @srv.tool()
    def review(phase: str) -> dict:
        """Dry run: the command that would start the independent reviewer as a fresh session."""
        from . import launcher
        e = engine()
        phase = e.p.phase_key(phase)
        role = e.p.review_role(phase)               # the variant's review policy
        if role is None:
            return {"agent": None, "command": None, "note": f"phase '{phase}' has no review session (review policy: "
                    "gates only); `done` accepts it when its checks pass"}
        plan = launcher.plan(e.p, role, phase, launcher.review_prompt(e.p, phase), kind="review")
        return {"agent": plan.agent, "role": role, "command": plan.shell(), "prompt_file": str(plan.prompt_file)}

    @srv.tool(annotations=ro)
    def readability(schematic: str = "") -> dict:
        """Readability score, categories and the top findings of the project's (or a given) schematic."""
        from pathlib import Path
        from .readability import report as rr
        e = engine()
        sch = Path(schematic) if schematic else e.p.root / e.p.paths["schematic"]
        d = rr.run(sch, e.p.build / "readability")
        return {"score": d["score"], "categories": d["categories"], "findings": d["findings"][:60],
                "renders": d["renders"]}

    @srv.tool(annotations=ro)
    def budget() -> dict:
        """Cost of this run and this month against the caps."""
        return engine().spend_status()

    return srv


def main(args) -> int:
    try:
        srv = build_server(args)
    except ImportError:
        print(json.dumps({"error": "the MCP SDK is not installed: pip install 'agentic-pcb[mcp]'"}))
        return 1
    srv.run("stdio")
    return 0
