"""Board gallery: facts of a board from its KiCad files, and boards from other people (docs/gallery.md).

``gallery export`` writes a submission folder, ``gallery check`` validates it (schema, licence, privacy, file
kinds and sizes, ERC and DRC again), and ``gallery build --submissions`` makes the site of the gallery repository
from such folders: what the check verified is marked so, the run figures are reported by the submitter.

Most of it runs without KiCad on a synthetic design; the tests that re-run ERC and DRC need kicad-cli, and the
tests on the two real boards need their files on this machine (otherwise they are skipped).
"""
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml
from test_gallery import predecessor, project, registry, run, text_of

from agentic_pcb import gallery
from agentic_pcb.cli import main
from agentic_pcb.gallery import boardfacts, bundle, submission

# ------------------------------------------------------------------ a synthetic board

SCH_ROOT = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")
  (uuid "0f3a9c2e-1b7d-4e5f-9a8b-112233445566")
  (paper "A4")
  (lib_symbols)
  (sheet (at 50 50) (size 20 10) (uuid "0f3a9c2e-1b7d-4e5f-9a8b-112233445599")
    (property "Sheetname" "power" (at 50 49 0) (effects (font (size 1.27 1.27))))
    (property "Sheetfile" "power.kicad_sch" (at 50 61 0) (effects (font (size 1.27 1.27))))
  )
  (sheet_instances (path "/" (page "1")))
)
"""
SCH_POWER = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")
  (uuid "0f3a9c2e-1b7d-4e5f-9a8b-112233445577")
  (paper "A4")
  (lib_symbols
    (symbol "local:TPS62162"
      (property "Reference" "U" (at 0 0 0) (effects (font (size 1.27 1.27))))
      (property "Description" "3 A synchronous step-down converter, WSON-8" (at 0 0 0) (effects (font (size 1.27 1.27))))
      (property "ki_keywords" "DC/DC" (at 0 0 0) (effects (font (size 1.27 1.27))))
    )
  )
  (symbol (lib_id "local:TPS62162") (at 100 100 0) (unit 1) (uuid "0f3a9c2e-1b7d-4e5f-9a8b-112233445588")
    (property "Reference" "U?" (at 100 95 0) (effects (font (size 1.27 1.27))))
    (property "Value" "TPS62162" (at 100 105 0) (effects (font (size 1.27 1.27))))
    (instances (project "board" (path "/0f3a9c2e-1b7d-4e5f-9a8b-112233445566/0f3a9c2e-1b7d-4e5f-9a8b-112233445599"
                                      (reference "U1") (unit 1))))
  )
)
"""


def fp(lib, ref, value, at, attrs, pads, rot=0, extra=""):
    """A footprint: ``pads`` is a list of (name, type, layers, net)."""
    ps = "".join(f'\n    (pad "{n}" {t} rect (at {i} 0) (size 0.5 0.5) (layers {" ".join(chr(34) + l + chr(34) for l in ls)})'
                 + (f' (net "{net}")' if net else "") + ")" for i, (n, t, ls, net) in enumerate(pads))
    return (f'  (footprint "{lib}" (layer "F.Cu") (at {at[0]} {at[1]} {rot})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    (attr {attrs}){extra}{ps}\n  )\n')


CU = ["F.Cu", "F.Paste", "F.Mask"]
TH = ["*.Cu", "*.Mask"]


def synthetic_pcb() -> str:
    parts = [
        fp("Package_SON:WSON-8-1EP_2x2mm_P0.5mm", "U1", "TPS62162", (20, 10), "smd",
           [(str(i), "smd", CU, n) for i, n in enumerate(["/power/USB_5V", "Net-(U1-SW)", "FB_3V3", "GND", "+3V3",
                                                          "GND", "GND", "+1V8", "GND"], 1)]
           + [("9", "smd", ["F.Paste"], None)]),                                  # a paste window: no joint
        fp("Resistor_SMD:R_0402_1005Metric", "R1", "10k", (10, 10), "smd", [("1", "smd", CU, "FB_3V3"), ("2", "smd", CU, "GND")]),
        fp("Resistor_SMD:R_0402_1005Metric", "R2", "33k", (10, 12), "smd", [("1", "smd", CU, "+3V3"), ("2", "smd", CU, "FB_3V3")]),
        fp("Capacitor_SMD:C_0805_2012Metric", "C1", "22u", (12, 12), "smd", [("1", "smd", CU, "+3V3"), ("2", "smd", CU, "GND")]),
        fp("Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P", "J1", "USB4105", (5, 15), "smd",
           [("A4", "smd", CU, "/power/VBUS"), ("B4", "smd", CU, "/power/VBUS"), ("A1", "smd", CU, "GND"),
            ("B1", "smd", CU, "GND"), ("", "np_thru_hole", ["*.Cu", "*.Mask"], None),
            ("", "np_thru_hole", ["*.Cu", "*.Mask"], None), ("S1", "thru_hole", TH, "GND"), ("S1", "thru_hole", TH, "GND")]),
        fp("Connector_PinHeader_2.54mm:PinHeader_2x05_P2.54mm_Vertical", "J2", "IO", (40, 15), "through_hole",
           [(str(i), "thru_hole", TH, "-5V" if i == 1 else "GND") for i in range(1, 11)]),
        fp("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", "JP1", "EN", (30, 20), "through_hole",
           [("1", "thru_hole", TH, None), ("2", "thru_hole", TH, None)]),
        fp("TestPoint:TestPoint_Pad_D1.5mm", "TP1", "5V", (30, 5), "exclude_from_pos_files exclude_from_bom",
           [("1", "smd", CU, "/power/USB_5V")]),                                      # a test pad: no part
        fp("Fiducial:Fiducial_1mm_Mask2mm", "FID1", "Fiducial", (2, 2), "smd board_only exclude_from_bom", [("1", "smd", CU, None)]),
        fp("Resistor_SMD:R_0201_0603Metric", "R3", "DNP", (14, 14), "smd dnp", [("1", "smd", CU, None), ("2", "smd", CU, None)]),
        # a cut-out drawn inside a footprint, turned by 90 degrees: it reaches past the board's right edge
        fp("Board:EdgeTab", "H1", "tab", (60, 10), "exclude_from_pos_files exclude_from_bom", [], rot=90,
           extra='\n    (fp_line (start 0 0) (end 0 5) (layer "Edge.Cuts"))'),
    ]
    return ("(kicad_pcb (version 20241229) (generator \"pcbnew\") (generator_version \"9.0\")\n"
            "  (general (thickness 1.2))\n  (paper \"A4\")\n"
            "  (layers (0 \"F.Cu\" signal) (4 \"In1.Cu\" power) (6 \"In2.Cu\" power) (2 \"B.Cu\" signal) (25 \"Edge.Cuts\" user))\n"
            "  (gr_rect (start 0 0) (end 50 30) (layer \"Edge.Cuts\"))\n"
            "  (gr_arc (start 50 10) (mid 55 15) (end 50 20) (layer \"Edge.Cuts\"))\n"
            + "".join(parts) + ")\n")


def synthetic_board(folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "board.kicad_pcb").write_text(synthetic_pcb())
    (folder / "board.kicad_sch").write_text(SCH_ROOT)
    (folder / "power.kicad_sch").write_text(SCH_POWER)
    return folder / "board.kicad_pcb", folder / "board.kicad_sch"


def test_board_facts_of_a_synthetic_board(tmp_path):
    pcb, sch = synthetic_board(tmp_path / "hw")
    f = boardfacts.compute(pcb, sch, stated={"input": "5 V from USB-C", "current": "up to 0.5 A", "colour": "red"})
    # the outline: the rectangle, the arc that bulges to x = 55, and the footprint's cut-out turned to x = 65
    assert f["size_mm"] == [65.0, 30.0] and f["copper_layers"] == 4 and f["thickness_mm"] == 1.2
    # parts: SMD or through-hole and fitted; test pad, fiducial, DNP part and the cut-out are no parts
    assert f["parts"] == {"total": 7, "smd": 5, "tht": 2, "smallest": "0402",
                          "not_counted": {"no part (test pad, net tie, hole or graphic)": 2, "on the board only": 1,
                                          "not fitted (DNP)": 1}}
    # pads of the fitted parts; the non-plated holes and the paste window are no solder joints
    assert f["pads"] == {"total": 36, "npth": 2, "solder_joints": 33}
    # rails from the net names (FB_3V3 is a feedback node, VBUS names no voltage); stated values kept apart
    assert [r["text"] for r in f["rails"]] == ["5 V", "3.3 V", "1.8 V", "−5 V"]
    assert f["power_stated"] == {"input": "5 V from USB-C", "current": "up to 0.5 A"}
    # the kind of the chip comes from its symbol in a sub-sheet; connectors from the footprint names
    assert f["chips"] == [{"refs": ["U1"], "value": "TPS62162", "type": "buck converter", "pads": 9}]
    assert [(c["refs"], c["kind"]) for c in f["connectors"]] == [(["J1"], "USB-C"), (["J2"], "pin header 2×5")]
    assert f["text"] == {
        "board": "65 × 30 mm, 4 layers, 1.2 mm",
        "parts": "7 (5 SMD, 2 through-hole), smallest 0402, 33 solder joints",
        "power": "5 V, 3.3 V, 1.8 V, −5 V; stated: input 5 V from USB-C, current up to 0.5 A",
        "chips": "U1 TPS62162 (buck converter)",
        "connectors": "J1 USB-C, J2 pin header 2×5"}
    # without the schematic the chip is its part number only; a board file with nothing on it has no facts
    assert boardfacts.compute(pcb)["text"]["chips"] == "U1 TPS62162"
    (tmp_path / "empty.kicad_pcb").write_text("(kicad_pcb (version 20241229))\n")
    assert boardfacts.compute(tmp_path / "empty.kicad_pcb") is None and boardfacts.compute(None) is None


def test_names_and_kinds():
    rail = boardfacts.rail
    assert [rail(n) for n in ("+3V3", "/buck_3v3/USB_5V", "/buck_3v3/OUT_3V3", "-7V8_B", "+3.3V", "12V", "+5VA",
                              "/usb_audio/+1V1")] == [3.3, 5.0, 3.3, -7.8, 3.3, 12.0, 5.0, 1.1]
    for n in ("GND", "VBUS", "V3A_IN", "FB_3V3", "Net-(U201-FB)", "unconnected-(J1-SBU1-PadA8)", "PWR_BAD_N", "LED1_K",
              "VREF_2V5", "M_O3"):
        assert rail(n) is None, n
    kind = boardfacts.connector_kind
    assert kind("Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12") == "USB-C"
    assert kind("Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical") == "pin header 1×3"
    assert kind("bassface:Jack_6.35mm_Neutrik_NMJ6HCD2_Horizontal_Pad2.4mm") == "6.35 mm jack"
    assert kind("Connector_Audio:Jack_3.5mm_CUI_SJ1-3523N_Horizontal") == "3.5 mm jack"
    assert kind("Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical") == "JST PH"
    assert kind("Connector_USB:USB_Micro-B_Molex-105017-0001") == "Micro-USB"
    assert kind("Connector_Coaxial:SMA_Amphenol_132134_Vertical") == "SMA"
    assert kind("mylib:Something") == "connector"
    chip = boardfacts.chip_type
    assert chip("Regulator_Switching_ Step-Up DC-DC Converter") == "boost converter"
    assert chip("Amplifier_Operational_ Dual Low-Noise JFET-Input Operational Amplifiers") == "op-amp"
    assert chip("MCU_RaspberryPi_ A microcontroller by Raspberry Pi, no flash") == "microcontroller"
    assert chip("Audio_ 2.1 VRMS, 112dB Audio Stereo DAC with PLL") == "DAC"
    assert chip("Comparator_ Low-Power, Low-Offset Voltage, Dual Comparators") == "comparator"
    assert chip("project_ 4.2V-18V input, 2A synchronous buck") == "buck converter"
    assert chip("mylib_ some part") is None
    assert boardfacts.size_code("Resistor_SMD:R_0603_1608Metric") == "0603"
    assert boardfacts.size_code("Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm") is None
    assert boardfacts.size_code("Package_SO:SOIC-8_3.9x4.9mm_P1.27mm") is None


# ------------------------------------------------------------------ the two real boards

def real(env: str, default: str, rel: str) -> Path:
    root = Path(os.environ.get(env) or os.path.expanduser(default))
    if not (root / rel).is_file():
        pytest.skip(f"{root / rel} is not on this machine (set {env})")
    return root


def copy_kicad(src: Path, dst: Path) -> Path:
    dst.mkdir(parents=True)
    for f in src.iterdir():
        if f.is_file() and f.suffix in (".kicad_pcb", ".kicad_sch", ".kicad_pro"):
            shutil.copy2(f, dst / f.name)
    return dst


def test_facts_of_pilot_01(tmp_path, request):
    root = real("AGENTIC_PCB_PILOT", "~/agentic-runs/pilot-01", "hardware/board.kicad_pcb")
    hw = copy_kicad(root / "hardware", tmp_path / "hw")
    f = boardfacts.compute(hw / "board.kicad_pcb", hw / "board.kicad_sch")
    assert f["text"] == {"board": "38 × 24 mm, 2 layers, 1.6 mm",
                         "parts": "20 (15 SMD, 5 through-hole), smallest 0603, 60 solder joints",
                         "power": "5 V, 3.3 V", "chips": "U201 AP62200WU-7 (buck converter)",
                         "connectors": "J101 USB-C, J301 pin header 1×3"}
    assert f["parts"]["total"] == 20 and (f["parts"]["smd"], f["parts"]["tht"]) == (15, 5)
    # 62 pads, of which 2 are the non-plated locating holes of the USB-C connector: 60 solder joints
    assert f["pads"] == {"total": 62, "npth": 2, "solder_joints": 60}
    if shutil.which("kicad-cli"):                          # KiCad's own statistics say the same
        out = tmp_path / "stats.json"
        subprocess.run(["kicad-cli", "pcb", "export", "stats", "--format", "json", "--units", "mm", "-o", str(out),
                        str(hw / "board.kicad_pcb")], capture_output=True, check=True)
        st = json.loads(out.read_text())
        assert st["components"]["total"]["total"] == 20 == f["parts"]["total"]
        assert st["pads"]["smd"] + st["pads"]["through_hole"] == 60 and st["pads"]["npth"] == 2


def test_facts_of_bass_interface(tmp_path):
    root = real("AGENTIC_PCB_BASS_PUBLIC", "~/bass-interface-public", "hardware/bass-interface.kicad_pcb")
    hw = copy_kicad(root / "hardware", tmp_path / "hw")
    f = boardfacts.compute(hw / "bass-interface.kicad_pcb", hw / "bass-interface.kicad_sch")
    t = f["text"]
    assert t["board"] == "100 × 100 mm, 4 layers, 1.6 mm"
    assert t["parts"] == "377 (358 SMD, 19 through-hole), smallest 0603, 1043 solder joints"
    assert t["power"] == "8.2 V, 5 V, 3.3 V, 1.1 V, −7.8 V"
    assert t["chips"].startswith("U604 RP2040 (microcontroller), U603 PCM5102APWR (DAC), 2 × OPA1679IDR (op-amp)")
    assert t["connectors"] == "4 × 6.35 mm jack, J503 XLR, J701 USB-C, J901 pin header 2×7"
    types = {c["value"]: c["type"] for c in f["chips"]}
    assert types["TPS61085DGKR"] == "boost converter" and types["LM393DR2G"] == "comparator"
    assert types["USBLC6-2SC6"] == "ESD protection" and types["XC6206P332MR"] == "linear regulator"
    # test pads, net ties, fiducials and the parts not fitted are counted apart
    assert f["parts"]["not_counted"] == {"no part (test pad, net tie, hole or graphic)": 28, "not fitted (DNP)": 3,
                                         "on the board only": 3}


# ------------------------------------------------------------------ export, check, build

GALLERY_BLOCK = """
gallery:
  slug: test-supply
  category: Power
  license: CERN-OHL-S-2.0
  submitter: {name: "A. Person", homepage: "https://example.org/~a/"}
  power: {input: "5 V from USB-C", output: "3.3 V", current: "up to 0.5 A"}
"""


def submitted(tmp_path, monkeypatch, kicad=False, **kw):
    """A finished synthetic run with KiCad files, exported -> (submission folder, log)."""
    from agentic_pcb.gallery import media
    monkeypatch.setattr(media, "render_board", lambda *a, **k: (_ for _ in ()).throw(media.MediaError("no KiCad here")))
    monkeypatch.setattr(media, "export_schematic", lambda *a, **k: [])
    cfg = project(tmp_path, inject=[], extra=GALLERY_BLOCK)
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    synthetic_board(cfg.parent / "hardware")
    log = []
    code = submission.export(tmp_path / "out", root=cfg.parent, cache=tmp_path / "cache", kicad=kicad,
                             log=log.append, **kw)
    return tmp_path / "out" / "test-supply", code, "\n".join(log)


def test_export_writes_a_submission_folder(tmp_path, monkeypatch):
    folder, code, log = submitted(tmp_path, monkeypatch)
    assert code == 0, log
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    assert names == ["docs/review-architecture-a1.md", "docs/review-docs-a1.md",
                     "docs/review-final-a1.md", "docs/review-firmware-a1.md", "docs/review-jlcpcb-a1.md",
                     "docs/review-pcb-a1.md", "docs/review-schematic-a1.md", "docs/spec.md", "entry.json",
                     "kicad/board.kicad_pcb", "kicad/board.kicad_sch", "kicad/power.kicad_sch",
                     "submission.yaml", "test-supply.zip"]
    sub = yaml.safe_load((folder / "submission.yaml").read_text())
    assert sub == {"schema": 1, "submitter": {"name": "A. Person", "homepage": "https://example.org/~a/"},
                   "license": "CERN-OHL-S-2.0",
                   "kicad": {"schematic": "kicad/board.kicad_sch", "pcb": "kicad/board.kicad_pcb"},
                   "power": {"input": "5 V from USB-C", "output": "3.3 V", "current": "up to 0.5 A"}}
    entry = json.loads((folder / "entry.json").read_text())
    assert entry["slug"] == "test-supply" and entry["license"] == "CERN-OHL-S-2.0"
    assert entry["board_facts"]["text"]["board"] == "65 × 30 mm, 4 layers, 1.2 mm"
    assert str(tmp_path) not in (folder / "entry.json").read_text()
    with zipfile.ZipFile(folder / "test-supply.zip") as z:
        assert "test-supply/hardware/board.kicad_pcb" in z.namelist() and "test-supply/README.txt" in z.namelist()
    assert "test-supply: OK" in log and "ERC and DRC not re-checked (switched off)" in log
    # the command line: no licence, no name -> refused, nothing written
    assert main(["gallery", "export", str(folder.parent.parent / "proj"), "--out", str(tmp_path / "o2"),
                 "--license", "MIT", "--no-render", "--no-kicad"]) == 0       # the name comes from the gallery block
    assert (tmp_path / "o2/test-supply/submission.yaml").is_file()
    cfg = tmp_path / "proj" / "agentic-pcb.yaml"
    cfg.write_text(cfg.read_text().replace('  submitter: {name: "A. Person", homepage: "https://example.org/~a/"}\n', "")
                   .replace("  license: CERN-OHL-S-2.0\n", ""))
    assert main(["gallery", "export", str(tmp_path / "proj"), "--out", str(tmp_path / "o3"), "--name", "B",
                 "--no-render", "--no-kicad"]) == 2 and not (tmp_path / "o3/test-supply").exists()
    assert main(["gallery", "export", str(tmp_path / "proj"), "--out", str(tmp_path / "o3"), "--license", "MIT",
                 "--no-render", "--no-kicad"]) == 2
    # a folder that is no earlier submission is never overwritten
    (tmp_path / "o4/test-supply").mkdir(parents=True)
    (tmp_path / "o4/test-supply/keep.txt").write_text("x")
    assert main(["gallery", "export", str(tmp_path / "proj"), "--out", str(tmp_path / "o4"), "--license", "MIT",
                 "--github", "someone", "--no-render", "--no-kicad"]) == 2
    assert (tmp_path / "o4/test-supply/keep.txt").read_text() == "x"


def broken(folder: Path, tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name / folder.name
    shutil.copytree(folder, dst)
    return dst


def problems(folder: Path) -> list[str]:
    res = submission.check(folder, kicad=False)
    assert res["ok"] is (not res["problems"])
    return res["problems"]


def test_check_refuses_what_must_not_be_published(tmp_path, monkeypatch):
    folder, code, log = submitted(tmp_path, monkeypatch)
    assert code == 0 and problems(folder) == []
    key = "sk-" + "ant-" + "a1B2" * 8                                       # has the form of a key, is none

    def case(name, change):
        f = broken(folder, tmp_path, name)
        change(f)
        return problems(f)

    def edit(rel, old, new):
        def go(f):
            p = f / rel
            assert old in p.read_text(), (rel, old)
            p.write_text(p.read_text().replace(old, new, 1))
        return go

    def entry(change):
        def go(f):
            e = json.loads((f / "entry.json").read_text())
            change(e)
            (f / "entry.json").write_text(json.dumps(e))
        return go

    def sub(change):
        def go(f):
            s = yaml.safe_load((f / "submission.yaml").read_text())
            change(s)
            (f / "submission.yaml").write_text(yaml.safe_dump(s))
        return go

    # privacy: the rules of the site build, also inside the board's archive
    assert case("mail", entry(lambda e: e.update(description="Questions to jane.doe@uni-example.ch"))) == \
        ["entry.json: private data: e-mail address (line 1)"]
    assert case("home", edit("kicad/board.kicad_pcb", '(paper "A4")', '(paper "A4") (model "/home/someone/x.step")')) \
        == ["kicad/board.kicad_pcb: private data: home folder path (line 3)"]
    assert case("key", edit("docs/spec.md", "# SPEC", f"# SPEC {key}")) == ["docs/spec.md: private data: key or token (line 1)"]

    def zipped(f):
        with zipfile.ZipFile(f / "test-supply.zip", "a") as z:
            z.writestr("test-supply/notes.txt", "organization_id: 0123abcd-4567\n")
    assert case("zip", zipped) == ["test-supply.zip: private data: test-supply/notes.txt: account, organisation or "
                                   "session id (line 1)"]
    # the submitter: a name or a handle, never an e-mail address; the licence is required
    got = case("who", sub(lambda s: s.update(submitter={"name": "jane@uni-example.ch"})))
    assert "submission.yaml: `submitter.name` is a name of at most 80 characters, without @ or address" in got
    assert any(g.startswith("submission.yaml: private data: e-mail address (line ") for g in got)
    assert case("anon", sub(lambda s: s.update(submitter={"homepage": "https://example.org/"}))) == \
        ["submission.yaml: `submitter` needs a `name` or a `github` handle"]
    assert case("extra", sub(lambda s: s["submitter"].update(email="x"))) == \
        ["submission.yaml: `submitter` may hold only name, github and homepage (not email)"]
    assert case("nolic", sub(lambda s: s.pop("license"))) == ["submission.yaml: `license` is missing"]
    assert case("lic", sub(lambda s: s.update(license="not stated"))) == [
        "submission.yaml: `license` is required: the licence of everything in this folder (e.g. CERN-OHL-S-2.0, or "
        "one per kind of file)"]
    # schema
    assert case("cat", entry(lambda e: e.update(category="Toys"))) == \
        ["entry.json: category `Toys` is not one of: Power, Microcontroller boards, Sensors & measurement, Audio, "
         "Interfaces & USB, Other"]
    assert case("slug", entry(lambda e: e.update(slug="other"))) == \
        ["entry.json: slug `other` differs from the folder name `test-supply`"]
    assert case("type", entry(lambda e: e["numbers"]["api_cost"].update(usd="a lot"))) == \
        ["entry.json: `numbers.api_cost.usd` must be a whole number or a number or empty"]
    assert case("link", entry(lambda e: e["links"].append({"label": "x", "url": "javascript:alert(1)"}))) == \
        ["entry.json: links[0] must be an http(s) address"]
    assert case("nofile", sub(lambda s: s["kicad"].update(pcb="kicad/other.kicad_pcb"))) == \
        ["submission.yaml: `kicad.pcb` kicad/other.kicad_pcb is not in the folder"]
    # files: only what a submission holds, of the right kinds and sizes, no links, no scripts in pictures
    assert case("stray", lambda f: (f / "notes.txt").write_text("x")) == \
        ["notes.txt: not part of a submission (allowed: docs, entry.json, img, kicad, submission.yaml, test-supply.zip)"]
    assert case("hidden", lambda f: (f / "docs/.x.md").write_text("x")) == ["docs/.x.md: a hidden file (not allowed)"]
    assert case("script", lambda f: (f / "kicad/run.sh").write_text("x")) == [
        "kicad/run.sh: kicad/ holds only KiCad files (.kicad_pro, .kicad_sch, .kicad_pcb, .kicad_dru, .kicad_sym, "
        ".kicad_mod, .kicad_wks, sym-lib-table, fp-lib-table)"]
    assert case("link2", lambda f: (f / "docs/x.md").symlink_to(f / "entry.json")) == ["docs/x.md: a link (not allowed)"]

    def svg(f, body):
        (f / "img").mkdir(exist_ok=True)
        (f / "img/sch_09.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>')
        e = json.loads((f / "entry.json").read_text())
        e["images"].append({"file": "img/sch_09.svg", "kind": "schematic"})
        (f / "entry.json").write_text(json.dumps(e))
    assert case("svg", lambda f: svg(f, "<script>alert(1)</script>")) == \
        ["img/sch_09.svg: the SVG holds scripts, event handlers or links to elsewhere (<script)"]
    assert case("svg2", lambda f: svg(f, '<a href="https://x.org/">x</a>')) == \
        ["img/sch_09.svg: the SVG holds scripts, event handlers or links to elsewhere (href=\")"]
    assert case("svgok", lambda f: svg(f, '<path d="M0 0h9"/>')) == []
    assert case("unlisted", lambda f: ((f / "img").mkdir(exist_ok=True), (f / "img/extra.png").write_bytes(b"\x89PNG"))) \
        == ["img/extra.png: in the folder but not named in entry.json"]
    monkeypatch.setattr(submission, "FILE_MAX_MB", 0.0001)
    monkeypatch.setattr(submission, "TOTAL_MAX_MB", 0.001)
    got = case("big", lambda f: None)
    assert any("larger than 0.0001 MB" in g for g in got) and any("in all, more than 0.001 MB" in g for g in got)


def test_build_from_submissions(tmp_path, monkeypatch):
    folder, code, log = submitted(tmp_path, monkeypatch)
    assert code == 0, log
    subs = tmp_path / "out"
    spec = predecessor(tmp_path)                                       # a second board: a design without a run log
    public = tmp_path / "old-public"
    synthetic_board(public / "hardware")
    (public / "SPEC.md").write_text("# SPEC\n")
    spec.update({"images_from": str(public), "paths": {"pcb": "hardware/board.kicad_pcb"}, "license": "MIT"})
    assert submission.export(subs, spec=spec, base=tmp_path, render=False, kicad=False, cache=tmp_path / "cache",
                             submitter={"github": "@someone"}, log=lambda *_: None) == 0
    assert yaml.safe_load((subs / "old-design/submission.yaml").read_text())["submitter"] == {"github": "someone"}
    reg = registry(tmp_path, [{"slug": "old-design"}],
                   site={"title": "test boards", "author": "A. Person", "repository": "https://example.org/repo",
                         "submit": "https://example.org/repo/CONTRIBUTING.md"})
    out, logs = tmp_path / "site", []
    assert gallery.build(out, registry=reg, submissions=subs, verify=False, log=logs.append) == 0, logs
    page = (out / "boards/test-supply/index.html").read_text()
    t = text_of(page)
    # the board block, computed from the KiCad files, with the stated power marked as stated
    assert "Board 65 × 30 mm, 4 layers, 1.2 mm Parts 7 (5 SMD, 2 through-hole), smallest 0402, 33 solder joints" in t
    assert "Power 5 V, 3.3 V, 1.8 V, −5 V; stated: input 5 V from USB-C, output 3.3 V, current up to 0.5 A" in t
    assert "Chips U1 TPS62162 (buck converter) Connectors J1 USB-C, J2 pin header 2×5" in t
    assert "Checks not re-checked (KiCad was not available when this page was made)" in t
    # the run figures, reported by the submitter, who is named as they named themselves
    assert "Submitted by A. Person" in t and 'href="https://example.org/~a/"' in page
    assert "Status, models, cost, time and attempts: reported by the submitter." in t
    assert page.count("<dl") == 2 and page.index('class="plain facts"') < page.index("<dt>Status</dt>")
    old = text_of((out / "boards/old-design/index.html").read_text())
    assert "Submitted by @someone" in old and "Workflow predecessor workflow" in old
    assert 'href="https://github.com/someone"' in (out / "boards/old-design/index.html").read_text()
    # the order of the registry first; the archive of the submission is the download
    index = (out / "index.html").read_text()
    assert index.index("boards/old-design/") < index.index("boards/test-supply/")
    assert (out / "boards/test-supply/test-supply.zip").read_bytes() == (folder / "test-supply.zip").read_bytes()
    assert "Submit a board" in index and "reported by the submitter" in (out / "compare.html").read_text()
    e = json.loads((out / "boards/test-supply/entry.json").read_text())
    assert e["submission"]["submitter"] == {"name": "A. Person", "homepage": "https://example.org/~a/"}
    assert e["verified"]["kicad"] is None and "numbers" in e["reported"] and e["board_facts"]["pads"]["solder_joints"] == 33
    assert gallery.privacy_scan(out) == []
    # a submission that does not pass the check stops the build: nothing is published
    (subs / "test-supply/notes.txt").write_text("x")
    logs = []
    assert gallery.build(tmp_path / "site2", registry=reg, submissions=subs, verify=False, log=logs.append) == 2
    assert any("submission test-supply: notes.txt: not part of a submission" in l for l in logs)
    assert not (tmp_path / "site2/index.html").exists()


def test_check_reruns_erc_and_drc(tmp_path, monkeypatch, kicad):
    folder, code, log = submitted(tmp_path, monkeypatch)
    # the synthetic board has parts that its schematic does not have: board and schematic differ
    res = submission.check(folder, kicad=True, cache=tmp_path / "vcache")
    assert not res["ok"] and res["verify"]["erc"]["ok"] and not res["verify"]["drc"]["ok"]
    assert any(p.startswith("DRC with schematic parity: ") and "extra_footprint" in p for p in res["problems"])
    # a board that agrees with its schematic passes; a rule the project switches off is named
    (folder / "kicad/board.kicad_pcb").write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew") (generator_version "9.0")\n  (general (thickness 1.6))\n'
        '  (paper "A4")\n  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))\n  (net 0 "")\n'
        '  (gr_rect (start 100 100) (end 140 120) (stroke (width 0.1) (type default)) (fill no) (layer "Edge.Cuts"))\n)\n')
    (folder / "kicad/power.kicad_sch").write_text(SCH_POWER.split("  (symbol (lib_id")[0] + ")\n")
    (folder / "kicad/board.kicad_pro").write_text(json.dumps(
        {"board": {"design_settings": {"rule_severities": {"clearance": "ignore"}}}, "meta": {"version": 3}}))
    res = submission.check(folder, kicad=True, cache=tmp_path / "vcache")
    assert res["ok"], res["problems"]
    v = res["verify"]
    assert v["kicad"] and v["erc"]["errors"] == 0 and v["drc"]["parity"] == 0 and v["drc"]["ignored_beyond_defaults"] == ["clearance"]
    assert "DRC with schematic parity: the project switches off clearance" in res["notes"]
    assert any(l.startswith("  DRC with schematic parity: no errors") for l in submission.report(res))
    # the result is kept for the same files and KiCad version
    calls = []
    monkeypatch.setattr(submission, "recheck", lambda *a: calls.append(a))
    assert submission.check(folder, kicad=True, cache=tmp_path / "vcache")["verify"] == v and calls == []
    # the page says what was verified
    monkeypatch.undo()
    out, logs = tmp_path / "site", []
    assert gallery.build(out, submissions=folder.parent, verify=True, log=logs.append) == 0, logs
    t = text_of((out / "boards/test-supply/index.html").read_text())
    assert f"Checks ✓ ERC and DRC with schematic parity: no errors, verified (re-checked with KiCad {v['kicad']})" in t
    assert "the project switches off 1 rule that KiCad checks by default" in t


def test_user_names_of_a_ci_runner_are_no_private_data(monkeypatch):
    from agentic_pcb import tracking
    monkeypatch.setattr(tracking, "_private_tokens", lambda: [("/home/jane", "~"), ("root", "<user>"),
                                                              ("jane", "<user>")])
    assert bundle.findings("the root sheet of the schematic") == []
    assert bundle.findings("drawn by jane") == [("user name of this machine", 1)]


def test_board_block_of_a_registry_board(tmp_path):
    """The owner's own gallery (registry and collection): the same board block, without the marks of a submission."""
    cfg = project(tmp_path, inject=[], extra="\ngallery:\n  power: {output: \"3.3 V\"}\n")
    e, res, out = run(cfg)
    synthetic_board(cfg.parent / "hardware")
    site, logs = tmp_path / "site", []
    assert gallery.build(site, registry=registry(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent)}]),
                         render=False, log=logs.append) == 0, logs
    page = (site / "boards/test-supply/index.html").read_text()
    t = text_of(page)
    assert "Board 65 × 30 mm, 4 layers, 1.2 mm" in t and "Power 5 V, 3.3 V, 1.8 V, −5 V; stated: output 3.3 V" in t
    assert "Checks" not in t and "Submitted by" not in t and "reported by the submitter" not in t
    entry = json.loads((site / "boards/test-supply/entry.json").read_text())
    assert entry["board_facts"]["parts"]["total"] == 7 and "submission" not in entry
