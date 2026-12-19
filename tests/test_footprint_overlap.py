"""footprint_overlap gate: KiCad's courtyard rules forced to error on a copy of the project.

Uses the public bass-interface board if it is on this machine (it has no overlaps); a copy with one footprint
moved onto another and the rule switched off in the project file must fail."""
import json
import re
import shutil
from pathlib import Path

import pytest

from agentic_pcb.checks import drc as D

BOARD = Path.home() / "bass-interface-public" / "hardware" / "bass-interface.kicad_pcb"
pytestmark = pytest.mark.skipif(not BOARD.is_file() or not shutil.which("kicad-cli"),
                                reason="needs the public bass-interface board and kicad-cli")


class Ctx:
    def __init__(self, root):
        self.root, self.results = Path(root), []

    def path(self, rel):
        return self.root / BOARD.name

    def fmt(self, x):
        return x

    def out(self, *parts):
        q = self.root / "out" / "/".join(parts)
        q.parent.mkdir(parents=True, exist_ok=True)
        return q

    def fail(self, name, detail=""):
        self.results.append((False, name, detail))

    def check(self, cond, name, detail=""):
        self.results.append((bool(cond), name, detail))
        return cond


def _copy(tmp_path):
    for ext in (".kicad_pcb", ".kicad_pro"):
        shutil.copy2(BOARD.with_suffix(ext), tmp_path / BOARD.with_suffix(ext).name)
    return tmp_path / BOARD.name


def test_real_board_passes(tmp_path):
    _copy(tmp_path)
    c = Ctx(tmp_path)
    D.footprint_overlap(c, pcb="x")
    assert c.results and c.results[0][0], c.results


def test_overlap_fails_even_with_the_rule_switched_off(tmp_path):
    pcb = _copy(tmp_path)
    t = pcb.read_text()
    starts = [m.start() for m in re.finditer(r"\n\t\(footprint ", t)]
    at = re.compile(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)")
    a, b = at.search(t, starts[0]), at.search(t, starts[1])
    pcb.write_text(t[:b.start()] + f"\n\t\t(at {a.group(1)} {a.group(2)}" + t[b.end():])
    pro = pcb.with_suffix(".kicad_pro")
    data = json.loads(pro.read_text())
    data.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rule_severities", {})[
        "courtyards_overlap"] = "ignore"
    pro.write_text(json.dumps(data))
    c = Ctx(tmp_path)
    D.footprint_overlap(c, pcb="x")
    ok, _, detail = c.results[0]
    assert not ok and "courtyards_overlap" in detail and "checked as errors anyway" in detail
