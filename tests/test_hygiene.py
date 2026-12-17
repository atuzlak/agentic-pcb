from pathlib import Path

from schgen import Sheet
from agentic_pcb import checks as C


def run(root: Path, **params):
    ctx = C.Context(root=root, build=root / "build", paths={"schematic": "hardware/board.kicad_sch"})
    C.run_check(ctx, "project_hygiene", params)
    return {r.name.replace("WARNING: ", ""): (r.ok, r.warning) for r in ctx.results}


def test_hygiene_flags_generator_note_backups_and_missing_fields(tmp_path):
    hw = tmp_path / "hardware"
    hw.mkdir()
    sh = Sheet()
    sh.symbol("test:ASYM", "U1", 50.8, 50.8, fields={"MPN": "X1"})
    sh.symbol("test:ASYM", "U2", 101.6, 50.8)                       # no MPN, no footprint
    sh.text("Generated from gen/design.py - edit there", 30.48, 30.48)
    sh.write(hw / "board.kicad_sch")
    (hw / "board.kicad_sch-bak").write_text("old")
    (tmp_path / "notes.txt").write_text("stray")
    r = run(tmp_path, required=["hardware/board.kicad_sch", "SPEC.md"], bom_fields=["MPN"])
    assert r["hygiene: required project files present"] == (False, False)            # SPEC.md missing
    assert r["hygiene: no editor, backup or cache files in the project"][0] is False
    assert r["hygiene: BOM fields complete on every fitted part"][0] is False
    assert r["hygiene: every board part has a footprint from a known library"][0] is False
    assert r["hygiene: no stray files or folders in the project root"] == (True, True)  # a warning
    gen = r["hygiene: the KiCad files are the source (no note sends editors to a generator script)"]
    assert gen == (True, True)
    assert (tmp_path / "build" / "hygiene" / "report.md").is_file()
