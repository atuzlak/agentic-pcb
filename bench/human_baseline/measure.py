#!/usr/bin/env python3
"""Measure the schematic readability of the sampled repositories (one Slurm array task = one chunk).

Per repository: a shallow, blob-less, sparse clone of only `*.kicad_pro` and `*.kicad_sch` into a fresh
empty directory (no hooks, no submodules, no LFS, no symlinks), the commit SHA, the KiCad projects
(root schematic = same stem as the `.kicad_pro`), the readability analysis of each project without
renders, one JSON line per project plus one per repository, then the clone is deleted. Only metrics
are kept, never schematic files or renders.

Downloaded files are untrusted data: nothing from a clone is executed. Each project is analysed by
this script in a child process started with `python -I` (cwd outside the clone, killed after the
per-project timeout); every file the parser opens must lie inside the clone (or the child's own output
folder), which also covers hierarchical sheet paths such as `../../x.kicad_sch`. kicad-cli (netlist
export, needed for the decoupling metric) runs natively or from the Apptainer image through a small
wrapper on PATH.

    measure.py run --sample sample.csv --results R --task-index 3 --chunk-size 20 [--sif kicad.sif]
    measure.py run --sample sample.csv --results R --repos owner/a,owner/b      (local test)
    measure.py reference --sch .../bass-interface.kicad_sch --results R            (same pipeline)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
HB_VERSION = "0.1.0"
MIN_SYMBOLS = 5                 # fewer real parts: not a design (template, empty or library demo)
MAX_SCH_FILES = 1000            # more schematic files in one repository: a library or archive, skipped
MAX_SCH_BYTES = 64 * 2 ** 20    # one schematic file larger than this is not parsed
KICAD6_FIRST = 20211123         # file format of the KiCad 6.0 release
RELEASE_VERSIONS = [(20211123, 6), (20230121, 7), (20231120, 8), (20250114, 9)]
STATUS_RANK = {"ok": 0, "skipped": 1, "timeout": 2, "parse_error": 3}
IMAGE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"   # PATH inside the KiCad image

# git: no hooks, no templates, no credentials, no symlinks, no LFS, no submodules, no local protocols
GIT_CFG = ["-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false", "-c", "credential.helper=",
           "-c", "init.templateDir=", "-c", "protocol.file.allow=never", "-c", "protocol.ext.allow=never",
           "-c", "submodule.recurse=false", "-c", "fetch.recurseSubmodules=false", "-c", "core.fsmonitor=false",
           "-c", "filter.lfs.smudge=", "-c", "filter.lfs.process=", "-c", "filter.lfs.required=false",
           "-c", "advice.detachedHead=false", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60"]
UNAVAILABLE = re.compile(r"Repository not found|could not read Username|terminal prompts disabled|"
                         r"returned error: 40[134]|access denied|DMCA|is disabled", re.I)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def import_path() -> None:
    """agentic_pcb from the environment, else from this repository's src/ (our own code, never a clone)."""
    try:
        import agentic_pcb  # noqa: F401
    except ImportError:
        src = HERE.parents[1] / "src"
        if (src / "agentic_pcb").is_dir():
            sys.path.insert(0, str(src))


def git_env() -> dict:
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ASKPASS": "/bin/false", "SSH_ASKPASS": "/bin/false",
                "GIT_ALLOW_PROTOCOL": "https"})
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


def run(cmd: list[str], timeout: float, cwd: str | Path | None = None, env: dict | None = None) -> tuple[int, str, str]:
    """Run with a hard timeout; the whole process group is killed on expiry. -> (code, stdout, stderr)."""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return 124, out or "", (err or "") + "\n[timeout]"


def short(msg: str, n: int = 300) -> str:
    msg = " ".join(str(msg).split())
    return msg if len(msg) <= n else msg[: n - 3] + "..."


# ------------------------------------------------------------------------------------ KiCad version

def kicad_major(version: int | None, generator_version: str | None) -> str:
    """KiCad release that wrote the file: '6'..'10', 'N nightly' for X.99 builds, 'pre-6' for 5.99 files."""
    if generator_version:
        m = re.match(r"(\d+)\.(\d+)", generator_version)
        if m:
            major, minor = int(m.group(1)), int(m.group(2))
            return f"{major + 1} nightly" if minor >= 99 else str(major)
    if version is None:
        return "unknown"
    if version < KICAD6_FIRST:
        return "pre-6"
    major = 6
    for v, mj in RELEASE_VERSIONS:
        if version >= v:
            major = mj
    return str(major)


def read_header(path: Path) -> dict:
    with open(path, "rb") as f:
        head = f.read(4096).decode("utf-8", "replace")
    if head.startswith("version https://git-lfs"):
        return {"lfs_pointer": True}
    if not head.lstrip().startswith("(kicad_sch"):
        return {"not_kicad_sch": True}
    v = re.search(r"\(version\s+(\d+)\)", head)
    g = re.search(r'\(generator\s+"?([^")\s]+)"?\)', head)
    gv = re.search(r'\(generator_version\s+"([^"]*)"\)', head)
    return {"version": int(v.group(1)) if v else None, "generator": g.group(1) if g else None,
            "generator_version": gv.group(1) if gv else None}


# ------------------------------------------------------------------------------------ child: one project

def measure_one(root: str, allowed: str, out: str) -> dict:
    """Runs in a child process (python -I). Prints nothing itself; returns the project record."""
    import_path()
    from agentic_pcb import sexpr
    from agentic_pcb.kicad import schematic as ksch
    from agentic_pcb.readability import report as rr

    roots = [Path(allowed).resolve(), Path(out).resolve()]
    orig = sexpr.parse_file

    def guarded(path):
        p = Path(path)
        rp = p.resolve()
        if not any(rp == r or r in rp.parents for r in roots):
            raise PermissionError(f"outside the repository: {path}")
        if p.is_symlink() or not rp.is_file():
            raise PermissionError(f"not a regular file: {path}")
        if rp.stat().st_size > MAX_SCH_BYTES:
            raise PermissionError(f"larger than {MAX_SCH_BYTES >> 20} MB: {path}")
        return orig(rp)

    sexpr.parse_file = guarded
    try:
        return _measure(Path(root), allowed, out, ksch, rr)
    finally:
        sexpr.parse_file = orig


def _measure(rootp: Path, allowed: str, out: str, ksch, rr) -> dict:
    rec: dict = {}
    hdr = read_header(rootp)
    rec.update({k: hdr.get(k) for k in ("version", "generator", "generator_version")})
    rec["kicad_file_version"] = rec.pop("version")
    rec["kicad_major"] = kicad_major(rec["kicad_file_version"], rec["generator_version"])
    if hdr.get("lfs_pointer"):
        return dict(rec, status="skipped", error="lfs_pointer: schematic stored in Git LFS (not downloaded)")
    if hdr.get("not_kicad_sch"):
        return dict(rec, status="parse_error", error="not a kicad_sch file")
    if rec["kicad_major"] == "pre-6":
        return dict(rec, status="skipped", error=f"pre_kicad6: file version {rec['kicad_file_version']} "
                    "(KiCad 5.99 nightly)")
    # pass 1: the hierarchy, read with our own code only, before kicad-cli sees anything
    sch = ksch.load(rootp)
    unsafe = [e for e in sch.errors if "outside the repository" in e or "not a regular file" in e
              or "larger than" in e]
    sheet_versions = []
    for sh in sch.sheets:
        try:
            v = read_header(sh.path).get("version")
            if v:
                sheet_versions.append(v)
        except OSError:
            pass
    rec["sheet_file_versions"] = [min(sheet_versions), max(sheet_versions)] if sheet_versions else None
    if unsafe:
        return dict(rec, status="skipped", error="unsafe_path: " + short(unsafe[0].replace(allowed, "<repo>"), 200))
    # pass 2: the readability analysis, exactly as `agentic-pcb readability --no-render`
    data = rr.run(rootp, Path(out), render=False, tiles=0)
    M = data["metrics"]
    keep = {k: v for k, v in M.items() if isinstance(v, (int, float, bool, type(None))) or k == "overlaps_by_type"}
    rec.update({"sheets": M.get("sheets"), "symbols": M.get("symbols"), "power_symbols": M.get("power_symbols"),
                "score": data["score"], "categories": data["categories"], "subscores": data["subscores"],
                "metrics": keep, "netlist": bool(data["netlist"]),
                "parse_errors": [short(e.replace(allowed, "<repo>"), 200) for e in data["parse_errors"]][:5]})
    if data["parse_errors"]:
        rec.update(status="parse_error", error=f"{len(data['parse_errors'])} sheet(s) not read: "
                   + rec["parse_errors"][0])
    elif not data["netlist"]:
        rec.update(status="parse_error", error="kicad-cli netlist export failed (decoupling not scored)")
    elif (M.get("symbols") or 0) < MIN_SYMBOLS:
        rec.update(status="skipped", error=f"too_small: {M.get('symbols')} symbols (< {MIN_SYMBOLS})")
    else:
        rec.update(status="ok", error="")
    return rec


# ------------------------------------------------------------------------------------ parent: repositories

class Runner:
    def __init__(self, a, results: Path, label: str):
        self.a = a
        self.results = results
        self.out_file = results / "tasks" / f"{label}.jsonl"
        self.out_file.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.stop_reason = ""
        self.work = Path(a.work).resolve() if a.work else Path(tempfile.mkdtemp(prefix="hb-"))
        self.work.mkdir(parents=True, exist_ok=True)
        self.bin = self.work / "bin"
        self.khome = self.work / "khome"
        self.kicad_version = ""
        self.tool = {}

    # -- kicad-cli wrapper
    def setup_kicad(self) -> None:
        self.bin.mkdir(exist_ok=True)
        self.khome.mkdir(exist_ok=True)
        q = shlex.quote
        if self.a.sif:
            awork = self.work / "apptainer-work"
            awork.mkdir(exist_ok=True)
            # the image's own PATH, so that kicad-cli can never resolve to this wrapper (it lies in a bound folder)
            body = (f"exec apptainer exec --containall --workdir {q(str(awork))} --home {q(str(self.khome))} "
                    f"--bind {q(str(self.work))} {q(self.a.sif)} env PATH={IMAGE_PATH} kicad-cli \"$@\"")
        else:
            native = self.a.kicad_cli or shutil.which("kicad-cli")
            if not native:
                raise SystemExit("kicad-cli not found (give --sif for the Apptainer image or --kicad-cli)")
            kh = q(str(self.khome))
            body = (f"HOME={kh} XDG_CONFIG_HOME={kh}/.config XDG_CACHE_HOME={kh}/.cache "
                    f"XDG_DATA_HOME={kh}/.local/share KICAD_CONFIG_HOME= exec {q(native)} \"$@\"")
        shim = self.bin / "kicad-cli"
        shim.write_text("#!/bin/sh\n# written by measure.py: kicad-cli for the human baseline\n" + body + "\n")
        shim.chmod(0o755)
        code, out, err = run([str(shim), "version"], 300, cwd=self.work)
        self.kicad_version = (out.strip().splitlines() or ["?"])[-1] if code == 0 else ""
        if not self.kicad_version:
            raise SystemExit(f"kicad-cli does not start: {short(err)}")
        mm = ".".join(self.kicad_version.split(".")[:2])
        # global library tables from KiCad's templates, as KiCad's own image does for its user
        cfg = f"$HOME/.config/kicad/{mm}"
        cmd = f'mkdir -p "{cfg}" && cp /usr/share/kicad/template/*-lib-table "{cfg}/" 2>/dev/null || true'
        if self.a.sif:
            run(["apptainer", "exec", "--containall", "--workdir", str(self.work / "apptainer-work"),
                 "--home", str(self.khome), "--bind", str(self.work), self.a.sif, "sh", "-c", cmd], 300)
        else:
            run(["sh", "-c", cmd], 60, env=dict(os.environ, HOME=str(self.khome)))
        self.tool = {"hb_version": HB_VERSION, "agentic_pcb": agentic_pcb_version(),
                     "kicad_cli": self.kicad_version, "kicad_from": "apptainer" if self.a.sif else "native",
                     "python": sys.version.split()[0]}

    def child_env(self) -> dict:
        env = dict(os.environ)
        env["PATH"] = f"{self.bin}{os.pathsep}{env.get('PATH', '')}"
        return env

    # -- results
    def write(self, lines: list[dict]) -> None:
        text = "".join(json.dumps(r, sort_keys=False) + "\n" for r in lines)
        with self.lock:
            with open(self.out_file, "a", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())

    def free_mb(self) -> float:
        return shutil.disk_usage(self.work).free / 2 ** 20

    # -- one project in a child process
    def project(self, root: Path, allowed: Path, out: Path) -> dict:
        out.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        code, so, se = run([sys.executable, "-I", str(Path(__file__).resolve()), "_one", str(root), str(allowed),
                            str(out)], self.a.timeout, cwd=out, env=self.child_env())
        dt = round(time.monotonic() - t0, 1)
        if code == 124:
            return {"status": "timeout", "error": f"no result within {self.a.timeout} s", "seconds": dt}
        lines = [l for l in so.splitlines() if l.startswith("{")]
        if code != 0 or not lines:
            tail = se.strip().splitlines()[-1] if se.strip() else f"exit code {code}"
            return {"status": "parse_error", "error": short(tail.replace(str(allowed), "<repo>")), "seconds": dt}
        rec = json.loads(lines[-1])
        rec["seconds"] = dt
        return rec

    # -- one repository
    def repo(self, row: dict) -> list[dict]:
        name = row["full_name"]
        base = {"repo": name, "idx": row.get("idx"), "licence": row.get("license_spdx", ""),
                "created_at": row.get("created_at"), "pushed_at": row.get("pushed_at"),
                "created_year": row.get("created_year"), "group": row.get("group"),
                "stars": row.get("stars"), "size_kb": row.get("size_kb")}
        t0 = time.monotonic()
        rdir = Path(tempfile.mkdtemp(prefix="r", dir=self.work))
        clone = rdir / "clone"                 # git creates it: a fresh, empty directory
        try:
            info = self.clone(name, row.get("default_branch") or "", clone)
            if info.get("status"):
                return [dict(base, kind="repo", **info, seconds=round(time.monotonic() - t0, 1),
                             measured_at=now(), tool=self.tool)]
            lines = []
            todo = info.pop("projects")
            for k, rel in enumerate(todo):
                if time.monotonic() - t0 > self.a.repo_budget:
                    lines.append(dict(base, kind="project", project=rel, commit=info["commit"], status="timeout",
                                      error=f"repository budget of {self.a.repo_budget} s used up"))
                    continue
                rec = self.project(clone / rel, clone, rdir / f"out{k}")
                lines.append(dict(base, kind="project", project=rel, commit=info["commit"], branch=info["branch"],
                                  commit_date=info["commit_date"], **rec, measured_at=now(), tool=self.tool))
            st = sorted((l["status"] for l in lines), key=lambda s: STATUS_RANK.get(s, 9))
            ok = [l for l in lines if l["status"] == "ok"]
            if ok:
                status, reason = "ok", ""
            else:
                status = "skipped" if all(s == "skipped" for s in st) else st[-1]
                reason = "no_usable_project: " + ", ".join(
                    sorted({(l.get("error") or l["status"]).split(":")[0] for l in lines}))
            repo_line = dict(base, kind="repo", status=status, skip_reason=reason if status == "skipped" else "",
                             error=reason if status not in ("ok", "skipped") else "", commit=info["commit"],
                             branch=info["branch"], commit_date=info["commit_date"],
                             projects_found=info["projects_found"],
                             projects_measured=len(lines), projects_ok=len(ok),
                             kicad_sch_files=info["kicad_sch_files"], legacy_sch_files=info["legacy_sch_files"],
                             seconds=round(time.monotonic() - t0, 1), measured_at=now(), tool=self.tool)
            return lines + [repo_line]
        finally:
            shutil.rmtree(rdir, ignore_errors=True)

    def clone(self, name: str, branch: str, dest: Path) -> dict:
        """-> {'status': ..} when the repository cannot be measured, else commit, branch and projects."""
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name):
            return {"status": "skipped", "skip_reason": "bad_name", "error": ""}
        url = f"https://github.com/{name}.git"
        env = git_env()
        base = ["git", *GIT_CFG, "clone", "--depth", "1", "--filter=blob:none", "--no-checkout", "--single-branch",
                "--no-tags", "--no-recurse-submodules", "--quiet"]
        tried = [["--branch", branch]] if branch else []
        err = ""
        for extra in tried + [[]]:
            shutil.rmtree(dest, ignore_errors=True)
            code, _, err = run(base + extra + [url, str(dest)], self.a.clone_timeout, cwd=dest.parent, env=env)
            if code == 0:
                break
            if UNAVAILABLE.search(err):
                return {"status": "skipped", "skip_reason": "repo_unavailable", "error": short(err, 160)}
        else:
            kind = "timeout" if code == 124 else "clone_error"
            return {"status": "clone_error", "skip_reason": "", "error": f"{kind}: {short(err, 200)}"}
        g = ["git", *GIT_CFG, "-C", str(dest)]
        _, sha, _ = run(g + ["rev-parse", "HEAD"], 60, env=env)
        _, br, _ = run(g + ["rev-parse", "--abbrev-ref", "HEAD"], 60, env=env)
        _, cdate, _ = run(g + ["log", "-1", "--format=%cI", "HEAD"], 60, env=env)
        code, names, err = run(g + ["ls-tree", "-r", "-z", "--name-only", "HEAD"], 300, env=env)
        if code != 0:
            return {"status": "clone_error", "skip_reason": "", "error": f"ls-tree: {short(err, 200)}"}
        files = [f for f in names.split("\0") if f]
        sch = [f for f in files if f.endswith(".kicad_sch")]
        pro = [f for f in files if f.endswith(".kicad_pro")]
        legacy = [f for f in files if f.endswith(".sch")]
        info = {"commit": sha.strip(), "branch": br.strip(), "commit_date": cdate.strip(),
                "kicad_sch_files": len(sch), "legacy_sch_files": len(legacy)}
        sch_set = set(sch)
        projects = [p[: -len(".kicad_pro")] + ".kicad_sch" for p in pro]
        projects = [p for p in projects if p in sch_set]
        info["projects_found"] = len(projects)
        if not projects:
            why = ("kicad_sch_without_kicad_pro" if sch else "legacy_kicad5_only" if legacy
                   else "kicad_pro_without_schematic" if pro else "no_kicad_files")
            return dict(info, status="skipped", skip_reason=why, error="", projects_found=0)
        if len(sch) > MAX_SCH_FILES:
            return dict(info, status="skipped", skip_reason="too_many_schematic_files",
                        error=f"{len(sch)} .kicad_sch files")
        sparse = dest / ".git" / "info" / "sparse-checkout"
        sparse.parent.mkdir(parents=True, exist_ok=True)
        sparse.write_text("*.kicad_pro\n*.kicad_sch\n")
        run(g + ["config", "core.sparseCheckout", "true"], 60, env=env)
        run(g + ["config", "core.sparseCheckoutCone", "false"], 60, env=env)
        code, _, err = run(g + ["checkout", "--quiet", "HEAD"], self.a.clone_timeout, env=env)
        if code != 0:
            kind = "timeout" if code == 124 else "checkout_error"
            return dict(info, status="clone_error", skip_reason="", error=f"{kind}: {short(err, 200)}")
        # only regular files inside the clone, nothing else checked out
        root = dest.resolve()
        for dp, dn, fn in os.walk(dest):
            dn[:] = [d for d in dn if d != ".git"]
            for f in fn:
                p = Path(dp) / f
                if p.is_symlink() or root not in p.resolve().parents:
                    return dict(info, status="skipped", skip_reason="unsafe_path", error=str(p.relative_to(dest)))
        present = [p for p in projects if (dest / p).is_file()]
        present.sort(key=lambda p: (-(dest / p).stat().st_size, p))   # largest root schematic first
        info["projects"] = present[: self.a.max_projects]
        return info

    def process(self, rows: list[dict]) -> int:
        n = len(rows)
        counter = {"done": 0}

        def one(row):
            if self.stop.is_set():
                return
            if self.free_mb() < self.a.min_free_mb:
                self.stop_reason = f"free disk below {self.a.min_free_mb} MB ({self.free_mb():.0f} MB): stopped"
                self.stop.set()
                return
            t0 = time.monotonic()
            try:
                lines = self.repo(row)
            except Exception as e:                      # keep the task alive; the repository is retried later
                lines = [{"kind": "repo", "repo": row["full_name"], "idx": row.get("idx"), "status": "clone_error",
                          "skip_reason": "", "error": f"internal: {short(repr(e), 200)}", "measured_at": now()}]
            self.write(lines)
            r = lines[-1]
            sc = [l["score"] for l in lines if l.get("kind") == "project" and l.get("status") == "ok"]
            with self.lock:
                counter["done"] += 1
                k = counter["done"]
            detail = (f"{len(sc)} project(s) ok, score {max(sc) if sc else '-'}" if r["status"] == "ok"
                      else (r.get("skip_reason") or r.get("error") or ""))
            print(f"{k:4d}/{n}  {row['full_name']}: {r['status']}  {short(detail, 120)}  "
                  f"({time.monotonic() - t0:.0f} s)", flush=True)

        with ThreadPoolExecutor(max_workers=max(1, self.a.jobs)) as ex:
            list(ex.map(one, rows))
        if self.stop.is_set():
            print(self.stop_reason, file=sys.stderr, flush=True)
            return 3
        return 0


def agentic_pcb_version() -> str:
    bid = HERE / "BUNDLE_ID"
    if bid.is_file():
        return bid.read_text().strip()
    try:
        import_path()
        import agentic_pcb
        v = agentic_pcb.__version__
    except Exception:
        v = "?"
    code, out, _ = run(["git", "-C", str(HERE), "describe", "--always", "--dirty"], 30)
    return f"{v} ({out.strip()})" if code == 0 else v


def finished_repos(results: Path, max_clone_errors: int = 3) -> set[str]:
    """Repositories with a final record; clone errors are retried up to max_clone_errors times."""
    last, errors = {}, {}
    for f in sorted((results / "tasks").glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("kind") == "repo":
                last[r["repo"]] = r["status"]
                if r["status"] == "clone_error":
                    errors[r["repo"]] = errors.get(r["repo"], 0) + 1
    return {k for k, s in last.items() if s != "clone_error" or errors.get(k, 0) >= max_clone_errors}


def read_sample(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["idx"] = int(r["idx"])
    return sorted(rows, key=lambda r: r["idx"])


def cmd_run(a) -> int:
    rows = read_sample(Path(a.sample))
    if a.repos:
        want = [x.strip() for x in a.repos.split(",") if x.strip()]
        by = {r["full_name"]: r for r in rows}
        rows = [by.get(w) or {"full_name": w, "idx": None} for w in want]
        label = a.label or "local"
    else:
        rows = rows[a.task_index * a.chunk_size:(a.task_index + 1) * a.chunk_size]
        label = a.label or f"task-{a.task_index:04d}"
    results = Path(a.results)
    done = finished_repos(results)
    todo = [r for r in rows if r["full_name"] not in done]
    print(f"{label}: {len(rows)} repositories in this chunk, {len(rows) - len(todo)} already measured, "
          f"{len(todo)} to do", flush=True)
    if not todo:
        return 0
    rn = Runner(a, results, label)
    try:
        rn.setup_kicad()
        print(f"kicad-cli {rn.kicad_version} ({rn.tool['kicad_from']}), work {rn.work}, "
              f"free {rn.free_mb():.0f} MB", flush=True)
        return rn.process(todo)
    finally:
        if not a.keep_work:
            shutil.rmtree(rn.work, ignore_errors=True)


def cmd_reference(a) -> int:
    """Measure the AI-designed reference through the same pipeline: a fresh folder with only the
    .kicad_pro and .kicad_sch files, the same kicad-cli wrapper, the same child process."""
    src = Path(a.sch).resolve()
    results = Path(a.results)
    a.max_projects = 1
    rn = Runner(a, results, "reference")
    rn.out_file = results / "reference.jsonl"
    try:
        rn.setup_kicad()
        rdir = Path(tempfile.mkdtemp(prefix="ref", dir=rn.work))
        clone = rdir / "clone"
        clone.mkdir()
        for f in src.parent.iterdir():
            if f.suffix in (".kicad_sch", ".kicad_pro") and f.is_file() and not f.is_symlink():
                shutil.copy2(f, clone / f.name)
        rec = rn.project(clone / src.name, clone, rdir / "out0")
        line = dict({"kind": "reference", "repo": a.name, "project": src.name, "licence": "", "commit": a.commit},
                    **rec, measured_at=now(), tool=rn.tool)
        rn.out_file.parent.mkdir(parents=True, exist_ok=True)
        rn.out_file.write_text(json.dumps(line) + "\n")
        print(f"reference {a.name}: {rec.get('status')} score {rec.get('score')} "
              f"(kicad-cli {rn.kicad_version}, {rn.tool['kicad_from']})", flush=True)
        return 0 if rec.get("status") == "ok" else 1
    finally:
        if not a.keep_work:
            shutil.rmtree(rn.work, ignore_errors=True)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["_one"]:                       # child process: one project, JSON on stdout
        root, allowed, out = argv[1:4]
        try:
            rec = measure_one(root, allowed, out)
        except RecursionError:
            rec = {"status": "parse_error", "error": "nesting too deep"}
        except Exception as e:
            rec = {"status": "parse_error", "error": short(f"{type(e).__name__}: {e}".replace(allowed, "<repo>"))}
        print(json.dumps(rec, default=str))
        return 0
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--results", required=True, help="results folder (tasks/*.jsonl, reference.jsonl)")
        p.add_argument("--work", help="scratch folder for clones (default: a new temp folder; deleted at the end)")
        p.add_argument("--sif", help="KiCad Apptainer image; without it kicad-cli from PATH is used")
        p.add_argument("--kicad-cli", help="native kicad-cli binary (default: from PATH)")
        p.add_argument("--timeout", type=int, default=300, help="seconds per project")
        p.add_argument("--keep-work", action="store_true")
        p.add_argument("--min-free-mb", type=int, default=350, help="stop when the work disk has less free space")

    p = sub.add_parser("run", help="measure a chunk of the sample")
    common(p)
    p.add_argument("--sample", default=str(HERE / "sample.csv"))
    p.add_argument("--task-index", type=int, default=0)
    p.add_argument("--chunk-size", type=int, default=20)
    p.add_argument("--repos", help="comma-separated owner/name list instead of a chunk (local tests)")
    p.add_argument("--label", help="results file name (default task-NNNN or local)")
    p.add_argument("--jobs", type=int, default=1, help="repositories measured in parallel")
    p.add_argument("--clone-timeout", type=int, default=300)
    p.add_argument("--repo-budget", type=int, default=1200, help="seconds per repository before skipping projects")
    p.add_argument("--max-projects", type=int, default=10, help="projects per repository (largest root first)")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("reference", help="measure the AI-designed reference schematic the same way")
    common(p)
    p.add_argument("--sch", required=True)
    p.add_argument("--name", default="bass-interface")
    p.add_argument("--commit", default="", help="commit of the reference (recorded only)")
    p.set_defaults(fn=cmd_reference)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
