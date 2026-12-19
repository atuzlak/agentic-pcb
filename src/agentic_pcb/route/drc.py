# Portions Copyright 2026 Copperhead Private Limited, licensed under the Apache License, Version 2.0
# (http://www.apache.org/licenses/LICENSE-2.0). Ported to Python from copperhead's src/kicad/report.ts
# (normalizeReport, describeConnection) and src/routing-engine/route.ts (newFindings, starvedPads, splitPours)
# at commit 95f401bb71b65c0c514bc0ac6ae3a4f387415a1f (https://github.com/copperheadhq/copperhead). MODIFIED by
# agentic-pcb (2026-12-19), see NOTICE: Python; findings returned as objects (for the per-net pruning) as well
# as `type (n vs m)` lines; a net whose unconnected count grows is a finding too (`unconnected_increase`);
# schematic parity kept apart; refill through kicad-cli or refill-zones.py.
"""KiCad's DRC as the router's judge: run it on scratch copies, compare two reports."""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import tools

NET = re.compile(r"\[([^\]]*)\]")
PAD = re.compile(r"\bpad (\S+) \[[^\]]*\] of (\S+)", re.I)
COPPER_ITEM = re.compile(r"^(Track|Via|Arc|Blind|Buried|Micro)", re.I)
#: an island of pour has no stable place: refilled, the pieces a zone keeps move (copperhead's rule)
PLACELESS = {"isolated_copper"}


def _item(i: dict) -> dict:
    pos = i.get("pos") or {}
    d = {"description": i.get("description", "")}
    if pos.get("x") is not None:
        d["x"], d["y"] = pos.get("x"), pos.get("y")
    return d


def _viol(v: dict) -> dict:
    return {"severity": v.get("severity", "error"), "type": v.get("type", "unknown"),
            "description": v.get("description", ""), "items": [_item(i) for i in v.get("items", [])]}


@dataclass
class DrcReport:
    violations: list = field(default_factory=list)
    unconnected: list = field(default_factory=list)
    parity: list = field(default_factory=list)

    @classmethod
    def from_json(cls, raw: dict) -> "DrcReport":
        return cls([_viol(v) for v in raw.get("violations", [])],
                   [_viol(v) for v in raw.get("unconnected_items", [])],
                   [_viol(v) for v in raw.get("schematic_parity", [])])

    @property
    def unrouted(self) -> int:
        return len(self.unconnected)

    def connections(self) -> list[str]:
        return [describe_connection(v) for v in self.unconnected]

    def unrouted_by_net(self) -> Counter:
        return Counter(connection_net(v) for v in self.unconnected)

    def by_type(self, severity: str | None = None) -> dict:
        c = Counter(v["type"] for v in self.violations if severity is None or v["severity"] == severity)
        return dict(sorted(c.items()))

    def summary(self) -> dict:
        return {"errors": sum(1 for v in self.violations if v["severity"] == "error"),
                "warnings": sum(1 for v in self.violations if v["severity"] == "warning"),
                "errors_by_type": self.by_type("error"), "warnings_by_type": self.by_type("warning"),
                "unconnected": self.unrouted, "parity": len(self.parity)}


def connection_net(v: dict) -> str:
    for i in v.get("items", []):
        m = NET.search(i.get("description", ""))
        if m:
            return m.group(1)
    return "unknown net"


def describe_connection(v: dict) -> str:
    """One missing connection as ``NET: A to B``; ends are ``REF.PAD`` for pads, else ``a zone at (x, y)``."""
    items = v.get("items", [])

    def end(i):
        if not i:
            return "an unknown item"
        m = PAD.search(i.get("description", ""))
        if m:
            return f"{m.group(2)}.{m.group(1)}"
        kind = (re.match(r"^(\w+)", i.get("description", "")) or [None, "item"])[1].lower()
        return f"a {kind} at ({i['x']}, {i['y']})" if "x" in i else f"a {kind}"
    return f"{connection_net(v)}: {end(items[0] if items else None)} to {end(items[1] if len(items) > 1 else None)}"


def _key(v: dict) -> str:
    parts = sorted(i["description"] if v["type"] in PLACELESS else f"{i['description']}@{i.get('x', '')},{i.get('y', '')}"
                   for i in v["items"])
    return "\0".join([v["type"], *parts])


def new_violations(after: DrcReport, before: DrcReport) -> list[dict]:
    """Findings ``after`` has that ``before`` has not, matched as a multiset by type and items (description and
    position), so a new finding is not hidden by an old one of the same type going away."""
    left = Counter(_key(v) for v in before.violations)
    fresh = []
    for v in after.violations:
        k = _key(v)
        if left[k] > 0:
            left[k] -= 1
        else:
            fresh.append(v)
    return fresh


def unconnected_increase(after: DrcReport, before: DrcReport) -> list[dict]:
    """A pseudo-finding per net that has more unconnected items after than before (a pour cut in two, copper
    that joins nothing): routing never makes a net less connected."""
    a, b = after.unrouted_by_net(), before.unrouted_by_net()
    out = []
    for net in sorted(n for n in a if a[n] > b.get(n, 0)):
        items = [i for v in after.unconnected if connection_net(v) == net for i in v["items"]]
        out.append({"severity": "error", "type": "unconnected_increase",
                    "description": f"{net}: {b.get(net, 0)} -> {a[net]} unconnected item(s)", "items": items, "net": net})
    return out


def findings(after: DrcReport, before: DrcReport) -> list[dict]:
    return new_violations(after, before) + unconnected_increase(after, before)


def summarise(fresh: list[dict], after: DrcReport, before: DrcReport) -> list[str]:
    """``type (n vs m)`` per finding type, as copperhead reports them."""
    out = []
    for t in sorted({v["type"] for v in fresh}):
        if t == "unconnected_increase":
            out.append(f"unconnected_increase ({', '.join(v['description'] for v in fresh if v['type'] == t)})")
        else:
            out.append(f"{t} ({sum(1 for v in after.violations if v['type'] == t)} vs "
                       f"{sum(1 for v in before.violations if v['type'] == t)})")
    return out


def starved_pads(report: DrcReport, start: DrcReport) -> list[str]:
    """Thermal pads the DRC finds starved that the start board did not, as ``REF:PAD:LAYER`` for the stitch."""
    def keys(r):
        out = []
        for v in r.violations:
            if v["type"] != "starved_thermal":
                continue
            m = re.search(r"\(layer ([^;)]+?)\s*[;)]", v["description"])
            for i in v["items"]:
                p = PAD.search(i["description"])
                if p and m:
                    out.append(f"{p.group(2)}:{p.group(1)}:{m.group(1)}")
        return out
    before = set(keys(start))
    return sorted(set(keys(report)) - before)


def split_pours(report: DrcReport) -> list[str]:
    """Nets whose pour the DRC finds split: an unconnected item with a pour piece at either end."""
    nets = set()
    for c in report.connections():
        m = re.match(r"^(.*): (.*) to (.*)$", c)
        if m and (m.group(2).startswith("a zone") or m.group(3).startswith("a zone")):
            nets.add(m.group(1))
    return sorted(nets)


def copper_nets(v: dict) -> set[str]:
    """Nets of the tracks, arcs and vias a finding names."""
    out = set()
    for i in v.get("items", []):
        if COPPER_ITEM.match(i.get("description", "")):
            m = NET.search(i["description"])
            if m:
                out.add(m.group(1))
    return out


def positions(v: dict) -> list[tuple[float, float]]:
    return [(float(i["x"]), float(i["y"])) for i in v.get("items", []) if "x" in i]


# --- running KiCad ---------------------------------------------------------------------------------

_SAVE_SUPPORTED: bool | None = None


def save_supported() -> bool:
    """Whether this kicad-cli refills and saves in its DRC (`--refill-zones --save-board`, KiCad 10)."""
    global _SAVE_SUPPORTED
    if _SAVE_SUPPORTED is None:
        cli = tools.kicad_cli()
        r = tools.run([cli, "pcb", "drc", "--help"], timeout=60) if cli else {"stdout": "", "stderr": ""}
        text = r["stdout"] + r["stderr"]
        _SAVE_SUPPORTED = "--refill-zones" in text and "--save-board" in text
    return _SAVE_SUPPORTED


def has_pours(text: str) -> bool:
    """A zone KiCad fills: any zone that is not a rule area (keepout)."""
    for m in re.finditer(r"\(zone\b", text):
        chunk = text[m.start():m.start() + 4000]
        if "(keepout" not in chunk and "(rule_area" not in chunk:
            return True
    return False


def run_drc(board: Path, out_json: Path, refill: bool = False, save: bool = False, parity: bool = False,
            severity_all: bool = False, python: str | None = None, timeout: float = 1800) -> DrcReport:
    """KiCad's DRC of ``board`` (a scratch copy: with ``save`` the board is refilled and saved over itself)."""
    cli = tools.kicad_cli()
    if not cli:
        raise tools.RouteError("kicad-cli is not on PATH")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    if out_json.exists():
        out_json.unlink()
    cmd = [cli, "pcb", "drc", "--format", "json", "-o", str(out_json)]
    if severity_all:
        cmd.append("--severity-all")
    if parity:
        cmd.append("--schematic-parity")
    if save and not save_supported():
        if not python:
            raise tools.RouteError("this kicad-cli cannot refill and save zones, and no KiCad Python was found to do it")
        r = tools.run([python, "-I", str(tools.REFILL_HELPER), str(board)], timeout=timeout)
        reply = tools.last_json(r["stdout"])
        if r["code"] != 0 or not reply or not reply.get("ok"):
            raise tools.RouteError(f"refilling the zones failed: {(reply or {}).get('error') or r['stderr'][-300:]}")
    elif refill or save:
        cmd.append("--refill-zones")
        if save:
            cmd.append("--save-board")
    r = tools.run(cmd + [str(board)], timeout=timeout)
    if r["timed_out"]:
        raise tools.RouteError(f"KiCad's DRC did not finish within {timeout:.0f} s")
    try:
        raw = json.loads(out_json.read_text())
    except (OSError, ValueError):
        raise tools.RouteError("KiCad's DRC wrote no report (the board likely fails to load): "
                               + (r["stdout"] + r["stderr"]).strip()[-600:]) from None
    return DrcReport.from_json(raw)


def scratch_project(dst: Path, text: str, stem: str, rule_files: dict, schematics: list | None = None) -> Path:
    """A scratch copy of the board as ``<dst>/<stem>.kicad_pcb`` beside copies of the project's rule files
    (``{".kicad_pro": path, ".kicad_dru": path}``) and, for parity, its schematic files (``[(rel, path)]``)."""
    dst.mkdir(parents=True, exist_ok=True)
    for ext, src in rule_files.items():
        if src:
            shutil.copyfile(src, dst / f"{stem}{ext}")
    for rel, src in schematics or []:
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst / rel)
    board = dst / f"{stem}.kicad_pcb"
    with open(board, "w", encoding="utf-8", newline="") as f:     # byte for byte, line endings included
        f.write(text)
    return board
