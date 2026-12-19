"""Board house, assembly mode and parts source (design.fab, design.parts) and the scope of a project.

docs/manufacturing_and_scope.md. The JLCPCB gates must stay exactly as strict as before the house became a
choice: the results of jlcpcb_package are compared with those recorded before the change, and a JLCPCB project
still gets every check of before with the same parameters.
"""
import json
import zipfile
from pathlib import Path

import pytest
import yaml
from conftest import REPO, make_project

from agentic_pcb import checks as C
from agentic_pcb import driver, fab, launcher, scope
from agentic_pcb.checks.fab_package import board_facts, gerber_extent
from agentic_pcb.cli import main
from agentic_pcb.config import Project
from agentic_pcb.gallery import costs
from agentic_pcb.gallery.entry import snapshot_run
from agentic_pcb.gates import Engine

# ------------------------------------------------------------------ JLCPCB: exactly as before

BASE = {"jlcpcb/gerbers.zip": ["b-F_Cu.gtl", "b-B_Cu.gbl", "b-In1_Cu.g1", "b-In2_Cu.g2", "b-Edge_Cuts.gm1", "b.drl"],
        "jlcpcb/bom.csv": "Comment,Designator,Footprint,LCSC\n10k,\"R1,R2\",R_0402,C25744\n100n,C1,C_0402,C1525\nU,U1,SOT,\n",
        "jlcpcb/cpl.csv": "Designator,Mid X,Mid Y,Layer,Rotation\nR1,1,1,Top,0\nR2,2,2,Top,0\nC1,3,3,Top,0\nU1,4,4,Top,0\n",
        "jlcpcb/global_sourcing.csv": "Designator,Part\nU1,ABC\n",
        "jlcpcb/stock_check.csv": "LCSC,stock,qty_needed,library_type\nC25744,1000,10,Basic\nC1525,1000,5,Extended\n"}
CASES = {
    "ok": {}, "no_zip": {"jlcpcb/gerbers.zip": None},
    "no_inner": {"jlcpcb/gerbers.zip": ["b-F_Cu.gtl", "b-B_Cu.gbl", "b-Edge_Cuts.gm1", "b.drl"]},
    "no_drill": {"jlcpcb/gerbers.zip": ["b-F_Cu.gtl", "b-B_Cu.gbl", "b-In1_Cu.g1", "b-In2_Cu.g2", "b-Edge_Cuts.gm1"]},
    "no_outline": {"jlcpcb/gerbers.zip": ["b-F_Cu.gtl", "b-B_Cu.gbl", "b-In1_Cu.g1", "b-In2_Cu.g2", "b.drl"]},
    "no_bom": {"jlcpcb/bom.csv": None}, "no_cpl": {"jlcpcb/cpl.csv": None},
    "no_lcsc": {"jlcpcb/global_sourcing.csv": None},
    "cpl_mismatch": {"jlcpcb/cpl.csv": "Designator,Mid X,Mid Y,Layer,Rotation\nR1,1,1,Top,0\nC1,3,3,Top,0\nU1,4,4,Top,0\n"
                                       "X9,1,1,Top,0\n"},
    "no_stock": {"jlcpcb/stock_check.csv": None},
    "short": {"jlcpcb/stock_check.csv": "LCSC,stock,qty_needed,library_type\nC25744,5,10,Basic\nC1525,1000,5,Basic\n"},
    "uncovered": {"jlcpcb/stock_check.csv": "LCSC,stock,qty_needed,library_type\nC25744,1000,10,Basic\n"},
    "extended": {"jlcpcb/stock_check.csv": "LCSC,stock,qty_needed,library_type\nC25744,1000,10,Extended\n"
                                           "C1525,1000,5,Extended\n"},
    "bad_zip": {"jlcpcb/gerbers.zip": "notazip"},
    "empty_bom": {"jlcpcb/bom.csv": "Comment,Designator,Footprint,LCSC\n", "jlcpcb/cpl.csv": "Designator\n"},
}


def write_files(d: Path, files: dict) -> None:
    for rel, content in files.items():
        if content is None:
            continue
        f = d / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, list):
            with zipfile.ZipFile(f, "w") as z:
                for n in content:
                    z.writestr(n, "x")
        elif isinstance(content, bytes):
            f.write_bytes(content)
        else:
            f.write_text(content)


@pytest.mark.parametrize("case", list(CASES))
def test_jlcpcb_package_gives_the_results_of_before(tmp_path, case):
    """Recorded at e14dce4, before the Gerber and BOM/CPL part became shared helpers."""
    golden = json.loads((REPO / "tests/fixtures/jlcpcb_package_golden.json").read_text())["results"]
    write_files(tmp_path, {**BASE, **CASES[case]})
    for ext in (1, 15):
        ctx = C.Context(root=tmp_path, build=tmp_path / "build")
        res = C.run_check(ctx, "jlcpcb_package", {"dir": "jlcpcb", "max_extended": ext})
        assert [[r.ok, r.name, r.detail] for r in res] == golden[f"{case}/{ext}"]


OLD_RELEASE = [{"check": "nonempty", "paths": ["jlcpcb/order_settings.md", "jlcpcb/cost_estimate.md"]},
               {"check": "jlcpcb_package", "dir": "jlcpcb", "max_extended": 15, "inner_layers": "auto"}]


def formatted(p: Project, checks: list[dict]) -> list[dict]:
    """Check entries with the path placeholders filled in, as the checks see them."""
    ctx = C.Context(root=p.root, build=p.build, paths=p.paths)

    def f(v):
        return ctx.fmt(v) if isinstance(v, str) else [f(x) for x in v] if isinstance(v, list) else v
    return [{k: f(v) for k, v in c.items()} for c in checks]


def init(tmp_path, *args, design: dict | None = None, name="dev") -> Path:
    root = tmp_path / name
    assert main(["init", str(root), *args]) == 0
    cfg = root / "agentic-pcb.yaml"
    raw = yaml.safe_load(cfg.read_text())
    raw["design"]["cost"] = {"units": 5, "target": 20, "hard_limit": 30, "currency": "CHF"}
    for k, v in (design or {}).items():
        raw["design"][k] = v
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False))
    return cfg


@pytest.mark.parametrize("fab_block", [None, {"house": "jlcpcb", "assembly": "house"}])
def test_a_jlcpcb_project_keeps_every_gate_of_before(tmp_path, fab_block):
    cfg = init(tmp_path, design={"fab": fab_block} if fab_block else {})
    raw = yaml.safe_load(cfg.read_text())
    if fab_block is None:                         # a project file written before `fab:` existed
        del raw["design"]["fab"], raw["design"]["parts"]
        cfg.write_text(yaml.safe_dump(raw, sort_keys=False))
    p = Project.load(config=cfg)
    assert (p.fab["house"], p.fab["assembly"], p.fab["source"], p.fab["dir"]) == ("jlcpcb", "house", "jlcpcb", "jlcpcb")
    new = formatted(p, p.gate_checks("release"))
    for old in OLD_RELEASE:                       # every check of before, with the same parameters
        assert old in new
    assert [c["check"] for c in new] == ["nonempty", "jlcpcb_package", "package_agrees"]
    assert formatted(p, p.gate_checks("jlcpcb")) == new            # the old name still names the phase
    # the board rules of the pcb phase are unchanged but for the wording of the reason
    stack = [c for c in p.gate_checks("pcb") if c["check"] == "board_stackup"][0]
    assert {k: v for k, v in stack.items() if k != "top_side_reason"} == {
        "check": "board_stackup", "gnd_plane_layer": "In1.Cu", "gnd_plane_min_layers": 4, "split_plane_layer": None,
        "top_side_only": True, "copper_layers": [2, 4], "max_outline_mm": [100, 100]}


def test_the_reference_profile_keeps_its_gates_exactly(tmp_path):
    """mixed-signal-audio reproduces the bass-interface run: same release gate, JLCPCB only."""
    root = tmp_path / "audio"
    assert main(["init", str(root), "--profile", "mixed-signal-audio"]) == 0
    p = Project.load(config=root / "agentic-pcb.yaml")
    assert p.gate_checks("release") == [
        {"check": "nonempty", "paths": ["jlcpcb/order_settings.md", "jlcpcb/cost_estimate.md"]},
        {"check": "jlcpcb_package", "dir": "jlcpcb", "max_extended": 15}]
    cfg = root / "agentic-pcb.yaml"
    cfg.write_text(cfg.read_text() + "design:\n  fab: {house: pcbway}\n")
    with pytest.raises(ValueError, match="supports design.fab.house jlcpcb only"):
        Project.load(config=cfg)


# ------------------------------------------------------------------ the house and the assembly mode select the gates

@pytest.mark.parametrize("house,assembly,checks,folder", [
    ("jlcpcb", "house", ["nonempty", "jlcpcb_package", "package_agrees"], "jlcpcb"),
    ("jlcpcb", "hand", ["nonempty", "fab_package", "package_agrees"], "jlcpcb"),
    ("jlcpcb", "none", ["nonempty", "fab_package", "package_agrees"], "jlcpcb"),
    ("pcbway", "house", ["nonempty", "fab_package", "package_agrees"], "pcbway"),
    ("aisler", "hand", ["nonempty", "fab_package", "package_agrees"], "aisler"),
    ("eurocircuits", "none", ["nonempty", "fab_package", "package_agrees"], "eurocircuits"),
    ("generic", "house", ["nonempty", "fab_package", "package_agrees"], "fab"),
])
def test_each_house_selects_its_gates(tmp_path, house, assembly, checks, folder):
    cfg = init(tmp_path, design={"fab": {"house": house, "assembly": assembly}})
    p = Project.load(config=cfg)
    got = formatted(p, p.gate_checks("release"))
    assert [c["check"] for c in got] == checks
    assert got[0]["paths"] == [f"{folder}/order_settings.md", f"{folder}/cost_estimate.md"]
    assert all(c.get("dir", folder) == folder for c in got)
    pkg = [c for c in got if c["check"] in ("fab_package", "package_agrees")]
    assert all(c["assembly"] == assembly for c in pkg)
    agrees = [c for c in got if c["check"] == "package_agrees"][0]
    assert agrees["copper_layers"] == [2, 4] and agrees["max_outline_mm"] == [100, 100]
    assert [label for label, _ in fab.package_files(p.fab)] == (
        ["Gerbers"] + (["BOM"] if assembly != "none" else []) + (["CPL"] if assembly == "house" else [])
        + (["stock check"] if (house, assembly) == ("jlcpcb", "house") else []))


def test_unknown_house_assembly_or_source_is_refused(tmp_path):
    for block, word in (({"fab": {"house": "jlcpbc"}}, "house"), ({"fab": {"assembly": "robot"}}, "assembly"),
                        ({"parts": {"source": "ebay"}}, "source")):
        cfg = init(tmp_path, design=block, name=word)
        with pytest.raises(ValueError, match=f"design.(fab|parts).{word}"):
            Project.load(config=cfg)


def test_parts_source_default_and_prompt(tmp_path):
    p = Project.load(config=init(tmp_path, design={"fab": {"house": "pcbway", "assembly": "hand"}, "parts": {}}))
    assert p.fab["source"] == "any"                 # another house: no catalogue assumed
    text = launcher.work_prompt(p, "release", "release")
    assert "Board house: **PCBWay**; assembly: **hand**" in text and "`pcbway/`" in text
    assert "on the house's own website" in text and "Do not assume that JLCPCB's rules" in text
    assert "supplier's own product page" in text and "Never invent stock or prices" in text
    assert "stock_check.csv" not in text
    q = Project.load(config=init(tmp_path, design={"parts": {"source": "lcsc"}}, name="j"))
    t2 = launcher.review_prompt(q, "release")
    assert "local JLCPCB/LCSC catalogue" in t2 and "at most 15 Extended part types" in t2
    assert "Manufacturing and parts" in (q.root / "AGENTS.md").read_text()


# ------------------------------------------------------------------ a package compared with its board and schematic

BOARD = """(kicad_pcb (version 20241229) (generator "test")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (25 "Edge.Cuts" user))
  (gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts"))
  (via (at 5 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu"))
  (footprint "R:R_0402" (layer "F.Cu") (at 10 10) (property "Reference" "R1") (attr smd)
    (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu")))
  (footprint "C:C_0402" (layer "{c1_layer}") (at 12 10 90) (property "Reference" "C1") (attr smd)
    (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu")))
  (footprint "Conn:J" (layer "F.Cu") (at 20 10) (property "Reference" "J1")
    (attr through_hole exclude_from_pos_files exclude_from_bom)
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu"))
    (pad "2" thru_hole circle (at 2.54 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu")))
  (footprint "MountingHole:H" (layer "F.Cu") (at 3 17) (property "Reference" "H1") (attr exclude_from_pos_files exclude_from_bom)
    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu")))
)
"""
HEAD = "%TF.FileFunction,{f}*%\n%FSLAX46Y46*%\n%MOMM*%\n"
EDGE = HEAD.format(f="Profile,NP") + "%ADD10C,0.1*%\nD10*\nX0Y0D02*\nX{w}000000Y0D01*\nX{w}000000Y-20000000D01*\n" \
                                     "X0Y-20000000D01*\nX0Y0D01*\nM02*\n"
PTH = "M48\nMETRIC\nT1C0.3\nT2C1.0\n%\nG90\nG05\nT1\nX5.0Y-5.0\nT2\nX20.0Y-10.0\nX22.54Y-10.0\nM30\n"
NPTH = "M48\nMETRIC\nT1C3.2\n%\nG90\nG05\nT1\nX3.0Y-17.0\nM30\n"


def gerbers(w=30, copper=("L1,Top", "L2,Bot")) -> bytes:
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, f in enumerate(copper):
            z.writestr(f"b-{i}_Cu.gbr", HEAD.format(f=f"Copper,{f}") + "M02*\n")
        z.writestr("b-Edge_Cuts.gm1", EDGE.format(w=w))
        z.writestr("b-PTH.drl", PTH)
        z.writestr("b-NPTH.drl", NPTH)
    return buf.getvalue()


def package_project(tmp_path, house="pcbway", assembly="house", c1_layer="F.Cu"):
    from schgen import Sheet
    cfg = init(tmp_path, design={"fab": {"house": house, "assembly": assembly},
                                 "board": {"copper_layers": 2, "max_outline_mm": [40, 25]}})
    root = cfg.parent
    (root / "hardware").mkdir()
    (root / "hardware/board.kicad_pcb").write_text(BOARD.replace("{c1_layer}", c1_layer))
    s = Sheet()
    for i, ref in enumerate(("R1", "C1", "J1")):
        s.symbol("test:ASYM", ref, 50 + 30 * i, 50)
    s.items[-1] = s.items[-1].replace("(in_bom yes)", "(in_bom no)")          # J1: fitted by hand, not in the BOM
    s.write(root / "hardware/board.kicad_sch")
    d = fab.settings({"fab": {"house": house}})["dir"]
    write_files(root, {f"{d}/gerbers.zip": gerbers(), f"{d}/order_settings.md": "settings " * 40,
                       f"{d}/cost_estimate.md": "cost " * 60,
                       f"{d}/bom.csv": "Comment,Designator,Footprint,LCSC\n10k,R1,R_0402,C25744\n100n,C1,C_0402,C1525\n",
                       f"{d}/cpl.csv": "Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,-10,Top,0\nC1,12,-10,Top,90\n",
                       f"{d}/stock_check.csv": "LCSC,stock,qty_needed,library_type\nC25744,1000,10,Basic\n"
                                               "C1525,1000,10,Basic\n"})
    return Engine(Project.load(config=cfg)), root / d


def failed(res):
    return [r.name for r in res if not r.ok]


def test_board_facts_and_gerber_extent():
    tree_board = BOARD.replace("{c1_layer}", "F.Cu")
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "b.kicad_pcb"
        f.write_text(tree_board)
        b = board_facts(f)
    assert b["copper"] == ["F.Cu", "B.Cu"] and b["outline"] == (30, 20) and b["holes"] == 4
    assert b["parts"]["J1"][1] >= {"exclude_from_bom", "through_hole"} and b["parts"]["R1"][0] == "F.Cu"
    # a 10 x 6 mm outline with 1 mm rounded corners, drawn with G03 arcs (inch units, 2.5 format)
    arcs = ("%FSLAX25Y25*%\n%MOIN*%\nG75*\nG01*\nX3937Y0D02*\nX35433Y0D01*\nG03X39370Y3937I0J3937D01*\nG01*\n"
            "X39370Y19685D01*\nG03X35433Y23622I-3937J0D01*\nG01*\nX3937Y23622D01*\nG03X0Y19685I0J-3937D01*\nG01*\n"
            "X0Y3937D01*\nG03X3937Y0I3937J0D01*\nM02*\n")
    w, h = gerber_extent(arcs)
    assert abs(w - 10.0) < 0.01 and abs(h - 6.0) < 0.01


@pytest.mark.parametrize("assembly", ["house", "hand", "none"])
def test_assembly_modes(tmp_path, kicad, assembly):
    e, d = package_project(tmp_path, assembly=assembly)
    ok, res = e.run_checks("release")
    assert ok, failed(res)
    names = [r.name for r in res]
    assert "Gerber outline matches the board outline" in names and "drill files have the board's 4 holes" in names
    has_bom = any(n.startswith("every part in the BOM is on the board") for n in names)
    assert has_bom == (assembly != "none")
    assert any("CPL" in n for n in names) == (assembly == "house")
    # what each mode does not need may be missing
    if assembly != "house":
        (d / "cpl.csv").unlink()
    if assembly == "none":
        (d / "bom.csv").unlink()
    ok, res = e.run_checks("release")
    assert ok, failed(res)
    if assembly == "house":                       # ... and what it needs may not
        (d / "cpl.csv").unlink()
        ok, res = e.run_checks("release")
        assert "pcbway/cpl.csv exists" in failed(res)


def test_a_package_that_does_not_match_the_board_fails(tmp_path, kicad):
    e, d = package_project(tmp_path, assembly="hand")
    pcb = e.p.root / "hardware/board.kicad_pcb"
    good = pcb.read_text()
    # a part left out of a hand-assembly BOM fails; with house assembly it is a warning (fitted by hand)
    (d / "bom.csv").write_text("Comment,Designator\n10k,R1\n")
    assert "BOM lists every part that the board puts in the BOM" in failed(e.run_checks("release")[1])
    e2, d2 = package_project(tmp_path / "house", assembly="house")
    (d2 / "bom.csv").write_text("Comment,Designator,LCSC\n10k,R1,C25744\n")
    (d2 / "cpl.csv").write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,10,-10,Top,0\n")
    ok, res = e2.run_checks("release")
    assert ok and any(r.warning and "not in the house's BOM" in r.name and "C1" in r.detail for r in res)
    # a part in the BOM that is not on the board, or is excluded from the BOM there
    (d / "bom.csv").write_text("Comment,Designator\n10k,R1\n100n,C1\nconn,J1\nx,R9\n")
    bad = failed(e.run_checks("release")[1])
    assert "every part in the BOM is on the board, and not DNP or excluded from the BOM there" in bad
    assert "every part in the BOM is in the schematic, and not DNP or excluded from the BOM there" in bad
    (d / "bom.csv").write_text("Comment,Designator\n10k,R1\n100n,C1\n")
    # stale Gerbers: the board grew, got a via more, or the outline in the Gerbers is too large for design.board
    pcb.write_text(good.replace("(end 30 20)", "(end 32 20)"))
    assert "Gerber outline matches the board outline" in failed(e.run_checks("release")[1])
    pcb.write_text(good.replace("(via (at 5 5)", "(via (at 6 6) (size 0.6) (drill 0.3) (layers \"F.Cu\" \"B.Cu\"))\n"
                                "  (via (at 5 5)"))
    assert "drill files have the board's 5 holes" in failed(e.run_checks("release")[1])
    pcb.write_text(good)
    (d / "gerbers.zip").write_bytes(gerbers(w=45))
    bad = failed(e.run_checks("release")[1])
    assert "Gerber outline <= 40 x 25 mm (design.board)" in bad and "Gerber outline matches the board outline" in bad
    (d / "gerbers.zip").write_bytes(gerbers(copper=("L1,Top", "L2,Inr", "L3,Inr", "L4,Bot")))
    bad = failed(e.run_checks("release")[1])
    assert "Gerbers have the board's 2 copper layers" in bad and "Gerber copper layers: one of 2 (design.board)" in bad
    # the CPL names the wrong side
    e3, d3 = package_project(tmp_path / "side", assembly="house", c1_layer="B.Cu")
    assert "every part in the CPL is on the board, on the side the CPL names" in failed(e3.run_checks("release")[1])


def test_a_jlcpcb_package_is_compared_with_the_board_too(tmp_path, kicad):
    e, d = package_project(tmp_path, house="jlcpcb", assembly="house")
    ok, res = e.run_checks("release")
    assert ok, failed(res)
    assert [r.check for r in res if r.check in ("jlcpcb_package", "package_agrees")][0] == "jlcpcb_package"
    (d / "stock_check.csv").write_text("LCSC,stock,qty_needed,library_type\nC25744,1000,10,Basic\n")
    assert "stock check covers every LCSC part" in failed(e.run_checks("release")[1])


# ------------------------------------------------------------------ scope

GENERAL = ["architecture", "schematic", "pcb", "firmware", "release", "docs", "final"]


@pytest.mark.parametrize("value,phases,final_deps", [
    ("schematic", ["architecture", "schematic", "final"], ["schematic"]),
    ("pcb", ["architecture", "schematic", "pcb", "final"], ["pcb", "schematic"]),
    ("release", ["architecture", "schematic", "pcb", "release", "final"], ["release", "schematic"]),
    ("full", GENERAL, ["docs"]),
    ({"level": "pcb", "firmware": True}, ["architecture", "schematic", "pcb", "firmware", "final"], ["pcb", "firmware"]),
    ({"level": "full", "firmware": False, "docs": False}, ["architecture", "schematic", "pcb", "release", "final"],
     ["release", "schematic"]),
])
def test_scope_levels_and_switches(tmp_path, value, phases, final_deps):
    cfg = init(tmp_path)
    cfg.write_text(cfg.read_text() + "\n" + yaml.safe_dump({"scope": value}))
    p = Project.load(config=cfg)
    assert list(p.phases) == phases and p.out_of_scope == [n for n in GENERAL if n not in phases]
    assert p.phases["final"]["deps"] == final_deps
    assert p.phases["final"]["include"] == [n for n in phases if n != "final"]
    for gone in p.out_of_scope:
        with pytest.raises(KeyError, match="outside the scope"):
            p.gate_checks(gone)
    e = Engine(p)
    assert set(e.state.data["phases"]) == set(phases)             # not "pending": not there at all
    assert e.state.ready(p.phases) == ["architecture"]


def test_a_smaller_scope_needs_only_its_own_limits(tmp_path):
    root = tmp_path / "s"
    assert main(["init", str(root), "--scope", "schematic"]) == 0
    p = Project.load(config=root / "agentic-pcb.yaml")
    assert p.missing_parameters() == []                         # the cost limits belong to the docs phase
    assert scope.label(p.scope) == "schematic" and "scope: schematic" in (root / "agentic-pcb.yaml").read_text()
    assert main(["init", str(tmp_path / "w"), "--without", "firmware,docs", "--with", "release"]) == 0
    q = Project.load(config=tmp_path / "w/agentic-pcb.yaml")
    assert q.out_of_scope == ["firmware", "docs"]
    assert main(["init", str(tmp_path / "x"), "--scope", "pcb", "--with", "nonsense"]) == 2
    with pytest.raises(ValueError, match="scope level 'tiny'"):
        scope.parse("tiny")


SCOPED = """
phases:
  architecture: {agent: architect, deps: [], checks: [{check: nonempty, paths: [docs/arch.md], min_bytes: 10}]}
  schematic: {agent: schematic, deps: [architecture], checks: [{check: exists, paths: [hw/board.sch]}]}
  pcb: {agent: layout, deps: [schematic], checks: [{check: exists, paths: [hw/board.pcb]}]}
  firmware: {agent: firmware, deps: [schematic], checks: [{check: exists, paths: [fw/NOT_NEEDED.md]}]}
  release:
    agent: release
    aliases: [jlcpcb]
    deps: [pcb]
    checks: [{check: exists, paths: [jlcpcb/gerbers.zip]}]
  docs: {agent: docs, deps: [release, firmware], checks: [{check: nonempty, paths: [docs/cost_summary.json], min_bytes: 10}]}
  final: {agent: reviewer, deps: [docs], include: [architecture, schematic, pcb, firmware, release, docs]}
"""
RECORDED = {"architecture": {"docs/arch.md": "architecture of the test design\n"},
            "schematic": {"hw/board.sch": "(sch)\n"}, "pcb": {"hw/board.pcb": "(pcb)\n"},
            "firmware": {"fw/NOT_NEEDED.md": "none\n"}, "jlcpcb": {"jlcpcb/gerbers.zip": "zip\n"},
            "docs": {"docs/cost_summary.json": json.dumps({"units": 5, "total_chf": 30, "per_unit_chf": 6})}}


def replay_project(tmp_path, extra="", inject=()):
    src = tmp_path / "recorded"
    for files in RECORDED.values():
        write_files(src, files)
    v = {"name": "replay-test", "require_toolchain_gate": False, "git_snapshots": False, "max_attempts": 3,
         "roles": {"default": {"agent": "replay"}},
         "replay": {"source": str(src), "inject": list(inject), "synthetic_usd_per_session": 0.5,
                    # the manifest and the injected failure use the phase's old name
                    "manifest": {"name": "test", "phases": {p: {"copy": list(f)} for p, f in RECORDED.items()}}}}
    cfg = make_project(tmp_path, SCOPED, yaml.safe_dump(v), extra)
    prof = tmp_path / "profile/profile.yaml"
    prof.write_text(prof.read_text() + "scope_levels: {schematic: [architecture, schematic], pcb: [pcb], "
                                       "release: [release]}\nscope_always: [final]\n")
    (cfg.parent / "SPEC.md").write_text("# SPEC: Scoped test (prototype v1)\n\n## 1. Purpose\n\n1. A small board.\n")
    return cfg


def test_a_scoped_run_is_complete_when_its_scope_is_done(tmp_path, capsys):
    cfg = replay_project(tmp_path, "scope: pcb\n")
    e = Engine(Project.load(config=cfg))
    res = driver.Driver(e, execute=True, out=lambda *_: None).run()
    assert res["status"] == "complete" and set(res["phases"]) == {"architecture", "schematic", "pcb", "final"}
    assert not (cfg.parent / "jlcpcb").exists() and not (cfg.parent / "fw").exists()   # nothing outside the scope ran
    assert any(ev["type"] == "run_complete" for ev in e.rec.events())
    s = e.summary()
    assert s["completed"] and s["scope"] == "pcb" and s["outside_scope"] == ["firmware", "release", "docs"]
    assert main(["--config", str(cfg), "status"]) == 0                  # exit 0: everything of the scope is done
    out = capsys.readouterr().out
    assert "scope pcb (not part of this project: firmware, release, docs)" in out and "docs" not in out.split("\n", 2)[2]
    # the gallery: "layout done", 4 of 4 phases, no manufacturing cost expected
    entry = snapshot_run(None, None, project=Project.load(config=cfg))
    st = entry["status"]
    assert (st["stage"], st["phases_done"], st["phases_total"], st["complete"]) == ("layout done", 4, 4, True)
    assert [s["name"] for s in st["ladder"]["steps"]] == ["in progress", "layout done", "ordered", "built", "measured"]
    assert entry["spec"]["scope"] == {"level": "pcb", "switches": {}} and entry["cost_card"]["design"]["label"] == \
        "design, API cost"
    assert main(["--config", str(cfg), "costs"]) == 0
    card = capsys.readouterr().out
    assert "Status: layout done  (4 of 4 phases done; scope: pcb)" in card and "not in the scope of this project" in card
    # --only limits one invocation; it cannot name a phase outside the scope
    with pytest.raises(KeyError, match="outside the scope"):
        driver.Driver(e, only=["docs"])
    assert driver.Driver(e, only=["schematic"]).targets() == ["schematic"]


def test_the_ladder_of_a_scope():
    ph = lambda **s: [{"name": n, "status": v} for n, v in s.items()]  # noqa: E731
    lad = costs.ladder(ph(architecture="done", schematic="done", final="done"), None, {}, {"level": "schematic"})
    assert lad["step"] == "schematic done" and [s["name"] for s in lad["steps"]] == ["in progress", "schematic done"]
    lad = costs.ladder(ph(architecture="done", schematic="active", final="pending"), None, {}, {"level": "schematic"})
    assert lad["step"] == "in progress"
    # scope release ends with the order package: the full ladder, the release phase under either name
    full = {"files": {"Gerbers": True, "BOM": True}, "complete": True, "stock_snapshot": None}
    for name in ("release", "jlcpcb"):
        lad = costs.ladder(ph(architecture="done", schematic="done", pcb="done", **{name: "done"}, final="done"),
                           full, {}, {"level": "release"})
        assert lad["step"] == "production-ready"
        assert lad["steps"][2]["rule"] == f"phases {name} and final passed; Gerbers and BOM are in the order package"
    assert costs.rank("schematic done") == costs.rank("designed") == 1


# ------------------------------------------------------------------ old phase names keep working

def test_a_run_that_began_before_the_rename_keeps_its_phase_name(tmp_path):
    cfg = init(tmp_path)
    state = cfg.parent / ".agentic-pcb/state.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"run": {"id": "r1", "toolchain_ok": True}, "phases": {
        n: {"status": "done", "attempts": 1} for n in ["architecture", "schematic", "pcb", "firmware", "jlcpcb", "docs",
                                                        "final"]}}))
    p = Project.load(config=cfg)
    assert list(p.phases) == ["architecture", "schematic", "pcb", "firmware", "jlcpcb", "docs", "final"]
    assert p.phases["docs"]["deps"] == ["jlcpcb", "firmware"] and "jlcpcb" in p.phases["final"]["include"]
    assert p.resolve_phase("release") == "jlcpcb" and p.phase_key("release") == "jlcpcb"
    assert formatted(p, p.gate_checks("release"))[:2] == OLD_RELEASE
    e = Engine(p)
    assert e.state.all_done() and e.summary()["completed"] and e.review_path("release").name == "jlcpcb.md"
    assert main(["--config", str(cfg), "status"]) == 0
    # a new project uses the new name and accepts the old one
    fresh = Project.load(config=init(tmp_path, name="new"))
    assert "release" in fresh.phases and "jlcpcb" not in fresh.phases and fresh.phase_key("jlcpcb") == "release"


def test_phase_names_pin_an_old_name(tmp_path):
    cfg = init(tmp_path)
    cfg.write_text(cfg.read_text() + "phase_names: {release: jlcpcb}\n")
    assert "jlcpcb" in Project.load(config=cfg).phases
    cfg.write_text(cfg.read_text().replace("phase_names: {release: jlcpcb}", "phase_names: {release: fab}"))
    with pytest.raises(ValueError, match="not an old name of phase 'release'"):
        Project.load(config=cfg)
    # the reference variant keeps the name of the bass-interface run, and the reference fixture's extra phase
    # that includes the phase by that name still loads
    ref = (REPO / "tests/fixtures/bass-interface/agentic-pcb.yaml").read_text()
    (tmp_path / "ref").mkdir()
    (tmp_path / "ref/agentic-pcb.yaml").write_text(ref.replace("$AGENTIC_PCB_REFERENCE", str(tmp_path / "ref"))
                                                   .replace("../../../build/regression/", str(tmp_path / "ref/b/")))
    p = Project.load(config=tmp_path / "ref/agentic-pcb.yaml")
    assert "jlcpcb" in p.phases and "release" not in p.phases and p.phases["pcb_fix"]["include"] == ["pcb", "jlcpcb"]
    assert p.gate_checks("release") == p.gate_checks("jlcpcb")


def test_the_replay_takes_old_phase_names_in_its_manifest_and_injections(tmp_path):
    cfg = replay_project(tmp_path, inject=[{"phase": "jlcpcb", "attempt": 1, "review": "FAIL"}])
    e = Engine(Project.load(config=cfg))
    assert "release" in e.p.phases
    res = driver.Driver(e, execute=True, until="release", out=lambda *_: None).run()
    assert res["status"] == "target-reached"
    assert (cfg.parent / "jlcpcb/gerbers.zip").is_file()                 # copied for the phase by its old name
    assert e.state.data["phases"]["release"]["attempts"] == 2              # the injected review failure
