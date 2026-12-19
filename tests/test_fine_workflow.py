"""The finer workflow (profile general-fine, docs/workflow_fine.md): profile composition, scope, the review policy
of a variant (a cheaper reviewer or the gates alone per phase), and the gates of the new phases (requirements,
key parts, simulation limits against the spec, placement), each on small synthetic files and boards."""
import csv
import json
import sqlite3
from pathlib import Path

import pytest
import yaml
from conftest import REPO, make_project

from agentic_pcb import checks as C
from agentic_pcb import driver, launcher, rules
from agentic_pcb.checks.requirements import spec_requirements
from agentic_pcb.cli import main
from agentic_pcb.config import Project, Variant, load_profile
from agentic_pcb.freeze import Frozen
from agentic_pcb.gates import Engine

FINE = ["requirements", "architecture", "parts", "schematic", "simulation", "placement", "routing", "firmware",
        "release", "docs", "final"]
SPEC01 = REPO / "bench/specs/01-usbc-3v3-supply"


def init(tmp_path, *extra, variant="pilot-fine", name="p"):
    root = tmp_path / name
    assert main(["init", str(root), "--profile", "general-fine", "--variant-name", variant,
                 "--spec-dir", str(SPEC01), *extra]) == 0
    return root / "agentic-pcb.yaml"


def run(ctx_root, check, params=None, state_dir=None):
    ctx = C.Context(root=ctx_root, build=ctx_root / "build", paths={"sim": "sim", "pcb": "board.kicad_pcb"},
                    state_dir=state_dir)
    C.run_check(ctx, check, params or {})
    return ctx.results


def by_name(results):
    return {r.name: r for r in results}


# ------------------------------------------------------------------ the profile

def test_general_fine_extends_general_with_smaller_phases(tmp_path):
    _, prof, phases = load_profile("general-fine")
    assert list(phases) == FINE and prof["extends"] == "general"
    _, _, general = load_profile("general")
    assert list(general) == ["architecture", "schematic", "pcb", "firmware", "release", "docs", "final"]
    # general's pcb phase, every board gate included, is the routing phase; "pcb" stays a name for it
    assert phases["routing"]["aliases"] == ["pcb"] and phases["routing"]["agent"] == "layout"
    assert phases["routing"]["checks"][:-1] == general["pcb"]["checks"]
    assert phases["routing"]["checks"][-1]["check"] == "placement"
    assert phases["release"]["deps"] == ["routing"] and phases["firmware"]["deps"] == ["schematic"]
    assert phases["architecture"]["checks"] == general["architecture"]["checks"]
    assert phases["schematic"]["checks"] == general["schematic"]["checks"]
    assert phases["final"]["include"] == [n for n in FINE if n != "final"]
    deps = {n: p.get("deps") for n, p in phases.items()}
    assert deps["requirements"] == [] and deps["architecture"] == ["requirements"] and deps["parts"] == ["architecture"]
    assert deps["schematic"] == ["parts"] and deps["simulation"] == ["schematic"] and deps["placement"] == ["simulation"]
    assert deps["routing"] == ["placement"]
    assert phases["simulation"]["freeze"] == ["{sim}/limits.json"]


def test_a_fine_project_keeps_the_variant_gates_of_pcb_for_routing(tmp_path):
    p = Project.load(config=init(tmp_path))
    assert p.phase_key("pcb") == "routing"                     # `agentic-pcb check pcb` means routing
    routing = [c["check"] for c in p.gate_checks("routing")]
    assert "project_hygiene" in routing and "drc" in routing and "silkscreen_refs" in routing  # default's pcb gate
    assert [c["check"] for c in p.gate_checks("placement")] == ["nonempty", "schematic_parity", "footprint_overlap",
                                                                "models_3d", "placement", "board_stackup"]
    kp = next(c for c in p.gate_checks("parts") if c["check"] == "key_parts")
    assert (kp["units"], kp["max_extended"], kp["source"], kp["house"], kp["assembly"]) == (5, 2, "jlcpcb", "jlcpcb",
                                                                                           "house")
    st = next(c for c in p.gate_checks("placement") if c["check"] == "board_stackup")
    assert st["gnd_plane_layer"] is None and st["max_outline_mm"] == [40, 25] and st["copper_layers"] == 2
    sim = [c["check"] for c in p.gate_checks("simulation")]
    assert sim[-2:] == ["ngspice_meas", "sim_limits_spec"] and "erc" in sim      # the schematic gate runs again
    assert p.missing_parameters() == []


def test_rename_remove_and_order_are_checked(tmp_path):
    def profile(phases_yaml, extends="general"):
        d = tmp_path / f"prof{len(list(tmp_path.iterdir()))}"
        d.mkdir()
        (d / "profile.yaml").write_text(f"name: t\n" + (f"extends: {extends}\n" if extends else ""))
        (d / "phases.yaml").write_text(phases_yaml)
        return str(d)
    with pytest.raises(ValueError, match="'nope' is not a phase"):
        load_profile(profile("rename_phases: {nope: x}\nphases: {}\n"))
    with pytest.raises(ValueError, match="'gone' is not a phase"):
        load_profile(profile("remove_phases: [gone]\nphases: {}\n"))
    with pytest.raises(ValueError, match="need a profile to extend"):
        load_profile(profile("remove_phases: [a]\nphases: {a: {deps: []}}\n", extends=None))
    _, _, ph = load_profile(profile("remove_phases: [firmware]\norder: [docs]\nphases: {}\n"))
    assert list(ph)[0] == "docs" and "firmware" not in ph and ph["docs"]["deps"] == ["release", "firmware"]
    # a dependency on a removed phase is an invalid graph: the engine refuses it
    cfg = tmp_path / "proj/agentic-pcb.yaml"
    cfg.parent.mkdir()
    cfg.write_text(f"profile: {profile('remove_phases: [firmware]')}\nvariant: default\n")
    (cfg.parent / "SPEC.md").write_text("x\n")
    with pytest.raises(ValueError, match="unknown phase 'firmware'"):
        Engine(Project.load(config=cfg))


@pytest.mark.parametrize("level, phases, final_deps", [
    ("schematic", ["requirements", "architecture", "parts", "schematic", "simulation", "final"],
     ["simulation", "schematic"]),
    ("pcb", ["requirements", "architecture", "parts", "schematic", "simulation", "placement", "routing", "final"],
     ["routing", "schematic"]),
    ("release", [n for n in FINE if n not in ("firmware", "docs")], ["release", "schematic"]),
    ("full", FINE, ["docs"]),
])
def test_scope_of_a_fine_project(tmp_path, level, phases, final_deps):
    p = Project.load(config=init(tmp_path, "--scope", level))
    assert list(p.phases) == phases and p.phases["final"]["deps"] == final_deps
    assert p.phases["final"]["include"] == [n for n in phases if n != "final"]
    assert Engine(p).state.ready(p.phases) == ["requirements"]


def test_the_gallery_reads_a_fine_project(tmp_path):
    """Read-only use of the gallery code: an entry of a fine project lists its eleven phases in order."""
    from agentic_pcb.gallery.entry import snapshot_run
    p = Project.load(config=init(tmp_path))
    entry = snapshot_run(None, None, project=p)
    assert [ph["name"] for ph in entry["phases"]] == FINE
    assert entry["status"]["phases_total"] == 11


# ------------------------------------------------------------------ the review policy

def test_review_role_per_phase(tmp_path):
    p = Project.load(config=init(tmp_path))
    roles = {n: p.review_role(n) for n in p.phases}
    assert roles == {"requirements": "reviewer-light", "architecture": "reviewer", "parts": "reviewer-light",
                     "schematic": "reviewer", "simulation": "reviewer-light", "placement": "reviewer-light",
                     "routing": "reviewer", "firmware": "reviewer", "release": "reviewer", "docs": "reviewer",
                     "final": "reviewer"}
    assert p.variant.role("reviewer-light")["model"] == "sonnet" and p.variant.role("reviewer")["model"] == "opus"
    g = Project.load(config=init(tmp_path, variant="pilot-fine-gates", name="g"))
    assert [n for n in g.phases if g.review_role(n) is None] == ["requirements", "parts", "simulation", "placement"]
    # without a policy: the reviewer, for every phase (as before)
    d = Project.load(config=init(tmp_path, variant="default", name="d"))
    assert {d.review_role(n) for n in d.phases} == {"reviewer"}
    # a policy may name a phase by an old name; the final review cannot be switched off
    cfg = init(tmp_path, variant="default", name="o")
    cfg.write_text(cfg.read_text() + "\nvariant_overrides: {review_policy: {pcb: gates}}\n")
    assert Project.load(config=cfg).review_role("routing") is None
    cfg.write_text(cfg.read_text().replace("{pcb: gates}", "{final: gates}"))
    with pytest.raises(ValueError, match="phase 'final' has no work of its own"):
        Project.load(config=cfg)


def test_pilot_fine_matches_pilot(tmp_path):
    pilot, fine = Variant.load("pilot"), Variant.load("pilot-fine")
    for k in ("max_attempts", "budget_usd_per_run", "budget_usd_per_month", "budget_usd_per_provider_month",
              "check_options", "prompt_fragments", "reviewer", "gates"):
        assert getattr(fine, k) == getattr(pilot, k), k
    assert fine.raw["driver"] == pilot.raw["driver"]
    for role in ("default", "architect", "schematic", "layout", "release", "docs", "firmware", "reviewer"):
        assert fine.role(role) == pilot.role(role), role
    assert {fine.role(r)["model"] for r in ("requirements", "parts", "simulation", "placement")} == {"sonnet"}
    assert fine.role("reviewer-light")["model"] == "sonnet" and fine.role("reviewer")["model"] == "opus"


def test_dry_run_plan_and_prompts_of_a_fine_project(tmp_path, capsys):
    cfg = init(tmp_path)
    assert main(["--config", str(cfg), "run"]) == 0
    out = capsys.readouterr().out
    blocks = {b.split()[0]: b for b in out.split("\n\n") if b.strip() and b.split()[0] in FINE}
    assert list(blocks) == FINE
    assert "review: role reviewer-light -> claude-sdk (model sonnet" in blocks["requirements"]
    assert "review: role reviewer -> claude-sdk (model opus" in blocks["schematic"]
    assert "gate:   requirements_trace" in blocks["requirements"] and "key_parts" in blocks["parts"]
    assert "dry run: nothing was started" in out
    e = Engine(Project.load(config=cfg))
    assert e.state.data["run"] is None
    # the brief reaches the work and the review prompt; the light reviewer gets the read-only template
    p = e.p
    assert "docs/00_requirements.md" in launcher.work_prompt(p, "requirements", "requirements")
    assert "What this phase is to produce" in launcher.review_prompt(p, "placement")
    plan = launcher.plan(p, "reviewer-light", "parts", "x")
    assert "Read,Grep,Glob" in plan.shell() and "Edit" not in plan.shell().split("--allowed-tools", 1)[1]
    assert "| requirements | requirements | - | reviewer-light |" in rules.render_agents_md(p)
    # the review command takes the policy's role
    assert main(["--config", str(cfg), "review", "parts"]) == 0
    assert "as reviewer-light for phase 'parts'" in capsys.readouterr().out
    g = init(tmp_path, variant="pilot-fine-gates", name="g")
    assert main(["--config", str(g), "run"]) == 0
    assert out.count("review: none") == 0 and capsys.readouterr().out.count("review: none: the gate checks decide") == 4
    assert main(["--config", str(g), "review", "parts"]) == 0
    assert "no review session" in capsys.readouterr().out
    assert "its gate checks only" in rules.render_agents_md(Project.load(config=g))


PHASES = """
phases:
  a: {agent: architect, deps: [], checks: [{check: nonempty, paths: [docs/a.md], min_bytes: 5}]}
  b: {agent: schematic, deps: [a], checks: [{check: nonempty, paths: [docs/b.md], min_bytes: 5}]}
  final: {agent: reviewer, deps: [b], include: [a, b]}
"""


def replay_variant(src, policy, inject=()):
    return yaml.safe_dump({"name": "policy-test", "require_toolchain_gate": False, "git_snapshots": False,
                           "max_attempts": 2, "roles": {"default": {"agent": "replay"}}, "review_policy": policy,
                           "replay": {"source": str(src), "inject": list(inject),
                                      "manifest": {"name": "t", "phases": {"a": {"copy": ["docs/a.md"]},
                                                                           "b": {"copy": ["docs/b.md"]}}}}})


def test_driver_follows_the_review_policy(tmp_path):
    src = tmp_path / "recorded/docs"
    src.mkdir(parents=True)
    (src / "a.md").write_text("phase a output\n")
    (src / "b.md").write_text("phase b output\n")
    cfg = make_project(tmp_path, PHASES, replay_variant(src.parent, {"a": "gates", "b": "reviewer-light"}))
    e = Engine(Project.load(config=cfg))
    lines = []
    res = driver.Driver(e, execute=True, out=lines.append).run()
    assert res["status"] == "complete", lines
    reviews = [(ev["phase"], ev["role"]) for ev in e.rec.events() if ev["type"] == "session_start" and ev["kind"] == "review"]
    assert reviews == [("b", "reviewer-light"), ("final", "reviewer")]           # no review session for a
    verdicts = {ev["phase"]: ev for ev in e.rec.events() if ev["type"] == "review_verdict"}
    assert verdicts["a"]["reviewer"] == "gates" and verdicts["a"]["verdict"] == "PASS" and verdicts["a"]["attempt"] == 1
    assert verdicts["b"]["reviewer"] == "reviewer-light" and verdicts["final"]["reviewer"] == "reviewer"
    assert e.state.data["phases"]["a"]["attempts"] == 1 and not (cfg.parent / "reviews/a.md").exists()
    assert "[a] no review session (review policy: gates only)" in lines


def test_a_gates_only_phase_fails_like_any_other_and_is_bounded(tmp_path):
    src = tmp_path / "recorded/docs"
    src.mkdir(parents=True)
    (src / "a.md").write_text("phase a output\n")
    cfg = make_project(tmp_path, PHASES, replay_variant(src.parent, {"a": "gates"},
                                                        inject=[{"phase": "a", "attempt": 1, "omit": ["docs/a.md"]}]))
    e = Engine(Project.load(config=cfg))
    res = driver.Driver(e, execute=True, out=lambda *_: None, only=["a"]).run()
    assert res["status"] == "target-reached"
    assert e.state.data["phases"]["a"]["attempts"] == 2              # one failed gate, one gate pass
    # done by hand, without a review file: accepted once the checks pass, counted as an attempt
    (tmp_path / "manual").mkdir()
    cfg2 = make_project(tmp_path / "manual", PHASES, replay_variant(src.parent, {"a": "gates"}))
    e2 = Engine(Project.load(config=cfg2))
    assert e2.done("a")[0] is False                                  # checks fail: nothing written yet
    (cfg2.parent / "docs").mkdir()
    (cfg2.parent / "docs/a.md").write_text("by hand, long enough\n")
    ok, msg = e2.done("a")
    assert ok, msg
    assert e2.state.data["phases"]["a"]["attempts"] == 1 and e2.state.data["phases"]["a"]["last_verdict"] == "GATES PASS"
    assert e2.done("b")[0] is False                                  # b still needs its review verdict


# ------------------------------------------------------------------ requirements gate

SPEC = """# SPEC: test
## 2. Functions
2.1 **must** Supply 3.3 V.
2.2 **should** Show an LED.
| # | quantity | limit |
|---|---|---|
| 5.1 **must** | output voltage | 3.2 V to 3.4 V |
| 5.2 **must** | ripple | <= 20 mV |
9.1 **must** Outline at most 40 x 25 mm.
"""
REQS = """# Requirements
| ID | SPEC | Requirement | Verification |
|---|---|---|---|
| R1 | 2.1 | 3.3 V output from a 5 V USB-C source | bench test A1 |
| R2 | 5.1 | output 3.20 to 3.40 V over load and input range | simulation (sim/load.cir) and bench test A2 |
| R3 | 5.2 | ripple at most 20 mV peak to peak at 500 mA | simulation, oscilloscope |
| R4 | 9.1 | board outline at most 40 x 25 mm | gate check board_stackup, calipers |
"""


def test_spec_requirements_of_a_bench_spec():
    reqs = spec_requirements((SPEC01 / "SPEC.md").read_text())
    assert [n for n, lv in reqs.items() if lv == "should"] == ["2.4", "5.8", "7.2", "9.2"]
    assert len([n for n, lv in reqs.items() if lv == "must"]) == 22 and reqs["5.7"] == "must" and reqs["1.1"] is None


@pytest.mark.parametrize("change, failing", [
    ({}, []),
    ({"| R4 | 9.1 |": "| R4 | 9.3 |"}, ["every requirement names SPEC numbers", "every must of SPEC.md"]),
    ({"| R3 |": "| R2 |"}, ["unique number"]),
    ({"| R3 |": "| three |"}, ["unique number"]),
    ({"gate check board_stackup, calipers": "fine"}, ["says how it is verified"]),
    ({"| R1 | 2.1 | 3.3 V output from a 5 V USB-C source |": "| R1 | 2.1 | |"}, ["written out"]),
    ({"| ID | SPEC |": "| Number | Section |"}, ["requirements table"]),
])
def test_requirements_trace(tmp_path, change, failing):
    text = REQS
    for a, b in change.items():
        text = text.replace(a, b)
    (tmp_path / "SPEC.md").write_text(SPEC)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/00_requirements.md").write_text(text)
    res = run(tmp_path, "requirements_trace")
    bad = [r.name for r in res if not r.ok]
    assert len(bad) == len(failing) and all(any(f in b for b in bad) for f in failing), bad
    if not failing:
        assert any(r.warning and "2.2" in r.detail for r in res)            # the should without a requirement


# ------------------------------------------------------------------ parts gate

def catalogue(path, rows, date="2026-11-26"):
    con = sqlite3.connect(path)
    con.execute("""CREATE VIRTUAL TABLE parts using fts5('LCSC Part','First Category','Second Category','MFR.Part',
        'Package','Solder Joint' unindexed,'Manufacturer','Library Type','Description','Datasheet' unindexed,
        'Price' unindexed,'Stock' unindexed, tokenize="trigram")""")
    con.execute("CREATE TABLE meta('filename','size','partcount','date','last_update')")
    con.execute("INSERT INTO meta VALUES('cache.sqlite3', 1, ?, ?, '')", (len(rows), date))
    con.executemany("INSERT INTO parts VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(n, "", "", mpn, "", "", "", lib, "", "", "1-9:0.1", str(stock)) for n, mpn, lib, stock in rows])
    con.commit()
    con.close()
    return path


CAT = [("C1001", "AP62200WU-7", "Extended", 19666), ("C1002", "TYPE-C-31-M-12", "Extended", 400000),
       ("C1003", "MWSA0518S-3R3MT", "Extended", 8000), ("C1004", "CL21A106KAYNNNE", "Basic", 9000000),
       ("C1005", "RARE-PART", "Basic", 20)]
PARTS = [{"Ref": "U1", "Function": "buck", "MPN": "AP62200WU-7", "Catalogue": "C1001", "Qty": "1", "Fitted": "house"},
         {"Ref": "J1", "Function": "USB-C", "MPN": "TYPE-C-31-M-12", "Catalogue": "C1002", "Qty": "1", "Fitted": ""},
         {"Ref": "L1", "Function": "inductor", "MPN": "MWSA0518S-3R3MT", "Catalogue": "C1003", "Qty": "1",
          "Fitted": "hand"},
         {"Ref": "C1", "Function": "input cap", "MPN": "CL21A106KAYNNNE", "Catalogue": "C1004", "Qty": "2",
          "Fitted": "house"}]


def write_parts(root, rows, extra_cols=()):
    (root / "docs").mkdir(exist_ok=True)
    cols = ["Ref", "Function", "MPN", "Catalogue", "Qty", "Datasheet", "Fitted", *extra_cols]
    with open(root / "docs/03_key_parts.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({"Datasheet": "https://example.invalid/ds.pdf", **r})


@pytest.mark.parametrize("edit, failing", [
    (lambda rows: rows, []),
    (lambda rows: [{**rows[0], "Catalogue": "C9999"}] + rows[1:], ["exists in the catalogue"]),
    (lambda rows: [{**rows[0], "MPN": "TPS54202"}] + rows[1:], ["the part named by the MPN"]),
    (lambda rows: rows + [{"Ref": "U2", "MPN": "RARE-PART", "Catalogue": "C1005", "Qty": "1"}], ["catalogue stock"]),
    (lambda rows: [{**rows[2], "Fitted": "house"}] + rows[:2] + rows[3:], ["at most 2 Extended"]),
    (lambda rows: [{**rows[0], "Datasheet": ""}] + rows[1:], ["datasheet link"]),
    (lambda rows: [{**rows[0], "Catalogue": ""}] + rows[1:], ["has an LCSC number"]),
    (lambda rows: [{**rows[0], "Qty": "x"}] + rows[1:], ["quantity per board"]),
])
def test_key_parts_against_the_catalogue(tmp_path, edit, failing):
    db = catalogue(tmp_path / "parts.db", CAT)
    write_parts(tmp_path, edit([dict(r) for r in PARTS]))
    res = run(tmp_path, "key_parts", {"units": 5, "max_extended": 2, "db": str(db), "max_snapshot_age_days": 0})
    bad = [r.name for r in res if not r.ok]
    assert len(bad) == len(failing) and all(any(f in b for b in bad) for f in failing), bad


def test_key_parts_library_class_and_missing_catalogue(tmp_path, monkeypatch):
    db = catalogue(tmp_path / "parts.db", CAT, date="2020-01-01")
    write_parts(tmp_path, [{**PARTS[0], "Library": "Basic"}, PARTS[3]], extra_cols=("Library",))
    res = run(tmp_path, "key_parts", {"units": 5, "max_extended": 2, "db": str(db)})
    assert [r.name for r in res if not r.ok] == ["docs/03_key_parts.csv: Basic/Extended as stated matches the catalogue"]
    assert any(r.warning and "older than 60 days" in r.name for r in res)
    from agentic_pcb import parts
    monkeypatch.setenv("AGENTIC_PCB_PARTS_DB", str(tmp_path / "none.db"))
    monkeypatch.setattr(parts, "DEFAULT_DB", tmp_path / "none2.db")
    res = run(tmp_path, "key_parts", {"units": 5, "max_extended": 2})
    assert [r.name for r in res if not r.ok] == ["local parts catalogue found (agentic-pcb parts)"]


def test_key_parts_from_a_supplier_page(tmp_path):
    rows = [{"Ref": "U1", "MPN": "LT3045", "Catalogue": "584-LT3045EDD", "Qty": "1",
             "Source": "https://www.mouser.com/ProductDetail/584-LT3045EDD", "Checked": "2026-12-19", "Stock": "2,500"},
            {"Ref": "J1", "MPN": "XYZ", "Catalogue": "123", "Qty": "1", "Source": "", "Checked": "unverified",
             "Stock": ""}]
    write_parts(tmp_path, rows, extra_cols=("Source", "Checked", "Stock"))
    res = run(tmp_path, "key_parts", {"units": 5, "source": "mouser", "house": "aisler", "assembly": "hand"})
    assert all(r.ok for r in res), [r.name for r in res if not r.ok]
    assert any(r.warning and "unverified" in r.name and "J1" in r.detail for r in res)
    write_parts(tmp_path, [{**rows[0], "Stock": "20"}, {**rows[1], "Checked": "2026-12-19"}],
                extra_cols=("Source", "Checked", "Stock"))
    bad = [r.name for r in run(tmp_path, "key_parts", {"units": 5, "source": "mouser"}) if not r.ok]
    assert any("Source URL" in b for b in bad) and any("stock on the product page" in b for b in bad)
    write_parts(tmp_path, rows)                                      # no Source and Checked columns at all
    assert [r.name for r in run(tmp_path, "key_parts", {"source": "mouser"}) if not r.ok][0].endswith("Source, Checked")


# ------------------------------------------------------------------ simulation gate

SPEC_LIMITS = {"5.1": {"unit": "V", "min": 3.2, "max": 3.4, "verify": "bench"},
               "5.2": {"unit": "mV", "max": 30, "verify": "simulation"}}
SIM = {"load.cir": {"vmin": {"min": 3.21, "req": "5.1"}, "vmax": {"max": 3.4, "req": "5.1 (worst case)"}},
       "ripple.cir": {"ripple_mv": {"max": 20, "req": "5.2", "unit": "mV"}}}


def sim_project(tmp_path, sim, spec_limits=SPEC_LIMITS, spec_sim=None, freeze=True):
    (tmp_path / "SPEC.md").write_text(SPEC)
    for rel, data in (("sim/limits.json", sim), ("spec/limits.json", spec_limits), ("spec/sim_limits.json", spec_sim)):
        if data is not None:
            (tmp_path / rel).parent.mkdir(exist_ok=True)
            (tmp_path / rel).write_text(json.dumps(data))
    state = tmp_path / ".agentic-pcb"
    if freeze:
        fr = Frozen(state, tmp_path)
        for rel in ("spec/limits.json", "spec/sim_limits.json"):
            if (tmp_path / rel).is_file():
                fr.freeze(rel, "start", "t")
    return state


def failing(results):
    return [(r.name, r.detail) for r in results if not r.ok]


def test_sim_limits_against_the_spec(tmp_path):
    state = sim_project(tmp_path, SIM)
    res = run(tmp_path, "sim_limits_spec", state_dir=state)
    assert not failing(res) and not [r for r in res if r.warning]
    assert "3 bounds compared" in by_name(res)["sim/limits.json: no limit is looser than the requirement it cites in "
                                               "spec/limits.json"].detail


@pytest.mark.parametrize("sim, expect", [
    ({"load.cir": {"vmin": {"min": 3.1, "req": "5.1"}}}, "vmin min 3.1 is looser than 5.1 min 3.2 V"),
    ({"r.cir": {"ripple": {"max": 0.03, "unit": "V", "req": "5.2"}}}, None),                   # 30 mV: the same
    ({"r.cir": {"ripple": {"max": 0.035, "unit": "V", "req": "5.2"}}}, "is looser than 5.2 max 30 mV"),
    ({"r.cir": {"ripple": {"max": 25, "req": "5.2"}}}, None),                                 # spec unit assumed
    ({"r.cir": {"ripple": {"max": 35, "req": "5.2"}}}, "give `unit`"),
    ({"r.cir": {"ripple": {"max": 20, "unit": "Hz", "req": "5.2"}}}, "in Hz, 5.2 in mV"),
    ({"r.cir": {"ripple": {"max": 20, "req": "study of an alternative, 6.6 V"}}}, "no requirement number"),
    ({"r.cir": {"ripple": {"max": 20, "req": "5.9"}}}, "not a requirement of SPEC.md"),
    ({"r.cir": {"ripple": {"req": "5.2"}}}, "r.cir:ripple"),
    ({"load.cir": {"vmin": {"min": 3.25, "req": "5.1"}}}, "no limit cites: 5.2"),          # 5.2 is verified by sim
])
def test_sim_limits_failures(tmp_path, sim, expect):
    state = sim_project(tmp_path, sim)
    bad = failing(run(tmp_path, "sim_limits_spec", state_dir=state))
    if expect is None:
        assert not bad
    else:
        assert bad and any(expect in d or expect in n for n, d in bad), bad


def test_sim_limits_use_the_frozen_spec_and_the_requirements_file(tmp_path):
    state = sim_project(tmp_path, {"load.cir": {"vmin": {"min": 3.15, "req": "5.1"}},
                                   "ripple.cir": {"r": {"max": 20, "req": "5.2", "unit": "mV"}}})
    loose = json.loads((tmp_path / "spec/limits.json").read_text())
    loose["5.1"]["min"] = 3.0                          # editing the spec file after the start does not move the bar
    (tmp_path / "spec/limits.json").write_text(json.dumps(loose))
    assert any("looser than 5.1 min 3.2" in d for _, d in failing(run(tmp_path, "sim_limits_spec", state_dir=state)))
    # not frozen: read from disk, with a warning
    (tmp_path / "n").mkdir()
    state2 = sim_project(tmp_path / "n", SIM, freeze=False)
    res = run(tmp_path / "n", "sim_limits_spec", state_dir=state2)
    assert not failing(res) and any(r.warning and "not frozen" in r.name for r in res)
    # a requirement that docs/00_requirements.md verifies by simulation needs a limit
    (tmp_path / "n/docs").mkdir()
    (tmp_path / "n/docs/00_requirements.md").write_text(REQS.replace("| 9.1 |", "| 9.1, 2.1 |")
                                                        .replace("calipers", "simulation of the outline"))
    assert any("no limit cites: 2.1, 9.1" in d for _, d in failing(run(tmp_path / "n", "sim_limits_spec",
                                                                         state_dir=state2)))


def test_sim_limits_of_the_spec_itself(tmp_path):
    spec_sim = {"fe.cir": {"gain_err": {"max": 0.5, "unit": "%", "req": "2.1"}}}
    state = sim_project(tmp_path, {**SIM, "fe.cir": {"gain_err": {"max": 0.4, "unit": "%", "req": "2.1"}}},
                        spec_sim=spec_sim)
    assert not failing(run(tmp_path, "sim_limits_spec", state_dir=state))
    state = sim_project(tmp_path, {**SIM, "fe.cir": {"gain_err": {"max": 0.6, "unit": "%", "req": "2.1"}}},
                        spec_sim=spec_sim)
    assert any("fe.cir:gain_err max 0.5 -> 0.6" in d for _, d in failing(run(tmp_path, "sim_limits_spec",
                                                                              state_dir=state)))
    state = sim_project(tmp_path, SIM, spec_sim=spec_sim)
    assert any("fe.cir removed" in d for _, d in failing(run(tmp_path, "sim_limits_spec", state_dir=state)))


# ------------------------------------------------------------------ placement gate

def fp(ref, x, y, pads, rot=0, crt=(-1, -0.6, 1, 0.6), layer="F.Cu"):
    """A footprint: pads [(name, dx, dy, net, pintype)], courtyard rectangle (x1, y1, x2, y2) in its own frame."""
    p = "".join(f'\n    (pad "{n}" smd rect (at {dx} {dy}) (size 0.6 0.6) (layers "{layer}") (net "{net}")'
                + (f' (pintype "{t}")' if t else "") + ")" for n, dx, dy, net, t in pads)
    c = (f'\n    (fp_rect (start {crt[0]} {crt[1]}) (end {crt[2]} {crt[3]}) (layer "{layer[0]}.CrtYd"))'
         if crt else "")
    return (f'  (footprint "Test:{ref}" (layer "{layer}") (at {x} {y} {rot})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS")){c}{p})\n')


def board(tmp_path, fps, outline="rect"):
    edge = {"rect": '(gr_rect (start 0 0) (end 40 25) (layer "Edge.Cuts"))',
            "open": '(gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts")) (gr_line (start 40 0) (end 40 25) '
                    '(layer "Edge.Cuts"))',
            "rounded": '(gr_line (start 1 0) (end 39 0) (layer "Edge.Cuts")) (gr_arc (start 39 0) (mid 39.7071 0.2929) '
                       '(end 40 1) (layer "Edge.Cuts")) (gr_line (start 40 1) (end 40 25) (layer "Edge.Cuts")) '
                       '(gr_line (start 40 25) (end 0 25) (layer "Edge.Cuts")) (gr_line (start 0 25) (end 0 1) '
                       '(layer "Edge.Cuts")) (gr_arc (start 0 1) (mid 0.2929 0.2929) (end 1 0) (layer "Edge.Cuts"))'}
    (tmp_path / "board.kicad_pcb").write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) '
        f'(25 "Edge.Cuts" user))\n  {edge[outline]}\n' + "".join(fps) + ")\n")
    return run(tmp_path, "placement")


GOOD = [fp("U1", 20, 12, [("1", -1, 0, "+3V3", ""), ("2", 1, 0, "GND", "")], crt=(-2, -2, 2, 2)),
        fp("C1", 20, 14.5, [("1", -0.5, 0, "+3V3", ""), ("2", 0.5, 0, "GND", "")]),
        fp("C2", 35, 20, [("1", -0.5, 0, "/out/VOUT_FILT", ""), ("2", 0.5, 0, "GND", "")]),   # no IC on its net
        fp("J1", 1.5, 12, [("1", 0, -1, "+3V3", ""), ("2", 0, 1, "GND", "")], crt=(-2.5, -2, 1, 2)),  # overhangs
        fp("R1", 30, 5, [("1", -0.5, 0, "+3V3", ""), ("2", 0.5, 0, "Net-(R1-2)", "")])]


@pytest.mark.parametrize("outline", ["rect", "rounded"])
def test_placement_passes(tmp_path, outline):
    res = board(tmp_path, GOOD, outline)
    assert all(r.ok for r in res), [(r.name, r.detail) for r in res if not r.ok]
    assert by_name(res)["decoupling capacitors within 4 mm of a supply pin of their IC"].detail == "1 capacitor(s) checked"


@pytest.mark.parametrize("change, expect", [
    ({"C1": fp("C1", 20, 20, [("1", -0.5, 0, "+3V3", ""), ("2", 0.5, 0, "GND", "")])},
     "C1 (+3V3) 8.02 mm from U1 pin 1"),
    ({"J1": fp("J1", 20, 6, [("1", 0, -1, "+3V3", ""), ("2", 0, 1, "GND", "")])}, "J1 5.00 mm"),
    ({"R1": fp("R1", 45, 5, [("1", -0.5, 0, "+3V3", ""), ("2", 0.5, 0, "N", "")])}, "R1 at (45.00, 5.00): pads"),
    ({"R1": fp("R1", 0.5, 5, [("1", 1, 0, "+3V3", ""), ("2", 2, 0, "N", "")])}, "courtyard crosses the edge"),
    # rotated by 90 degrees (counter-clockwise on screen, y down): the +3V3 pad moves 1 mm below the centre
    ({"C1": fp("C1", 20, 16.5, [("1", -1, 0, "+3V3", ""), ("2", 1, 0, "GND", "")], rot=90)}, "C1 (+3V3) 5.59 mm"),
])
def test_placement_failures(tmp_path, change, expect):
    fps = [change.get(f.split('"Test:')[1].split('"')[0], f) for f in GOOD]
    bad = [(r.name, r.detail) for r in board(tmp_path, fps) if not r.ok]
    assert len(bad) == 1 and expect in bad[0][1], bad


def test_placement_power_pins_and_open_outline(tmp_path):
    # with pin types on the board, only the IC's power pins count: the EN pin next to C1 does not
    ic = fp("U1", 20, 12, [("1", -1, 0, "+3V3", "power_in"), ("5", 0, 2, "+3V3", "input"), ("2", 1, 0, "GND", "")],
            crt=(-2, -2, 3, 3))
    cap = fp("C1", 20, 16.5, [("1", -0.5, 0, "+3V3", ""), ("2", 0.5, 0, "GND", "")])   # 2.5 mm from pin 5
    bad = [(r.name, r.detail) for r in board(tmp_path, [ic, cap]) if not r.ok]
    assert bad and "C1 (+3V3) 4.53 mm from U1 pin 1" in bad[0][1]
    res = board(tmp_path, GOOD, outline="open")
    assert [r.name for r in res if not r.ok] == ["board outline (Edge.Cuts) is closed"]
    assert "open at (0.00, 0.00)" in res[-1].detail
