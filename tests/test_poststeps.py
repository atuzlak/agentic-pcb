"""Steps between a work session and the gate (driver.post_work): the redraw step.

The engine is used only through its command. Two tests replace the command by a stand-in that writes the
files the command writes (no KiCad needed); one runs the real command on a small label-only schematic
made up for the test (synthetic) and lets the netlist and ERC gates judge the result.
"""
import json
import subprocess

import pytest
import yaml

import schgen
from conftest import make_project
from agentic_pcb import driver, poststeps
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

PHASES = """
phases:
  schematic:
    agent: schematic
    deps: []
    checks:
      - {check: exists, paths: [hw/soup.kicad_sch]}
%s
"""
GATES = """      - {check: netlist_equivalence, reference: reference/netlist.xml}
      - {check: erc_baseline, reference: reference/erc.json}
"""
MINIMAL = '(kicad_sch (version 20250114) (generator "test") (uuid "11111111-1111-1111-1111-111111111111") (paper "A4"))\n'


def soup(path):
    """Five parts, every pin on a label or a power symbol, nothing wired (synthetic)."""
    s = schgen.Sheet(paper="A4", title="soup")
    nets = {"U1": ("IN", "N1", None), "U2": ("N1", "N2", None), "U3": ("N2", "OUT", "N3"),
            "U4": ("N3", "IN", None), "U5": ("OUT", None, None)}
    for i, (ref, (a, b, c)) in enumerate(nets.items()):
        x, y = 50.8 + 40.64 * (i % 3), 50.8 + 50.8 * (i // 3)
        s.symbol("test:ASYM", ref, x, y, fields={"MPN": "M" + ref})
        for name, px, py, ang in ((a, x - 5.08, y - 2.54, 180), (b, x + 5.08, y + 1.27, 0)):
            if name:
                s.label(name, px, py, ang)
            else:
                s.no_connect(px, py)
        if c:
            s.label(c, x, y + 6.35, 270)
        else:
            s.symbol("power:GND", f"#PWR0{i}", x, y + 6.35, value="GND", units_pins=("1",))
    s.write(path)


def project(tmp_path, step, gates="", write=None, max_attempts=2):
    src = tmp_path / "recorded" / "hw" / "soup.kicad_sch"
    src.parent.mkdir(parents=True)
    (write or (lambda f: f.write_text(MINIMAL)))(src)
    v = {"name": "poststep-test", "require_toolchain_gate": False, "git_snapshots": False, "max_attempts": max_attempts,
         "roles": {"default": {"agent": "replay"}},
         "replay": {"source": str(tmp_path / "recorded"),
                    "manifest": {"name": "synthetic", "phases": {"schematic": {"copy": ["hw/soup.kicad_sch"]}}}},
         "driver": {"post_work": {"schematic": [step]}}}
    cfg = make_project(tmp_path, PHASES % gates, yaml.safe_dump(v), extra="paths:\n  schematic: hw/soup.kicad_sch\n")
    return cfg, src


def run(cfg):
    lines = []
    e = Engine(Project.load(config=cfg))
    res = driver.Driver(e, execute=True, out=lines.append).run()
    return e, res, "\n".join(lines)


def stand_in(monkeypatch, ok=True, score=(40.0, 70.0), report=True):
    """Replaces `agentic-pcb redraw` by a stand-in that writes what the command writes."""
    real = subprocess.run
    calls = []

    def fake(cmd, *a, **kw):
        if not (isinstance(cmd, list) and "redraw" in cmd and "agentic_pcb.cli" in cmd):
            return real(cmd, *a, **kw)
        calls.append(cmd)
        out = __import__("pathlib").Path(cmd[cmd.index("redraw") + 2])
        (out / ".redraw" / "source").mkdir(parents=True)
        (out / ".redraw" / "source" / "soup.netlist.xml").write_text("<export/>\n")
        (out / ".redraw" / "source" / "erc.json").write_text("{}\n")
        (out / "soup.kicad_sch").write_text(MINIMAL.replace("test", "redrawn"))
        (out / "soup.kicad_pro").write_text("{}\n")
        if report:
            (out / ".redraw" / "redraw_report.json").write_text(json.dumps(
                {"ok": ok, "netlist": "equivalent: stand-in", "score": {"v0.2": list(score)}}))
        return subprocess.CompletedProcess(cmd, 0 if ok and report else 1, "stand-in\n", "")

    monkeypatch.setattr(poststeps.subprocess, "run", fake)
    return calls


def test_redraw_step_adopts_an_accepted_drawing(tmp_path, monkeypatch):
    cfg, src = project(tmp_path, {"step": "redraw"})
    calls = stand_in(monkeypatch)
    e, res, log = run(cfg)
    assert res["status"] == "complete", log
    root = cfg.parent
    assert len(calls) == 1 and "--no-render" in calls[0] and calls[0][-3].endswith("hw/soup.kicad_sch")
    assert '"redrawn"' in (root / "hw" / "soup.kicad_sch").read_text()              # the redrawn sheet is in place
    assert (root / "build/redraw/schematic-1/original/soup.kicad_sch").read_text() == src.read_text()
    assert not (root / "hw" / "soup.kicad_pro").exists()                             # no project file is invented
    assert (root / "reference/netlist.xml").is_file() and (root / "reference/erc.json").is_file()
    ev = [x for x in e.rec.events() if x["type"] == "post_step"]
    assert len(ev) == 1 and ev[0]["step"] == "redraw" and ev[0]["adopted"] is True and ev[0]["sheets"] == 1
    assert "step redraw: ok True, adopted True" in log


def test_redraw_step_keeps_the_session_drawing_and_tells_the_next_session(tmp_path, monkeypatch):
    # the engine rejects its own drawing; the gate asks for a file nobody writes, so the phase fails
    cfg, src = project(tmp_path, {"step": "redraw"}, gates="      - {check: exists, paths: [never.txt]}\n")
    stand_in(monkeypatch, ok=False)
    e, res, log = run(cfg)
    root = cfg.parent
    assert res["status"] == "blocked"
    assert (root / "hw" / "soup.kicad_sch").read_text() == src.read_text()           # untouched
    assert (root / "reference/netlist.xml").is_file()                                # the reference is still written
    ev = [x for x in e.rec.events() if x["type"] == "post_step"]
    assert len(ev) == 2 and not any(x["adopted"] for x in ev)
    findings = (root / "build/driver/schematic.findings.md").read_text()
    assert "automatic redraw of the schematic was not adopted" in findings and "never.txt" in findings


def test_redraw_step_rules(tmp_path, monkeypatch):
    cfg, src = project(tmp_path, {"step": "redraw"})
    e = Engine(Project.load(config=cfg))
    sch = cfg.parent / "hw" / "soup.kicad_sch"
    assert poststeps.run(e, "schematic", 1, {"step": "redraw"})["reason"] == "schematic hw/soup.kicad_sch not found"
    sch.parent.mkdir()
    sch.write_text(MINIMAL)
    stand_in(monkeypatch, score=(70.0, 40.0))                                        # the redraw scores lower
    r = poststeps.run(e, "schematic", 1, {"step": "redraw"})
    assert r["ok"] and not r["adopted"] and "scores lower" in r["reason"] and sch.read_text() == MINIMAL
    assert poststeps.run(e, "schematic", 2, {"step": "redraw", "adopt": "never"})["reason"] == "adopt: never"
    pro = sch.with_suffix(".kicad_pro")
    pro.write_text('{"net_settings": {}}\n')                                         # the session's project file
    r = poststeps.run(e, "schematic", 3, {"step": "redraw", "adopt": "always"})
    assert r["adopted"] is True and '"redrawn"' in sch.read_text()
    assert pro.read_text() == "{}\n" and "project_file" in r                         # the engine's copy, with its net classes
    assert (cfg.parent / "build/redraw/schematic-3/original/soup.kicad_pro").read_text() == '{"net_settings": {}}\n'
    sch.write_text(MINIMAL)
    stand_in(monkeypatch, report=False)                                              # the command fails early
    r = poststeps.run(e, "schematic", 4, {"step": "redraw"})
    assert not r["ok"] and "gave no report" in r["reason"] and sch.read_text() == MINIMAL
    try:
        poststeps.run(e, "schematic", 1, {"step": "nope"})
        raise AssertionError("unknown step accepted")
    except KeyError as ex:
        assert "unknown post-work step" in str(ex)


def test_redraw_step_with_the_engine_and_the_gates(kicad, tmp_path):
    """The real command on a label-only schematic: redrawn with wires, and the gates prove the same circuit."""
    cfg, src = project(tmp_path, {"step": "redraw"}, gates=GATES, write=soup, max_attempts=1)
    e, res, log = run(cfg)
    root = cfg.parent
    ev = [x for x in e.rec.events() if x["type"] == "post_step"]
    assert len(ev) == 1 and ev[0]["ok"], log + "\n" + (root / "build/redraw/schematic-1/redraw.log").read_text()
    assert ev[0]["accepted"] and ev[0]["adopted"], ev[0]
    assert res["status"] == "complete", log + "\n" + (root / "build/checks/schematic.txt").read_text()
    text = (root / "hw" / "soup.kicad_sch").read_text()
    assert text.count("(wire") >= 4 and src.read_text().count("(wire") == 0          # wired now, labels before
    checks = (root / "build/checks/schematic.txt").read_text()
    assert "PASS  netlist equivalent to the reference" in checks
    assert "PASS  ERC: no errors beyond the reference" in checks
    assert (root / "build/redraw/schematic-1/original/soup.kicad_sch").read_text() == src.read_text()


@pytest.mark.reference
def test_redraw_step_on_the_reference_design(reference, kicad, tmp_path):
    """Ten sheets: the step replaces the root and every sub-sheet, and the gates find the same circuit in
    the project afterwards. Needs a bass-interface checkout (AGENTIC_PCB_REFERENCE); it is only read."""
    import shutil
    phases = (PHASES % GATES).replace("hw/soup.kicad_sch", "hardware/bass-interface.kicad_sch")
    v = {"name": "poststep-reference", "require_toolchain_gate": False, "git_snapshots": False, "max_attempts": 1}
    cfg = make_project(tmp_path, phases, yaml.safe_dump(v),
                       extra="paths:\n  schematic: hardware/bass-interface.kicad_sch\n")
    root = cfg.parent
    shutil.copytree(reference / "hardware", root / "hardware",
                    ignore=shutil.ignore_patterns("*.3dshapes", "*-backups", "*.kicad_pcb", "*.kicad_prl", "*.zip"))
    before = {f.name: f.read_bytes() for f in (root / "hardware").glob("*.kicad_sch")}
    assert len(before) == 10
    e = Engine(Project.load(config=cfg))
    info = poststeps.run(e, "schematic", 1, {"step": "redraw"})
    assert info["ok"] and info["accepted"] and info["adopted"], info
    after = {f.name: f.read_bytes() for f in (root / "hardware").glob("*.kicad_sch")}
    assert set(after) == set(before) and all(after[n] != before[n] for n in before)     # every sheet redrawn
    kept = root / "build/redraw/schematic-1/original"
    assert {f.name: f.read_bytes() for f in kept.glob("*.kicad_sch")} == before          # the session's drawing is kept
    assert (kept / "bass-interface.kicad_pro").is_file() and "project_file" in info      # net classes of renamed nets
    ok, results = e.run_checks("schematic")
    assert ok, [f"{r.name}: {r.detail}" for r in results if not r.ok]
    names = [r.name for r in results]
    assert "netlist equivalent to the reference" in names and "ERC: no errors beyond the reference" in names
