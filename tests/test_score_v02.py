from agentic_pcb.readability.score_v02 import score_v02, components


def m(**kw):
    base = {"pins_label_only": 0, "sheets_with_parts": 1, "wired_ratio": 1.0,
            "max_symbols_per_sheet": 20, "overlaps_per_10_symbols": 0.0}
    base.update(kw)
    return base


def test_clean_design_scores_100():
    assert score_v02(m())["score"] == 100.0


def test_label_soup_scores_low():
    d = score_v02(m(pins_label_only=753, sheets_with_parts=9, wired_ratio=0.0,
                    max_symbols_per_sheet=95, overlaps_per_10_symbols=3.3))
    assert d["score"] < 30


def test_monotonic_in_lookups():
    s = [score_v02(m(pins_label_only=n, wired_ratio=0.5))["score"] for n in (0, 10, 50, 100, 200)]
    assert s == sorted(s, reverse=True)


def test_lookups_are_per_sheet():
    one = components(m(pins_label_only=100, sheets_with_parts=1))["lookups"]
    four = components(m(pins_label_only=100, sheets_with_parts=4))["lookups"]
    assert four > one
