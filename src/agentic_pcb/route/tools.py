# Portions Copyright 2026 Copperhead Private Limited, licensed under the Apache License, Version 2.0
# (http://www.apache.org/licenses/LICENSE-2.0). Ported to Python from copperhead's
# src/routing-engine/discovery.ts, process.ts and adapters/freerouting.ts at commit
# 95f401bb71b65c0c514bc0ac6ae3a4f387415a1f (https://github.com/copperheadhq/copperhead). MODIFIED by
# agentic-pcb (2026-12-19), see NOTICE: Python; agentic-pcb's environment variables and project key; the
# Freerouting process gets its own home, config, data, state, cache and temp folders and a closed proxy,
# so it neither writes the user's ~/.config/freerouting nor reaches the network (Freerouting 2.5 checks
# GitHub for a new version at every start); settings a jar version does not know are left out.
"""What the router needs and how to run it: KiCad's Python with pcbnew, Java, and the Freerouting jar.

Freerouting is GPL-3.0. agentic-pcb never vendors, links or downloads it: it runs the jar the user installed
as a separate program (``AGENTIC_PCB_FREEROUTING_JAR`` or ``route.freerouting_jar`` in agentic-pcb.yaml).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ENV_JAR = "AGENTIC_PCB_FREEROUTING_JAR"
ENV_PYTHON = "AGENTIC_PCB_KICAD_PYTHON"
HELPERS = Path(__file__).resolve().parent / "helpers"
SPECCTRA_HELPER = HELPERS / "specctra-helper.py"
REFILL_HELPER = HELPERS / "refill-zones.py"

#: The oldest Java any Freerouting 2.x runs on; a given jar may need newer (2.6.0 needs 25).
FREEROUTING_MIN_JAVA = 21
JAVA_HINT = ("install a Java runtime, version 21 or later (25 for Freerouting 2.6), and put `java` on PATH or "
             "set JAVA_HOME")
FREEROUTING_HINT = (f"download the Freerouting jar from github.com/freerouting/freerouting/releases and set {ENV_JAR} "
                    "to its path, or `route: {freerouting_jar: <path>}` in agentic-pcb.yaml (agentic-pcb never "
                    "downloads it: Freerouting is GPL-3.0 and runs as a separate program)")
PCBNEW_HINT = (f"install KiCad 10 (its Python module pcbnew; on Linux the system python3 has it), or set "
               f"{ENV_PYTHON} to a Python interpreter that imports pcbnew of the same release as kicad-cli")

# A closed local port: Java's HTTP client goes nowhere (Freerouting's version check and analytics).
NO_NETWORK_PROXY = ("127.0.0.1", "9")


class RouteError(Exception):
    """Routing failed; nothing was written."""


class RouteUnavailable(RouteError):
    def __init__(self, missing: list[dict]):
        self.missing = missing
        super().__init__("routing is not available here: " + "; ".join(f"{m['what']}: {m['why']} ({m['hint']})"
                                                                         for m in missing))


def run(cmd: list[str], timeout: float | None = None, cwd=None, env=None) -> dict:
    """Run a program; never raises for a non-zero exit. On timeout its process group is killed."""
    t0 = time.monotonic()
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    except FileNotFoundError:
        return {"code": 127, "stdout": "", "stderr": f"command not found: {cmd[0]}", "not_found": True,
                "timed_out": False, "seconds": 0.0}
    try:
        out, err = p.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            p.kill()
        out, err = p.communicate()
        timed_out = True
    return {"code": p.returncode, "stdout": out or "", "stderr": err or "", "not_found": False,
            "timed_out": timed_out, "seconds": round(time.monotonic() - t0, 2)}


def last_json(stdout: str) -> dict | None:
    """The last line of ``stdout`` that parses as a JSON object (a helper's reply)."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict):
            return v
    return None


def major_minor(text: str) -> str | None:
    m = re.search(r"(\d+)\.(\d+)", text or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


# --- configuration ------------------------------------------------------------------------------------

def project_config(start: Path | None = None, config: str | Path | None = None) -> tuple[dict, Path | None]:
    """The ``route:`` block of the nearest agentic-pcb.yaml (or of ``config``), and that file's folder."""
    import yaml
    path = Path(config).resolve() if config else None
    if path is None:
        here = Path(start or Path.cwd()).resolve()
        for d in [here] + list(here.parents):
            if (d / "agentic-pcb.yaml").is_file():
                path = d / "agentic-pcb.yaml"
                break
    if path is None or not path.is_file():
        return {}, None
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}, path.parent
    block = raw.get("route") if isinstance(raw, dict) else None
    return (block if isinstance(block, dict) else {}), path.parent


def jar_path(cfg: dict | None = None, base: Path | None = None, env: dict | None = None) -> Path | None:
    """The jar: the environment variable first, else ``route.freerouting_jar`` of the project file."""
    env = os.environ if env is None else env
    raw = (env.get(ENV_JAR) or "").strip() or str((cfg or {}).get("freerouting_jar") or "").strip()
    if not raw:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not p.is_absolute():
        p = ((base or Path.cwd()) / p)
    return p.resolve()


def version_from_jar_name(jar: Path) -> str:
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", jar.name)
    return m.group(1) if m else "unknown"


def version_from_output(output: str) -> str | None:
    m = re.search(r"\bFreerouting v(\d+(?:\.\d+)+\S*)", output)
    return m.group(1) if m else None


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


# --- KiCad ---------------------------------------------------------------------------------------------

def kicad_cli() -> str | None:
    return shutil.which("kicad-cli")


def kicad_cli_version() -> str | None:
    cli = kicad_cli()
    if not cli:
        return None
    r = run([cli, "version"], timeout=30)
    return r["stdout"].strip() if r["code"] == 0 else None


def python_candidates(env: dict | None = None) -> list[str]:
    env = os.environ if env is None else env
    override = (env.get(ENV_PYTHON) or "").strip()
    if override:
        return [override]
    out = []
    cli = kicad_cli()
    if cli:
        out.append(str(Path(cli).resolve().parent / "python3"))
    out += ["/usr/bin/python3", shutil.which("python3") or "python3", sys.executable]
    seen, res = set(), []
    for p in out:
        if p and p not in seen and (not os.path.isabs(p) or os.path.exists(p)):
            seen.add(p)
            res.append(p)
    return res


def find_kicad_python(env: dict | None = None) -> tuple[dict | None, dict | None]:
    """(``{"path", "version"}``, None) for the first Python whose pcbnew has Specctra export and import and is the
    release of kicad-cli; (None, missing piece) when there is none."""
    cli_version = major_minor(kicad_cli_version() or "")
    tried = []
    for py in python_candidates(env):
        r = run([py, "-I", str(SPECCTRA_HELPER), "version"], timeout=60)
        if r["not_found"]:
            continue
        reply = last_json(r["stdout"])
        if r["code"] != 0 or not reply or not reply.get("ok") or not isinstance(reply.get("version"), str):
            tried.append(str((reply or {}).get("error") or "pcbnew does not import"))
            continue
        if cli_version and major_minor(reply["version"]) != cli_version:
            tried.append(f"its pcbnew is KiCad {reply['version']}, kicad-cli is KiCad {cli_version}")
            continue
        return {"path": py, "version": reply["version"]}, None
    why = (f"{ENV_PYTHON} does not run a pcbnew with Specctra export and import" if (env or os.environ).get(ENV_PYTHON)
           else "no Python with KiCad's pcbnew module was found")
    if tried:
        why += f" ({'; '.join(dict.fromkeys(tried))})"
    return None, {"what": "pcbnew", "why": why, "hint": PCBNEW_HINT}


def run_helper(python: str, args: list[str], what: str, timeout: float = 300) -> dict:
    """Run specctra-helper.py with KiCad's Python in isolated mode; its JSON reply, or RouteError."""
    r = run([python, "-I", str(SPECCTRA_HELPER), *args], timeout=timeout)
    reply = last_json(r["stdout"])
    if r["timed_out"]:
        raise RouteError(f"{what} did not finish within {timeout:.0f} s")
    if r["code"] != 0 or not reply or not reply.get("ok"):
        detail = (reply or {}).get("error") or (r["stderr"].strip().splitlines() or [f"exit {r['code']}"])[-1]
        raise RouteError(f"{what} failed: {detail}")
    return reply


# --- Java and Freerouting -------------------------------------------------------------------------------

def java_binary(env: dict | None = None) -> str:
    env = os.environ if env is None else env
    home = (env.get("JAVA_HOME") or "").strip()
    if home and (Path(home) / "bin" / "java").exists():
        return str(Path(home) / "bin" / "java")
    return shutil.which("java") or "java"


def java_major(output: str) -> int | None:
    m = re.search(r'version "(\d+)(?:\.(\d+))?', output)
    if not m:
        return None
    first = int(m.group(1))
    return int(m.group(2)) if first == 1 and m.group(2) else first


def java_needed(output: str) -> int | None:
    """The Java a jar needs when this one is too old (class-file version N is Java N - 44)."""
    if "UnsupportedClassVersionError" not in output:
        return None
    m = re.search(r"class file version (\d+)", output)
    return int(m.group(1)) - 44 if m else None


def freerouting_home(home: Path) -> dict:
    """Folders and settings of one Freerouting process, all inside ``home``; returns the environment."""
    for sub in ("config/freerouting", "data", "state", "cache", "tmp"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    # a fixed profile id (Freerouting refuses a settings file without one); the same for every run
    settings = {"profile": {"id": "6b7c6f0e-3a5c-5d6e-9f61-6167656e7463", "email": "",
                            "allow_telemetry": False, "allow_contact": False},
                "usage_and_diagnostic_data": {"disable_analytics": True},
                "gui": {"enabled": False},
                "logging": {"file": {"enabled": False}},
                "network": {"proxy_url": f"http://{NO_NETWORK_PROXY[0]}:{NO_NETWORK_PROXY[1]}"}}
    (home / "config" / "freerouting" / "freerouting.json").write_text(json.dumps(settings, indent=2))
    env = dict(os.environ)
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"),
               XDG_STATE_HOME=str(home / "state"), XDG_CACHE_HOME=str(home / "cache"))
    return env


def jvm_flags(home: Path) -> list[str]:
    host, port = NO_NETWORK_PROXY
    return ["-Djava.awt.headless=true", f"-Duser.home={home}", f"-Djava.io.tmpdir={home / 'tmp'}",
            f"-Dhttp.proxyHost={host}", f"-Dhttp.proxyPort={port}", f"-Dhttps.proxyHost={host}",
            f"-Dhttps.proxyPort={port}", "-Dhttp.nonProxyHosts="]


def freerouting_settings(version: str) -> list[str]:
    """Settings for every run (from copperhead's adapter, checked against Freerouting 2.6.0 there and 2.5.0 here):
    no GUI, telemetry, analytics or log file; no neck-down below the class width (DRC refuses those); no
    optimizer stage (slow, little gain); in 2.6 no fallback strategies (they neck tracks down to 0.15 mm)."""
    s = ["--gui.enabled=false", "--profile.allow_telemetry=false",
         "--usage_and_diagnostic_data.disable_analytics=true", "--logging.file.enabled=false",
         f"--network.proxy_url=http://{NO_NETWORK_PROXY[0]}:{NO_NETWORK_PROXY[1]}",
         "--router.automatic_neckdown=false", "--router.optimizer.enabled=false"]
    if _vtuple(version) >= (2, 6):
        s.append("--router.autorouter.fallback_strategies=none")
    return s


def freerouting_args(jar: Path, version: str, dsn: Path, ses: Path, max_passes: int, threads: int,
                     ignore_classes: list[str], home: Path) -> list[str]:
    args = [*jvm_flags(home), "-jar", str(jar), *freerouting_settings(version),
            f"--router.autorouter.max_passes={max_passes}", f"--router.max_threads={threads}"]
    if ignore_classes:
        args.append(f"--router.autorouter.ignore_net_classes={','.join(ignore_classes)}")
    return args + ["-de", str(dsn), "-do", str(ses)]


@dataclass
class Availability:
    ok: bool
    missing: list = field(default_factory=list)
    python: dict | None = None
    java: str | None = None
    java_version: int | None = None
    jar: Path | None = None
    freerouting_version: str | None = None
    kicad_cli: str | None = None
    kicad_version: str | None = None

    def as_dict(self) -> dict:
        return {"ok": self.ok, "missing": self.missing, "kicad_python": self.python, "java": self.java,
                "java_version": self.java_version, "jar": str(self.jar) if self.jar else None,
                "freerouting_version": self.freerouting_version, "kicad_cli": self.kicad_cli,
                "kicad_version": self.kicad_version}


def check_java(env: dict | None = None) -> tuple[str, int | None]:
    java = java_binary(env)
    r = run([java, "-version"], timeout=30)
    return java, (None if r["not_found"] else java_major(r["stderr"] + "\n" + r["stdout"]))


def discover(cfg: dict | None = None, base: Path | None = None, env: dict | None = None,
             probe_jar: bool = True, scratch: Path | None = None) -> Availability:
    """Can the router run here? Names everything that is missing at once; never raises for a missing piece."""
    a = Availability(ok=False, kicad_cli=kicad_cli())
    if not a.kicad_cli:
        a.missing.append({"what": "kicad-cli", "why": "kicad-cli is not on PATH", "hint": "install KiCad 10"})
    else:
        a.kicad_version = kicad_cli_version()
    a.python, miss = find_kicad_python(env)
    if miss:
        a.missing.append(miss)
    a.java, a.java_version = check_java(env)
    if a.java_version is None:
        a.missing.append({"what": "java", "why": "no Java runtime was found", "hint": JAVA_HINT})
    elif a.java_version < FREEROUTING_MIN_JAVA:
        a.missing.append({"what": "java", "why": f"Java {a.java_version} was found, Freerouting needs "
                                                 f"{FREEROUTING_MIN_JAVA} or later", "hint": JAVA_HINT})
    a.jar = jar_path(cfg, base, env)
    if a.jar is None:
        a.missing.append({"what": "freerouting", "why": "no Freerouting jar is configured", "hint": FREEROUTING_HINT})
    elif not a.jar.is_file():
        a.missing.append({"what": "freerouting", "why": f"the configured jar {a.jar} does not exist",
                          "hint": FREEROUTING_HINT})
    if not a.missing and probe_jar:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="fr-probe-", dir=scratch) as tmp:
            home = Path(tmp)
            penv = freerouting_home(home)
            r = run([a.java, *jvm_flags(home), "-jar", str(a.jar), *freerouting_settings(version_from_jar_name(a.jar)),
                     "-h"], timeout=60, env=penv, cwd=tmp)
        out = r["stdout"] + "\n" + r["stderr"]
        need = java_needed(out)
        if need is not None:
            a.missing.append({"what": "java", "why": f"Java {a.java_version} was found, {a.jar.name} needs Java {need}",
                              "hint": JAVA_HINT})
        elif r["code"] != 0 or r["timed_out"]:
            a.missing.append({"what": "freerouting", "why": f"{a.jar.name} did not start "
                              f"({'timed out' if r['timed_out'] else 'exit %s' % r['code']})", "hint": FREEROUTING_HINT})
        else:
            a.freerouting_version = version_from_output(out) or version_from_jar_name(a.jar)
    elif a.jar is not None and a.jar.is_file():
        a.freerouting_version = version_from_jar_name(a.jar)
    a.ok = not a.missing
    return a


def run_freerouting(a: Availability, dsn: Path, ses: Path, max_passes: int, threads: int,
                    ignore_classes: list[str], timeout: float, home: Path) -> dict:
    env = freerouting_home(home)
    version = a.freerouting_version or version_from_jar_name(a.jar)
    cmd = [a.java, *freerouting_args(a.jar, version, dsn, ses, max_passes, threads, ignore_classes, home)]
    r = run(cmd, timeout=max(1.0, timeout), cwd=str(dsn.parent), env=env)
    out = r["stdout"] + "\n" + r["stderr"]
    return {"version": version_from_output(out) or version, "code": r["code"], "timed_out": r["timed_out"],
            "seconds": r["seconds"], "output_tail": "\n".join(out.strip().splitlines()[-12:]),
            "log": out, "command": cmd}
