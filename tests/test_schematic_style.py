"""wire_width gate on synthetic project files."""
import json

from agentic_pcb.checks.schematic_style import wire_width


class Ctx:
    def __init__(self, p):
        self.p, self.results = p, []

    def path(self, rel):
        return self.p

    def fmt(self, x):
        return x

    def fail(self, n, d=""):
        self.results.append((False, n, d))

    def check(self, c, n, d=""):
        self.results.append((bool(c), n, d))


def run(tmp_path, cls):
    p = tmp_path / "b.kicad_pro"
    p.write_text(json.dumps({"net_settings": {"classes": cls}}))
    c = Ctx(p)
    wire_width(c, project="x")
    return c.results[0]


def test_wire_width(tmp_path):
    assert run(tmp_path, [{"name": "Default", "wire_width": 6, "bus_width": 12}])[0]
    ok, _, why = run(tmp_path, [{"name": "Default", "clearance": 0.2}])       # pilot-01 before the fix
    assert not ok and "wire_width = None" in why
    assert not run(tmp_path, [{"name": "Default", "wire_width": 0, "bus_width": 12}])[0]
