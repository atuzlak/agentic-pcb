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

    @srv.tool()
    def route(board: str = "", output: str = "", nets: list[str] | None = None, skip_nets: list[str] | None = None,
              max_passes: int = 0, timeout_s: float = 0, rip_up: bool = False, in_place: bool = False,
              ground_vias: bool = False) -> dict:
        """Route a placed board with Freerouting (a separate program): only copper that adds no DRC finding is kept
        (a net whose copper does is left out), zones are refilled, and the result goes to a new file
        (<board>.routed.kicad_pcb; `in_place` overwrites the board, with a backup). Default board: the project's.
        `nets` routes only these, `skip_nets` never routes these (e.g. a plane net); existing copper stays unless
        `rip_up`. A tool, not a gate: the phase's checks and review still decide. Returns the report (connections
        routed and unrouted with net names, vias, DRC before and after, time, Freerouting version)."""
        from pathlib import Path

        from .route import RouteError, RouteOptions, RouteUnavailable, route_board
        try:
            e = engine()
            root, build, cfg_path = e.p.root, e.p.build, e.p.config_path
            cfg = e.p.raw.get("route") if isinstance(e.p.raw.get("route"), dict) else {}
            default_board = root / e.p.paths["pcb"]
        except FileNotFoundError:
            root, build, cfg_path, cfg, default_board = Path.cwd(), Path.cwd() / "build", None, {}, None
        target = Path(board) if board else default_board
        if target is None:
            return {"ok": False, "error": "no board given and no agentic-pcb project found"}
        target = target if target.is_absolute() else root / target
        opts = RouteOptions(nets=list(nets) if nets else None, skip_nets=list(skip_nets or []),
                            max_passes=max_passes or int(cfg.get("max_passes", 20)),
                            timeout_s=timeout_s or float(cfg.get("timeout_s", 900)),
                            threads=int(cfg.get("threads", 1)), rip_up=rip_up, ground_vias=ground_vias)
        out = (Path(output) if Path(output).is_absolute() else root / output) if output else None
        try:
            r = route_board(target, out, opts, report_dir=build / "route", in_place=in_place, config=cfg_path)
        except RouteUnavailable as ex:
            return {"ok": False, "error": str(ex), "missing": ex.missing}
        except RouteError as ex:
            return {"ok": False, "error": str(ex)}
        from .route.report import lines
        r["connections"]["unrouted_list"] = r["connections"]["unrouted_list"][:80]
        return {"ok": bool(r.get("written")) or r["complete"], "summary": "\n".join(lines(r)), "report": r}

    return srv


def main(args) -> int:
    try:
        srv = build_server(args)
    except ImportError:
        print(json.dumps({"error": "the MCP SDK is not installed: pip install 'agentic-pcb[mcp]'"}))
        return 1
    srv.run("stdio")
    return 0
