"""Silkscreen label/marking checks (synthetic board text) and reopening a done phase."""
import json

from agentic_pcb.checks import silkscreen as S
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine

from conftest import make_project

BOARD = """(kicad_pcb (version 20250000)
 (footprint "R_0603" (layer "F.Cu")
  (property "Reference" "R1" (at 0 0) (layer "F.SilkS") (effects (font (size 1 1))))
  (pad "1" smd rect) (pad "2" smd rect))
 (footprint "C_0603" (layer "F.Cu")
  (property "Reference" "C1" (at 0 0) (layer "F.SilkS") (hide yes) (effects (font (size 1 1))))
  (pad "1" smd rect) (pad "2" smd rect))
 (footprint "L_1210" (layer "F.Cu")
  (property "Reference" "L1" (at 0 0) (layer "F.Fab") (effects (font (size 1 1))))
  (pad "1" smd rect) (pad "2" smd rect))
 (footprint "D_0603" (layer "F.Cu")
  (property "Reference" "D1" (at 0 0) (layer "F.SilkS") (hide yes) (effects (font (size 1 1))))
  (fp_text user "${REFERENCE}" (at 0 0) (layer "F.SilkS") (effects (font (size 0.6 0.6))))
  (pad "1" smd rect) (pad "2" smd rect))
 (footprint "Logo" (layer "F.Cu")
  (property "Reference" "G1" (at 0 0) (layer "F.SilkS") (hide yes) (effects (font (size 1 1)))))
 (gr_text "made with Agentic-PCB" (at 1 1) (layer "F.SilkS") (effects (font (size 1 1))))
 (gr_text "hidden note" (at 1 1) (layer "F.Fab") (effects (font (size 1 1))))
)
"""


class Ctx:
    def __init__(self, board):
        self.board, self.results = board, []

    def path(self, rel):
        return self.board

    def fmt(self, x):
        return x

    def fail(self, name, detail=""):
        self.results.append((False, name, detail))

    def check(self, cond, name, detail=""):
        self.results.append((bool(cond), name, detail))
        return cond


def test_labels_and_marking(tmp_path):
    b = tmp_path / "b.kicad_pcb"
    b.write_text(BOARD)
    labels = {r: ok for r, ok, pads in S.footprint_labels(b) if pads}
    assert labels == {"R1": True, "C1": False, "L1": False, "D1": True}     # G1 has no pads: not counted
    c = Ctx(b)
    S.silkscreen_refs(c, pcb="x")
    assert not c.results[0][0] and "C1, L1" in c.results[0][2]
    S.board_marking(c, pcb="x")                                               # case-insensitive
    assert c.results[1][0]
    S.board_marking(c, pcb="x", text=["prototype v1"])
    assert not c.results[2][0] and "prototype v1" in c.results[2][2]


def test_reopen_resets_later_phases_and_writes_findings(tmp_path):
    cfg = make_project(tmp_path, "phases:\n  a: {deps: []}\n  b: {deps: [a]}\n  c: {deps: [b]}\n  d: {deps: [a]}\n")
    e = Engine(Project.load(config=cfg))
    ph = e.state.data["phases"]
    for p in ("a", "b", "c", "d"):
        ph[p].update(status="done", attempts=1, last_verdict="VERDICT: PASS")
    e.state.save()
    ok, msg = e.reopen("b", "Put every reference designator on the silkscreen.")
    assert ok and "back to pending: c" in msg
    ph = Engine(Project.load(config=cfg)).state.data["phases"]
    assert ph["b"]["status"] == "active" and ph["b"]["attempts"] == 1 and "last_verdict" not in ph["b"]
    assert Engine(Project.load(config=cfg)).attempt_limit("b") == 3                  # 2 + 1 for the change
    assert ph["c"]["status"] == "pending" and ph["a"]["status"] == "done" and ph["d"]["status"] == "done"
    f = e.p.build / "driver" / "b.findings.md"
    assert "reference designator" in f.read_text()
    assert not e.reopen("b", " ")[0] and not e.reopen("zz", "x")[0]
