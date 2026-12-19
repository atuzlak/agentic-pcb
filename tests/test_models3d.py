"""models_3d gate on a synthetic board."""
from agentic_pcb.checks.models3d import missing_models

BOARD = """(kicad_pcb (version 20250000)
 (footprint "Lib:Has" (property "Reference" "U1") (pad "1" smd rect) (model "${KIPRJMOD}/3d/has.STEP"))
 (footprint "Lib:Gone" (property "Reference" "J1") (pad "1" smd rect) (model "${KIPRJMOD}/3d/gone.step"))
 (footprint "Lib:None" (property "Reference" "R1") (pad "1" smd rect))
 (footprint "Lib:Hidden" (property "Reference" "R2") (pad "1" smd rect) (model "${KIPRJMOD}/3d/has.step" (hide yes)))
 (footprint "MountingHole:M3" (property "Reference" "H1") (pad "" np_thru_hole circle))
 (footprint "Lib:Logo" (property "Reference" "G1"))
)
"""


def test_missing_models(tmp_path):
    (tmp_path / "3d").mkdir()
    (tmp_path / "3d" / "has.step").write_text("ISO-10303-21;")     # .STEP in the board resolves to .step
    b = tmp_path / "b.kicad_pcb"
    b.write_text(BOARD)
    got = {r: why for r, _, why in missing_models(b)}
    assert set(got) == {"J1", "R1", "R2"}
    assert "not found" in got["J1"] and got["R1"] == got["R2"] == "no 3D model named"
