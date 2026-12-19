"""`agentic-pcb route`: route a placed board with Freerouting; keep only copper that adds no DRC finding."""
from __future__ import annotations

import argparse
import json
import sys

EXIT_COMPLETE, EXIT_PARTIAL, EXIT_FAILED = 0, 1, 2


def _names(values) -> list[str]:
    out = []
    for v in values or []:
        out += [x.strip() for x in v.split(",") if x.strip()]
    return out


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agentic-pcb route",
        description="Route a placed KiCad board with Freerouting (run as a separate program): export to Specctra "
                    "DSN, route headless, import the session, keep only the copper that adds no DRC finding (a net "
                    "whose copper does is left out), refill the zones, write the result to a new file and a report. "
                    "A tool, not a gate: the board gates and the review still decide.",
        epilog="Needs Java 21+ (25 for Freerouting 2.6), a Freerouting jar (AGENTIC_PCB_FREEROUTING_JAR or "
               "`route: {freerouting_jar: ...}` in agentic-pcb.yaml) and KiCad 10 with its Python module pcbnew. "
               "Exit codes: 0 every connection of the nets to route is routed, 1 output written with connections "
               "left, 2 nothing written (error, tool missing, or no progress). `agentic-pcb doctor` checks the setup.")
    p.add_argument("board", help="the placed .kicad_pcb (read only unless --in-place)")
    p.add_argument("-o", "--output", help="routed board to write (default: <board>.routed.kicad_pcb beside it)")
    p.add_argument("--in-place", action="store_true", help="overwrite the input board (a backup goes to the report folder)")
    p.add_argument("--nets", action="append", metavar="A,B", help="route only these nets, named as KiCad shows them (repeatable or a "
                   "comma list)")
    p.add_argument("--skip-nets", action="append", metavar="A,B", help="never route these nets, e.g. a plane net such as "
                   "GND (repeatable or a comma list)")
    p.add_argument("--max-passes", type=int, default=None, help="Freerouting's routing passes at most (default 20)")
    p.add_argument("--timeout", type=float, default=None, metavar="SECONDS",
                   help="router time for all router runs of this route (default 900)")
    p.add_argument("--threads", type=int, default=None, help="router threads (default 1: the same input gives the same result)")
    p.add_argument("--rip-up", action="store_true", help="remove the existing (unlocked) tracks and vias of the nets to "
                   "route before routing; by default existing copper stays and is routed around")
    p.add_argument("--no-power-widths", action="store_true", help="route power nets at their net class width "
                   "(default: power nets of the Default class wider, up to 1 mm, as copperhead does)")
    p.add_argument("--ground-vias", action="store_true", help="also stitch ground pours across layers with a grid of vias")
    p.add_argument("--no-repairs", action="store_true", help="no clean-up after the route (dangling copper, stitching "
                   "vias for starved thermal pads and split pours)")
    p.add_argument("--no-parity", action="store_true", help="report DRC without --schematic-parity")
    p.add_argument("--report-dir", default="build/route", help="folder of the report (default build/route)")
    p.add_argument("--config", help="agentic-pcb.yaml to read `route:` settings from (default: the nearest one)")
    p.add_argument("--keep-scratch", action="store_true", help="keep the scratch folder (DSN, SES, Freerouting log)")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    return p


def options(a, cfg: dict):
    from .engine import RouteOptions

    def pick(cli, key, default):
        return cli if cli is not None else cfg.get(key, default)
    return RouteOptions(nets=_names(a.nets) or None, skip_nets=_names(a.skip_nets),
                        max_passes=int(pick(a.max_passes, "max_passes", 20)),
                        timeout_s=float(pick(a.timeout, "timeout_s", 900)),
                        threads=int(pick(a.threads, "threads", 1)), rip_up=a.rip_up,
                        power_widths=not a.no_power_widths, ground_vias=a.ground_vias, repairs=not a.no_repairs,
                        parity=not a.no_parity, keep_scratch=a.keep_scratch)


def main(argv=None) -> int:
    from pathlib import Path

    from . import tools
    from .engine import route_board
    from .report import lines
    a = parser().parse_args(argv)
    cfg, _ = tools.project_config(Path(a.board).resolve().parent, a.config)
    try:
        r = route_board(a.board, a.output, options(a, cfg), report_dir=a.report_dir, in_place=a.in_place,
                        config=a.config)
    except tools.RouteUnavailable as e:
        if a.json:
            print(json.dumps({"ok": False, "error": str(e), "missing": e.missing}, indent=2))
        else:
            print("agentic-pcb route: not routed, something is missing:", file=sys.stderr)
            for m in e.missing:
                print(f"  {m['what']}: {m['why']}\n    {m['hint']}", file=sys.stderr)
        return EXIT_FAILED
    except tools.RouteError as e:
        if a.json:
            print(json.dumps({"ok": False, "error": str(e)}, indent=2))
        else:
            print(f"agentic-pcb route: not routed: {e}", file=sys.stderr)
        return EXIT_FAILED
    if a.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        print("\n".join(lines(r)))
    if not r.get("written") and not r["complete"]:
        return EXIT_FAILED
    return EXIT_COMPLETE if r["complete"] else EXIT_PARTIAL


if __name__ == "__main__":
    sys.exit(main())
