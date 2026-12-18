"""Steps the run driver runs after a work session and before the gate checks of a phase.

Configured in the variant::

    driver:
      post_work:
        schematic:
          - {step: redraw, mode: if_needed}

A step returns a small dict for the event log (``post_step``); its ``note`` goes into the findings of
the next session if the gate fails. A step that fails never stops the run: the gate checks that follow
judge what is in the project.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

STEPS: dict = {}


def step(name):
    def reg(fn):
        STEPS[name] = fn
        return fn
    return reg


def run(engine, phase: str, attempt: int, spec: dict) -> dict:
    name = spec.get("step")
    if name not in STEPS:
        raise KeyError(f"unknown post-work step '{name}' (known: {', '.join(sorted(STEPS)) or 'none'})")
    return STEPS[name](engine, phase, attempt, spec)


@step("redraw")
def redraw(engine, phase: str, attempt: int, spec: dict) -> dict:
    """Redraw the schematic of the project readable and keep the proof that it is the same circuit.

    The schematic the agent left is the circuit. The redraw engine draws that circuit again (wires, framed
    blocks, sheet pins) and proves on its own output that the netlist is the same and that ERC shows nothing
    new. This step uses the engine only through its command, ``agentic-pcb redraw``:

    1. ``agentic-pcb redraw <schematic> <build>/redraw/<phase>-<attempt>/redrawn``
    2. the netlist and the ERC report of the agent's drawing go to ``reference/netlist.xml`` and
       ``reference/erc.json``: the references of the ``netlist_equivalence`` and ``erc_baseline`` gates, which
       then check the schematic that is in the project, whoever drew it
    3. if the engine accepts its drawing and (``adopt: if_better``) no readability score got lower, the agent's
       sheets move to ``<build>/redraw/<phase>-<attempt>/original/`` and the redrawn sheets take their place.
       The project file is replaced by the engine's copy if that differs (the engine moves the net-class
       patterns of nets it renamed); libraries and everything else stay as they are.

    Options: ``adopt`` (if_better, the default | always | never), ``route`` (true), ``render`` (false),
    ``timeout_s`` (1800), ``reference_dir`` (reference), ``args`` (more arguments for the command).
    """
    from .kicad import schematic as ksch
    p = engine.p
    rel = p.paths.get("schematic")
    if not rel:
        return {"ok": False, "adopted": False, "reason": "the project has no path 'schematic'"}
    src = p.root / rel
    if not src.is_file():
        return {"ok": False, "adopted": False, "reason": f"schematic {rel} not found"}
    work = p.build / "redraw" / f"{phase}-{attempt}"
    shutil.rmtree(work, ignore_errors=True)
    out = work / "redrawn"
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "agentic_pcb.cli", "redraw", str(src), str(out)]
    if not spec.get("render", False):
        cmd.append("--no-render")
    if not spec.get("route", True):
        cmd.append("--no-route")
    cmd += [str(a) for a in spec.get("args") or []]
    try:
        r = subprocess.run(cmd, cwd=p.root, capture_output=True, text=True, timeout=int(spec.get("timeout_s", 1800)))
        rc, log = r.returncode, (r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        rc, log = 124, "timeout"
    (work / "redraw.log").write_text(log + "\n")
    info = {"ok": False, "adopted": False, "exit": rc, "report": str((out / ".redraw" / "redraw_report.md"))}
    # references for the gates: the circuit as the agent drew it
    ref_dir = p.root / spec.get("reference_dir", "reference")
    src_files = out / ".redraw" / "source"
    netlists = sorted(src_files.glob("*.netlist.xml")) if src_files.is_dir() else []
    if netlists:
        ref_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(netlists[0], ref_dir / "netlist.xml")
        if (src_files / "erc.json").is_file():
            shutil.copyfile(src_files / "erc.json", ref_dir / "erc.json")
        info["reference"] = str((ref_dir / "netlist.xml").relative_to(p.root))
    try:
        rep = json.loads((out / ".redraw" / "redraw_report.json").read_text())
    except (OSError, ValueError):
        info["reason"] = f"the redraw engine gave no report (exit code {rc}): {log.strip().splitlines()[-1][:200] if log.strip() else ''}"
        info["note"] = f"The automatic redraw of the schematic did not run ({info['reason']}); the schematic is as the session left it."
        return info
    info.update(ok=True, accepted=bool(rep.get("ok")), netlist=rep.get("netlist"), score=rep.get("score"))
    mode = spec.get("adopt", "if_better")
    worse = [k for k, v in (rep.get("score") or {}).items()
             if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] is not None and v[1] is not None and v[1] < v[0]]
    if mode == "never":
        info["reason"] = "adopt: never"
    elif not rep.get("ok"):
        info["reason"] = "the engine does not accept its own drawing (not the same circuit, or new ERC errors)"
    elif mode != "always" and worse:
        info["reason"] = f"the redrawn schematic scores lower than the session's drawing ({', '.join(worse)})"
    elif not (out / src.name).is_file():
        info["reason"] = f"the redrawn project has no root sheet {src.name}"
    else:
        old = [sh.path.resolve() for sh in ksch.load(src).sheets]
        new = [f for f in sorted(out.rglob("*.kicad_sch")) if ".redraw" not in f.relative_to(out).parts]
        keep = work / "original"
        for f in dict.fromkeys(old):
            try:
                dest = keep / f.relative_to(src.parent.resolve())
            except ValueError:
                continue                                  # a sheet outside the schematic folder stays where it is
            if f.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(dest))
        for f in new:
            dest = src.parent / f.relative_to(out)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
        # the engine renames some nets (a local label becomes a sheet pin) and moves their net-class
        # patterns in its copy of the project file: without that copy the nets would lose their classes
        pro_new, pro_old = out / (src.stem + ".kicad_pro"), src.with_suffix(".kicad_pro")
        if pro_new.is_file() and pro_old.is_file() and pro_new.read_bytes() != pro_old.read_bytes():
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pro_old, keep / pro_old.name)
            shutil.copyfile(pro_new, pro_old)
            info["project_file"] = "replaced by the engine's copy (net classes follow the renamed nets)"
        info.update(adopted=True, sheets=len(new), original=str(keep))
    if not info["adopted"]:
        info["note"] = (f"The automatic redraw of the schematic was not adopted: {info['reason']}. The schematic is as "
                        f"the session left it. Report: {info['report']}")
    return info
