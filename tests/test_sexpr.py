from agentic_pcb import sexpr


def test_parse_nested_and_strings():
    t = sexpr.parse('(kicad_sch (version 20260306) (text "a \\"quoted\\" (x)" (at 1 2.5 90)) (flag yes) bare)')
    assert t[0] == "kicad_sch"
    txt = sexpr.first(t, "text")
    assert txt[1] == 'a "quoted" (x)'
    assert sexpr.floats(sexpr.first(txt, "at"), 3) == (1.0, 2.5, 90.0)
    assert sexpr.value(t, "version") == "20260306"
    assert sexpr.flag(t, "flag") and sexpr.flag(t, "bare") and not sexpr.flag(t, "missing")
