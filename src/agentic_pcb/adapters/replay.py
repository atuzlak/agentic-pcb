"""Replay agent: the loop without a model.

A work session copies the recorded outputs of one phase of a finished design into the project; a
review session restates the gate checks and derives the verdict from them. Nothing is generated and
nothing is judged: the replay proves that the run driver, the gates, the retries, the budget pause and
the recorder work end to end, at no model cost, and it is the regression test of the loop.

Configuration in the variant::

    roles: {default: {agent: replay}, reviewer: {agent: replay}}
    replay:
      manifest: bench/replay/bass-interface.yaml   # or inline: {phases: {<phase>: {copy: [...]}}}
      source: /path/to/the/finished/design         # default: the manifest's source_env variable
      inject:                                      # deliberate failures, to exercise the retry paths
        - {phase: schematic, attempt: 1, omit: [docs/04_schematic_notes.md]}   # gate fails once
        - {phase: pcb, attempt: 1, review: FAIL}                               # review fails once
      synthetic_usd_per_session: 0.0               # made-up cost per session, to exercise the budget caps

Manifest: ``phases.<phase>.copy`` lists files, folders or globs relative to the source root;
``exclude`` lists patterns to leave out; ``link`` lists paths that are linked instead of copied
(large read-only caches). Synthetic cost is labelled as such everywhere it is recorded.
"""
from __future__ import annotations

import fnmatch
import os
import shutil
import time
from pathlib import Path

import yaml

from ..config import REPO
from . import Agent, Request, Result

MODEL = "local/replay-synthetic"      # no price row: only the synthetic cost counts


def _match(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatch(rel, p) or rel == p or rel.startswith(p.rstrip("/") + "/") for p in patterns or [])


class ReplayAgent(Agent):
    name = "replay"
    provider = "local"

    def __init__(self, project, role: str):
        self.project, self.role = project, role
        self.cfg = dict(project.variant.raw.get("replay") or {})
        m = self.cfg.get("manifest") or {}
        if isinstance(m, (str, Path)):
            mp = Path(os.path.expandvars(str(m))).expanduser()
            cands = [mp] if mp.is_absolute() else [project.root / mp, REPO / mp]
            found = next((c for c in cands if c.is_file()), None)
            if found is None:
                raise FileNotFoundError(f"replay manifest '{m}' not found (looked in {[str(c) for c in cands]})")
            m = yaml.safe_load(found.read_text()) or {}
        # phases of the manifest under the names this project uses (an old name such as jlcpcb works too)
        m = {**m, "phases": {project.resolve_phase(k): v for k, v in (m.get("phases") or {}).items()}}
        self.manifest = m
        src = self.cfg.get("source") or os.environ.get(str(m.get("source_env") or ""), "")
        self.source = Path(os.path.expandvars(str(src))).expanduser() if src else None

    # ------------------------------------------------------------------ helpers
    def injected(self, phase: str, attempt: int, key: str):
        for inj in self.cfg.get("inject") or []:
            if (self.project.resolve_phase(str(inj.get("phase"))) == phase and int(inj.get("attempt", 1)) == attempt
                    and key in inj):
                return inj[key]
        return None

    def describe(self, req: Request) -> str:
        if req.kind == "review":
            return "replay reviewer (no model): verdict from the gate checks"
        n = len((self.manifest.get("phases") or {}).get(req.phase, {}).get("copy") or [])
        return f"replay (no model): copy {n} recorded path(s) of phase '{req.phase}' from {self.source}"

    def files(self, phase: str) -> tuple[list[tuple[Path, str]], list[str]]:
        """(source file, relative path) of everything the phase copies; and the manifest entries not found."""
        spec = (self.manifest.get("phases") or {}).get(phase) or {}
        skip = list(spec.get("exclude") or []) + list(spec.get("link") or [])
        out, missing, seen = [], [], set()

        def add(f: Path):
            rel = f.relative_to(self.source).as_posix()
            if rel not in seen and not _match(rel, skip):
                seen.add(rel)
                out.append((f, rel))

        for pat in spec.get("copy") or []:
            hits = sorted(self.source.glob(pat)) if any(c in pat for c in "*?[") else [self.source / pat]
            hits = [h for h in hits if h.exists()]
            if not hits:
                missing.append(pat)
            for h in hits:
                if not h.is_dir():
                    add(h)
                    continue
                for base, dirs, names in os.walk(h):        # excluded folders are not entered (large caches)
                    b = Path(base)
                    dirs[:] = sorted(d for d in dirs
                                     if not _match((b / d).relative_to(self.source).as_posix() + "/_", skip))
                    for n in sorted(names):
                        add(b / n)
        return out, missing

    def usage(self) -> dict:
        usd = float(self.cfg.get("synthetic_usd_per_session") or 0)
        return {"usage": [(MODEL, {})], "reported_usd": usd, "synthetic": True} if usd else {}

    # ------------------------------------------------------------------ sessions
    def run(self, req: Request) -> Result:
        t0 = time.time()
        res = self.review(req) if req.kind == "review" else self.work(req)
        res.duration_s = round(time.time() - t0, 2)
        res.meta.update({"agent": "replay", "model": None})
        for k, v in self.usage().items():
            setattr(res, k, v)
        return res

    def work(self, req: Request) -> Result:
        phases = self.manifest.get("phases") or {}
        if req.phase not in phases:
            return Result(ok=True, text=f"replay: phase '{req.phase}' has no recorded outputs; nothing copied")
        if self.source is None or not self.source.is_dir():
            return Result(ok=False, produced=False, error=f"replay source not found: {self.source} (set "
                          f"`replay.source` or ${self.manifest.get('source_env')})")
        files, missing = self.files(req.phase)
        if missing:
            return Result(ok=False, produced=False, error=f"replay manifest entries not found in {self.source}: "
                          f"{missing[:10]}")
        omit = self.injected(req.phase, req.attempt, "omit") or []
        root, n, size, left_out = self.project.root, 0, 0, []
        for f, rel in files:
            if _match(rel, omit):
                left_out.append(rel)
                continue
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            n += 1
            size += f.stat().st_size
        links = []
        for rel in phases[req.phase].get("link") or []:
            src, dst = self.source / rel, root / rel
            if src.exists() and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.symlink_to(src, target_is_directory=src.is_dir())
                links.append(rel)
        text = (f"replay: copied {n} recorded file(s) ({size / 1e6:.1f} MB) of phase '{req.phase}' from "
                f"{self.manifest.get('name', self.source.name)}")
        if left_out:
            text += f"; left out on purpose (replay.inject, attempt {req.attempt}): {left_out}"
        if links:
            text += f"; linked: {links}"
        return Result(ok=True, text=text, meta={"files": n, "bytes": size, "omitted": left_out, "linked": links})

    def review(self, req: Request) -> Result:
        forced = self.injected(req.phase, req.attempt, "review")
        lines = [f"# Review of phase '{req.phase}', attempt {req.attempt} (replay reviewer)", "",
                 "Written by the replay agent of agentic-pcb, not by a model and not by a person. It restates the "
                 "gate checks and derives the verdict from them; it is not a design review.", "",
                 f"- gate checks before this review: {'all passed' if req.checks_ok else 'FAILED'}"]
        fails = [l for l in req.checks_text.splitlines() if l.startswith("FAIL")]
        lines += [f"  - {l}" for l in fails[:40]]
        verdict = "PASS" if req.checks_ok else "FAIL"
        if str(forced or "").upper() == "FAIL":
            verdict = "FAIL"
            lines += ["", "- major: failure injected by the replay configuration (`replay.inject`) to exercise the "
                      "retry path; not a finding about the design."]
        elif not req.checks_ok:
            lines += ["", "- blocker: the gate checks of this phase fail (list above)."]
        lines += ["", f"VERDICT: {verdict}"]
        return Result(ok=True, text="\n".join(lines) + "\n", meta={"injected": bool(forced)})


# ---------------------------------------------------------------------- a fresh project for a replay
def init_project(manifest_path, source, dest, variant: str | None = None) -> Path:
    """Create the project a replay runs in: project file from the manifest's ``project`` block, the run's
    inputs (SPEC.md) from the source, a git repository for the per-attempt commits. Returns the project file."""
    import subprocess
    manifest_path, source, dest = Path(manifest_path).resolve(), Path(source).resolve(), Path(dest).resolve()
    m = yaml.safe_load(manifest_path.read_text()) or {}
    proj = dict(m.get("project") or {})
    if not source.is_dir():
        raise FileNotFoundError(f"replay source not found: {source}")
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"{dest} is not empty")
    dest.mkdir(parents=True, exist_ok=True)
    cfg = {"profile": proj.get("profile", "general"), "variant": variant or proj.get("variant"), "build": "build"}
    py = proj.pop("python_in_source", None)
    if py and (source / py).exists():
        cfg["python"] = str(source / py)
    if proj.get("paths"):
        cfg["paths"] = proj["paths"]
    (dest / "agentic-pcb.yaml").write_text(
        f"# Replay project of '{m.get('name', source.name)}': the recorded files are copied phase by phase by the\n"
        "# replay agent of agentic-pcb. No model is involved.\n" + yaml.safe_dump(cfg, sort_keys=False))
    for rel in m.get("inputs") or []:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, dest / rel)
    (dest / ".gitignore").write_text("build/\n.agentic-pcb/\n.venv/\n*.kicad_prl\n*-backups/\nfp-info-cache\n"
                                     "__pycache__/\nfirmware/.deps\nfirmware/build/\n")
    g = ["git", "-C", str(dest)]
    subprocess.run(g + ["init", "-q"], capture_output=True, timeout=60)
    who = subprocess.run(g + ["config", "user.email"], capture_output=True, text=True, timeout=20)
    ident = [] if who.stdout.strip() else ["-c", "user.name=agentic-pcb", "-c", "user.email=agentic-pcb@localhost"]
    subprocess.run(g + ["add", "-A"], capture_output=True, timeout=60)
    subprocess.run(g + ident + ["commit", "-q", "-m", "replay project: inputs"], capture_output=True, timeout=60)
    return dest / "agentic-pcb.yaml"


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m agentic_pcb.adapters.replay",
                                 description="create the project for a replay run (then: agentic-pcb run --execute)")
    ap.add_argument("manifest", help="replay manifest, e.g. bench/replay/bass-interface.yaml")
    ap.add_argument("dest", help="new, empty folder for the replay project")
    ap.add_argument("--source", help="checkout of the finished design (default: the manifest's source_env variable)")
    ap.add_argument("--variant", help="variant name or file (default: from the manifest)")
    a = ap.parse_args(argv)
    m = yaml.safe_load(Path(a.manifest).read_text()) or {}
    src = a.source or os.environ.get(str(m.get("source_env") or ""), "")
    if not src:
        print(f"no source: pass --source or set ${m.get('source_env')}")
        return 2
    try:
        cfg = init_project(a.manifest, src, a.dest, a.variant)
    except (FileNotFoundError, FileExistsError) as ex:
        print(f"replay: {ex}")
        return 2
    print(f"replay project {cfg.parent} created; next: cd {cfg.parent} && agentic-pcb run --execute")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
