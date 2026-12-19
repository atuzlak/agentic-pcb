# Portions Copyright 2026 Copperhead Private Limited, licensed under the Apache License, Version 2.0
# (http://www.apache.org/licenses/LICENSE-2.0). The flow follows copperhead's src/routing-engine/route.ts
# (routeBoard, routeInScratch, routerBudget, worthWriting) at commit 95f401bb71b65c0c514bc0ac6ae3a4f387415a1f
# (https://github.com/copperheadhq/copperhead). MODIFIED by agentic-pcb (2026-12-19), see NOTICE: Python;
# nets to route or skip; rip-up of the nets to route; per-net pruning instead of all-or-nothing (a net whose
# new copper adds a DRC finding is left out and the rest is kept; with no net to blame, nothing is kept, as in
# copperhead); ground vias off by default; no second pass round starved pads (copperhead's clear-spokes);
# refill with kicad-cli's own `--refill-zones --save-board` on the scratch copy (KiCad 10) instead of copperhead's
# fill splice; DRC before and after with schematic parity for the report; the result is written to a new file.
"""Route a placed board with Freerouting and keep only the copper that adds no DRC finding.

    scratch copy beside the project's rule files -> refill pours, DRC (the start)
    -> export DSN (existing copper fixed) -> Freerouting (separate process) -> import SES
    -> splice the new copper into the start board's text -> refill, DRC -> repairs (dangling copper, starved
    thermal pads, split pours) -> per net: leave out the copper of a net that adds a DRC finding -> write

Never writes the input board unless asked to (``in_place``); every KiCad and pcbnew call works on scratch copies.
"""
from __future__ import annotations

import json
import math
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import drc as D
from . import splice as S
from . import tools as T
from .tools import RouteError, RouteUnavailable

LATER_PASS_MIN_S = 60          # a second route (without power widths) is not started with less router time left
PRUNE_ROUNDS = 8
PROXIMITY_MM = (1.5, 4.0)      # how far from a finding the copper of a net may be to be blamed for it


@dataclass
class RouteOptions:
    nets: list | None = None            # route only these nets (default: every net)
    skip_nets: list = field(default_factory=list)   # never route these (e.g. a plane net)
    max_passes: int = 20
    timeout_s: float = 900              # router time, over all router runs of this route
    threads: int = 1                    # one thread: repeated runs give the same result
    rip_up: bool = False                # remove existing tracks and vias of the nets to route first (locked ones stay)
    power_widths: bool = True           # route power nets of the Default class wider (copperhead's rule)
    ground_vias: bool = False           # stitch ground pours with a grid of vias (copperhead's default is on)
    repairs: bool = True                # drop dangling copper, stitch starved thermal pads and split pours
    parity: bool = True                 # DRC of the report with --schematic-parity where the schematic exists
    keep_scratch: bool = False


def read_text(p: Path) -> str:
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def write_text(p: Path, text: str) -> None:
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def project_files(board: Path) -> dict:
    """The KiCad project a board belongs to: its rule files (by the board's name, else the folder's only
    .kicad_pro) and its schematic files, for scratch copies."""
    folder, stem = board.parent, board.stem
    pro = folder / f"{stem}.kicad_pro"
    if not pro.is_file():
        pros = sorted(folder.glob("*.kicad_pro"))
        pro = pros[0] if len(pros) == 1 else None
    pstem = pro.stem if pro else stem
    dru = folder / f"{pstem}.kicad_dru"
    schematics = []
    if (folder / f"{pstem}.kicad_sch").is_file():
        for p in sorted(folder.rglob("*.kicad_sch")):
            rel = p.relative_to(folder)
            if len(rel.parts) > 4 or any(part.startswith(".") or part == "build" or part.endswith("-backups")
                                         for part in rel.parts[:-1]):
                continue
            schematics.append((str(rel), p))
    return {"stem": pstem, "rules": {".kicad_pro": pro, ".kicad_dru": dru if dru.is_file() else None},
            "schematics": schematics, "project": pro}


def _seg_distance(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _near(item: S.CopperItem, p, r) -> bool:
    pts = item.points()
    if item.kind == "via":
        return math.dist(p, pts[0]) <= r
    return any(_seg_distance(p, a, b) <= r for a, b in zip(pts, pts[1:]))


@dataclass
class Attempt:
    """One router run and what was kept of it."""
    power_widths: bool
    export: dict
    router: dict
    imported_text: str
    text: str = ""
    report: D.DrcReport | None = None
    splice: S.Splice | None = None
    excluded: dict = field(default_factory=dict)      # net -> findings its copper added (left out)
    repairs: list = field(default_factory=list)
    gave_up: str = ""


class Router:
    def __init__(self, board: Path, opts: RouteOptions, avail: T.Availability, work: Path, text: str):
        self.board, self.opts, self.avail, self.work = board, opts, avail, work
        self.proj = project_files(board)
        self.stem = self.proj["stem"]
        self.rules = self.proj["rules"]
        self.python = avail.python["path"]
        self.router_seconds = 0.0
        self.checks = 0
        self.input_text = text
        all_nets = S.net_names(text)
        # names as the file writes them (``/A{slash}B``) and as KiCad shows them (``/A/B``, in DRC reports too)
        by_display = {S.display_name(n): n for n in all_nets}
        resolve = lambda names: {n if n in all_nets else by_display.get(n, n) for n in names}
        nets, skip = resolve(opts.nets or []), resolve(opts.skip_nets)
        unknown = sorted((nets | skip) - all_nets)
        if unknown:
            raise RouteError(f"the board has no net named {', '.join(repr(n) for n in unknown[:10])} "
                             f"(it has {len(all_nets)} nets)")
        self.targets = (nets if opts.nets else set(all_nets)) - skip
        self.targets_shown = {S.display_name(n) for n in self.targets}
        self.skipped = sorted(all_nets - self.targets)
        self.ripped = (0, 0)
        if opts.rip_up:
            text, removed, kept_locked = S.strip_copper(text, self.targets)
            self.ripped = (removed, kept_locked)
        self.n = 0
        # the start: the board as routing finds it, pours refilled (KiCad's own save of it)
        self.start_text, self.start_report = self.check(text, "start")
        self.start_board = D.scratch_project(work / "start", self.start_text, self.stem, self.rules)

    # every check is a refill and DRC of a scratch copy; returns KiCad's save of it and its report
    def check(self, text: str, what: str) -> tuple[str, D.DrcReport]:
        self.checks += 1
        d = self.work / f"check-{self.checks:02d}-{what}"
        b = D.scratch_project(d, text, self.stem, self.rules)
        pours = D.has_pours(text)
        rep = D.run_drc(b, d / "drc.json", save=pours, python=self.python)
        out = read_text(b) if pours else text
        if not self.opts.keep_scratch:
            shutil.rmtree(d, ignore_errors=True)
        return out, rep

    def left(self) -> float:
        return self.opts.timeout_s - self.router_seconds

    def route_once(self, power_widths: bool) -> Attempt:
        self.n += 1
        d = self.work / f"route-{self.n}"
        exp = D.scratch_project(d / "export", self.start_text, self.stem, self.rules)
        dsn, ses = d / "export" / f"{self.stem}.dsn", d / "export" / f"{self.stem}.ses"
        args = ["export", str(exp), str(dsn)]
        if not power_widths:
            args.append("--no-power-widths")
        if self.skipped:
            skip = d / "skip-nets.txt"
            write_text(skip, "".join(n + "\n" for n in self.skipped))
            args.append(f"--skip-nets-file={skip}")
        reply = T.run_helper(self.python, args, "the Specctra DSN export")
        if self.left() < 1:
            raise RouteError(f"no router time left of the {self.opts.timeout_s:.0f} s limit")
        fr = T.run_freerouting(self.avail, dsn, ses, self.opts.max_passes, self.opts.threads,
                               reply.get("skip_classes") or [], self.left(), d / "freerouting-home")
        self.router_seconds += fr["seconds"]
        if fr["timed_out"]:
            raise RouteError(f"Freerouting did not finish within the time limit ({self.opts.timeout_s:.0f} s of router "
                             f"time) and was stopped; it writes its result only at the end, so nothing was routed. "
                             f"Give it longer (--timeout) or fewer passes (--max-passes).")
        if fr["code"] != 0 or not ses.is_file():
            raise RouteError(f"Freerouting failed (exit {fr['code']}{'' if ses.is_file() else ', no session written'}):"
                             f"\n{fr['output_tail']}")
        imported = D.scratch_project(d / "import", self.start_text, self.stem, self.rules)
        T.run_helper(self.python, ["import", str(exp), str(ses), str(imported)], "the Specctra session import")
        fr_log = fr.pop("log")
        write_text(d / "freerouting.log", fr_log)
        a = Attempt(power_widths, reply, fr, read_text(imported))
        a.router["log_file"] = str(d / "freerouting.log")
        self.imported = imported
        self.assemble(a)
        if self.opts.repairs:
            self.repair(a)
        if self.opts.ground_vias:
            self.ground(a)
        self.prune(a)
        return a

    def assemble(self, a: Attempt) -> None:
        a.splice = S.splice_routed_copper(self.start_text, a.imported_text, only=self.targets, exclude=set(a.excluded))
        a.text, a.report = self.check(a.splice.text, f"route{self.n}") if a.splice.text != self.start_text \
            else (self.start_text, self.start_report)

    def _repair(self, a: Attempt, name: str, args: list[str]) -> dict | None:
        """An optional repair on the imported copy: undone (and named) if it fails."""
        backup = self.imported.with_suffix(".before-repair")
        shutil.copyfile(self.imported, backup)
        try:
            reply = T.run_helper(self.python, args, name)
            a.imported_text = read_text(self.imported)
            return reply
        except RouteError as e:
            shutil.copyfile(backup, self.imported)
            a.repairs.append({"repair": name, "skipped": str(e).splitlines()[0]})
            return None

    def repair(self, a: Attempt) -> None:
        fresh = D.findings(a.report, self.start_report)
        if any(v["type"] in ("track_dangling", "via_dangling") for v in fresh):
            r = self._repair(a, "dropping unconnected copper",
                             ["tidy", str(self.imported), str(self.start_board), str(self.imported)])
            if r and r.get("removed"):
                a.repairs.append({"repair": "dropped unconnected copper", "items": r["removed"]})
                self.assemble(a)
        fresh = D.findings(a.report, self.start_report)
        starved = D.starved_pads(a.report, self.start_report) if any(v["type"] == "starved_thermal" for v in fresh) else []
        targets = starved + [f"zone:{n}" for n in D.split_pours(a.report)]
        if targets:
            r = self._repair(a, "stitching starved pads and split pours",
                             ["stitch", str(self.imported), str(self.imported), *targets])
            if r and r.get("stitched"):
                a.repairs.append({"repair": "stitching vias", "vias": r["stitched"], "still_short": r.get("unstitched", 0)})
                self.assemble(a)

    def ground(self, a: Attempt) -> None:
        for part in ("grid", "islands"):
            before_text, before = a.imported_text, (a.text, a.report, a.splice)
            r = self._repair(a, f"ground vias ({part})", ["ground", str(self.imported), str(self.imported), "auto", part])
            if not r or not (r.get("ground_vias") or r.get("island_vias")):
                continue
            prev_report = a.report
            self.assemble(a)
            if D.findings(a.report, prev_report) or a.report.unrouted > prev_report.unrouted:
                write_text(self.imported, before_text)
                a.imported_text = before_text
                a.text, a.report, a.splice = before
                a.repairs.append({"repair": f"ground vias ({part})", "undone": "they added a DRC finding"})
            else:
                a.repairs.append({"repair": f"ground vias ({part})", "vias": r.get("ground_vias", 0) + r.get("island_vias", 0)})

    def blame(self, fresh: list[dict], a: Attempt) -> dict:
        """Nets whose new copper is to blame for ``fresh``: named in a finding, else near one."""
        live = {n: items for n, items in a.splice.by_net.items() if n not in a.excluded}
        shown = {S.display_name(n): n for n in live}                  # DRC reports name nets as KiCad shows them
        out: dict[str, list] = {}
        for v in fresh:
            hit = {shown[n] for n in D.copper_nets(v) if n in shown}
            if v["type"] == "unconnected_increase" and v.get("net") in shown:
                hit.add(shown[v["net"]])
            if not hit:
                pts = D.positions(v)
                for r in PROXIMITY_MM:
                    hit = {n for n, items in live.items() if any(_near(i, p, r) for i in items for p in pts)}
                    if hit:
                        break
            for n in hit:
                out.setdefault(n, []).append(f"{v['type']}: {v['description']}"[:200])
        return out

    def prune(self, a: Attempt) -> None:
        for _ in range(PRUNE_ROUNDS):
            fresh = D.findings(a.report, self.start_report)
            if not fresh:
                return
            blamed = self.blame(fresh, a)
            if not blamed:
                break
            a.excluded.update(blamed)
            self.assemble(a)
        if D.findings(a.report, self.start_report):          # nothing left to blame: keep nothing (copperhead's rule)
            fresh = D.findings(a.report, self.start_report)
            a.gave_up = "; ".join(D.summarise(fresh, a.report, self.start_report))
            for n in a.splice.by_net:
                a.excluded.setdefault(n, []).append("left out with the rest: findings without a net to blame")
            self.assemble(a)

    def target_unrouted(self, rep: D.DrcReport) -> int:
        by = rep.unrouted_by_net()
        return sum(c for n, c in by.items() if n in self.targets_shown or n == "unknown net")

    def route(self) -> Attempt:
        first = self.route_once(self.opts.power_widths)
        if not (self.opts.power_widths and first.excluded and first.export.get("power_widened")) \
                or self.left() < LATER_PASS_MIN_S:
            return first
        try:
            plain = self.route_once(False)
        except RouteError:
            return first
        better = (plain.report.unrouted, len(plain.excluded)) < (first.report.unrouted, len(first.excluded))
        if better:
            plain.repairs.append({"repair": "routed again without wider power tracks",
                                  "why": "the route with them left nets out for DRC findings"})
        return plain if better else first


def _length(items) -> float:
    return round(sum(i.length_mm() for i in items), 2)


def route_board(board: str | Path, output: str | Path | None = None, opts: RouteOptions | None = None,
                report_dir: str | Path = "build/route", in_place: bool = False, config: str | Path | None = None,
                env: dict | None = None) -> dict:
    """Route ``board`` and write the result to ``output`` (default ``<stem>.routed.kicad_pcb`` beside it).

    Returns the report (also written as ``<report_dir>/<stem>.route.json`` and ``.md``). Raises RouteUnavailable
    when Java, the jar, kicad-cli or KiCad's pcbnew is missing, and RouteError when routing fails; nothing is
    written then.
    """
    t0 = time.monotonic()
    opts = opts or RouteOptions()
    board = Path(board).resolve()
    if not board.is_file():
        raise RouteError(f"board not found: {board}")
    if in_place:
        out = board
    else:
        out = Path(output).resolve() if output else board.with_name(f"{board.stem}.routed.kicad_pcb")
        if out == board:
            raise RouteError("the output is the input board: pass --in-place to overwrite it")
    rdir = Path(report_dir).resolve()
    rdir.mkdir(parents=True, exist_ok=True)
    cfg, base = T.project_config(board.parent, config)
    work = rdir / f".scratch-{board.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        avail = T.discover(cfg, base, env, scratch=work)
        if not avail.ok:
            raise RouteUnavailable(avail.missing)
        text = read_text(board)
        r = Router(board, opts, avail, work, text)
        a = r.route()
        report = _report(r, a, board, out, in_place, avail, opts)
        progress = a.report.unrouted < r.start_report.unrouted or (a.report.unrouted == 0 and a.text != r.start_text)
        report["written"] = False
        if progress:
            if in_place:
                if read_text(board) != text:
                    raise RouteError(f"{board.name} changed on disk while it was being routed; nothing was written")
                shutil.copyfile(board, rdir / f"{board.stem}.before-route.kicad_pcb")
                report["backup"] = str(rdir / f"{board.stem}.before-route.kicad_pcb")
            write_text(out, a.text)
            report["written"] = True
        else:
            report["not_written"] = ("nothing to route: every connection of the nets to route is already routed"
                                     if r.target_unrouted(r.start_report) == 0 else
                                     "no progress: the router connected nothing that could be kept")
        report["drc"] = _report_drc(r, text, a.text if report["written"] else text, work, opts)
        report["seconds_total"] = round(time.monotonic() - t0, 1)
        report["checks"] = r.checks
        from .report import write
        report["report_files"] = write(report, rdir, board.stem)
        return report
    finally:
        if not opts.keep_scratch:
            shutil.rmtree(work, ignore_errors=True)


def _report(r: Router, a: Attempt, board: Path, out: Path, in_place: bool, avail: T.Availability,
            opts: RouteOptions) -> dict:
    start, end = r.start_report, a.report
    before_t, after_t = r.target_unrouted(start), r.target_unrouted(end)
    routed = before_t - after_t
    by_net = a.splice.by_net
    remaining = [D.describe_connection(v) for v in end.unconnected
                 if D.connection_net(v) in r.targets_shown or D.connection_net(v) == "unknown net"]
    shown = S.display_name
    return {
        "tool": "agentic-pcb route",
        "input": str(board), "output": str(out), "in_place": in_place,
        "options": {k: v for k, v in asdict(opts).items() if k != "keep_scratch"},
        "nets": {"to_route": len(r.targets), "skipped": [shown(n) for n in r.skipped[:200]],
                 "skipped_count": len(r.skipped)},
        "ripped_up": {"removed": r.ripped[0], "locked_kept": r.ripped[1]},
        "connections": {
            "to_route": before_t, "routed": routed, "unrouted": after_t,
            "routed_percent": round(100.0 * routed / before_t, 1) if before_t else 100.0,
            "unrouted_list": remaining[:300],
            "unrouted_all_nets_before": start.unrouted, "unrouted_all_nets_after": end.unrouted,
        },
        "added": {**a.splice.added, "track_length_mm": _length(i for items in by_net.values() for i in items)},
        "routed_nets": {shown(n): {"segments": sum(1 for i in items if i.kind != "via"),
                                   "vias": sum(1 for i in items if i.kind == "via"), "length_mm": _length(items)}
                        for n, items in sorted(by_net.items())},
        "left_out_nets": {shown(n): reasons[:5] for n, reasons in sorted(a.excluded.items())},
        "gave_up": a.gave_up,
        "new_findings": D.summarise(D.findings(end, start), end, start),
        "repairs": a.repairs,
        "power_widths": {"widened": a.export.get("power_widened", {}), "at_minimum": a.export.get("power_at_minimum", []),
                         "used": a.power_widths},
        "router": {"engine": "freerouting", "version": a.router["version"], "jar": str(avail.jar),
                   "java": avail.java_version, "exit_code": a.router["code"], "seconds": a.router["seconds"],
                   "seconds_all_runs": round(r.router_seconds, 1), "runs": r.n,
                   "max_passes": opts.max_passes, "threads": opts.threads,
                   "ignored_net_classes": a.export.get("skip_classes", [])},
        "kicad": {"kicad_cli": avail.kicad_version, "pcbnew": avail.python["version"], "python": avail.python["path"]},
        "project_files": {"stem": r.stem, "kicad_pro": str(r.rules[".kicad_pro"] or ""),
                          "kicad_dru": str(r.rules[".kicad_dru"] or ""), "schematics": len(r.proj["schematics"])},
        "complete": after_t == 0,
    }


def _report_drc(r: Router, before_text: str, after_text: str, work: Path, opts: RouteOptions) -> dict:
    """DRC of the input and of the output as the gates see them: all severities, zones refilled, schematic parity
    where the project has a schematic. On scratch copies of the project."""
    parity = opts.parity and bool(r.proj["schematics"])
    out = {"schematic_parity": parity}
    for name, text in (("before", before_text), ("after", after_text)):
        d = work / f"report-{name}"
        b = D.scratch_project(d, text, r.stem, r.rules, r.proj["schematics"] if parity else None)
        try:
            out[name] = D.run_drc(b, d / "drc.json", refill=True, parity=parity, severity_all=True,
                                  python=r.python).summary()
        except RouteError as e:
            out[name] = {"error": str(e)}
    return out
