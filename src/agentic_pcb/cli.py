"""agentic-pcb command line. The same functions are exposed by the MCP server (``agentic-pcb mcp``)
and wrapped by the Claude Code plugin; the gates live here, not in any agent's hooks."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from . import checks as C


def _project(a):
    from .config import Project
    return Project.load(config=a.config, root=a.root, variant=a.variant, build=a.build)


def _engine(a):
    from .gates import Engine
    return Engine(_project(a))


def cmd_status(a):
    e = _engine(a)
    run = e.state.data.get("run") or {}
    print(f"project {e.p.root.name}  profile {e.p.profile.get('name')}  variant {e.p.variant.name}  "
          f"run {run.get('id', '(not started)')}" + (f"  PAUSED: {run['paused']}" if run.get("paused") else ""))
    from .driver import scope_line
    print(scope_line(e.p))
    for n in e.p.phases:
        p = e.state.data["phases"][n]
        deps = ", ".join(e.p.phases[n].get("deps", [])) or "-"
        print(f"{p['status']:8} {n:16} attempts {p.get('attempts', 0)}/{e.attempt_limit(n)}  deps: {deps}"
              + (f"  ({p['done_at']})" if p.get("done_at") else ""))
    sp = e.spend_status()
    print(f"cost: run USD {sp['run_usd']:.2f} / {sp['budget_usd_per_run']}, month USD {sp['month_usd']:.2f} / "
          f"{sp['budget_usd_per_month']}")
    return 0 if e.state.all_done() else 1


def cmd_ready(a):
    e = _engine(a)
    ok, why = e.can_start_session()
    if not ok:
        print(f"(paused) {why}")
        return 3
    r = e.state.ready(e.p.phases)
    print("\n".join(r) if r else "(nothing ready: all done)" if e.state.all_done() else "(none)")
    return 0


def cmd_check(a):
    e = _engine(a)
    a.phase = e.p.phase_key(a.phase)              # an old name (jlcpcb) works too
    ok, results = e.run_checks(a.phase)
    text = C.format_results(results, a.phase)
    out = e.p.build / "checks" / f"{a.phase}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n")
    if a.json:
        print(json.dumps({"phase": a.phase, "ok": ok, "results": [r.as_dict() for r in results]}, indent=1))
    else:
        print(text)
    return 0 if ok else 1


def cmd_done(a):
    e = _engine(a)
    a.phase = e.p.phase_key(a.phase)              # an old name (jlcpcb) works too
    ok, msg = e.done(a.phase)
    print(msg)
    return 0 if ok else 1


def cmd_start(a):
    e = _engine(a)
    ok, results = e.start(offline=a.offline)
    print(C.format_results(results, "start (toolchain gate)"))
    print(f"\nrun {e.rec.run_id} started; versions in {e.p.build / 'toolchain.md'}" if ok else
          "\nrun not started: fix the toolchain (upgrades only with the user's OK)")
    return 0 if ok else 1


def cmd_review(a):
    from . import launcher
    e = _engine(a)
    a.phase = e.p.phase_key(a.phase)              # an old name (jlcpcb) works too
    if a.role is None:                            # the variant's review policy (default: the role "reviewer")
        a.role = e.p.review_role(a.phase)
        if a.role is None:
            print(f"phase '{a.phase}' has no review session (review policy of variant '{e.p.variant.name}': gates "
                  f"only); `agentic-pcb done {a.phase}` accepts it when its checks pass")
            return 0
    ok_budget, why = e.can_start_session()
    attempt = e.begin_attempt(a.phase, snapshot=a.execute)
    _, results = e.run_checks(a.phase)
    (e.p.build / "checks").mkdir(parents=True, exist_ok=True)
    (e.p.build / "checks" / f"{a.phase}.txt").write_text(C.format_results(results, a.phase) + "\n")
    e.keep_attempt_artifacts(a.phase, attempt)
    prompt = launcher.review_prompt(e.p, a.phase)
    plan = launcher.plan(e.p, a.role, a.phase, prompt, kind="review")
    prov_ok, prov_why = e.provider_allowed(plan.provider)
    if ok_budget and not prov_ok:
        ok_budget, why = False, prov_why
    role = e.p.variant.role(a.role)
    e.rec.log("review_launch", phase=a.phase, attempt=attempt, role=a.role, agent=plan.agent,
              model=role.get("model"), effort=role.get("effort"), dry_run=not a.execute,
              prompt_sha256=launcher.sha(prompt), command=plan.command[:2])
    if not a.execute:
        print(f"# dry run: {plan.agent} ({role.get('model')}) as {a.role} for phase '{a.phase}', attempt {attempt}")
        print(f"# prompt: {plan.prompt_file}")
        print(plan.shell())
        if not ok_budget:
            print(f"# note: would not start now: {why}")
        return 0
    if not ok_budget:
        print(why)
        return 3
    text, meta = launcher.execute(plan, e.p)
    e.ingest_result(a.role, plan.agent, meta)
    out = e.review_path(a.phase)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text.rstrip() + "\n")
    print(f"review written to {out}; verdict: {e.record_verdict(a.phase, reviewer=a.role)}")
    return 0


def cmd_run(a):
    """Run driver: the whole loop unattended (driver.py). Dry run unless --execute."""
    from . import driver
    return driver.main_cli(_engine(a), a)


def cmd_verdict(a):
    e = _engine(a)
    a.phase = e.p.phase_key(a.phase)              # an old name (jlcpcb) works too
    v = e.record_verdict(a.phase)
    print(v or "(no review)")
    return 0 if v == "VERDICT: PASS" else 1


def cmd_refreeze(a):
    ok, msg = _engine(a).refreeze(a.file)
    print(msg)
    return 0 if ok else 1


def cmd_resume(a):
    ok, msg = _engine(a).resume()
    print(msg)
    return 0 if ok else 1


def cmd_reopen(a):
    ok, msg = _engine(a).reopen(a.phase, a.reason)
    print(msg)
    return 0 if ok else 1


def cmd_budget(a):
    print(json.dumps(_engine(a).spend_status(), indent=1))
    return 0


def cmd_costs(a):
    """Read-only: the numbers of `summary` (event log), the phase states, docs/cost_summary.json and the
    `gallery:` block of the project file. Writes nothing."""
    from .gallery import costs, snapshot_run
    entry = snapshot_run(None, None, project=_project(a))
    if a.json:
        print(json.dumps({"slug": entry["slug"], "title": entry["title"], **entry["cost_card"]}, indent=1,
                         ensure_ascii=False))
    else:
        print(costs.format_card(entry))
    return 0


def cmd_usage(a):
    e = _engine(a)
    from .budget import usage_from_claude_json
    data = json.loads(Path(a.file).read_text() if a.file else sys.stdin.read())
    pairs = usage_from_claude_json(data) if ("modelUsage" in data or "usage" in data) else [(a.model, data)]
    last = {}
    for model, usage in pairs:
        last = e.record_usage(a.role, model or a.model or "", usage, source=a.source)
    print(json.dumps(last, indent=1))
    return 0 if last.get("ok", True) else 3


def cmd_ingest(a):
    from . import tracking
    e = _engine(a)
    n = tracking.ingest(e, a.kind, Path(a.path), role=a.role)
    print(f"ingested {n} events from {a.path} ({a.kind})")
    return 0


def cmd_summary(a):
    from . import tracking
    e = _engine(a)
    s = tracking.finish_summary(e) if a.write else e.summary()
    print(json.dumps(tracking.mask(s) if a.public else s, indent=1, default=str))
    return 0


def cmd_export(a):
    from . import tracking
    e = _engine(a)
    db = Path(a.db) if a.db else e.p.build / "runs.sqlite"
    n = tracking.export_sqlite(e.p.state_dir / "runs", db, public=a.public)
    print(f"{n} runs written to {db}")
    return 0


def cmd_rules(a):
    from . import rules
    for p in rules.write(_project(a), Path(a.out) if a.out else None):
        print(f"wrote {p}")
    return 0


def cmd_readability(a):
    from .readability import report as rr
    out = Path(a.out)
    d = rr.run(Path(a.schematic), out, render=not a.no_render, tiles=a.tiles)
    print(f"score {d['score']} / 100  " + ", ".join(f"{c} {s}" for c, s in d["categories"].items()))
    print(f"report: {out / 'report.md'}")
    return 0


def cmd_redraw(a):
    from .redraw import circuit, engine, proof
    if a.describe:
        print(circuit.DESCRIPTION, end="")
        return 0
    if not a.schematic or not a.out_dir:
        print("agentic-pcb redraw: a source and an output folder are needed", file=sys.stderr)
        return 2
    opts = {"route": not a.no_route, "drop_comments": tuple(a.drop_comment or ()),
            "text_replace": dict(r.split("=", 1) for r in a.replace or [])}
    if a.symbols:
        opts["symbols"] = list(a.symbols)
    if a.power_flag:
        opts["power_flags"] = list(a.power_flag)
    if a.name:
        opts["name"] = a.name
    if a.project:
        opts["project"] = a.project
    src, out = Path(a.schematic), Path(a.out_dir)
    try:
        res = engine.redraw(src, out, opts)
    except (circuit.CircuitError, engine.library.LibraryError, engine.source.SourceError) as ex:
        print(f"agentic-pcb redraw: {ex}", file=sys.stderr)
        return 2
    d = proof.prove(src.resolve(), res, render=not a.no_render, erc_reference=a.erc_reference)
    print(f"netlist: {d['netlist']}")
    print(f"ERC errors {sum(d['erc']['source']['error'].values())} -> {sum(d['erc']['redrawn']['error'].values())}"
          f", new: {d['erc']['new_errors'] or 'none'}")
    for k, (x, y) in d["score"].items():
        print(f"readability {k}: {'-' if x is None else format(x, '.1f')} -> {y:.1f}")
    print(f"report: {out / '.redraw' / 'redraw_report.md'}")
    print("PASS" if d["ok"] else "FAIL: the redrawn schematic is not accepted")
    return 0 if d["ok"] else 1


def cmd_doctor(a):
    """Setup check without a project: the things that cost human inputs in the first run."""
    ok = True
    for tool in ("kicad-cli", "ngspice", "pdftoppm", "git"):
        found = shutil.which(tool)
        ok &= bool(found) or tool == "pdftoppm"
        print(f"{'ok ' if found else 'MISSING'}  {tool}  {found or ''}")
    free = shutil.disk_usage(Path.cwd()).free / 1e9
    print(f"{'ok ' if free > 2 else 'LOW'}  free disk {free:.1f} GB (KiCad, 3D models and builds need a few GB)")
    try:
        t = Path.cwd() / ".agentic-pcb-write-test"
        t.write_text("x")
        t.unlink()
        print("ok   current folder is writable")
    except OSError as e:
        ok = False
        print(f"FAIL current folder not writable: {e} (agent sandbox settings?)")
    return 0 if ok else 1


def cmd_init(a):
    import subprocess
    import yaml
    from .config import Project, load_profile, load_yaml
    from . import rules
    root = Path(a.dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    cfg = root / "agentic-pcb.yaml"
    if cfg.exists() and not a.force:
        print(f"{cfg} exists (use --force)")
        return 1
    prof_dirs, profile, _ = load_profile(a.profile)            # the profile and the profiles it extends

    def prof_file(rel):
        return next((d / rel for d in prof_dirs if (d / rel).is_file()), prof_dirs[0] / rel)
    paths = {"kicad_project": "hardware/board.kicad_pro", "schematic": "hardware/board.kicad_sch",
             "pcb": "hardware/board.kicad_pcb", "sim": "sim", **(profile.get("paths") or {})}
    text = (f"# agentic-pcb project file\nprofile: {a.profile}\nvariant: {a.variant_name}\n"
            "python: .venv/bin/python\nbuild: build\npaths:\n" + "".join(f"  {k}: {v}\n" for k, v in paths.items()))
    made = ["agentic-pcb.yaml"]
    spec_dir = Path(a.spec_dir).resolve() if a.spec_dir else None
    extra = {}
    if spec_dir:                       # a prepared device spec (bench/specs/<name>): SPEC.md, project.yaml, the rest
        if not (spec_dir / "SPEC.md").is_file():
            print(f"{spec_dir} has no SPEC.md")
            return 1
        extra = load_yaml(spec_dir / "project.yaml") if (spec_dir / "project.yaml").is_file() else {}
        for f in sorted(x for x in spec_dir.iterdir() if x.is_file() and x.name != "project.yaml"):
            dst = root / f.name if f.name == "SPEC.md" else root / "spec" / f.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, dst)
            made.append(str(dst.relative_to(root)))
        # the limits and acceptance tests of the spec are inputs like SPEC.md: frozen when the run starts
        spec_files = [m for m in made if m.startswith("spec/")]
        if spec_files:
            extra["freeze"] = list(dict.fromkeys(list(extra.get("freeze") or []) + spec_files))
    design = extra.pop("design", None) or (load_yaml(prof_file("design_defaults.yaml"))
                                           if prof_file("design_defaults.yaml").is_file() else None)
    if design:
        text += ("\n# Limits of this device that the gate checks enforce (profile checks read them with `from: design.<key>`).\n"
                 "# Keep them in step with SPEC.md; the file is frozen when the run starts.\n"
                 + yaml.safe_dump({"design": design}, sort_keys=False, allow_unicode=True))
    from . import scope as scope_mod
    sc = extra.pop("scope", None)
    if a.scope or a.with_ or a.without:                # the command line wins over the spec folder's project.yaml
        sw = {n.strip(): True for x in a.with_ or [] for n in x.split(",") if n.strip()}
        sw.update({n.strip(): False for x in a.without or [] for n in x.split(",") if n.strip()})
        sc = {"level": a.scope or "full", **sw} if sw else (a.scope or "full")
    try:
        scope_mod.apply(load_profile(a.profile)[2], scope_mod.parse(sc), profile)   # an unknown phase or level
    except ValueError as ex:                                                        # fails here, not at `start`
        print(f"agentic-pcb init: {ex}", file=sys.stderr)
        return 2
    if not scope_mod.is_full(scope_mod.parse(sc)):
        text += ("\n# What this project does (docs/manufacturing_and_scope.md): phases outside the scope are not part\n"
                 "# of it. Levels: schematic, pcb, release, full; `<phase>: true|false` adds or removes one phase.\n"
                 + yaml.safe_dump({"scope": sc}, sort_keys=False, allow_unicode=True))
    if extra:
        text += "\n" + yaml.safe_dump(extra, sort_keys=False, allow_unicode=True)
    if "gallery" not in extra:                       # how the board is listed in the gallery (docs/gallery.md)
        from .gallery import init_block
        text += init_block(root, extra, a.profile)
    cfg.write_text(text)
    spec = prof_file(str(profile.get("spec_template") or "spec_template.md"))
    if spec.is_file() and not (root / "SPEC.md").exists():
        shutil.copy(spec, root / "SPEC.md")
        made.append("SPEC.md")
    gi = root / ".gitignore"
    if not gi.exists():
        gi.write_text("build/\n.agentic-pcb/\n.venv/\n*.kicad_prl\n*-backups/\nfp-info-cache\n__pycache__/\n")
        made.append(".gitignore")
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agentic-pcb": {"command": "agentic-pcb",
                                                                               "args": ["mcp"]}}}, indent=2) + "\n")
    rules.write(Project.load(config=cfg))
    made += ["AGENTS.md", "CLAUDE.md", ".mcp.json"]
    if a.git and not (root / ".git").exists():      # the run driver commits every attempt and every finished phase
        g = ["git", "-C", str(root)]
        subprocess.run(g + ["init", "-q"], capture_output=True, timeout=60)
        who = subprocess.run(g + ["config", "user.email"], capture_output=True, text=True, timeout=20)
        ident = [] if who.stdout.strip() else ["-c", "user.name=agentic-pcb", "-c", "user.email=agentic-pcb@localhost"]
        subprocess.run(g + ["add", "-A"], capture_output=True, timeout=60)
        subprocess.run(g + ident + ["commit", "-q", "-m", f"agentic-pcb init (profile {a.profile})"],
                       capture_output=True, timeout=60)
        made.append("git repository with a first commit")
    print(f"initialised {root}: {', '.join(dict.fromkeys(made))}")
    return 0


def cmd_mcp(a):
    from . import mcp_server
    return mcp_server.main(a)


def cmd_hook(a):
    """Claude Code hooks: read the hook JSON on stdin, answer in the hook protocol."""
    from . import guard, tracking
    data = json.loads(sys.stdin.read() or "{}")
    try:
        e = _engine(a)
    except FileNotFoundError:
        return 0                                   # not an agentic-pcb project: stay out of the way
    if a.event == "pretooluse":
        tracking.tool_start(e, data)
        if (e.state.data.get("run") or {}).get("id"):
            ok_b, why_b = e.can_start_session()
            if not ok_b:
                print(json.dumps({"continue": False, "stopReason": why_b, "hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why_b}}))
                return 0
        ok, why = guard.pre_tool_use(e.p, data.get("tool_name", ""), data.get("tool_input", {}),
                                     data.get("agent_type", ""))
        if not ok:
            e.rec.log("guard_block", tool=data.get("tool_name"), reason=why)
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                     "permissionDecisionReason": why}}))
        return 0
    if a.event == "posttooluse":
        tracking.tool_end(e, data)
        return 0
    if a.event in ("stop", "subagent-stop"):
        import os
        if not os.environ.get("AGENTIC_PCB_DRIVER"):     # sessions of `agentic-pcb run`: the driver records their
            tracking.ingest_transcript_incremental(e, data)   # usage from the session result, not twice
        if a.event == "stop":
            allow, why = guard.stop(e.p)
            if not allow:
                print(json.dumps({"decision": "block", "reason": why}))
        return 0
    if a.event == "prompt":
        text = data.get("prompt", "")
        e.rec.log("human_input", kind=guard.classify_prompt(text), text=text, session=data.get("session_id"))
        return 0
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args[:1] == ["parts"]:                  # own argument parser; needs no project
        from . import parts
        return parts.main(args[1:])
    if args[:1] == ["gallery"]:                # own argument parser; needs no project
        from .gallery import cli as gallery_cli
        return gallery_cli.main(args[1:])
    ap = argparse.ArgumentParser(prog="agentic-pcb", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--config", help="project file (default: agentic-pcb.yaml in the current folder or above)")
    ap.add_argument("--root", help="project root (default: from the project file)")
    ap.add_argument("--variant", help="workflow variant (overrides the project file)")
    ap.add_argument("--build", help="folder for generated files (default: from the project file)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("status", cmd_status, "phases, attempts, cost")
    add("ready", cmd_ready, "phases that can start now")
    p = add("check", cmd_check, "run the gate checks of a phase")
    p.add_argument("phase")
    p.add_argument("--json", action="store_true")
    p = add("done", cmd_done, "mark a phase done (re-runs the checks, needs VERDICT: PASS)")
    p.add_argument("phase")
    p = add("start", cmd_start, "start a run: toolchain gate, freeze spec and config, record the configuration")
    p.add_argument("--offline", action="store_true", help="skip the latest-version lookups")
    p = add("review", cmd_review, "start the independent reviewer as a fresh headless session (dry run by default)")
    p.add_argument("phase")
    p.add_argument("--role", help="reviewer role (default: the variant's review_policy for the phase, else reviewer)")
    p.add_argument("--execute", action="store_true", help="really start the agent (costs API usage)")
    p = add("run", cmd_run, "drive the whole loop unattended: work, check, independent review, retry, done, commit "
                            "(dry run by default)")
    p.add_argument("--execute", action="store_true", help="really start the agent sessions (agents that call a "
                                                          "model spend API credits)")
    p.add_argument("--until", metavar="PHASE", help="run this phase and what it depends on, then stop")
    p.add_argument("--only", metavar="A,B", help="only these phases")
    p.add_argument("--max-parallel", type=int, help="phases worked on at the same time (default: 2, or "
                                                    "driver.max_parallel of the variant)")
    p.add_argument("--max-sessions", type=int, help="stop after this many agent sessions")
    p.add_argument("--max-hours", type=float, help="start no new session after this many hours")
    p.add_argument("--offline", action="store_true", help="if the run is started here: skip the latest-version "
                                                          "lookups of the toolchain gate")
    p = add("verdict", cmd_verdict, "read and record the verdict of reviews/<phase>.md")
    p.add_argument("phase")
    p = add("refreeze", cmd_refreeze, "accept a change to a frozen file (tightening only, or a person confirms)")
    p.add_argument("file")
    add("resume", cmd_resume, "resume a run that was paused by its budget")
    p = add("reopen", cmd_reopen, "reopen a done phase for a change a person asks for; later phases go back to pending")
    p.add_argument("phase")
    p.add_argument("--reason", required=True, help="the change, written as findings for the next attempt")
    add("budget", cmd_budget, "cost of this run and this month against the caps")
    add("parts", None, "read-only look-ups in a local JLCPCB parts catalogue: "
                       "`agentic-pcb parts search|show|info --help`")
    add("gallery", None, "website of the boards designed so far, built from recorded run data: "
                         "`agentic-pcb gallery build|add|list|export|check --help`")
    p = add("costs", cmd_costs, "cost card of this device: design cost, status ladder, manufacturing cost, "
                                "total to the first working batch")
    p.add_argument("--json", action="store_true")
    p = add("usage", cmd_usage, "record usage (claude -p JSON result or a usage block) in the cost ledger")
    p.add_argument("--role", default="orchestrator")
    p.add_argument("--model", default="")
    p.add_argument("--source", default="manual")
    p.add_argument("--file")
    p = add("ingest", cmd_ingest, "import an agent's own session log or OpenTelemetry file into the run log")
    p.add_argument("kind", choices=["claude", "codex", "gemini", "otel"])
    p.add_argument("path")
    p.add_argument("--role", default="orchestrator")
    p = add("summary", cmd_summary, "run summary: times, human inputs, verdicts, cost per completed board")
    p.add_argument("--write", action="store_true", help="also write build/runs/<run>/summary.json")
    p.add_argument("--public", action="store_true", help="mask private paths and names")
    p = add("export", cmd_export, "one SQLite file across all runs, for analysis")
    p.add_argument("--db")
    p.add_argument("--public", action="store_true", help="mask private paths, names and verbatim prompts")
    p = add("rules", cmd_rules, "write AGENTS.md and CLAUDE.md from the core rules, profile and variant")
    p.add_argument("--out")
    p = add("readability", cmd_readability, "readability report for any .kicad_sch (no project needed)")
    p.add_argument("schematic")
    p.add_argument("--out", default="build/readability")
    p.add_argument("--no-render", action="store_true")
    p.add_argument("--tiles", type=int, default=2)
    p = add("redraw", cmd_redraw, "redraw a KiCad schematic with wires, framed blocks and sheet pins; proves it is the same circuit")
    p.add_argument("schematic", nargs="?", help="root .kicad_sch of the source project (not modified), a KiCad XML "
                                                "netlist, or a circuit description (.json, .yaml)")
    p.add_argument("out_dir", nargs="?", help="folder for the redrawn project (not the source folder)")
    p.add_argument("--no-render", action="store_true")
    p.add_argument("--no-route", action="store_true", help="labels instead of routed wires for open connections")
    p.add_argument("--drop-comment", action="append", metavar="REGEX", help="remove matching title-block comments")
    p.add_argument("--replace", action="append", metavar="OLD=NEW", help="replace text in notes and title blocks")
    p.add_argument("--symbols", action="append", metavar="PATH", help="netlist or description: a symbol library "
                   "file or folder besides the installed KiCad libraries (repeatable)")
    p.add_argument("--power-flag", action="append", metavar="NET", help="netlist or description: put a PWR_FLAG on "
                   "this net (repeatable); 'auto' = on every supply that no pin drives")
    p.add_argument("--name", help="netlist or description: project name (default: from the input)")
    p.add_argument("--project", metavar="FILE", help="netlist or description: a .kicad_pro to start the project "
                   "file from (net classes, rules)")
    p.add_argument("--erc-reference", metavar="JSON", help="ERC report whose errors are accepted (default: the "
                   "source drawing; none for a netlist or description)")
    p.add_argument("--describe", action="store_true", help="print the circuit description format and exit")
    add("doctor", cmd_doctor, "check the local setup (tools, disk, write access)")
    p = add("init", cmd_init, "create a project from a profile")
    p.add_argument("dir", nargs="?", default=".")
    p.add_argument("--profile", default="general")
    p.add_argument("--variant-name", default="default")
    p.add_argument("--force", action="store_true")
    p.add_argument("--spec-dir", metavar="DIR", help="a prepared device spec: its SPEC.md becomes the project's, its "
                                                     "project.yaml (design limits) is merged into agentic-pcb.yaml")
    p.add_argument("--git", action="store_true", help="also create a git repository with a first commit (the run "
                                                      "driver commits every attempt and every finished phase)")
    p.add_argument("--scope", choices=["schematic", "pcb", "release", "full"], help="what the project does: "
                   "schematic (architecture + schematic), pcb (+ layout), release (+ order package), full (default)")
    p.add_argument("--with", dest="with_", action="append", metavar="PHASE", help="add a phase to the scope, e.g. "
                   "--with firmware (repeatable, or a comma list)")
    p.add_argument("--without", action="append", metavar="PHASE", help="leave a phase out, e.g. --without docs")
    add("mcp", cmd_mcp, "serve the same functions over MCP (stdio)")
    p = add("hook", cmd_hook, "agent hook entry point (Claude Code)")
    p.add_argument("event", choices=["pretooluse", "posttooluse", "stop", "subagent-stop", "prompt"])
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (FileNotFoundError, KeyError, ValueError) as ex:
        print(f"agentic-pcb: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
