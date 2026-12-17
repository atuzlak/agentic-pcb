"""Needs a bass-interface checkout (AGENTIC_PCB_REFERENCE). Reads only; outputs go to tmp_path."""
import pytest

from agentic_pcb.kicad import schematic as S
from agentic_pcb.readability import metrics as R

pytestmark = pytest.mark.reference


def test_reference_readability_baseline(reference):
    sch = S.load(reference / "hardware/bass-interface.kicad_sch")
    assert len(sch.sheets) == 10 and not sch.errors
    rep = R.analyse(sch, None)
    m = rep.metrics
    assert m["pins_wired_to_part"] == 0 and m["pins_label_only"] > 500      # label soup
    assert m["sheet_pins"] == 0 and m["cross_sheet_signals_global"] > 30     # interfaces hidden
    assert m["off_grid"] == 0 and m["wire_crossings"] == 0
    assert 30 < rep.score < 60
