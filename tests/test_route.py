"""`agentic-pcb route` (docs/routing.md): the splice and the DRC rule without KiCad, the per-net pruning with KiCad's
DRC, and the whole route with Freerouting on a small synthetic board (tests/fixtures/route/tiny.kicad_pcb).

The Freerouting tests run when AGENTIC_PCB_FREEROUTING_JAR names a jar and Java is installed, and skip otherwise.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from agentic_pcb.route import drc as D
from agentic_pcb.route import splice as S
from agentic_pcb.route import tools as T

FIX = Path(__file__).parent / "fixtures" / "route"
TINY = FIX / "tiny.kicad_pcb"


def seg(x1, y1, x2, y2, net, layer="F.Cu", width=0.2, uid="00000000-0000-0000-0000-000000000001", locked=False):
    lock = "\n\t\t(locked yes)" if locked else ""
    return (f"\t(segment{lock}\n\t\t(start {x1} {y1})\n\t\t(end {x2} {y2})\n\t\t(width {width})\n\t\t(layer \"{layer}\")\n"
            f"\t\t(net \"{net}\")\n\t\t(uuid \"{uid}\")\n\t)\n")


def via(x, y, net, uid="00000000-0000-0000-0000-0000000000a1"):
    return (f"\t(via\n\t\t(at {x} {y})\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers \"F.Cu\" \"B.Cu\")\n"
            f"\t\t(net \"{net}\")\n\t\t(uuid \"{uid}\")\n\t)\n")


def with_items(text: str, *items: str) -> str:
    close = text.rstrip().rfind(")")
    return text[:close] + "".join(items) + text[close:]


# --- the splice ----------------------------------------------------------------------------------------

def test_splice_adds_only_new_copper_and_keeps_every_other_byte():
    original = with_items(TINY.read_text(), seg(106.9125, 105, 110, 105, "/A"))
    imported = with_items(original, seg(110, 105, 123.0875, 105, "/A", uid="u2"), via(120, 110, "GND", uid="u3"),
                          seg(124.9125, 105, 124.9125, 110, "/B", uid="u4"))
    out = S.splice_routed_copper(original, imported)
    assert out.added == {"segments": 2, "arcs": 0, "vias": 1}
    assert sorted(out.by_net) == ["/A", "/B", "GND"]
    close = original.rstrip().rfind(")")
    assert out.text.startswith(original[:close]) and out.text.endswith(original[close:])
    assert S.splice_routed_copper(original, imported).text == out.text          # deterministic
    again = S.read_board(out.text, "spliced")
    assert len(again.copper) == 4
    only = S.splice_routed_copper(original, imported, only={"/A"})
    assert sorted(only.by_net) == ["/A"] and only.left_out == {"GND": 1, "/B": 1}
    excl = S.splice_routed_copper(original, imported, exclude={"/A"})
    assert sorted(excl.by_net) == ["/B", "GND"]
    assert S.splice_routed_copper(original, original).text == original


def test_splice_refuses_when_the_router_moved_fixed_copper():
    original = with_items(TINY.read_text(), seg(106.9125, 105, 110, 105, "/A"))
    moved = with_items(TINY.read_text(), seg(106.9125, 105, 111, 105, "/A"))
    with pytest.raises(S.SpliceError, match="changed copper that was fixed"):
        S.splice_routed_copper(original, moved)
    renet = with_items(TINY.read_text(), seg(106.9125, 105, 110, 105, "/B"))
    with pytest.raises(S.SpliceError, match="another net"):
        S.splice_routed_copper(original, renet)


def test_splice_refuses_unknown_nets_and_blind_vias():
    original = TINY.read_text()
    with pytest.raises(S.SpliceError, match="does not have"):
        S.splice_routed_copper(original, with_items(original, seg(101, 101, 102, 101, "/NOPE")))
    blind = via(120, 110, "GND").replace("(via\n", "(via blind\n")
    with pytest.raises(S.SpliceError, match="blind via"):
        S.splice_routed_copper(original, with_items(original, blind))


def test_strip_copper_by_net_keeps_locked_items():
    text = with_items(TINY.read_text(), seg(106.9125, 105, 110, 105, "/A"), seg(110, 105, 112, 105, "/A", uid="u2"),
                      seg(124.9125, 105, 124.9125, 110, "/B", uid="u3", locked=True), via(120, 110, "GND", uid="u4"))
    out, removed, locked = S.strip_copper(text, {"/A", "/B"})
    assert (removed, locked) == (2, 1)
    assert [i.net for i, *_ in S.copper_items(out)] == ["/B", "GND"]
    out2, removed2, _ = S.strip_copper(text, keep_locked=False)
    assert removed2 == 4 and out2 == TINY.read_text()
    assert S.net_names(text) == {"GND", "/A", "/B", "/C"}


# --- the DRC rule ----------------------------------------------------------------------------------------

def viol(t, *items, sev="error", desc=""):
    return {"severity": sev, "type": t, "description": desc,
            "items": [{"description": d, "pos": {"x": x, "y": y}} for d, x, y in items]}


def test_a_new_finding_is_not_hidden_by_an_old_one_of_the_same_type_going_away():
    old = viol("clearance", ("Track [/A] on F.Cu", 1, 1), ("Pad 1 [GND] of R1 on F.Cu", 1, 2))
    gone = viol("clearance", ("Track [/A] on F.Cu", 5, 5), ("Pad 2 [/B] of R2 on F.Cu", 5, 6))
    new = viol("clearance", ("Track [/C] on F.Cu", 9, 9), ("Pad 1 [/B] of R3 on F.Cu", 9, 8))
    before = D.DrcReport.from_json({"violations": [old, gone]})
    after = D.DrcReport.from_json({"violations": [old, new]})
    fresh = D.new_violations(after, before)
    assert len(fresh) == 1 and D.copper_nets(fresh[0]) == {"/C"}
    assert D.summarise(fresh, after, before) == ["clearance (2 vs 2)"]
    # an island of pour is matched by its zone, not its place (refills move it)
    i1 = D.DrcReport.from_json({"violations": [viol("isolated_copper", ("Zone [GND] on B.Cu", 1, 1))]})
    i2 = D.DrcReport.from_json({"violations": [viol("isolated_copper", ("Zone [GND] on B.Cu", 7, 7))]})
    assert D.new_violations(i2, i1) == []


def test_a_net_that_loses_connections_is_a_finding_and_connections_are_named():
    un = lambda a, b: {"type": "unconnected_items", "items": [{"description": a, "pos": {"x": 1, "y": 2}},
                                                            {"description": b, "pos": {"x": 3, "y": 4}}]}
    before = D.DrcReport.from_json({"unconnected_items": [un("Pad 1 [/A] of R1 on F.Cu", "Pad 2 [/A] of R2 on F.Cu")]})
    after = D.DrcReport.from_json({"unconnected_items": [un("Zone [GND] on B.Cu", "Zone [GND] on B.Cu")]})
    inc = D.unconnected_increase(after, before)
    assert [v["net"] for v in inc] == ["GND"]
    assert before.connections() == ["/A: R1.1 to R2.2"]
    assert after.connections() == ["GND: a zone at (1, 2) to a zone at (3, 4)"]
    assert D.split_pours(after) == ["GND"]
    starved = D.DrcReport.from_json({"violations": [viol(
        "starved_thermal", ("PTH pad 8 [GND] of U2", 1, 1),
        desc="Thermal relief connection to zone incomplete (layer B.Cu; zone min spoke count 2; actual 1)")]})
    assert D.starved_pads(starved, D.DrcReport()) == ["U2:8:B.Cu"]


# --- tools -------------------------------------------------------------------------------------------------

def test_freerouting_command_is_headless_offline_and_version_aware(tmp_path):
    jar = tmp_path / "freerouting-2.5.0.jar"
    a25 = T.freerouting_args(jar, "2.5.0", tmp_path / "b.dsn", tmp_path / "b.ses", 7, 1, ["agentic_pcb_skip_0"], tmp_path)
    a26 = T.freerouting_args(jar, "2.6.0", tmp_path / "b.dsn", tmp_path / "b.ses", 7, 1, [], tmp_path)
    for a in (a25, a26):
        assert "--gui.enabled=false" in a and "--profile.allow_telemetry=false" in a
        assert "-Dhttps.proxyHost=127.0.0.1" in a and f"-Duser.home={tmp_path}" in a
        assert "--router.autorouter.max_passes=7" in a and a[-4:] == ["-de", str(tmp_path / "b.dsn"), "-do", str(tmp_path / "b.ses")]
    assert "--router.autorouter.ignore_net_classes=agentic_pcb_skip_0" in a25
    assert not any("fallback_strategies" in x for x in a25) and "--router.autorouter.fallback_strategies=none" in a26
    env = T.freerouting_home(tmp_path / "home")
    assert env["XDG_CONFIG_HOME"].startswith(str(tmp_path)) and env["HOME"] == str(tmp_path / "home")
    assert (tmp_path / "home" / "config" / "freerouting" / "freerouting.json").is_file()


def test_jar_and_java_lookup(tmp_path):
    (tmp_path / "agentic-pcb.yaml").write_text("route:\n  freerouting_jar: tools/fr-2.6.0.jar\n  max_passes: 9\n")
    cfg, base = T.project_config(tmp_path / "hardware")
    assert cfg["max_passes"] == 9 and base == tmp_path
    assert T.jar_path(cfg, base, env={}) == (tmp_path / "tools" / "fr-2.6.0.jar").resolve()
    assert T.jar_path(cfg, base, env={T.ENV_JAR: "/opt/x/freerouting-2.5.0.jar"}) == Path("/opt/x/freerouting-2.5.0.jar")
    assert T.jar_path({}, None, env={}) is None
    assert T.version_from_jar_name(Path("freerouting-2.5.0.jar")) == "2.5.0"
    assert T.version_from_output("2026-12-19 INFO   Freerouting v2.6.0 (build-date: x)") == "2.6.0"
    assert T.java_major('openjdk version "25.0.5.1" 2026-11-17') == 25
    assert T.java_major('java version "1.8.0_392"') == 8
    assert T.java_needed("UnsupportedClassVersionError ... (class file version 69.0)") == 25


# --- with KiCad: the per-net pruning ------------------------------------------------------------------------

@pytest.fixture
def kicad_python(kicad):
    py, missing = T.find_kicad_python()
    if py is None:
        pytest.skip(f"no Python with KiCad's pcbnew: {missing['why']}")
    return py


def test_copper_that_adds_a_drc_finding_is_left_out_per_net(tmp_path, kicad_python):
    from agentic_pcb.route.engine import Attempt, RouteOptions, Router
    board = tmp_path / "tiny.kicad_pcb"
    shutil.copyfile(TINY, board)
    avail = T.Availability(ok=True, python=kicad_python)
    r = Router(board, RouteOptions(), avail, tmp_path / "work", board.read_text())
    clean = seg(106.9125, 105, 123.0875, 105, "/A", uid="u1")
    bad = seg(124.9125, 115, 105.0875, 115, "/C", uid="u2")          # runs over R3.1 (/B) and R4.2 (GND)
    a = Attempt(True, {}, {}, with_items(r.start_text, clean, bad))
    r.assemble(a)
    assert D.findings(a.report, r.start_report)                       # the raw route adds findings
    r.prune(a)
    assert sorted(a.excluded) == ["/C"] and sorted(a.splice.by_net) == ["/A"]
    assert D.findings(a.report, r.start_report) == []
    assert a.report.unrouted == r.start_report.unrouted - 1           # /A is connected, nothing else changed


def test_route_names_what_is_missing(tmp_path, kicad_python, monkeypatch):
    from agentic_pcb.route.cli import main
    board = tmp_path / "tiny.kicad_pcb"
    shutil.copyfile(TINY, board)
    monkeypatch.setenv(T.ENV_JAR, str(tmp_path / "nowhere" / "freerouting-9.9.9.jar"))
    monkeypatch.chdir(tmp_path)
    assert main([str(board), "--report-dir", str(tmp_path / "rep")]) == 2
    assert not (tmp_path / "tiny.routed.kicad_pcb").exists()


# --- with Freerouting: the whole route -------------------------------------------------------------------

@pytest.fixture
def freerouting(kicad_python):
    jar = os.environ.get(T.ENV_JAR)
    if not jar or not Path(jar).is_file():
        pytest.skip(f"set {T.ENV_JAR} to a Freerouting jar to run the routing tests")
    if T.check_java()[1] is None:
        pytest.skip("no Java runtime")
    return Path(jar)


def test_route_tiny_board_end_to_end(tmp_path, freerouting):
    from agentic_pcb.route import RouteOptions, route_board
    board = tmp_path / "tiny.kicad_pcb"
    shutil.copyfile(TINY, board)
    before = board.read_bytes()
    r = route_board(board, None, RouteOptions(timeout_s=300), report_dir=tmp_path / "rep")
    assert board.read_bytes() == before                                # the input is never written
    out = tmp_path / "tiny.routed.kicad_pcb"
    assert r["written"] and Path(r["output"]) == out and out.is_file()
    assert r["complete"] and r["connections"]["unrouted"] == 0 and r["connections"]["to_route"] >= 4
    assert r["new_findings"] == [] and r["left_out_nets"] == {}
    assert r["drc"]["after"]["errors"] == 0 and r["drc"]["after"]["unconnected"] == 0
    assert r["router"]["version"] and r["added"]["segments"] > 0
    assert Path(r["report_files"]["json"]).is_file() and "Route report" in Path(r["report_files"]["md"]).read_text()
    assert not any(p.name.startswith(".scratch") for p in (tmp_path / "rep").iterdir())


def test_route_only_some_nets_and_in_place(tmp_path, freerouting):
    from agentic_pcb.route.cli import main
    board = tmp_path / "tiny.kicad_pcb"
    shutil.copyfile(TINY, board)
    rep = tmp_path / "rep"
    code = main([str(board), "--skip-nets", "GND", "--in-place", "--report-dir", str(rep), "--timeout", "300"])
    assert code == 0                                                   # every net it was asked to route is routed
    import json
    r = json.loads((rep / "tiny.route.json").read_text())
    assert r["written"] and r["in_place"] and Path(r["backup"]).read_bytes() == TINY.read_bytes()
    assert "GND" not in r["routed_nets"] and set(r["routed_nets"]) == {"/A", "/B", "/C"}
    assert r["nets"]["skipped"] == ["GND"]
    text = board.read_text()
    assert {i.net for i, *_ in S.copper_items(text)} == {"/A", "/B", "/C"}
    assert r["connections"]["unrouted_all_nets_after"] >= 1            # GND is still open


def test_mcp_route_tool_reports_errors_as_results(tmp_path):
    import argparse
    import asyncio
    pytest.importorskip("mcp")
    from conftest import make_project
    from agentic_pcb.mcp_server import build_server
    cfg = make_project(tmp_path, "phases:\n  a: {deps: []}\n", extra="paths: {pcb: hardware/none.kicad_pcb}\n")
    srv = build_server(argparse.Namespace(config=str(cfg), root=None, variant=None, build=None))
    res = asyncio.run(srv.call_tool("route", {}))
    import json
    out = json.loads(res.content[0].text)
    assert out["ok"] is False and "board not found" in out["error"] and "none.kicad_pcb" in out["error"]


def test_net_names_as_kicad_shows_them():
    assert S.display_name("/VPP{slash}MCLR") == "/VPP/MCLR"
    assert S.display_name("Net-(D2-A)") == "Net-(D2-A)" and S.display_name("{unknown}") == "{unknown}"
    after = D.DrcReport.from_json({"violations": [viol("clearance", ("Track [/VPP/MCLR] on F.Cu", 1, 1),
                                                        ("Pad 1 [GND] of R1 on F.Cu", 1, 2))]})
    assert D.copper_nets(after.violations[0]) == {"/VPP/MCLR"}
