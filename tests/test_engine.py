import json

import pytest

from conftest import make_project
from agentic_pcb.config import Project
from agentic_pcb.gates import Engine
from agentic_pcb.phases import validate

PHASES = """
phases:
  a:
    deps: []
    freeze: [limits.json]
    checks:
      - {check: nonempty, paths: [a.md], min_bytes: 1}
  b:
    deps: [a]
    checks:
      - {check: exists, paths: [b.md]}
  final:
    deps: [b]
    include: [a, b]
"""


def engine(cfg):
    return Engine(Project.load(config=cfg))


def test_graph_validation():
    assert validate({"a": {"deps": ["b"]}, "b": {"deps": ["a"]}})
    assert validate({"a": {"deps": ["zzz"]}})
    assert not validate({"a": {}, "b": {"deps": ["a"]}})


def test_ready_check_done_cycle(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    e = engine(cfg)
    assert e.state.ready(e.p.phases) == ["a"]
    ok, msg = e.done("a")
    assert not ok and "checks fail" in msg
    (root / "a.md").write_text("x")
    (root / "limits.json").write_text(json.dumps({"d.cir": {"gain": {"min": 10, "max": 20}}}))
    ok, msg = e.done("a")
    assert not ok and "VERDICT: PASS" in msg
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("review\n\nVERDICT: PASS\n")
    ok, msg = e.done("a")
    assert ok, msg
    assert e.state.ready(e.p.phases) == ["b"]
    # final includes the checks of a and b
    names = [c["check"] for c in e.p.gate_checks("final")]
    assert names == ["nonempty", "exists"]


def test_frozen_limits_tighten_ok_loosen_refused(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    (root / "a.md").write_text("x")
    lim = root / "limits.json"
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 10, "max": 20}}}))
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("VERDICT: PASS\n")
    (root / "b.md").write_text("b")
    (root / "reviews" / "b.md").write_text("VERDICT: PASS\n")
    e = engine(cfg)
    assert e.done("a")[0]
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 5, "max": 20}}}))      # loosened
    ok, msg = e.done("b")
    assert not ok and "frozen files changed" in msg
    ok, msg = e.refreeze("limits.json")                                          # no TTY in tests
    assert not ok and "loosens" in msg
    lim.write_text(json.dumps({"d.cir": {"gain": {"min": 12, "max": 18}, "noise": {"max": 1}}}))  # tightened
    ok, msg = e.refreeze("limits.json")
    assert ok, msg
    assert e.done("b")[0]


def test_blocked_after_attempt_limit(tmp_path):
    cfg = make_project(tmp_path, PHASES)
    root = cfg.parent
    (root / "a.md").write_text("x")
    (root / "limits.json").write_text("{}")
    (root / "reviews").mkdir()
    (root / "reviews" / "a.md").write_text("major: broken\nVERDICT: FAIL\n")
    e = engine(cfg)
    for _ in range(2):
        e.record_verdict("a")
    ok, msg = e.done("a")
    assert not ok and "blocked" in msg
    assert e.state.status("a") == "blocked"
    ev = [x for x in e.rec.events() if x["type"] == "review_verdict"]
    assert ev and ev[0]["findings"][0]["severity"] == "major"


def test_toolchain_gate_required_by_default_variant(tmp_path):
    cfg = make_project(tmp_path, PHASES, variant="name: strict\nrequire_toolchain_gate: true\n")
    ok, msg = engine(cfg).done("a")
    assert not ok and "agentic-pcb start" in msg


def test_variant_gates_add_remove_and_options(tmp_path):
    var = ("name: v\nrequire_toolchain_gate: false\ngates:\n  a:\n    remove: [nonempty]\n    add:\n"
           "      - {check: exists, paths: [z.md]}\ncheck_options:\n  exists: {kind: any}\n")
    e = engine(make_project(tmp_path, PHASES, variant=var))
    assert e.p.gate_checks("a") == [{"check": "exists", "paths": ["z.md"], "kind": "any"}]


def test_unknown_phase_raises(tmp_path):
    e = engine(make_project(tmp_path, PHASES))
    with pytest.raises(KeyError):
        e.run_checks("nope")


# ---------------------------------------------------------------- limits of the device from the project file
PARAM_PHASES = """
phases:
  docs:
    deps: []
    checks:
      - {check: cost_summary, file: cost.json, from: design.cost, require: [units, hard_limit, target, currency]}
"""


def test_check_parameters_come_from_the_project_file(tmp_path):
    cfg = make_project(tmp_path, PARAM_PHASES, extra="design:\n  cost: {units: 10, hard_limit: 25, target: 20, "
                                                     "currency: USD}\n")
    e = engine(cfg)
    c = e.p.gate_checks("docs")[0]
    assert c == {"check": "cost_summary", "file": "cost.json", "units": 10, "hard_limit": 25, "target": 20,
                 "currency": "USD"}
    assert e.p.missing_parameters() == []
    (cfg.parent / "cost.json").write_text(json.dumps({"units": 10, "per_unit_usd": 24.5}))
    ok, res = e.run_checks("docs")
    assert ok and any("above the USD 20 target" in r.name for r in res if r.warning)
    (cfg.parent / "cost.json").write_text(json.dumps({"units": 10, "per_unit_usd": 25.5}))
    ok, res = e.run_checks("docs")
    assert not ok and any("USD 25 (hard limit)" in r.name for r in res if not r.ok)
    # a figure in another currency is not accepted as the SPEC's currency
    (cfg.parent / "cost.json").write_text(json.dumps({"units": 10, "per_unit_chf": 1.0}))
    assert not e.run_checks("docs")[0]
    (cfg.parent / "cost.json").write_text(json.dumps({"units": 10, "per_unit": 9.0, "currency": "usd"}))
    assert e.run_checks("docs")[0]


def test_run_does_not_start_while_a_required_limit_is_missing(tmp_path):
    cfg = make_project(tmp_path, PARAM_PHASES, extra="design:\n  cost: {units: 5, hard_limit: null, currency: EUR}\n")
    e = engine(cfg)
    assert e.p.gate_checks("docs")[0] == {"check": "project_parameters", "needed_by": "cost_summary",
                                          "source": "design.cost", "missing": ["hard_limit", "target"]}
    ok, res = e.start()
    assert not ok and e.state.data["run"] is None
    bad = [r for r in res if not r.ok]
    assert len(bad) == 1 and "design.cost.hard_limit, design.cost.target" in bad[0].detail
    ok, res = e.run_checks("docs")
    assert not ok                                    # and the gate itself fails, it is never skipped


def test_general_profile_gates_cost_and_stackup(tmp_path, capsys):
    """`init` writes the design block; without the device's cost limits the run does not start."""
    from agentic_pcb.cli import main
    root = tmp_path / "dev"
    assert main(["init", str(root)]) == 0
    text = (root / "agentic-pcb.yaml").read_text()
    assert "design:" in text and "hard_limit: null" in text and "copper_layers:" in text
    p = Project.load(config=root / "agentic-pcb.yaml")
    missing = p.missing_parameters()
    assert [m["needed_by"] for m in missing] == ["cost_summary"]
    assert missing[0]["missing"] == ["units", "hard_limit", "target", "currency"]
    stack = [c for c in p.gate_checks("pcb") if c["check"] == "board_stackup"][0]
    assert stack["copper_layers"] == [2, 4] and stack["gnd_plane_min_layers"] == 4 and stack["split_plane_layer"] is None
    assert [c for c in p.gate_checks("jlcpcb") if c["check"] == "jlcpcb_package"][0]["max_extended"] == 15
    (root / "agentic-pcb.yaml").write_text(text.replace("units: null", "units: 5").replace("target: null", "target: 20")
                                           .replace("hard_limit: null", "hard_limit: 30")
                                           .replace("currency: null", "currency: CHF"))
    p = Project.load(config=root / "agentic-pcb.yaml")
    assert p.missing_parameters() == []
    cost = [c for c in p.gate_checks("final") if c["check"] == "cost_summary"][0]
    assert (cost["units"], cost["hard_limit"], cost["target"], cost["currency"]) == (5, 30, 20, "CHF")
    # the reference profile is untouched: fixed values, no project block needed
    audio = tmp_path / "audio"
    assert main(["init", str(audio), "--profile", "mixed-signal-audio"]) == 0
    pa = Project.load(config=audio / "agentic-pcb.yaml")
    assert pa.missing_parameters() == [] and "design:" not in (audio / "agentic-pcb.yaml").read_text()
    c = [c for c in pa.gate_checks("docs") if c["check"] == "cost_summary"][0]
    assert c == {"check": "cost_summary", "file": "docs/cost_summary.json", "units": 5, "hard_limit": 80, "target": 60}


BOARD = """(kicad_pcb (version 20241229) (generator "test")
  (layers {layers} (25 "Edge.Cuts" user))
  (gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts"))
)
"""


def board_project(tmp_path, n_layers):
    names = ["F.Cu"] + [f"In{i}.Cu" for i in range(1, n_layers - 1)] + ["B.Cu"]
    cfg = make_project(tmp_path, """
phases:
  pcb:
    deps: []
    checks:
      - {check: board_stackup, pcb: board.kicad_pcb, from: design.board, require: [copper_layers, max_outline_mm],
         gnd_plane_layer: In1.Cu, gnd_plane_min_layers: 4, split_plane_layer: null, top_side_only: true}
  rel:
    deps: []
    checks:
      - {check: jlcpcb_package, dir: jlcpcb, inner_layers: auto, pcb: board.kicad_pcb}
""", extra="design:\n  board: {copper_layers: [2, 4], max_outline_mm: [40, 25]}\n")
    layers = " ".join(f'({i} "{n}" signal)' for i, n in enumerate(names))
    (cfg.parent / "board.kicad_pcb").write_text(BOARD.format(layers=layers))
    return cfg


def test_two_layer_board_passes_the_general_board_and_package_rules(tmp_path):
    import zipfile
    cfg = board_project(tmp_path, 2)
    e = engine(cfg)
    ok, res = e.run_checks("pcb")
    assert ok, [r.name for r in res if not r.ok]            # 2 of [2, 4] layers, no inner GND plane demanded
    names = [r.name for r in res]
    assert "copper layers: one of 2, 4" in names and not any("In1.Cu" in n for n in names)
    (cfg.parent / "jlcpcb").mkdir()
    with zipfile.ZipFile(cfg.parent / "jlcpcb" / "gerbers.zip", "w") as z:
        for n in ("b-F_Cu.gtl", "b-B_Cu.gbl", "b-Edge_Cuts.gm1", "b.drl"):
            z.writestr(n, "x")
    _, res = e.run_checks("rel")
    assert not any("gerbers contain inner layers" in r.name for r in res)   # none required for 2 layers
    assert any(r.name == "gerbers contain drill file" and r.ok for r in res)


def test_four_layer_board_needs_its_ground_plane_and_inner_gerbers(tmp_path):
    import zipfile
    cfg = board_project(tmp_path, 4)
    e = engine(cfg)
    ok, res = e.run_checks("pcb")
    assert not ok and any("In1.Cu: only GND zone(s)" in r.name for r in res if not r.ok)
    (cfg.parent / "jlcpcb").mkdir()
    with zipfile.ZipFile(cfg.parent / "jlcpcb" / "gerbers.zip", "w") as z:
        for n in ("b-F_Cu.gtl", "b-B_Cu.gbl", "b-Edge_Cuts.gm1", "b.drl"):
            z.writestr(n, "x")
    _, res = e.run_checks("rel")
    assert any("gerbers contain inner layers In1/In2" in r.name and not r.ok for r in res)
    # a board with 6 layers is outside the allowed counts
    cfg6 = board_project(tmp_path / "six", 6) if (tmp_path / "six").mkdir() is None else None
    _, res = engine(cfg6).run_checks("pcb")
    assert any(r.name == "copper layers: one of 2, 4" and not r.ok for r in res)


def test_a_role_or_variant_named_like_a_folder_of_the_project_is_still_found(tmp_path, monkeypatch):
    """`agentic-pcb start` in a project that already has docs/ and firmware/ looked up the role 'docs'
    and got the folder (found by the replay of the reference design, 2026-12-18)."""
    from agentic_pcb.config import find_resource
    from agentic_pcb.tracking import run_config
    for d in ("docs", "firmware", "default"):
        (tmp_path / d).mkdir()
    monkeypatch.chdir(tmp_path)
    assert find_resource("agents", "docs").name == "docs.md"
    assert find_resource("variants", "default").name == "default.yaml"
    (tmp_path / "p").mkdir()
    cfg = make_project(tmp_path / "p", "phases:\n  a:\n    agent: docs\n    deps: []\n    checks: []\n")
    prof = tmp_path / "p" / "profile" / "profile.yaml"
    prof.write_text(prof.read_text() + "roles: [docs, firmware]\n")
    conf = run_config(Engine(Project.load(config=cfg)))
    assert {"agents/docs.md", "agents/firmware.md", "agents/reviewer.md"} <= set(conf["prompt_sha256"])


def test_spec_files_are_frozen_and_the_specs_simulation_limits_gate_the_schematic(tmp_path):
    """`init --spec-dir`: the files of the spec are frozen at start, and gates listed in the spec's
    project.yaml are added to the phase after the variant's (a variant cannot drop them)."""
    from agentic_pcb.cli import main
    from conftest import REPO
    root = tmp_path / "board"
    assert main(["init", str(root), "--spec-dir", str(REPO / "bench/specs/05-usb-mic-preamp"),
                 "--variant-name", "baseline-bass-interface"]) == 0
    p = Project.load(config=root / "agentic-pcb.yaml")
    assert p.raw["freeze"] == ["spec/acceptance.md", "spec/limits.json", "spec/sim_limits.json"]
    sims = [c for c in p.gate_checks("schematic") if c["check"] == "ngspice_meas"]
    assert sims == [{"check": "ngspice_meas", "sim_dir": "{sim}", "limits": "spec/sim_limits.json", "min_decks": 3}]
    assert [c["check"] for c in p.gate_checks("schematic")][-1] == "ngspice_meas"       # after the variant's gates
    p.variant.require_toolchain_gate = False
    e = Engine(p)
    e.p.profile.pop("toolchain_policy", None)
    ok, _ = e.start(offline=True)
    assert ok and {"SPEC.md", "agentic-pcb.yaml", "spec/limits.json", "spec/sim_limits.json",
                   "spec/acceptance.md"} <= set(e.frozen.data)
    (root / "spec" / "sim_limits.json").write_text("{}\n")                               # an agent loosens the limits
    ok, msg = e.done("architecture")
    assert not ok and "frozen files changed" in msg and "spec/sim_limits.json" in msg
    # a gate for a phase that does not exist is an error, not silently nothing
    cfg = root / "agentic-pcb.yaml"
    cfg.write_text(cfg.read_text().replace("  schematic:\n    add:", "  schematics:\n    add:"))
    with pytest.raises(ValueError, match="unknown phase"):
        Project.load(config=cfg)


def test_a_profile_extends_another(tmp_path):
    """mcu-board is built on general: phases, limits from the project file, files and rules are inherited;
    its own checks are added; the audio profile (no `extends`) is untouched."""
    from agentic_pcb import rules
    from agentic_pcb.cli import main
    from agentic_pcb.config import load_profile
    root = tmp_path / "board"
    assert main(["init", str(root), "--profile", "mcu-board"]) == 0
    p = Project.load(config=root / "agentic-pcb.yaml")
    general = Project.load(config=_init(tmp_path / "g", "general"))
    assert list(p.phases) == list(general.phases) and p.profile["name"] == "mcu-board"
    assert [d.name for d in p.profile_dirs] == ["mcu-board", "general"]
    assert p.profile["freeze"] == general.profile["freeze"] and p.profile["roles"] == general.profile["roles"]
    sch, gsch = p.phases["schematic"]["checks"], general.phases["schematic"]["checks"]
    assert sch[:len(gsch)] == gsch and sch[len(gsch):] == [{"check": "nonempty", "paths": ["docs/04_mcu_pin_map.md"]}]
    assert {"erc", "schematic_readability"} <= {c["check"] for c in p.gate_checks("schematic")}   # variant gates on top
    assert p.phases["firmware"]["checks"] == [{"check": "firmware", "dir": "firmware", "required": True}]
    assert p.phases["firmware"]["deps"] == ["schematic"] and p.gate_checks("pcb") == general.gate_checks("pcb")
    assert p.raw["design"]["board"]["max_outline_mm"] == [100, 100]              # general's design defaults
    assert (root / "SPEC.md").read_text() == general.profile_file("spec_template.md").read_text()
    assert p.profile_file("toolchain.yaml").parent.name == "general"
    text = rules.render_agents_md(p)
    assert 0 < text.index("## Profile rules: general") < text.index("## Profile rules: mcu-board")
    audio = load_profile("mixed-signal-audio")
    assert [d.name for d in audio[0]] == ["mixed-signal-audio"] and "extends" not in audio[1]
    # a profile that extends itself is an error
    loop = tmp_path / "loop"
    loop.mkdir()
    (loop / "profile.yaml").write_text(f"name: loop\nextends: {loop}\n")
    with pytest.raises(ValueError, match="extends itself"):
        load_profile(str(loop))


def _init(root, profile):
    from agentic_pcb.cli import main
    assert main(["init", str(root), "--profile", profile]) == 0
    return root / "agentic-pcb.yaml"


def test_firmware_can_be_required(tmp_path):
    from agentic_pcb import checks as C
    cfg = make_project(tmp_path, "phases:\n  firmware:\n    agent: firmware\n    deps: []\n    checks: []\n")
    root = cfg.parent
    (root / "firmware").mkdir()
    (root / "firmware" / "NOT_NEEDED.md").write_text("no programmable part on this board: " + "x" * 200 + "\n")
    e = Engine(Project.load(config=cfg))

    def run(**kw):
        ctx = e.context()
        C.run_check(ctx, "firmware", {"dir": "firmware", **kw})
        return ctx.results
    assert all(r.ok for r in run())                                              # the note is enough by default
    bad = [r for r in run(required=True) if not r.ok]
    assert any("firmware is required" in r.name for r in bad)                    # not on a device type with firmware
    (root / "firmware" / "NOT_NEEDED.md").unlink()
    (root / "firmware" / "README.md").write_text("how to build and flash: " + "x" * 200 + "\n")
    (root / "firmware" / "build.sh").write_text("echo built\n")
    assert all(r.ok for r in run(required=True))
