"""Drawing a circuit that has no drawing: library symbols, grouping, a description and a netlist
end to end. The end-to-end tests need kicad-cli and the installed KiCad symbol libraries."""
import json
import os
import shutil
from pathlib import Path

import pytest

from agentic_pcb.kicad import netlist as knl
from agentic_pcb.redraw import circuit, group, library, sx
from agentic_pcb.redraw.model import Net, Part, Pin, Rail

FIX = Path(__file__).parent / "fixtures" / "circuits"
DEMO = Path("/usr/share/kicad/demos/complex_hierarchy/complex_hierarchy.kicad_sch")

LIB = '''(kicad_symbol_lib
\t(version 20251024)
\t(generator "test")
\t(symbol "BASE"
\t\t(pin_names (offset 0))
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(property "Reference" "Q" (at 5 2 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "BASE" (at 5 0 0) (effects (font (size 1.27 1.27))))
\t\t(property "Footprint" "Pkg:SOT-23" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(property "Datasheet" "base.pdf" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(property "Description" "parent" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(symbol "BASE_0_1" (rectangle (start -2.54 2.54) (end 2.54 -2.54) (stroke (width 0) (type default)) (fill (type none))))
\t\t(symbol "BASE_1_1"
\t\t\t(pin input line (at -5.08 0 0) (length 2.54) (name "G" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
\t\t\t(pin passive line (at 5.08 0 180) (length 2.54) (name "D" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27)))))
\t\t)
\t\t(symbol "BASE_1_2"
\t\t\t(pin input line (at -7.62 0 0) (length 2.54) (name "G" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
\t\t)
\t\t(embedded_fonts no)
\t)
\t(symbol "CHILD"
\t\t(extends "BASE")
\t\t(property "Reference" "Q" (at 5 2 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "CHILD" (at 5 0 0) (effects (font (size 1.27 1.27))))
\t\t(property "Footprint" "" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(property "Datasheet" "child.pdf" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(property "MPN" "X1" (at 0 0 0) (hide yes) (effects (font (size 1.27 1.27))))
\t\t(embedded_fonts no)
\t)
)
'''


def test_parse_at_reads_one_node():
    text = '(a 1) (b "x)" (c 2)) (d'
    assert sx.parse_at(text, text.index("(b")) == ["b", "x)", ["c", "2"]]
    with pytest.raises(ValueError):
        sx.parse_at(text, text.index("(d"))


def test_library_resolves_extends_like_kicad(tmp_path):
    (tmp_path / "mylib.kicad_sym").write_text(LIB)
    libs = library.SymbolLibs([tmp_path / "mylib.kicad_sym"], system=False)
    node = libs.get("mylib:CHILD")
    assert str(node[1]) == "mylib:CHILD" and sx.first(node, "extends") is None
    assert [str(c[1]) for c in sx.children(node, "symbol")] == ["CHILD_0_1", "CHILD_1_1", "CHILD_1_2"]
    props = {str(p[1]): str(p[2]) for p in sx.children(node, "property")}
    assert props["Value"] == "CHILD" and props["Datasheet"] == "child.pdf" and props["MPN"] == "X1"
    assert props["Footprint"] == "Pkg:SOT-23" and props["Description"] == "parent"    # empty or absent: inherited
    geo = library.geometry(node)
    assert sorted(p.number for p in geo.pins) == ["1", "2"]                          # alternate body style left out
    assert [(p.number, p.x) for p in library.geometry(node, 2).pins] == [("1", -7.62)]     # or the other one, never both
    assert str(libs.get("mylib:BASE")[1]) == "mylib:BASE"
    assert libs.extra_files(system=[]) == {"mylib": tmp_path / "mylib.kicad_sym"}
    with pytest.raises(library.LibraryError):
        libs.get("mylib:NOPE")
    with pytest.raises(library.LibraryError):
        libs.get("nolib:X")


def test_instance_node_carries_fields_and_flags(tmp_path):
    (tmp_path / "mylib.kicad_sym").write_text(LIB)
    libs = library.SymbolLibs([tmp_path], system=False)
    node = libs.get("mylib:BASE")
    n = library.instance(node, library.geometry(node), "mylib:BASE", "Q7", 1,
                         {"Reference": "Q7", "Value": "BASE", "Footprint": "F", "MPN": "abc"}, ("dnp",), "u-1", "proj", "/r")
    props = {str(p[1]): p for p in sx.children(n, "property")}
    assert str(props["MPN"][2]) == "abc" and sx.value(props["MPN"], "hide") == "yes"
    assert sx.value(props["Reference"], "hide") is None
    assert sx.value(n, "dnp") == "yes" and sx.value(n, "in_bom") == "yes"
    assert [str(p[1]) for p in sx.children(n, "pin")] == ["1", "2"]


def _part(ref, order, nets):
    p = Part(ref=ref, unit=1, lib_id="x:y", value=ref, raw=[], body_mm=[], order=order)
    for i, n in enumerate(nets):
        pin = Pin(part=p, number=str(i + 1), name="", lx=0, ly=0, angle=0, etype="passive", net=n)
        p.pins.append(pin)
        if n is not None:
            n.pins.append(pin)
    return p


def test_auto_blocks_grow_around_the_ics():
    vcc, gnd = Net("VCC"), Net("GND")
    vcc.rail, gnd.rail = Rail("VCC", "power:VCC", True), Rail("GND", "power:GND", False)
    a = [Net(f"A{i}") for i in range(6)]
    b = [Net(f"B{i}") for i in range(6)]
    link = Net("LINK")
    parts = [_part("U1", 0, [a[0], a[1], a[2], a[3], vcc, gnd]), _part("U2", 1, [b[0], b[1], b[2], link, vcc, gnd])]
    parts += [_part(f"R{i}", 10 + i, [a[i], a[i + 1]]) for i in range(4)]            # around U1
    parts += [_part(f"R{i + 10}", 20 + i, [b[i], b[i + 1]]) for i in range(4)]       # around U2
    parts += [_part("R20", 30, [a[3], link]), _part("C1", 40, [vcc, gnd]), _part("C2", 41, [vcc, gnd])]
    blocks = group.auto_blocks(parts)
    assert len(blocks) == 2
    refs = [{p.ref for p in blk} for blk in blocks]
    assert {"U1", "R0", "R1", "R2", "R3"} <= refs[0] and {"U2", "R10", "R11", "R12", "R13"} <= refs[1]
    assert sum("C1" in r for r in refs) == 1 and ("C1" in refs[0]) != ("C2" in refs[0])   # one capacitor each
    assert group.title_of(blocks[0]).startswith("U1")
    assert len(group.auto_sheets(blocks, max_parts=8)) == 2 and len(group.auto_sheets(blocks, max_parts=60)) == 1


def test_description_errors_are_plain(tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"parts": {"R1": {"lib": "Device:R"}}, "nets": {"A": ["R1.1", "R9.2"]}}))
    c = circuit.load(f)
    if not library.system_dirs():
        pytest.skip("KiCad symbol libraries not installed")
    with pytest.raises(circuit.CircuitError, match="unknown part"):
        circuit.to_design(c, library.SymbolLibs())
    f.write_text(json.dumps({"parts": {"R1": {"lib": "Device:R"}, "R2": {"lib": "Device:R"}},
                             "nets": {"A": ["R1.1", "R2.7"]}}))
    with pytest.raises(circuit.CircuitError, match="no pin"):
        circuit.to_design(circuit.load(f), library.SymbolLibs())
    f.write_text(json.dumps({"parts": {"R1": {"value": "1k"}}, "nets": {}}))
    with pytest.raises(circuit.CircuitError, match="library symbol"):
        circuit.load(f)


def test_netlist_xml_round_trip(tmp_path):
    nl = knl.Netlist()
    nl.components["R1"] = knl.Comp(ref="R1", value="1k", footprint="F", lib="Device:R", fields={"MPN": "a", "Datasheet": ""},
                                   flags=("dnp",), units={"A": ("1", "2")})
    nl.nets["/N"] = [("R1", "1", "passive"), ("R1", "2", "passive+no_connect")]
    nl.net_class["/N"] = "Audio"
    knl.write_xml(nl, tmp_path / "n.xml")
    back = knl.read_xml(tmp_path / "n.xml")
    r = back.components["R1"]
    assert (r.value, r.footprint, r.lib, r.flags, r.units) == ("1k", "F", "Device:R", ("dnp",), {"A": ("1", "2")})
    assert r.fields["MPN"] == "a" and r.fields["Datasheet"] == ""
    assert back.nets == nl.nets and back.net_class["/N"] == "Audio"


@pytest.fixture
def libs_installed(kicad):
    if not library.system_dirs() or not shutil.which("pdftoppm"):
        pytest.skip("KiCad symbol libraries or pdftoppm not installed")


def test_description_end_to_end(libs_installed, tmp_path):
    """A new design written as a description: drawn, proven the same circuit, ERC clean."""
    from agentic_pcb.redraw import engine, proof
    src = FIX / "preamp.yaml"
    res = engine.redraw(src, tmp_path / "a")
    assert res.equivalent, res.comparison.summary()
    assert res.comparison.components == 16 and res.comparison.nets == 9
    assert all(new == "/" + old for old, new in res.comparison.renamed.items())  # every net keeps its given name
    text = res.out_root.read_text()
    assert '(lib_id "Amplifier_Operational:TL072")' in text and text.count("(wire") > 10
    assert text.count('"PWR_FLAG"') >= 2 and '"TL072CDR"' in text
    d = proof.prove(src, res, render=False)
    assert d["ok"] and not d["erc"]["redrawn"]["error"], d["erc"]
    assert not d["erc"]["redrawn"]["warning"].get("lib_symbol_mismatch")        # embedded symbols equal the library's
    ref = tmp_path / "a" / ".redraw" / "source" / "preamp.netlist.xml"
    assert ref.is_file() and (tmp_path / "a" / ".redraw" / "source" / "erc.json").is_file()
    assert engine.redraw(src, tmp_path / "b").out_root.read_text() == text       # deterministic

    # the same circuit as a KiCad netlist, with sheets and blocks named by hints
    xml = tmp_path / "preamp.xml"
    shutil.copyfile(tmp_path / "a" / ".redraw" / "redrawn" / "preamp.netlist.xml", xml)
    res2 = engine.redraw(xml, tmp_path / "c", {"power_flags": ["+9V", "GND"]})
    assert res2.equivalent, res2.comparison.summary()
    assert proof.prove(xml, res2, render=False)["ok"]


def test_hints_give_sheets_and_blocks_and_units_follow_their_circuit(libs_installed, tmp_path):
    from agentic_pcb.redraw import engine, proof
    import yaml
    data = yaml.safe_load((FIX / "preamp.yaml").read_text())
    for ref, p in data["parts"].items():
        p["sheet"] = "supply" if ref in ("J3", "C5", "R2", "R3", "C2", "TP1") else "amp"
        p["block"] = {"J3": "input", "C5": "input"}.get(ref, "reference" if p["sheet"] == "supply" else "stage")
    data["sheets"] = {"supply": {"title": "Supply and reference", "notes": ["VREF = 4.5 V"]}, "amp": {"title": "Amplifier"}}
    data["blocks"] = {"supply/reference": {"title": "Half-supply reference", "notes": ["two 100k"]}}
    data["no_connect"] = ["U1.7"]
    data["nets"].pop("BUF")
    data["nets"]["VREF"].remove("U1.5")
    data["nets"]["VREF"].append("U1.6")                    # unit B now hangs on the reference only
    data["nets"]["GND"].append("U1.5")
    src = tmp_path / "preamp2.json"
    src.write_text(json.dumps(data))
    res = engine.redraw(src, tmp_path / "o")
    assert res.equivalent, res.comparison.summary()
    names = [s.name for s in res.design.sheets]
    assert names == ["", "supply", "amp"]
    sup = res.design.sheets[1]
    assert [b.title for b in sup.blocks][:1] == ["Half-supply reference"] and "two 100k" in sup.blocks[0].notes
    unit_b = next(p for s in res.design.sheets for p in s.parts() if p.ref == "U1" and p.unit == 2)
    assert unit_b.sheet.name == "supply"                   # moved to the sheet of its only neighbours
    root = res.out_root.read_text()
    assert root.count("(sheet\n") == 2 and '"VREF"' in root          # sheet symbols with pins on the top sheet
    assert "(no_connect" in (tmp_path / "o" / "supply.kicad_sch").read_text()
    d = proof.prove(src, res, render=False)
    assert d["ok"], d["erc"]


def test_repeated_sheets_are_drawn_from_the_netlist(libs_installed, tmp_path):
    """A hierarchy the engine cannot keep (a sheet used twice) is flattened instead of refused."""
    if not DEMO.is_file():
        pytest.skip("KiCad demo projects not installed")
    from agentic_pcb.redraw import engine, proof
    res = engine.redraw(DEMO, tmp_path / "o")
    assert res.equivalent, res.comparison.summary()
    assert any("drawn from the netlist" in w for w in res.warnings)
    d = proof.prove(DEMO, res, render=False)
    assert d["ok"], d["erc"]


def test_pin_mapped_part_has_its_small_circuits_at_the_pins(libs_installed, tmp_path):
    """A connector with many signal pins: series resistor, test point and crystal are drawn at
    their pins and wired, not set aside and joined by name."""
    from agentic_pcb.redraw import engine, proof
    src = FIX / "pins.yaml"
    res = engine.redraw(src, tmp_path / "a")
    assert res.equivalent, res.comparison.summary()
    d = proof.prove(src, res, render=False)
    assert d["ok"] and not d["erc"]["redrawn"]["error"], d["erc"]
    assert d["metrics"]["small_parts_label_only"][1] == 0
    assert d["metrics"]["pins_wired_to_part"][1] >= 12
    assert engine.redraw(src, tmp_path / "b").out_root.read_text() == res.out_root.read_text()     # deterministic


def test_own_variant_of_a_library_symbol_is_found_by_its_name(tmp_path):
    """KiCad's netlist names a symbol that the drawing keeps in its own variant without a library
    (lib=""); the netlist path must find that variant among the embedded symbols."""
    from agentic_pcb.redraw import engine
    sym = lambda name: (f'(symbol "{name}" (property "Reference" "J" (at 0 0 0)) (property "Value" "X" (at 0 0 0)) '      # noqa: E731
                        f'(symbol "{name.split(":")[-1]}_1_1" (pin passive line (at 0 0 0) (length 2.54) '
                        '(name "A") (number "1"))))')
    (tmp_path / "t.kicad_sch").write_text(
        '(kicad_sch (version 20250114) (generator "test") (uuid "u") (paper "A4") '
        f'(lib_symbols {sym("lib:X")} {sym("X_1")}) '
        '(symbol (lib_id "lib:X") (at 10 10 0) (unit 1) (uuid "a") (property "Reference" "J1" (at 0 0 0))) '
        '(symbol (lib_name "X_1") (lib_id "lib:X") (at 20 10 0) (unit 1) (uuid "b") (property "Reference" "J2" (at 0 0 0))))')
    emb = engine.embedded_symbols(tmp_path / "t.kicad_sch")
    assert set(emb) == {"lib:X", "X_1"}
    libs = library.SymbolLibs([], emb, system=False)
    assert str(libs.get("X_1")[1]) == "X_1"


def test_named_net_of_one_pin_keeps_its_label(libs_installed, tmp_path):
    """A name on a single pin: the pin stays connected to its label, so ERC reports no open pin."""
    from agentic_pcb.redraw import engine, proof
    src = tmp_path / "lone.json"
    src.write_text(json.dumps({
        "name": "lone", "title": "One named pin",
        "parts": {"J1": {"lib": "Connector_Generic:Conn_01x04", "value": "IO"},
                  "R1": {"lib": "Device:R", "value": "1k"}, "R2": {"lib": "Device:R", "value": "10k"}},
        "nets": {"A": ["J1.1", "R1.1"], "B": ["R1.2", "J1.2", "R2.1"], "SPARE": ["J1.3"], "GND": ["J1.4", "R2.2"]},
        "power_flags": ["GND"]}))
    res = engine.redraw(src, tmp_path / "o")
    assert res.equivalent, res.comparison.summary()
    assert '"SPARE"' in res.out_root.read_text()
    d = proof.prove(src, res, render=False)
    assert d["ok"] and not d["erc"]["redrawn"]["error"], d["erc"]


def test_net_class_follows_a_net_whose_class_the_drawing_gave(tmp_path):
    """A class from a directive label, or from a wildcard the new name no longer matches, becomes a pattern."""
    from agentic_pcb.redraw.engine import patch_net_classes
    pro = tmp_path / "p.kicad_pro"
    pro.write_text(json.dumps({"net_settings": {"classes": [{"name": "Default", "track_width": 0.2}, {"name": "USB"}],
                                                "netclass_patterns": [{"netclass": "USB", "pattern": "D+"}]}}))
    assert patch_net_classes(pro, {"D+": "/usb/D+"}, {"/usb/D-": "USB", "/pwr/VIN": "Power"})
    ns = json.loads(pro.read_text())["net_settings"]
    assert [c["name"] for c in ns["classes"]] == ["Default", "USB", "Power"] and ns["classes"][2]["track_width"] == 0.2
    assert ns["netclass_patterns"] == [{"netclass": "USB", "pattern": "/usb/D+"}, {"netclass": "Power", "pattern": "/pwr/VIN"},
                                       {"netclass": "USB", "pattern": "/usb/D-"}]
    assert not patch_net_classes(pro, {}, {"/usb/D-": "USB"})                    # nothing left to do


LONG_DEMOS = [
    ("cm5_minima/CM5_MINIMA_3.kicad_sch", "a no-connect mark at the end of a wire, not on the pin"),
    ("royalblue54L_feather/RoyalBlue54L-Feather.kicad_sch", "a net class given by a directive label on a wire"),
    ("kit-dev-coldfire-xilinx_5213/kit-dev-coldfire-xilinx_5213.kicad_sch", "hidden supply pins named unlike their net"),
    ("openair-max/One-Air-Max.kicad_sch", "a name on a single pin; the open end of a wire that was taken out"),
    ("tiny_tapeout/tinytapeout-demo.kicad_sch", "net classes by wildcards that the new names no longer match"),
    ("video/video.kicad_sch", "more than a hundred nets in one channel of the top sheet"),
    ("jetson-agx-thor-baseboard/jetson-agx-thor-baseboard.kicad_sch",
     "a name left on a wire that was taken out; marks on stacked pins; a power flag on such a wire (about 6 minutes)"),
    ("vme-wren/vme-wren.kicad_sch", "no-connect marks on pins that are on a net; 71 sheet instances (about 9 minutes)"),
]


@pytest.mark.parametrize("demo, what", [
    ("pic_programmer/pic_programmer.kicad_sch", "symbols with a second body style: every pin once"),
    ("sonde xilinx/sonde xilinx.kicad_sch", "a PWR_FLAG on a power symbol whose pin is hidden"),
] + LONG_DEMOS)
def test_kicad_demo_is_redrawn_identically(libs_installed, tmp_path, demo, what):
    src = DEMO.parent.parent / demo
    if not src.is_file():
        pytest.skip("KiCad demo projects not installed")
    if (demo, what) in LONG_DEMOS and not os.environ.get("AGENTIC_PCB_LONG_DEMOS"):
        pytest.skip("one to nine minutes each; set AGENTIC_PCB_LONG_DEMOS=1 to run")
    from agentic_pcb.redraw import engine, proof
    res = engine.redraw(src, tmp_path / "o")
    assert res.equivalent, res.comparison.summary()
    d = proof.prove(src, res, render=False)
    assert d["ok"], (what, d["erc"]["new_errors"])
