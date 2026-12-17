"""Pin positions (rotation and mirror) checked against KiCad's own ERC: a no-connect flag is put
on every computed pin position; KiCad must find every pin flagged and no flag dangling."""
import json
import subprocess
from collections import Counter

from schgen import Sheet
from agentic_pcb.kicad import schematic as S

BAD = {"pin_not_connected", "no_connect_dangling", "unconnected_wire_endpoint"}


def _erc(path, out):
    subprocess.run(["kicad-cli", "sch", "erc", "--severity-all", "--format", "json", "-o", str(out), str(path)],
                   capture_output=True, text=True, timeout=120)
    d = json.loads(out.read_text())
    return Counter(v["type"] for s in d["sheets"] for v in s["violations"])


def _sheet():
    sh = Sheet()
    i = 0
    for rot in (0, 90, 180, 270):
        for mir in ("", "x", "y"):
            sh.symbol("test:ASYM", f"U{i + 1}", 30.48 + 25.4 * (i % 6), 50.8 + 38.1 * (i // 6), rot, mir)
            i += 1
    return sh


def test_pin_transform_matches_kicad(tmp_path, kicad):
    sh = _sheet()
    p = sh.write(tmp_path / "x.kicad_sch")
    for s in S.load(p).sheets[0].symbols:
        for num, name, x, y, _ in s.pins():
            sh.no_connect(x, y)
    sh.write(p)
    v = _erc(p, tmp_path / "erc.json")
    assert not (set(v) & BAD), v


def test_negative_control_wrong_mirror_is_detected(tmp_path, kicad):
    sh = _sheet()
    p = sh.write(tmp_path / "x.kicad_sch")
    for s in S.load(p).sheets[0].symbols:
        s.mirror = ""                         # deliberately wrong
        for num, name, x, y, _ in s.pins():
            sh.no_connect(x, y)
    sh.write(p)
    v = _erc(p, tmp_path / "erc.json")
    assert v["pin_not_connected"] > 0
