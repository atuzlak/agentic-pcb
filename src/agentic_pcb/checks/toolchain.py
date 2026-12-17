"""Toolchain checks.

``kicad_version`` and ``tool_available`` are the simple presence checks of the bass-interface run.
``toolchain`` is the policy check that runs as the first gate of every run: it compares the
installed version of every tool in the profile's ``toolchain.yaml`` with the latest stable
release (PyPI JSON, GitHub releases, GitLab tags, Repology for system packages, apt candidate,
Flathub), warns or fails as the policy says, never upgrades anything, and writes the exact
versions to ``build/toolchain.json`` and ``build/toolchain.md`` for the run record.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request

import yaml

from . import register
from ..kicad import cli as kcli

USER_AGENT = "agentic-pcb-toolchain-check"
PRE = re.compile(r"(rc|alpha|beta|dev|pre|a\d|b\d)", re.I)


@register("kicad_version")
def kicad_version(ctx, min_major: int = 10):
    code, out = kcli.version()
    m = re.search(r"(\d+)\.(\d+)", out)
    ctx.check(code == 0 and m and int(m.group(1)) >= min_major, f"KiCad >= {min_major} installed", out.strip()[:200])


@register("tool_available")
def tool_available(ctx, tool: str):
    ctx.check(shutil.which(tool) is not None, f"{tool} installed")


# ------------------------------------------------------------------ version helpers

def vtuple(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", (v or "").split("+")[0])]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def newer(a: str, b: str) -> bool:
    """True if version a is newer than version b."""
    return vtuple(a) > vtuple(b)


def _get_json(url: str, timeout: float = 10.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def stable_max(names) -> str | None:
    good = [n.lstrip("v") for n in names if n and not PRE.search(n) and re.match(r"v?\d", n)]
    good = [n for n in good if not re.match(r"^\d+\.99(\.|$)", n)]   # KiCad nightlies are x.99
    return max(good, key=vtuple) if good else None


def latest_version(source: dict) -> tuple[str | None, str]:
    """Latest stable version from one source description -> (version, source label)."""
    if "pypi" in source:
        d = _get_json(f"https://pypi.org/pypi/{source['pypi']}/json")
        return d["info"]["version"], f"PyPI {source['pypi']}"
    if "github" in source:
        repo = source["github"]
        try:
            d = _get_json(f"https://api.github.com/repos/{repo}/releases/latest")
            return d.get("tag_name", "").lstrip("v") or None, f"GitHub release {repo}"
        except Exception:
            d = _get_json(f"https://api.github.com/repos/{repo}/tags?per_page=50")
            return stable_max(t["name"] for t in d), f"GitHub tags {repo}"
    if "gitlab_tags" in source:
        proj = urllib.parse.quote(source["gitlab_tags"], safe="")
        d = _get_json(f"https://gitlab.com/api/v4/projects/{proj}/repository/tags?per_page=50")
        return stable_max(t["name"] for t in d), f"GitLab tags {source['gitlab_tags']}"
    if "repology" in source:
        d = _get_json(f"https://repology.org/api/v1/project/{source['repology']}")
        newest = [x["version"] for x in d if x.get("status") == "newest"]
        return (max(newest, key=vtuple) if newest else None), f"Repology {source['repology']}"
    if "apt" in source:
        code, out = kcli.run(["apt-cache", "policy", source["apt"]], timeout=30)
        m = re.search(r"Candidate:\s*(\S+)", out)
        return (m.group(1) if m and m.group(1) != "(none)" else None), f"apt candidate {source['apt']}"
    if "flatpak" in source:
        code, out = kcli.run(["flatpak", "remote-info", "flathub", source["flatpak"]], timeout=60)
        m = re.search(r"Version:\s*(\S+)", out)
        return (m.group(1) if m else None), f"Flathub {source['flatpak']}"
    raise ValueError(f"unknown version source {source}")


def installed_version(spec: dict, python: str) -> str | None:
    if "python_package" in spec:
        exe = python if spec.get("python", "project") == "project" else sys.executable
        code, out = kcli.run([exe, "-c", "import importlib.metadata as m, sys; print(m.version(sys.argv[1]))",
                              spec["python_package"]], timeout=60)
        return out.strip().splitlines()[-1] if code == 0 and out.strip() else None
    if "command" in spec:
        cmd = list(spec["command"])
        if not shutil.which(cmd[0]):
            return None
        code, out = kcli.run(cmd, timeout=60)
        m = re.search(spec.get("regex", r"(\d+(?:\.\d+)+)"), out)
        return m.group(1) if m else None
    if "dpkg" in spec:
        code, out = kcli.run(["dpkg-query", "-W", "-f=${Version}", spec["dpkg"]], timeout=30)
        return out.strip() if code == 0 and out.strip() else None
    return None


@register("toolchain")
def toolchain(ctx, policy_file: str | None = None, tools: list | None = None, policy: dict | None = None,
              offline: bool = False):
    """Installed vs latest stable for every tool in the policy; writes build/toolchain.{json,md}."""
    pol_in, tool_list = dict(policy or {}), list(tools or [])
    if policy_file:
        data = yaml.safe_load(ctx.path(policy_file).read_text()) or {}
        pol_in = {**data.get("policy", {}), **pol_in}
        tool_list = data.get("tools", []) + tool_list
    pol = {"outdated": "warn", "unknown_latest": "warn", "cache_hours": 24, **pol_in}
    cache_path = ctx.out("cache", "latest_versions.json")
    try:
        cache = json.loads(cache_path.read_text())
    except (OSError, ValueError):
        cache = {}
    rows = []
    for t in tool_list:
        name = t["name"]
        inst = installed_version(t.get("installed", {}), ctx.python)
        latest, src, err = None, "", ""
        key = json.dumps(t.get("latest", {}), sort_keys=True)
        hit = cache.get(key)
        if hit and time.time() - hit["at"] < pol["cache_hours"] * 3600:
            latest, src = hit["version"], hit["source"] + " (cached)"
        elif t.get("latest") and not offline:
            try:
                latest, src = latest_version(t["latest"])
                cache[key] = {"version": latest, "source": src, "at": time.time()}
            except Exception as e:  # offline, rate-limited, renamed project ...
                err = f"{type(e).__name__}: {str(e)[:120]}"
        required = t.get("required", True)
        minimum = str(t["min"]) if t.get("min") is not None else None
        if inst is None:
            status = "missing"
            if required:
                ctx.fail(f"toolchain: {name} installed", "not found")
            else:
                ctx.warn(f"toolchain: {name} not installed (optional)", f"latest stable {latest or '?'}")
        elif minimum and vtuple(inst) < vtuple(minimum):
            status = "below minimum"
            ctx.fail(f"toolchain: {name} {inst} >= {minimum}", "upgrade needed (never done automatically)")
        elif latest and newer(latest, inst):
            status = "outdated"
            msg = f"toolchain: {name} {inst} is older than the latest stable {latest}"
            if t.get("outdated", pol["outdated"]) == "fail":
                ctx.fail(msg, f"{src}; upgrade with the user's OK, then re-run")
            else:
                ctx.warn(msg, src)
        elif latest is None and t.get("latest"):
            status = "latest unknown"
            if pol["unknown_latest"] == "fail":
                ctx.fail(f"toolchain: latest version of {name} known", err)
            else:
                ctx.warn(f"toolchain: latest version of {name} unknown", err)
        else:
            status = "current"
            ctx.ok(f"toolchain: {name} {inst}", f"latest stable {latest}" if latest else "")
        rows.append({"name": name, "installed": inst, "latest_stable": latest, "source": src,
                     "status": status, "required": required, "min": minimum, "error": err,
                     "upgrade": t.get("upgrade", "")})
    cache_path.write_text(json.dumps(cache, indent=1))
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    record = {"checked_at": stamp, "python": sys.version.split()[0], "policy": pol, "tools": rows}
    ctx.out("toolchain.json").write_text(json.dumps(record, indent=2) + "\n")
    md = [f"# Toolchain used ({stamp})", "",
          "Written by the `toolchain` check. Nothing is upgraded automatically; upgrades need the user's OK.", "",
          "| tool | installed | latest stable | status | source |", "|---|---|---|---|---|"]
    md += [f"| {r['name']} | {r['installed'] or '-'} | {r['latest_stable'] or '?'} | {r['status']} | "
           f"{r['source'] or r['error'] or '-'} |" for r in rows]
    ctx.out("toolchain.md").write_text("\n".join(md) + "\n")
