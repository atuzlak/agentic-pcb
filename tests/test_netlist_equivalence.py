"""The netlist comparison: what counts as the same circuit. No KiCad needed."""
from agentic_pcb import netlist_equivalence as ne
from agentic_pcb.kicad.netlist import Comp, Netlist, read_xml


def circuit(**change):
    comps = {r: Comp(ref=r, value=v, footprint="R_0603", lib="Device:R", fields={"MPN": "X" + r})
             for r, v in (("R1", "1k"), ("R2", "2k"), ("C1", "100n"))}
    nets = {"/IN": [("R1", "1", "passive")],
            "/MID": [("R1", "2", "passive"), ("R2", "1", "passive"), ("C1", "1", "passive")],
            "GND": [("R2", "2", "passive"), ("C1", "2", "passive")]}
    n = Netlist(components=comps, nets=nets, net_class={"/MID": "Audio"})
    for k, v in change.items():
        setattr(n, k, v)
    return n


def kinds(c):
    return sorted({d.kind for d in c.differences})


def test_identical_netlists_are_equivalent():
    c = ne.compare(circuit(), circuit())
    assert c.equivalent and not c.differences
    assert "3 components" in c.summary()


def test_renamed_net_is_listed_but_not_a_failure():
    b = circuit()
    b.nets["/sheet/MID_NEW"] = b.nets.pop("/MID")
    b.net_class = {"/sheet/MID_NEW": "Audio"}
    c = ne.compare(circuit(), b)
    assert c.equivalent and c.renamed == {"/MID": "/sheet/MID_NEW"}
    assert not ne.compare(circuit(), b, strict_names=True).equivalent


def test_lost_net_class_fails():
    b = circuit(net_class={})
    assert kinds(ne.compare(circuit(), b)) == ["net_class"]
    assert ne.compare(circuit(), b, compare_net_classes=False).equivalent


def test_split_net_fails():
    b = circuit()
    b.nets["/MID"] = [("R1", "2", "passive"), ("R2", "1", "passive")]
    b.nets["/OTHER"] = [("C1", "1", "passive"), ("X", "1", "passive")]
    b.components["X"] = Comp(ref="X")
    c = ne.compare(circuit(), b)
    assert not c.equivalent and "net_split" in kinds(c) and "component_extra" in kinds(c)


def test_shorted_nets_fail():
    b = circuit()
    b.nets["/MID"] = b.nets["/MID"] + b.nets.pop("GND")
    c = ne.compare(circuit(), b)
    assert not c.equivalent and kinds(c) == ["net_short"]


def test_pin_that_lost_its_net_fails():
    b = circuit()
    b.nets["/MID"] = [n for n in b.nets["/MID"] if n[0] != "C1"]
    c = ne.compare(circuit(), b)
    assert not c.equivalent and "net_split" in kinds(c) or "pin_missing" in kinds(c)


def test_changed_value_field_and_missing_part_fail():
    b = circuit()
    b.components["R1"].value = "10k"
    b.components["R2"].fields["MPN"] = "other"
    del b.components["C1"]
    b.nets = {k: [n for n in v if n[0] != "C1"] for k, v in b.nets.items()}
    c = ne.compare(circuit(), b)
    assert not c.equivalent
    assert {"component_changed", "component_missing"} <= set(kinds(c))


def test_single_pin_net_equals_no_net():
    b = circuit()
    del b.nets["/IN"]                      # a net with one pin and an unconnected pin are the same circuit
    assert ne.compare(circuit(), b).equivalent


def test_read_xml(tmp_path):
    p = tmp_path / "n.xml"
    p.write_text("""<?xml version="1.0" encoding="utf-8"?>
<export version="E"><components>
 <comp ref="R1"><value>1k</value><footprint>R_0603</footprint>
  <fields><field name="MPN">ABC</field></fields>
  <libsource lib="Device" part="R" description=""/>
  <property name="dnp"/><sheetpath names="/in/" tstamps="/1/"/><tstamps>2</tstamps></comp>
 <comp ref="R2"><value>2k</value><libsource lib="Device" part="R"/><sheetpath names="/" tstamps="/"/></comp>
</components><nets>
 <net code="1" name="/in/A" class="Audio"><node ref="R1" pin="1" pintype="passive"/><node ref="R2" pin="1" pintype="passive"/></net>
</nets></export>""")
    n = read_xml(p)
    assert set(n.components) == {"R1", "R2"}
    r1 = n.components["R1"]
    assert (r1.value, r1.footprint, r1.lib, r1.fields["MPN"], r1.sheet) == ("1k", "R_0603", "Device:R", "ABC", "/in/")
    assert "dnp" in r1.flags
    assert n.nets["/in/A"] == [("R1", "1", "passive"), ("R2", "1", "passive")] and n.net_class["/in/A"] == "Audio"
    assert "equivalent" in ne.markdown(ne.compare(n, n), "a", "b")
