from schgen import Sheet
from agentic_pcb.kicad import schematic as S
from agentic_pcb.readability import metrics as R


def analyse(sh, tmp_path):
    p = sh.write(tmp_path / "s.kicad_sch")
    return R.analyse(S.load(p), None)


def test_clean_wired_sheet_scores_high(tmp_path):
    sh = Sheet()
    sh.symbol("test:ASYM", "U101", 50.8, 50.8)
    sh.symbol("test:ASYM", "U102", 76.2, 50.8)
    # U101 pin 2 (55.88, 52.07) -> U102 pin 1 (71.12, 48.26): two orthogonal wires
    sh.wire(55.88, 52.07, 63.5, 52.07)
    sh.wire(63.5, 52.07, 63.5, 48.26)
    sh.wire(63.5, 48.26, 71.12, 48.26)
    for x, y in ((45.72, 48.26), (81.28, 52.07), (50.8, 57.15), (76.2, 57.15)):
        sh.no_connect(x, y)
    rep = analyse(sh, tmp_path)
    m = rep.metrics
    assert m["off_grid"] == 0 and m["wire_crossings"] == 0 and m["dangling_wire_ends"] == 0
    assert m["pins_wired_to_part"] == 2 and m["pins_label_only"] == 0
    assert rep.score > 85, (rep.score, rep.categories)


def test_messy_sheet_is_penalised(tmp_path):
    sh = Sheet(title="x" * 80)
    sh.symbol("test:ASYM", "U1", 50.8, 50.8, rot=90)          # IC not upright
    sh.symbol("test:ASYM", "U2", 52.0, 51.0)                   # off grid and overlapping U1
    sh.symbol("power:GND", "#PWR01", 101.6, 101.6, rot=180)    # ground pointing up
    sh.label("SIG", 45.72, 48.26)                              # label soup: short hop
    sh.label("SIG", 50.8, 45.72)
    sh.wire(20.32, 60.96, 40.64, 60.96)                        # crossing wires, no junction
    sh.wire(30.48, 50.8, 30.48, 71.12)
    sh.label("+5V", 120.0, 120.0)                              # supply as label
    rep = analyse(sh, tmp_path)
    m = rep.metrics
    assert m["off_grid"] > 0
    assert m["overlaps"] > 0
    assert m["wire_crossings"] == 1
    assert m["dangling_wire_ends"] == 4
    assert m["ics_not_upright"] == 1
    assert m["power_symbols_misoriented"] == 1
    assert m["short_hop_label_nets"] == 1
    assert m["supply_labels"] == 1
    assert m["titles_too_long"] == 1
    assert rep.score < 70
    kinds = {f.kind for f in rep.findings}
    assert {"off_grid", "wire_crossing", "overlap", "power_orientation", "ic_orientation"} <= kinds


def test_four_way_junction(tmp_path):
    sh = Sheet()
    sh.wire(20.32, 50.8, 40.64, 50.8)
    sh.wire(30.48, 40.64, 30.48, 60.96)
    sh.junction(30.48, 50.8)
    rep = analyse(sh, tmp_path)
    assert rep.metrics["four_way_junctions"] == 1 and rep.metrics["wire_crossings"] == 0
