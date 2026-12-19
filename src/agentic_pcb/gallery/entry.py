"""Gallery entries: one self-contained folder per board (``entry.json``, ``img/``, ``docs/``).

An entry is made from what a run recorded, never typed by hand: the event log, the run state, the
project file, the reviews and the cost summary (``snapshot_run``). A design that was not made with
agentic-pcb (the predecessor workflow) is described in the registry file with a source for every stated
value, and its phases, reviews and unit cost are still read from its files (``snapshot_declared``).

Everything here only reads the design project. Only whitelisted fields of the event log reach an entry
(no session ids, process ids, error output, host data or prompt text), and every string goes through
``public``: paths inside the project become project-relative, the rest is masked with ``tracking.mask``.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from .. import __version__, tracking
from ..fab import package_files as fab_files
from ..fab import settings as fab_settings
from ..gates import review_summary
from ..scope import label as scope_label
from ..scope import parse as scope_parse
from . import boardfacts, costs, media

SCHEMA = 1
ENV = "AGENTIC_PCB_GALLERY"
OFF = {"off", "0", "false", "no", "none"}
NOT_RECORDED = "not recorded"
CATEGORIES = ("Power", "Microcontroller boards", "Sensors & measurement", "Audio", "Interfaces & USB", "Other")
STAGES = costs.LADDER
AGENT_LABELS = {"claude-sdk": "Claude Agent SDK", "claude": "Claude Code (headless)", "codex": "Codex CLI",
                "gemini": "Gemini CLI", "opencode": "opencode", "goose": "goose",
                "mini-swe-agent": "mini-swe-agent", "replay": "replay agent (no model)"}
KEY_CHECKS = {"erc": "ERC", "drc": "DRC", "schematic_readability": "Schematic readability",
              "ngspice_meas": "Simulation limits", "ngspice": "Simulation", "board_stackup": "Board rules",
              "jlcpcb_package": "JLCPCB package", "fab_package": "Order package",
              "package_agrees": "Package matches the board", "cost_summary": "Unit cost", "firmware": "Firmware"}
DOC_MAX_BYTES = 400_000
OVERRIDE_KEYS = ("title", "description", "category", "publish", "ordered", "built", "measured", "invoice",
                 "repository", "links", "facts", "images", "cover", "render", "docs", "note", "license", "power")


class EntryError(ValueError):
    pass


# ------------------------------------------------------------------ small helpers

def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def public(obj, *roots: Path | None):
    """What may be published. A path inside one of the project folders ``roots`` becomes project-relative
    (``<project>/build/erc.json`` -> ``build/erc.json``), so the place of the project on the machine does not
    show; then ``tracking.mask`` (home folder, user name, host name)."""
    home = str(Path.home())
    forms = set()
    for r in roots:
        if r is None:
            continue
        for s in {str(r), str(Path(r).resolve())}:
            forms.add(s)
            if s.startswith(home + "/"):
                forms.add("~" + s[len(home):])
    pats = [re.compile(re.escape(f) + r"(/|(?![\w.-]))") for f in sorted(forms, key=len, reverse=True)]

    def rel(v):
        if isinstance(v, str):
            for p in pats:
                v = p.sub(lambda m: "" if m.group(1) else ".", v)
            return v
        if isinstance(v, dict):
            return {rel(k): rel(x) for k, x in v.items()}
        if isinstance(v, list):
            return [rel(x) for x in v]
        return v
    return tracking.mask(rel(obj) if pats else obj)


def collection_dir(explicit: str | Path | None = None) -> Path | None:
    """Folder that collects the entries of every project on this machine. ``AGENTIC_PCB_GALLERY`` names
    another folder, or switches the collection off (off, 0, false, no). None = switched off."""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get(ENV, "").strip()
    if env.lower() in OFF:
        return None
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "agentic-pcb" / "gallery" / "entries"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return s or "board"


def expand(p: str | Path, base: Path | None = None) -> Path:
    q = Path(os.path.expandvars(os.path.expanduser(str(p))))
    return q if q.is_absolute() or base is None else (base / q)


def read_events(path: Path) -> list[dict]:
    """The event log, tolerant of a last line that is still being written by a running driver."""
    out = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type"):
            out.append(ev)
    return out


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _short(text, n: int = 280) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _num(x, digits: int = 4):
    return round(float(x), digits) if isinstance(x, (int, float)) else None


# ------------------------------------------------------------------ gallery metadata of a project

def spec_title(root: Path) -> str:
    """First heading of SPEC.md without the 'SPEC:' prefix; '' for a missing file or the unfilled template."""
    try:
        for line in (root / "SPEC.md").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# "):
                t = re.sub(r"^(spec(ification)?\s*[:\-–]\s*)", "", line[2:].strip(), flags=re.I)
                return "" if "<" in t else t
    except OSError:
        pass
    return ""


def spec_purpose(root: Path) -> str:
    """One line on what the device is: the first sentence of the first requirement of SPEC.md."""
    try:
        lines = (root / "SPEC.md").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    seen_section, para = False, []
    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            if para:
                break
            seen_section = True
            continue
        if not seen_section:
            continue
        if not s:
            if para:
                break
            continue
        if s.startswith(("#", ">", "|", "```")):
            continue
        para.append(s)
    text = re.sub(r"^\d+(\.\d+)*\.?\s+", "", " ".join(para))
    text = re.sub(r"\*\*(must|should)\*\*\s*", "", text)
    if not text or "<" in text:
        return ""
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return _short(m.group(1) if m else text, 220)


def default_category(raw: dict, profile: str | None = None) -> str:
    """A category from what the project file says about the device; 'Other' when it says nothing."""
    covers = [str(c).lower() for c in ((raw.get("bench") or {}).get("covers") or [])]
    profile = str(profile or raw.get("profile") or "")
    if "audio" in profile:
        return "Audio"
    if covers == ["power"]:
        return "Power"
    if "mcu" in profile:
        return "Microcontroller boards"
    return "Other"


def project_meta(raw: dict, root: Path, overrides: dict | None = None, profile: str | None = None) -> dict:
    """Gallery metadata: defaults, then the ``gallery:`` block of the project file, then the registry."""
    block = raw.get("gallery") if isinstance(raw.get("gallery"), dict) else {}
    meta = {"title": "", "description": "", "category": "", "publish": True, "ordered": False, "built": False,
            "measured": False, "invoice": None, "render": True, "docs": True, "links": [], "facts": [],
            "images": [], "cover": "", "repository": "", "note": "", "license": "", "power": None}
    for src in (block, overrides or {}):
        for k, v in src.items():
            if k in meta and v is not None and v != "":
                meta[k] = v
    meta["title"] = str(meta["title"] or spec_title(root) or root.name)
    meta["description"] = str(meta["description"] or spec_purpose(root))
    meta["category"] = str(meta["category"] or default_category(raw, profile))
    meta["publish"] = bool(meta["publish"])
    return meta


def init_block(root: Path, raw: dict, profile: str) -> str:
    """The ``gallery:`` block that ``agentic-pcb init`` appends to the project file."""
    q = lambda s: json.dumps(str(s), ensure_ascii=False)  # noqa: E731  (a JSON string is a YAML string)
    return ("\n# Board gallery (docs/gallery.md): how this board is listed. A run adds or updates its entry at\n"
            "# every finished phase; nothing is uploaded. `publish: false` keeps the project out. Set this before\n"
            "# `agentic-pcb start`: the project file is frozen then.\n"
            "gallery:\n"
            f"  title: {q(spec_title(root) or root.name)}\n"
            "  description: \"\"        # one line; empty: the first requirement of SPEC.md\n"
            f"  category: {q(default_category(raw, profile))}        # {', '.join(CATEGORIES)}\n"
            "  publish: true\n"
            "  # Stated by you when it happens, as true or a date (the file is frozen during a run: `agentic-pcb\n"
            "  # refreeze` afterwards, or state it in the registry file of the gallery):\n"
            "  # ordered: 2027-01-15\n"
            "  # built: false\n"
            "  # measured: false\n"
            "  # invoice: {total: 41.20, currency: USD, units: 5, date: 2027-01-15, note: \"boards and parts\"}\n"
            "  # Licence of the design files, stated in the download of the board (README.txt); choose one before\n"
            "  # the board is published:\n"
            "  # license: CERN-OHL-S-2.0\n")


# ------------------------------------------------------------------ status

def _status(phases: list[dict], run_state: str, meta: dict, note: str = "", pkg: dict | None = None,
            scope: dict | None = None) -> dict:
    """Phases done, the state of the run and the status ladder (``costs.ladder``: its rules are there). The
    phases are those of the project's scope; phases outside it are not counted."""
    done = sum(1 for p in phases if p["status"] == "done")
    complete = bool(phases) and done == len(phases)
    lad = costs.ladder(phases, pkg, meta, scope)
    flags = {s["name"]: s["reached"] for s in lad["steps"] if s["name"] in costs.MANUAL}
    return {"phases_done": done, "phases_total": len(phases), "complete": complete, "run": run_state,
            "stage": lad["step"], "note": note, **flags, "ladder": lad, "package": pkg}


# ------------------------------------------------------------------ reviews

def _finding_counts(findings: list[dict]) -> dict:
    """Findings per severity. The recorder keeps every line that names a severity; the headings among them
    are the findings themselves (a review that uses no headings is counted line by line)."""
    heads = [f for f in findings if str(f.get("text", "")).lstrip().startswith("#")]
    c = Counter(f.get("severity") for f in (heads or findings))
    return {k: c[k] for k in ("blocker", "major", "minor") if c.get(k)}


def _git_show(root: Path, commit: str, rel: str) -> str | None:
    if not commit or not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        return None
    try:
        r = subprocess.run(["git", "-C", str(root), "show", f"{commit}:{rel}"], capture_output=True, text=True,
                           timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 and r.stdout.strip() else None


def _review_texts(root: Path, reviews_rel: str, events: list[dict]) -> dict:
    """{(phase, attempt): review text} for every recorded verdict. The review of the last verdict of a phase
    is the file in the project; an earlier one is in the commit of the following attempt (the driver commits
    every attempt, and at that point the review file still holds the failed review)."""
    out, last = {}, {}
    for i, ev in enumerate(events):
        if ev["type"] == "review_verdict":
            last[ev.get("phase")] = i
    for i, ev in enumerate(events):
        if ev["type"] != "review_verdict":
            continue
        phase, text = ev.get("phase"), None
        rel = f"{reviews_rel}/{phase}.md"
        if last.get(phase) == i:
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = None
            if text and not text.rstrip().endswith(f"VERDICT: {ev.get('verdict')}"):
                text = None                              # the file was replaced by a review still in progress
        if text is None:
            nxt = next((e for e in events[i + 1:] if e["type"] == "phase_commit" and e.get("phase") == phase), None)
            got = _git_show(root, (nxt or {}).get("commit", ""), rel)
            if got and got.rstrip().endswith(f"VERDICT: {ev.get('verdict')}"):
                text = got
        if text:
            out[(phase, ev.get("attempt"))] = text
    return out


# ------------------------------------------------------------------ an agentic-pcb run

def _role_cfg(variant: dict, role: str) -> dict:
    roles = variant.get("roles") or {}
    d = {"agent": "claude", "model": "inherit"}
    d.update(roles.get("default") or {})
    d.update(roles.get(role) or {})
    return d


def _load_project(config: Path):
    try:
        from ..config import Project
        return Project.load(config=config)
    except Exception:  # noqa: BLE001  an entry is still possible from the state and the event log
        return None


def snapshot_run(root: Path | None, dest: Path | None, project=None, overrides: dict | None = None,
                 render: bool = True, slug: str | None = None) -> dict:
    """Entry of an agentic-pcb project, from its recorded data. Reads the project, writes only ``dest``;
    with ``dest=None`` nothing is written at all (no documents, no pictures: the numbers only)."""
    if project is None:
        root = Path(root).resolve()
        cfg_file = root / "agentic-pcb.yaml"
        if not cfg_file.is_file():
            raise EntryError(f"{root.name}: no agentic-pcb.yaml (not an agentic-pcb project)")
        project = _load_project(cfg_file)
        raw = project.raw if project else (yaml.safe_load(cfg_file.read_text()) or {})
    else:
        root, raw = project.root, project.raw
    state_dir = project.state_dir if project else expand(raw.get("state_dir", ".agentic-pcb"), root)
    reviews_rel = str(raw.get("reviews", "reviews"))
    state = None
    for _ in range(4):                      # a running driver may be writing the file at this moment
        state = _read_json(state_dir / "state.json")
        if state is not None or not (state_dir / "state.json").exists():
            break
        time.sleep(0.2)
    state = state or {}
    run = state.get("run") or {}
    events = read_events(state_dir / "runs" / f"{run.get('id')}.jsonl") if run.get("id") else []
    start = next((e for e in events if e["type"] == "run_start"), {})
    cfg = start.get("config") or {}
    variant = cfg.get("variant") if isinstance(cfg.get("variant"), dict) else (project.variant.raw if project else {})
    profile = cfg.get("profile") or (project.profile.get("name") if project else raw.get("profile"))
    meta = project_meta(raw, root, overrides, profile)
    notes: list[str] = []

    # ---- phases
    names = list(project.phases) if project else list((state.get("phases") or {}))
    st_phases = state.get("phases") or {}
    by_phase = defaultdict(list)
    for ev in events:
        if ev.get("phase"):
            by_phase[ev["phase"]].append(ev)
    texts = _review_texts(root, reviews_rel, events)
    current, attempt_usd = {}, defaultdict(float)        # usage belongs to the attempt of the phase's last session
    for ev in events:
        if ev["type"] == "session_start" and ev.get("phase"):
            current[ev["phase"]] = ev.get("attempt")
        elif ev["type"] == "usage" and ev.get("phase"):
            attempt_usd[(ev["phase"], current.get(ev["phase"]))] += float(ev.get("usd") or 0)
    docs: list[dict] = []
    doc_texts: dict[str, str] = {}
    phases = []
    for name in names:
        sp = st_phases.get(name) or {}
        evs = by_phase.get(name, [])
        spec = (project.phases.get(name) or {}) if project else {}
        try:
            gates = list(dict.fromkeys(c.get("check") for c in project.gate_checks(name))) if project else []
            max_attempts = project.max_attempts(name) if project else variant.get("max_attempts")
        except Exception:  # noqa: BLE001
            gates, max_attempts = [], variant.get("max_attempts")
        history = []
        for ev in evs:
            if ev["type"] == "attempt_checks_failed":
                failed = [str(x) for x in (ev.get("failed") or [])]
                history.append({"attempt": ev.get("attempt"), "result": "CHECKS FAIL", "t": ev.get("t"),
                                "summary": _short(f"{len(failed)} gate check{'s' if len(failed) != 1 else ''} "
                                                  "failed" + (": " + "; ".join(failed[:3]) if failed else ""))})
            elif ev["type"] == "review_verdict":
                text = texts.get((name, ev.get("attempt")))
                item = {"attempt": ev.get("attempt"), "result": ev.get("verdict"), "t": ev.get("t"),
                        "summary": _short(ev.get("summary") or (review_summary(text) if text else "")),
                        "findings": _finding_counts(ev.get("findings") or [])}
                if text and meta["docs"]:
                    rel = f"docs/review-{slugify(name)}-a{ev.get('attempt')}.md"
                    doc_texts[rel] = text
                    docs.append({"file": rel, "kind": "review", "phase": name, "attempt": ev.get("attempt"),
                                 "title": f"Review of phase {name}, attempt {ev.get('attempt')}: {ev.get('verdict')}"})
                    item["doc"] = rel
                history.append(item)
        for h in history:
            h["cost_usd"] = _num(attempt_usd.get((name, h.get("attempt")), 0.0))
        status = sp.get("status", "pending")
        if status == "active":
            stage = (sp.get("driver") or {}).get("stage")
            history.append({"attempt": int(sp.get("attempts", 0)) + 1, "result": "OPEN",
                            "summary": "under review" if stage == "review" else "in work"})
        checks = [e for e in evs if e["type"] == "check"]
        last = checks[-1] if checks else None
        key = []
        if last:
            for r in last.get("results") or []:
                if r.get("check") in KEY_CHECKS:
                    key.append({"check": KEY_CHECKS[r["check"]], "name": _short(r.get("name"), 120),
                                "ok": bool(r.get("ok")), "detail": _short(r.get("detail"), 200)})
        art = next((e for e in reversed(evs) if e["type"] == "attempt_artifacts"
                    and e.get("readability_score") is not None), None)
        sessions = [e for e in evs if e["type"] == "session_start"]
        phases.append({
            "name": name, "status": status, "deps": list(spec.get("deps") or []),
            "role": (None if spec.get("agent") == "reviewer" or spec.get("work") is False
                     else spec.get("agent", "default")),
            "attempts": max([int(sp.get("attempts", 0))] + [int(s.get("attempt") or 0) for s in sessions]),
            "max_attempts": max_attempts, "gates": [g for g in gates if g],
            "checks": ({"ok": bool(last.get("ok")), "passed": last.get("passed"),
                        "total": len(last.get("results") or []), "t": last.get("t"),
                        "failed": [_short(x, 120) for x in (last.get("failed") or [])[:8]]} if last else None),
            "key_checks": key[:12], "readability_score": art.get("readability_score") if art else None,
            "history": history, "done_at": sp.get("done_at"), "blocked_reason": _short(sp.get("blocked_reason")),
            "sessions": len(sessions),
            "session_s": round(sum(float(e.get("duration_s") or 0) for e in evs if e["type"] == "model_session")),
            "cost_usd": _num(sum(float(e.get("usd") or 0) for e in evs if e["type"] == "usage")),
        })

    # ---- run state
    if not run.get("id"):
        run_state = "not started"
    elif phases and all(p["status"] == "done" for p in phases):
        run_state = "complete"
    elif run.get("paused"):
        run_state = "paused"
    elif any(p["status"] == "blocked" for p in phases):
        run_state = "blocked"
    else:
        run_state = "in progress"
    open_ = [f"{p['name']}: attempt {p['history'][-1]['attempt']} {p['history'][-1]['summary']}"
             for p in phases if p["history"] and p["history"][-1]["result"] == "OPEN"]
    note = "; ".join(open_)
    if run_state == "paused":
        note = _short(f"paused: {run.get('paused')}", 200)
    elif run_state == "blocked":
        note = "; ".join(f"{p['name']} blocked after {p['attempts']} attempts" for p in phases
                         if p["status"] == "blocked") + ("; " + note if note else "")

    # ---- method
    used_roles = defaultdict(lambda: {"sessions": 0, "usd": 0.0, "models": Counter(), "phases": []})
    for ev in events:
        if ev["type"] == "session_start":
            u = used_roles[ev.get("role")]
            u["sessions"] += 1
            if ev.get("phase") not in u["phases"]:
                u["phases"].append(ev.get("phase"))
        elif ev["type"] == "usage":
            u = used_roles[ev.get("role")]
            u["usd"] += float(ev.get("usd") or 0)
            u["models"][ev.get("model")] += float(ev.get("usd") or 0)
    role_names = list(dict.fromkeys([p["role"] for p in phases if p["role"]] + ["reviewer"]
                                    + [r for r in used_roles if r]))
    roles = []
    for r in role_names:
        c = (cfg.get("roles") or {}).get(r) or _role_cfg(variant, r)
        u = used_roles.get(r)
        roles.append({"role": r, "agent": c.get("agent"), "model": c.get("model"), "effort": c.get("effort"),
                      "sessions": u["sessions"] if u else 0, "cost_usd": _num(u["usd"]) if u else 0,
                      "models_billed": [m for m, _ in u["models"].most_common()] if u else []})
    agents = list(dict.fromkeys(r["agent"] for r in roles if r["agent"]))
    summ = tracking.summarise_events(events) if events else {}
    usage = [e for e in events if e["type"] == "usage"]
    tokens, tok_model = Counter(), defaultdict(Counter)
    for e in usage:
        for k, v in (e.get("tokens") or {}).items():
            if isinstance(v, (int, float)):
                tokens[k] += v
                tok_model[e.get("model")][k] += v
    cost_note = []
    if any(e.get("synthetic") for e in usage):
        cost_note.append("synthetic: a replay without a model, the amounts only exercise the budget")
    unknown = sum(1 for e in events if e["type"] == "usage_unknown")
    if unknown:
        cost_note.append(f"{unknown} session{'s' if unknown != 1 else ''} of an agent that reports no usage "
                         "are not included")
    if any(e.get("priced") is False for e in usage):
        cost_note.append("part of the cost is the amount the agent reported, not priced from tokens")
    sess = [e for e in events if e["type"] == "model_session" and e.get("kind")]
    human = dict(summ.get("human_inputs") or {})
    tools = [{"name": t.get("name"), "version": t.get("installed")}
             for t in ((cfg.get("toolchain") or {}).get("tools") or []) if t.get("installed")]
    design = raw.get("design") if isinstance(raw.get("design"), dict) else {}
    bench = raw.get("bench") if isinstance(raw.get("bench"), dict) else {}
    # scope and board house (scope.py, fab.py); from the raw project file when the project does not load
    scope, outside, fabs = (project.scope, list(project.out_of_scope), dict(project.fab)) if project else (None, [], None)
    if project is None:
        try:
            scope = scope_parse(raw.get("scope"))
            fabs = fab_settings(design)
            fabs["dir"] = str((raw.get("paths") or {}).get("fab_dir") or fabs["dir"])
        except ValueError:
            scope, fabs = None, None
    failed_usd = sum(attempt_usd.get((p["name"], h.get("attempt")), 0.0) for p in phases for h in p["history"]
                     if h["result"] in ("FAIL", "CHECKS FAIL"))
    commit = str(cfg.get("framework_commit") or "")
    entry = {
        "schema": SCHEMA, "slug": slug or slugify(root.name), "generated": now(),
        "generator": f"agentic-pcb {__version__}",
        "title": meta["title"], "description": meta["description"], "category": meta["category"],
        "publish": meta["publish"], "note": meta["note"], "license": meta["license"] or None,
        "workflow": {"kind": "agentic-pcb", "label": f"agentic-pcb {cfg.get('agentic_pcb') or __version__}",
                     "version": cfg.get("agentic_pcb") or __version__,
                     "commit": (commit[:10] + ("-dirty" if commit.endswith("-dirty") else "")) if commit else None},
        "spec": {"profile": profile, "device": bench.get("device"), "level": bench.get("level"),
                 "level_status": bench.get("status"), "covers": bench.get("covers") or [],
                 "variant": variant.get("name"), "variant_description": variant.get("description"),
                 "scope": scope, "scope_label": scope_label(scope), "outside_scope": outside,
                 "fab": {k: fabs.get(k) for k in ("house", "assembly", "source", "dir")} if fabs else None,
                 "limits": {"cost": design.get("cost"), "board": design.get("board"), "jlcpcb": design.get("jlcpcb")}},
        "run": {"id": run.get("id"), "started": run.get("started"),
                "last_event": events[-1].get("t") if events else None},
        "status": _status(phases, run_state, meta, note,
                          costs.package(root, fabs["dir"], fab_files(fabs)) if fabs else costs.package(root), scope),
        "phases": phases,
        "method": {
            "harness": [{"name": AGENT_LABELS.get(a, a), "adapter": a, "version": None} for a in agents],
            "roles": roles, "models": [m for m, _ in Counter({k: v for k, v in (summ.get("cost_by_model") or {})
                                                              .items() if k}).most_common()]
            or list(dict.fromkeys(r["model"] for r in roles if r["model"] and r["model"] != "inherit")),
            "max_attempts": variant.get("max_attempts"),
            "reviewer": variant.get("reviewer") or {}, "prompt_fragments": variant.get("prompt_fragments") or [],
            "parallel_phases": (variant.get("driver") or {}).get("max_parallel"),
            "budget": {"usd_per_run": variant.get("budget_usd_per_run"),
                       "usd_per_month": variant.get("budget_usd_per_month")},
            "human_inputs": {"total": sum(human.values()), "by_kind": human} if events else None,
            "toolchain": tools,
        },
        "numbers": {
            "api_cost": ({"usd": summ.get("cost_usd"), "by_role": {k: v for k, v in (summ.get("cost_by_role") or {})
                                                                  .items() if k},
                          "by_model": {k: v for k, v in (summ.get("cost_by_model") or {}).items() if k},
                          "by_phase": {p["name"]: p["cost_usd"] for p in phases if p["cost_usd"]},
                          "failed_attempts_usd": _num(failed_usd),
                          "note": "; ".join(cost_note)} if events else None),
            "time": ({"wall_s": summ.get("wall_s"), "active_s": summ.get("active_s"),
                      "gap_min": summ.get("gap_min"),
                      "session_s": round(sum(float(e.get("duration_s") or 0) for e in sess))} if events else None),
            "sessions": ({"total": sum(1 for e in events if e["type"] == "session_start"),
                          "failed": sum(1 for e in sess if e.get("ok") is False)} if events else None),
            "tokens": ({"total": int(sum(v for k, v in tokens.items() if k != "web_search")),
                        "by_class": {k: int(v) for k, v in tokens.items() if v},
                        "by_model": {m: int(sum(v for k, v in c.items() if k != "web_search"))
                                     for m, c in tok_model.items() if m}} if tokens else None),
            "manufacturing": costs.manufacturing(root, meta.get("invoice")),
            "budget_pauses": summ.get("budget_pauses", 0),
            "check_runs": summ.get("check_runs"), "failed_check_runs": summ.get("failed_check_runs"),
        },
        "facts": list(meta["facts"]), "links": _links(meta), "images": [], "docs": docs, "notes": notes,
    }

    entry["cost_card"] = costs.cost_card(entry)
    if dest is None:
        return public(entry, root)

    # ---- documents and pictures
    if meta["docs"]:
        for rel, title, kind in (("SPEC.md", "Specification (SPEC.md)", "spec"),
                                 ("DECISIONS.md", "Design decisions (DECISIONS.md)", "decisions")):
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            name = f"docs/{slugify(Path(rel).stem)}.md"
            doc_texts[name] = text
            entry["docs"].insert(0 if kind == "spec" else len(entry["docs"]),
                                 {"file": name, "kind": kind, "title": title})
    _write_docs(dest, doc_texts, entry, root)
    paths = (project.paths if project else None) or raw.get("paths") or {}
    pcb, sch = root / str(paths.get("pcb", "hardware/board.kicad_pcb")), root / str(paths.get("schematic",
                                                                                           "hardware/board.kicad_sch"))
    _pictures(entry, dest, root, meta, render, pcb=pcb, sch=sch)
    _board_facts(entry, pcb, sch, meta.get("power"))
    return write_entry(entry, dest, root)


def _board_facts(entry: dict, pcb: Path | None, sch: Path | None, stated=None) -> None:
    """The facts of the board from its KiCad files (``boardfacts``), into the entry; a note if they cannot be read."""
    try:
        facts = boardfacts.compute(pcb, sch, stated)
    except (OSError, ValueError, IndexError, TypeError) as ex:
        entry.setdefault("notes", []).append(f"board facts not read: {type(ex).__name__}")
        return
    if facts:
        entry["board_facts"] = facts


def _links(meta: dict) -> list[dict]:
    out = []
    if meta.get("repository"):
        out.append({"label": "Repository", "url": str(meta["repository"])})
    for l in meta.get("links") or []:
        if isinstance(l, dict) and l.get("url") and re.match(r"https?://", str(l["url"])):
            out.append({"label": str(l.get("label") or l["url"]), "url": str(l["url"])})
    return out


def _write_docs(dest: Path, texts: dict, entry: dict, root: Path | None = None) -> None:
    keep = []
    for d in entry["docs"]:
        text = public(texts.get(d["file"], ""), root)
        if not text.strip():
            continue
        if len(text.encode()) > DOC_MAX_BYTES:
            text = text.encode()[:DOC_MAX_BYTES].decode("utf-8", errors="ignore") + \
                "\n\n*(cut here: the file is longer than the gallery copies)*\n"
        f = dest / d["file"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        keep.append(d)
    entry["docs"] = keep


# ------------------------------------------------------------------ pictures

def _cache(dest: Path) -> dict:
    return _read_json(dest / ".cache.json") or {}


def _pictures(entry: dict, dest: Path, root: Path, meta: dict, render: bool, pcb: Path | None = None,
              sch: Path | None = None, images_from: Path | None = None) -> None:
    """Photos and figures the metadata names, then KiCad renders and schematic pages of what exists."""
    dest.mkdir(parents=True, exist_ok=True)
    img = dest / "img"
    cache, new_cache = _cache(dest), {}
    notes = entry.setdefault("notes", [])
    images = entry["images"]

    def add(path: Path, kind: str, caption: str, source: str = "") -> None:
        size = media.image_size(path)
        images.append({"file": f"img/{path.name}", "kind": kind, "caption": caption, "source": source,
                       "width": size[0] if size else None, "height": size[1] if size else None,
                       "bytes": path.stat().st_size})

    base = images_from or root
    for n, spec in enumerate(meta.get("images") or [], 1):
        spec = {"file": spec} if isinstance(spec, str) else dict(spec or {})
        if not spec.get("file"):
            continue
        src = expand(spec["file"], base)
        kind = str(spec.get("kind") or "photo")
        if not src.is_file():
            notes.append(f"picture not found: {spec['file']}")
            continue
        try:
            out = media.fit_image(src, img / f"{slugify(kind)}_{n:02d}", kind=kind)
        except (media.MediaError, OSError, ValueError) as ex:
            notes.append(f"picture {spec['file']} left out: {ex}")
            continue
        add(out, kind, str(spec.get("caption") or ""), str(spec["file"]) if not Path(str(spec["file"])).is_absolute()
            and not str(spec["file"]).startswith("~") else Path(str(spec["file"])).name)

    do_render = render and meta.get("render", True)
    for what, src, files in (("pcb", pcb, [pcb] if pcb else []),
                             ("sch", sch, (sorted(sch.parent.glob("*.kicad_sch")) + sorted(sch.parent.glob("*.kicad_pro")))
                              if sch and sch.is_file() else [])):
        if not src or not src.is_file():
            continue
        try:
            sha = media.sha_files(files)
        except OSError:
            continue
        old = cache.get(what) or {}
        version = media.RENDER_VERSION if what == "pcb" else media.SCHEMATIC_VERSION
        if old.get("sha") == sha and old.get("v") == version \
                and all((dest / i["file"]).is_file() for i in old.get("images", [])):
            images.extend(old["images"])                 # the KiCad files did not change: keep the pictures
            if old.get("board"):
                entry["board"] = old["board"]
            new_cache[what] = old
            continue
        if not do_render:
            notes.append(f"{'board renders' if what == 'pcb' else 'schematic pages'}: rendering switched off")
            continue
        try:
            start = len(images)
            size = {}
            if what == "pcb":
                files, size = media.render_board(src, img)
                for kind, f in files:
                    add(f, kind, "Board, top side (KiCad 3D render)" if kind == "render_top"
                        else entry.get("title") or "", src.name)
                if size:
                    entry["board"] = size
            else:
                for sheet, f in media.export_schematic(src, img, mask=lambda t: public(t, root, src.parent)):
                    add(f, "schematic", f"Schematic: {sheet}", src.name)
            new_cache[what] = {"sha": sha, "v": version, "images": images[start:], **({"board": size} if size else {})}
        except (media.MediaError, OSError) as ex:
            notes.append(f"{'board renders' if what == 'pcb' else 'schematic pages'} not made: {ex}")
    if meta.get("cover"):                    # a picture named by hand takes the place of the render on the index
        src = expand(meta["cover"], base)
        try:
            if not src.is_file():
                raise media.MediaError("file not found")
            out = media.fit_image(src, img / "cover_given", kind="cover")
            images[:] = [i for i in images if i.get("kind") != "cover"]
            add(out, "cover", entry.get("title") or "", Path(str(meta["cover"])).name)
        except (media.MediaError, OSError, ValueError) as ex:
            notes.append(f"cover {Path(str(meta['cover'])).name} left out: {ex}")
    (dest / ".cache.json").write_text(json.dumps(new_cache, indent=1) + "\n")


# ------------------------------------------------------------------ a design described in the registry

def _attempt_table(lines: list[str]) -> list[tuple[str, str]]:
    """Rows of a review's own table of attempts ("| Attempt | Verdict | ..."): [(number, PASS or FAIL)]."""
    rows = []
    for i, line in enumerate(lines):
        if re.match(r"^\|\s*attempt\s*\|\s*verdict\b", line, flags=re.I):
            for row in lines[i + 1:]:
                if not row.startswith("|"):
                    break
                m = re.match(r"^\|\s*(\d+)\s*\|\s*(PASS|FAIL)\b", row)
                if m:
                    rows.append((m.group(1), m.group(2)))
            break
    return rows


def _declared_phases(root: Path | None, spec: dict) -> list[dict]:
    """Phases of the predecessor workflow: its ``state/phases.json`` and the kept review of every phase."""
    if root is None:
        return []
    data = _read_json(root / str(spec.get("phases_file", "state/phases.json"))) or {}
    names = [n for n in (spec.get("phases") or list(data)) if n in data] if data else list(spec.get("phases") or [])
    infer = spec.get("review_history") == "from-attempt-number"
    out = []
    for name in names:
        p = data.get(name) or {}
        history, attempts = [], None
        try:
            text = (root / str(spec.get("reviews", "reviews")) / f"{name}.md").read_text(encoding="utf-8",
                                                                                        errors="replace")
        except OSError:
            text = ""
        if text:
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            last = lines[-1] if lines else ""
            verdict = last.split()[-1] if last.startswith("VERDICT:") else None
            rows = _attempt_table(lines)
            m = re.search(r"attempt\s+(\d+)", " ".join(lines[:2]), flags=re.I)
            if rows:                                      # the review lists its own attempts
                history = [{"attempt": int(n), "result": v} for n, v in rows]
            elif m and verdict:
                n = int(m.group(1))
                if infer:
                    history = [{"attempt": i, "result": "FAIL", "inferred": True} for i in range(1, n)]
                history.append({"attempt": n, "result": verdict})
            elif verdict:
                history = [{"attempt": None, "result": verdict}]
            if history:
                history[-1]["summary"] = _short(review_summary(text))
                attempts = history[-1]["attempt"]
        out.append({"name": name, "status": p.get("status", "pending") if data else "done",
                    "deps": list(p.get("deps") or []), "role": None, "attempts": attempts, "max_attempts":
                    spec.get("max_attempts"), "gates": [], "checks": None, "key_checks": [],
                    "readability_score": None, "history": history, "done_at": p.get("done_at"),
                    "blocked_reason": "", "sessions": None, "session_s": None, "cost_usd": None})
    return out


def snapshot_declared(spec: dict, dest: Path, base: Path | None = None, render: bool = True) -> dict:
    """Entry of a design that has no agentic-pcb run log (``kind: predecessor`` in the registry). Phases,
    review results and the unit cost are read from its files; everything else is what the registry states,
    each value with its source."""
    root = expand(spec["project"], base).resolve() if spec.get("project") else None
    if root is not None and not root.is_dir():
        raise EntryError(f"{spec.get('slug')}: project folder not found")
    meta = project_meta({}, root or Path(str(spec.get("slug") or "board")), {k: spec.get(k) for k in OVERRIDE_KEYS})
    meta["docs"] = False                      # nothing is copied out of such a project: links only
    phases = _declared_phases(root, spec)
    method = dict(spec.get("method") or {})
    numbers = dict(spec.get("numbers") or {})
    mfg = costs.manufacturing(root, meta.get("invoice"))
    if mfg and isinstance(numbers.get("manufacturing"), dict):          # what the registry says about the estimate
        mfg["note"] = str(numbers["manufacturing"].get("note") or "")
    wf = dict(spec.get("workflow") or {})
    all_done = bool(phases) and all(p["status"] == "done" for p in phases)
    entry = {
        "schema": SCHEMA, "slug": slugify(spec.get("slug") or (root.name if root else "board")),
        "generated": now(), "generator": f"agentic-pcb {__version__}",
        "title": meta["title"], "description": meta["description"], "category": meta["category"],
        "publish": meta["publish"], "note": meta["note"], "license": meta["license"] or None,
        "workflow": {"kind": str(spec.get("kind") or "predecessor"), "label": wf.get("label") or "predecessor workflow",
                     "version": wf.get("version"), "commit": None, "note": wf.get("note"), "source": wf.get("source")},
        "spec": {"profile": spec.get("profile"), "device": None, "level": None, "level_status": None, "covers": [],
                 "variant": spec.get("variant"), "variant_description": None, "limits": spec.get("limits") or {}},
        "run": {"id": None, "started": None, "last_event": None},
        "status": _status(phases, "complete" if all_done else "in progress", meta,
                          str(spec.get("status_note") or ""), costs.package(root)),
        "phases": phases,
        "phases_note": ("Only the last review of a phase is kept in the project. Earlier results follow from its "
                        "attempt number: in this workflow a new attempt started only after a failed review."
                        if any(h.get("inferred") for p in phases for h in p["history"]) else ""),
        "method": {
            "harness": [{"name": h.get("name"), "adapter": None, "version": h.get("version")}
                        for h in (method.get("harness") or [])],
            "roles": [{"role": r.get("role"), "agent": r.get("agent"), "model": r.get("model"),
                       "effort": r.get("effort"), "sessions": None, "cost_usd": None, "models_billed": [],
                       "note": r.get("note")} for r in (method.get("roles") or [])],
            "models": list(method.get("models") or []), "max_attempts": spec.get("max_attempts"),
            "reviewer": {}, "prompt_fragments": [], "parallel_phases": None,
            "budget": method.get("budget"), "human_inputs": method.get("human_inputs"), "toolchain":
            list(method.get("toolchain") or []), "source": method.get("source"),
        },
        "numbers": {"api_cost": numbers.get("api_cost"), "time": numbers.get("time"),
                    "sessions": numbers.get("sessions"), "tokens": numbers.get("tokens"), "manufacturing": mfg,
                    "budget_pauses": None, "check_runs": None, "failed_check_runs": None,
                    "source": numbers.get("source")},
        "facts": list(meta["facts"]), "links": _links(meta), "images": [], "docs": [], "notes": [],
    }
    entry["cost_card"] = costs.cost_card(entry)
    images_from = expand(spec["images_from"], base).resolve() if spec.get("images_from") else root
    meta["render"] = bool(spec.get("render", False))
    paths = spec.get("paths") or {}
    pcb = (images_from / paths["pcb"]) if images_from and paths.get("pcb") else None
    sch = (images_from / paths["schematic"]) if images_from and paths.get("schematic") else None
    _pictures(entry, dest, images_from or dest, meta, render, pcb=pcb, sch=sch, images_from=images_from)
    # the facts of the board: its schematic, if the registry names none, is the one beside the board file
    _board_facts(entry, pcb, sch or (pcb.with_suffix(".kicad_sch") if pcb else None), meta.get("power"))
    return write_entry(entry, dest, root, images_from)


# ------------------------------------------------------------------ entry folders

def write_entry(entry: dict, dest: Path, *roots: Path | None) -> dict:
    """Write entry.json (as ``public`` leaves it; ``roots`` are the project folders) and remove pictures and
    documents of an earlier version that it no longer names."""
    entry = public(entry, *roots)
    dest.mkdir(parents=True, exist_ok=True)
    keep = {i["file"] for i in entry["images"]} | {d["file"] for d in entry["docs"]}
    for sub in ("img", "docs"):
        if (dest / sub).is_dir():
            for f in (dest / sub).iterdir():
                if f.is_file() and f"{sub}/{f.name}" not in keep:
                    f.unlink()
    tmp = dest / "entry.json.tmp"
    tmp.write_text(json.dumps(entry, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(dest / "entry.json")
    return entry


def load_entry(folder: Path) -> dict | None:
    e = _read_json(folder / "entry.json")
    if not isinstance(e, dict) or e.get("schema") != SCHEMA or not e.get("slug"):
        return None
    st = e.get("status")
    if isinstance(st, dict):                       # step names of entries written before 2026-12-19
        if isinstance(st.get("stage"), str):
            st["stage"] = costs.step_name(st["stage"])
        lad = st.get("ladder")
        if isinstance(lad, dict):
            if isinstance(lad.get("step"), str):
                lad["step"] = costs.step_name(lad["step"])
            for s in lad.get("steps") or []:
                if isinstance(s, dict) and isinstance(s.get("name"), str):
                    s["name"] = costs.step_name(s["name"])
    return e


def apply_overrides(entry: dict, over: dict) -> dict:
    """Registry values on top of an entry that was made elsewhere (the facts a tool cannot know)."""
    for k in ("title", "description", "category", "note", "license"):
        if over.get(k):
            entry[k] = str(over[k])
    st = entry["status"]
    if any(k in over for k in costs.MANUAL):
        old = {s["name"]: s for s in (st.get("ladder") or {}).get("steps") or []}
        flags = {k: over[k] if k in over else old.get(k, {}) for k in costs.MANUAL}
        lad = costs.ladder(entry.get("phases") or [], st.get("package"), flags, (entry.get("spec") or {}).get("scope"))
        st.update({s["name"]: s["reached"] for s in lad["steps"] if s["name"] in costs.MANUAL})
        st["ladder"], st["stage"] = lad, lad["step"]
    if isinstance(over.get("invoice"), dict):
        n = entry.setdefault("numbers", {})
        inv = costs.manufacturing(None, over["invoice"])
        if inv:
            n["manufacturing"] = {**(n.get("manufacturing") or inv), "invoice": inv["invoice"]}
    entry["cost_card"] = costs.cost_card(entry)
    if over.get("facts"):
        entry["facts"] = list(over["facts"])
    if over.get("power") and entry.get("board_facts"):
        entry["board_facts"] = boardfacts.with_stated(entry["board_facts"], over["power"])
    extra = _links({"repository": over.get("repository"), "links": over.get("links")})
    have = {l["url"] for l in entry.get("links") or []}
    entry["links"] = (entry.get("links") or []) + [l for l in extra if l["url"] not in have]
    return entry


def register(root: Path | None = None, project=None, collection: str | Path | None = None,
             overrides: dict | None = None, render: bool = True) -> dict | None:
    """Add or update the entry of an agentic-pcb project in the collection folder (the driver calls this at
    every milestone; ``agentic-pcb gallery add`` does it by hand). Returns what was done, or None when the
    collection is switched off. ``publish: false`` removes an entry the project had."""
    coll = collection_dir(collection)
    if coll is None:
        return None
    root = Path(project.root if project is not None else root).resolve()
    raw = project.raw if project is not None else (yaml.safe_load((root / "agentic-pcb.yaml").read_text()) or {})
    block = raw.get("gallery") if isinstance(raw.get("gallery"), dict) else {}
    slug = slugify(block.get("slug") or root.name)
    dest = coll / slug
    origin = dest / ".origin"
    if dest.is_dir() and origin.is_file() and origin.read_text().strip() != str(root):
        slug = f"{slug}-{slugify(tracking.sha(str(root))[:6])}"         # another project with the same folder name
        dest, origin = coll / slug, coll / slug / ".origin"
    publish = block.get("publish", True) if (overrides or {}).get("publish") is None else overrides["publish"]
    if not publish:
        if (dest / "entry.json").is_file() and origin.is_file():
            shutil.rmtree(dest)
        return {"slug": slug, "published": False, "images": 0, "docs": 0}
    dest.mkdir(parents=True, exist_ok=True)
    origin.write_text(str(root) + "\n")           # stays on this machine: never copied into a site
    e = snapshot_run(root, dest, project=project, overrides=overrides, render=render, slug=slug)
    return {"slug": slug, "published": True, "images": len(e["images"]), "docs": len(e["docs"]),
            "phases_done": e["status"]["phases_done"], "phases_total": e["status"]["phases_total"]}
