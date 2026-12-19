"""Board gallery (docs/gallery.md): entries from recorded runs, the status ladder, the cost card, the site.

Everything runs with the replay agent on a synthetic design: no model, no network, no KiCad. The site is
built into a temporary folder and its pages are read back as text.
"""
import json
import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path

import pytest
import yaml
from conftest import make_project

from agentic_pcb import driver, gallery
from agentic_pcb.cli import main
from agentic_pcb.config import Project
from agentic_pcb.gallery import costs, markdown
from agentic_pcb.gates import Engine, review_summary

PHASES = """
phases:
  architecture:
    agent: architect
    deps: []
    checks:
      - {check: nonempty, paths: [docs/arch.md], min_bytes: 10}
  schematic:
    agent: schematic
    deps: [architecture]
    checks:
      - {check: exists, paths: [hw/board.sch]}
      - {check: nonempty, paths: [docs/sch_notes.md], min_bytes: 10}
  pcb:
    agent: layout
    deps: [schematic]
    checks:
      - {check: exists, paths: [hw/board.pcb]}
  firmware:
    agent: firmware
    deps: [schematic]
    checks:
      - {check: exists, paths: [fw/NOT_NEEDED.md]}
  jlcpcb:
    agent: release
    deps: [pcb, firmware]
    checks:
      - {check: exists, paths: [jlcpcb/gerbers.zip, jlcpcb/bom.csv, jlcpcb/cpl.csv, jlcpcb/stock_check.csv]}
  docs:
    agent: docs
    deps: [jlcpcb]
    checks:
      - {check: nonempty, paths: [docs/cost_summary.json], min_bytes: 10}
  final:
    agent: reviewer
    deps: [docs]
    include: [architecture, schematic, pcb, firmware, jlcpcb, docs]
"""

COST = {"units": 5, "total_chf": 31.0, "per_unit_chf": 6.2,
        "items": {"pcb_5pcs": 4.0, "assembly_fees": 9.5, "parts": 7.5, "extended_part_fees": 3.0, "shipping": 7.0},
        "quantity_breaks": [{"units": 20, "per_unit_chf": 3.4, "total_chf": 68.0}]}
FILES = {
    "architecture": {"docs/arch.md": "architecture of the synthetic test design\n"},
    "schematic": {"hw/board.sch": "(sch)\n", "docs/sch_notes.md": "notes on the synthetic schematic\n"},
    "pcb": {"hw/board.pcb": "(pcb)\n"},
    "firmware": {"fw/NOT_NEEDED.md": "no firmware in the synthetic design\n"},
    "jlcpcb": {"jlcpcb/gerbers.zip": "zip\n", "jlcpcb/bom.csv": "Comment,Designator,LCSC\n",
               "jlcpcb/cpl.csv": "Designator,Layer\n",
               "jlcpcb/stock_check.csv": "LCSC,stock,qty_needed,checked_at\nC1,900,5,2027-01-08\nC2,70,5,2027-01-09\n"},
    "docs": {"docs/cost_summary.json": json.dumps(COST)},
}
INJECT = [{"phase": "schematic", "attempt": 1, "omit": ["docs/sch_notes.md"]},
          {"phase": "pcb", "attempt": 1, "review": "FAIL"}]
USD = 0.25                               # synthetic cost of every session


def project(tmp_path, inject=INJECT, usd=USD, extra="", snapshots=False):
    src = tmp_path / "recorded"
    for files in FILES.values():
        for rel, text in files.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text)
    v = {"name": "replay-test", "description": "synthetic design, no model", "require_toolchain_gate": False,
         "git_snapshots": snapshots, "max_attempts": 3, "budget_usd_per_run": 50,
         "roles": {"default": {"agent": "replay"}},
         "replay": {"source": str(src), "inject": list(inject), "synthetic_usd_per_session": usd,
                    "manifest": {"name": "synthetic test design",
                                 "phases": {p: {"copy": list(f)} for p, f in FILES.items()}}}}
    cfg = make_project(tmp_path, PHASES, yaml.safe_dump(v), extra)
    (cfg.parent / "SPEC.md").write_text("# SPEC: Test supply (prototype v1)\n\n## 1. Purpose\n\n"
                                        "1. **must** A small board that makes 3.3 V from USB. It has one LED.\n")
    return cfg


def run(cfg, **kw):
    lines = []
    e = Engine(Project.load(config=cfg))
    res = driver.Driver(e, execute=True, out=lines.append, **kw).run()
    return e, res, "\n".join(lines)


def events(e, type_):
    return [ev for ev in e.rec.events() if ev["type"] == type_]


def registry(tmp_path, entries, site=None):
    f = tmp_path / "entries.yaml"
    f.write_text(yaml.safe_dump({"site": site or {"title": "test boards", "author": "A. Person",
                                                  "lead": "Boards of the test.", "intro": "What **this** is.",
                                                  "home": "https://example.org/~me/",
                                                  "repository": "https://example.org/repo"},
                                 "entries": entries}))
    return f


def build(tmp_path, entries, **kw):
    out = tmp_path / "site"
    log = []
    code = gallery.build(out, registry=registry(tmp_path, entries), log=log.append, **kw)
    return out, code, "\n".join(log)


def text_of(html: str) -> str:
    """The text of a page as a reader sees it: no tags, single spaces, no space before a comma."""
    return re.sub(r" ([,;])", r"\1", " ".join(re.sub(r"<[^>]+>", " ", html).split()))


# ------------------------------------------------------------------ status ladder

def phases(**status):
    return [{"name": n, "status": s, "history": [], "attempts": 1} for n, s in status.items()]


FULL = {"files": {"Gerbers": True, "BOM": True, "CPL": True, "stock check": True}, "complete": True,
        "stock_snapshot": "2027-01-09"}


def test_status_ladder_rules():
    step = lambda ph, pkg=None, flags=None: costs.ladder(ph, pkg, flags or {})["step"]  # noqa: E731
    # a design phase is open: in progress, whatever else is done
    assert step(phases(architecture="done", schematic="active", pcb="pending", jlcpcb="pending", final="pending")) \
        == "in progress"
    # every design phase passed: designed; the docs phase is not a design phase
    designed = phases(architecture="done", schematic="done", pcb="done", firmware="done", jlcpcb="active",
                      docs="pending", final="pending")
    assert step(designed) == "designed"
    assert step(designed, FULL) == "designed"                       # files alone are not enough: jlcpcb and final
    done = phases(architecture="done", schematic="done", pcb="done", firmware="done", jlcpcb="done", docs="done",
                  final="done")
    # jlcpcb and final passed, but a file of the order package is missing
    partial = {"files": {**FULL["files"], "stock check": False}, "complete": False, "stock_snapshot": None}
    lad = costs.ladder(done, partial, {})
    assert lad["step"] == "designed"
    assert "missing in the order package: stock check" in lad["steps"][2]["detail"]
    assert step(done, None) == "designed"
    # ... and with the whole package: ready to order, with the date of the stock data
    lad = costs.ladder(done, FULL, {})
    assert lad["step"] == "ready to order" and lad["steps"][2]["detail"] == "stock data of 2027-01-09"
    assert costs.ladder(done, {**FULL, "stock_snapshot": None}, {})["steps"][2]["detail"] \
        == "date of the stock data not recorded"
    # the last three steps are what the owner states, with a date where one is given
    lad = costs.ladder(done, FULL, {"ordered": "2027-01-15", "built": True, "measured": False})
    assert lad["step"] == "built"
    assert [(s["name"], s["reached"], s["date"]) for s in lad["steps"][3:]] == [
        ("ordered", True, "2027-01-15"), ("built", True, None), ("measured", False, None)]
    assert step(done, FULL, {"ordered": True, "built": True, "measured": "2027-02-01"}) == "measured"
    # a profile without the usual design phases: every phase has to be done
    assert step(phases(concept="done", layout="active")) == "in progress"
    assert step(phases(concept="done", layout="done")) == "designed"
    assert [s["name"] for s in lad["steps"]] == list(costs.LADDER)


FINE = ("requirements", "architecture", "parts", "schematic", "simulation", "placement", "routing", "firmware",
        "release", "docs", "final")


def test_design_phases_come_from_the_run_s_profile():
    """The finer profile (general-fine) has more design phases: designed only when routing and the rest passed."""
    status = dict.fromkeys(FINE, "done") | {"placement": "done", "routing": "active", "release": "pending",
                                            "docs": "pending", "final": "pending"}
    lad = costs.ladder(phases(**status), FULL, {})
    assert lad["step"] == "in progress"
    assert lad["steps"][1]["rule"] == ("every design phase passed its gate and review (requirements, architecture, "
                                       "parts, schematic, simulation, placement, routing, firmware)")
    for open_phase in ("requirements", "parts", "simulation", "placement"):
        assert costs.ladder(phases(**dict.fromkeys(FINE, "done") | {open_phase: "active", "release": "pending",
                                                                     "docs": "pending", "final": "pending"}),
                            FULL, {})["step"] == "in progress", open_phase
    assert costs.ladder(phases(**dict.fromkeys(FINE, "done") | {"release": "active"}), FULL, {})["step"] == "designed"
    assert costs.ladder(phases(**dict.fromkeys(FINE, "done")), FULL, {})["step"] == "ready to order"
    # the general profile as before; phases listed after final (bass-interface's round 1) are no design phases
    assert costs.design_phases(["architecture", "schematic", "pcb", "firmware", "jlcpcb", "docs", "final"]) \
        == ["architecture", "schematic", "pcb", "firmware"]
    assert costs.design_phases(["architecture", "schematic", "pcb", "firmware", "jlcpcb", "enclosure", "docs",
                                "final", "pcb_fix", "measurement_kit", "sim_validation"]) \
        == ["architecture", "schematic", "pcb", "firmware", "enclosure"]


def test_page_without_a_board_names_the_layout_phase():
    from agentic_pcb.gallery import site
    entry = lambda **st: {"title": "x", "images": [], "phases": phases(**st)}  # noqa: E731
    assert "No board to show yet: the routing phase is in progress" in \
        site.hero(entry(**dict.fromkeys(FINE[:6], "done"), routing="active", firmware="pending"))
    assert "the routing phase has not started" in site.hero(entry(placement="active", routing="pending"))
    assert "the pcb phase is blocked" in site.hero(entry(schematic="done", pcb="blocked"))
    assert "no render was made" in site.hero(entry(schematic="done", pcb="done"))


def test_order_package_and_stock_date(tmp_path):
    assert costs.package(tmp_path)["complete"] is False
    for rel, text in FILES["jlcpcb"].items():
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_text(text)
    pkg = costs.package(tmp_path)
    assert pkg["complete"] and pkg["stock_snapshot"] == "2027-01-09"       # the newest date of the column
    (tmp_path / "jlcpcb/stock_check.csv").write_text("LCSC,stock\nC1,5\n")
    assert costs.package(tmp_path)["stock_snapshot"] is None             # no date column: not recorded, not guessed
    (tmp_path / "jlcpcb/cpl.csv").unlink()
    assert costs.package(tmp_path)["files"]["CPL"] is False


# ------------------------------------------------------------------ a run in progress

def test_site_of_a_run_in_progress(tmp_path):
    """Three of seven phases done; one attempt failed its gate, one its review. Pages exist and show that."""
    cfg = project(tmp_path)
    e, res, out = run(cfg, until="pcb")
    assert res["status"] == "target-reached", out
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent), "category": "Power"}])
    assert code == 0, log
    index = (site / "index.html").read_text()
    compare = (site / "compare.html").read_text()
    about = (site / "about.html").read_text()
    page = (site / "boards/test-supply/index.html").read_text()
    entry = json.loads((site / "boards/test-supply/entry.json").read_text())
    assert (site / "assets/style.css").is_file() and (site / "assets/gallery.js").is_file()

    # title and purpose come from SPEC.md, the category from the registry
    assert entry["title"] == "Test supply (prototype v1)"
    assert entry["description"] == "A small board that makes 3.3 V from USB."
    for html in (compare, page):
        assert "Test supply (prototype v1)" in html
    assert entry["category"] == "Power" and "Power" in compare
    # the index is the boards and nothing else: a link per board; this one has no board yet, so its name
    # stands where the board would be. No text, no numbers, no table.
    assert '<a class="board empty" href="boards/test-supply/index.html"' in index
    assert text_of(index.split("<main", 1)[1].split("</main>")[0]).split(">", 1)[1].strip() == \
        "test boards Test supply (prototype v1)"
    assert "<table" not in index and "USD" not in index and "<img" not in index
    assert text_of(index).endswith("About · Compare · GitHub · A. Person")
    assert "What <strong>this</strong> is." in about and "Boards of the test." in about and "<table" not in about
    # in progress (the firmware phase is a design phase and has not run), 3 of 7
    assert entry["status"]["stage"] == "in progress" and entry["status"]["phases_done"] == 3
    assert "3 of 7 phases" in text_of(compare) and "in progress" in text_of(compare)
    t = text_of(page)
    # the page of a board: where the board would be, one line says there is none yet; then the name, the
    # purpose, one short list and one line of links. No table, no picture, nothing in a box.
    assert "No board to show yet" in t and "data-zoom" not in page
    assert page.index('class="hero') < page.index("<h1>Test supply (prototype v1)</h1>") < page.index("<dl")
    assert '<p class="lead">A small board that makes 3.3 V from USB.</p>' in page
    assert re.findall(r"<dt>(.*?)</dt>", page) == ["Status", "Models", "Design cost", "Manufacturing", "Design time",
                                                   "Attempts", "Workflow"]
    assert page.count("<dl") == 1 and not re.search(r"<(table|figure|img|section id|h2|ul)\b", page)
    assert "Status ● in progress, 3 of 7 phases done" in t
    assert "Attempts 5, 2 failed" in t and "variant replay-test" in t
    assert "Manufacturing not yet" in t                 # what a later phase will produce is "not yet"
    assert text_of(page.split('<p class="linkline">')[1].split("</p>")[0]) == \
        "Specification · Reviews · Data (JSON) · Download all (ZIP)"
    assert 'href="docs/spec.html"' in page and 'href="reviews.html"' in page and 'href="entry.json"' in page
    # cost: 3 work + 2 repeated work + 4 review sessions at USD 0.25
    sessions = len(events(e, "session_start"))
    assert sessions == 9 and entry["numbers"]["api_cost"]["usd"] == sessions * USD
    assert f"USD {sessions * USD:.2f}" in compare and f"Design cost USD {sessions * USD:.2f} API cost" in t
    assert "synthetic" in entry["numbers"]["api_cost"]["note"]
    # what the page no longer shows is in the data it links: the history of the two phases that needed a second
    # attempt, the agent, the budget cap
    hist = {p["name"]: [h["result"] for h in p["history"]] for p in entry["phases"]}
    assert hist["schematic"] == ["CHECKS FAIL", "PASS"] and hist["pcb"] == ["FAIL", "PASS"]
    assert hist["architecture"] == ["PASS"] and hist["jlcpcb"] == []
    method = json.dumps(entry["method"])
    assert "replay agent (no model)" in method and entry["method"]["budget"]["usd_per_run"] == 50
    assert entry["spec"]["variant"] == "replay-test" and entry["method"]["human_inputs"]["total"] == 0
    # the reviews are copied as pages and listed on one page (the failed one is gone: this fixture keeps no
    # git snapshots)
    docs = sorted(p.name for p in (site / "boards/test-supply/docs").iterdir())
    assert docs == ["review-architecture-a1.html", "review-pcb-a2.html", "review-schematic-a2.html", "spec.html"]
    listed = (site / "boards/test-supply/reviews.html").read_text()
    assert re.findall(r'<li><a href="(docs/[^"]+)">', listed) == [      # in the order of the phases
        "docs/review-architecture-a1.html", "docs/review-schematic-a2.html", "docs/review-pcb-a2.html"]
    assert "Review of phase pcb, attempt 2: PASS" in listed and 'href="index.html"' in listed
    assert not (site / "boards/test-supply/schematic.html").exists()     # no schematic file in this fixture
    # footer, and only relative links inside the site
    assert 'href="https://example.org/~me/"' in index and 'href="https://example.org/repo"' in index
    assert 'href="about.html"' in index and 'href="compare.html"' in index and 'href="index.html"' in index
    assert 'href="../../about.html"' in page and 'href="../../index.html"' in page
    for html in (index, compare, about, page, listed, (site / "boards/test-supply/docs/spec.html").read_text()):
        for link in re.findall(r'(?:href|src)="([^"]+)"', html):
            assert not link.startswith("/") and "file:" not in link, link
            assert link.startswith(("https://example.org", "../", "boards/", "assets/", "docs/", "img/", "entry.json",
                                    "index.html", "about.html", "compare.html", "reviews.html", "test-supply.zip")), link
        assert str(tmp_path) not in html
    assert str(tmp_path) not in json.dumps(entry)
    assert gallery.privacy_scan(site) == []

    # the run goes on: a rebuild picks up the new phases
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent)}])
    assert code == 0, log
    done = text_of((site / "boards/test-supply/index.html").read_text())
    assert "Status ✓ ready to order" in done and "phases done" not in done and "Attempts 9, 2 failed" in done
    assert "Manufacturing CHF 6.20 per unit, CHF 31.00 for 5 units (estimate)" in done


def test_failed_review_is_read_from_the_commit_of_the_next_attempt(tmp_path):
    """The driver commits every attempt. The review file is overwritten by the next review, so the text of a
    failed review is taken from the commit that still holds it (read with `git show`, nothing is checked out)."""
    cfg = project(tmp_path, snapshots=True, inject=[{"phase": "architecture", "attempt": 1, "review": "FAIL"}])
    root = cfg.parent
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@localhost"]
    subprocess.run(git + ["init", "-q"], check=True)
    (root / ".gitignore").write_text("build/\n.agentic-pcb/\n")
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "init"], check=True)
    e, res, out = run(cfg, until="architecture")
    assert res["status"] == "target-reached", out
    head = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout
    dest = tmp_path / "entry"
    entry = gallery.snapshot_run(root, dest)
    hist = entry["phases"][0]["history"]
    assert [(h["result"], h.get("doc")) for h in hist] == [("FAIL", "docs/review-architecture-a1.md"),
                                                          ("PASS", "docs/review-architecture-a2.md")]
    assert (dest / "docs/review-architecture-a1.md").read_text().rstrip().endswith("VERDICT: FAIL")
    assert (dest / "docs/review-architecture-a2.md").read_text().rstrip().endswith("VERDICT: PASS")
    # the project was only read
    assert subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout == head
    assert subprocess.run(git + ["status", "--porcelain"], capture_output=True, text=True).stdout == ""


# ------------------------------------------------------------------ the boards on the index

def kicad_like(folder, colour=(20, 110, 50)):
    """Two pictures as KiCad makes them of a 300 x 200 board: the ray-traced one with a soft shadow around the
    board, and the basic one without a shadow. Board material is drawn slightly see-through (alpha 229), a part
    on it is opaque, the left edge is half covered, and there is a hole."""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for name, shadow in (("high.png", True), ("basic.png", False)):
        im = Image.new("RGBA", (500, 400), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if shadow:
            d.ellipse((20, 20, 480, 390), fill=(0, 0, 0, 75))
            d.rectangle((90, 70, 409, 289), fill=(0, 0, 0, 210))            # darkest right next to the board
        d.rectangle((99, 80, 99, 279), fill=colour + (171 if shadow else 114,))
        d.rectangle((100, 80, 399, 279), fill=colour + (229,))
        d.rectangle((300, 100, 349, 149), fill=(40, 40, 40, 255))
        d.rectangle((200, 150, 219, 169), fill=(0, 0, 0, 75 if shadow else 0))
        im.save(folder / name)
        files.append(folder / name)
    return files


def fake_render(calls, mm=(30.0, 20.0)):
    """Stands in for KiCad: a green board of ``mm`` millimetres with a soft shadow around it, on a transparent
    background."""
    from agentic_pcb.gallery import media

    def render_board(pcb, out_dir, **kw):
        calls.append(pcb.name)
        high, basic = kicad_like(out_dir / "raw")
        board = media.cut_out(high, basic)
        shutil.rmtree(out_dir / "raw")
        return ([("render_top", media.save_cutout(board, out_dir / "board_top", media.MAX_PX)),
                 ("cover", media.save_cutout(board, out_dir / "cover", media.COVER_PX))],
                {"board_mm": list(mm), "image_mm": list(mm)})
    return render_board


def test_board_is_cut_out_of_its_render(tmp_path):
    """No backdrop and no shadow: what is left of a render is the board, cropped to its outline."""
    Image = pytest.importorskip("PIL.Image")
    from agentic_pcb.gallery import media
    high, basic = kicad_like(tmp_path)
    board = media.cut_out(high, basic)
    assert board.size == (305, 204)                                         # the board and two pixels around it
    alpha = board.getchannel("A")
    assert set(alpha.get_flattened_data()) == {0, 114, 255}                 # nothing of the shadow is left
    assert alpha.getpixel((0, 0)) == 0 and alpha.getpixel((2, 100)) == 114  # outside, and the half-covered edge
    assert alpha.getpixel((150, 100)) == 255 and board.getpixel((150, 100))[:3] == (20, 110, 50)   # board: opaque
    assert alpha.getpixel((113, 82)) == 0                                   # a hole in the board stays a hole
    # a render without floor and shadows is its own outline
    assert media.cut_out(basic).getchannel("A").tobytes() == alpha.tobytes()
    small = media.save_cutout(board, tmp_path / "cover", 120)
    with Image.open(small) as out:
        assert small.suffix in (".webp", ".png") and out.size == (120, 80)
        rgba = out.convert("RGBA")
        assert rgba.getpixel((44, 32))[3] == 0 and rgba.getpixel((80, 60))[3] == 255    # still see-through
    assert media.image_size(small) == (120, 80)
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(tmp_path / "empty.png")
    with pytest.raises(media.MediaError):
        media.cut_out(tmp_path / "empty.png")
    Image.new("RGBA", (40, 40), (0, 0, 0, 255)).save(tmp_path / "other.png")
    with pytest.raises(media.MediaError):
        media.cut_out(high, tmp_path / "other.png")


def test_index_shows_the_boards_and_nothing_else(tmp_path, monkeypatch):
    pytest.importorskip("PIL.Image")
    from PIL import Image
    from agentic_pcb.gallery import media, site as site_mod
    calls = []
    monkeypatch.setattr(media, "render_board", fake_render(calls))
    cfg = project(tmp_path, inject=[])
    e, res, out = run(cfg, until="pcb")
    assert res["status"] == "target-reached", out
    pcb = cfg.parent / "hardware" / "board.kicad_pcb"                      # the default place of the board file
    pcb.parent.mkdir()
    pcb.write_text("(kicad_pcb)\n")
    entries = [{"slug": "test-supply", "project": str(cfg.parent)}, predecessor(tmp_path)]
    site, code, log = build(tmp_path, entries)
    assert code == 0, log
    index = (site / "index.html").read_text()
    # the render, as a link to the board's page, with its name as alt text and as a quiet caption
    m = re.search(r'<a class="board" href="boards/test-supply/index.html"><span class="pic"><img '
                  r'src="(boards/test-supply/img/cover\.\w+)" alt="Test supply \(prototype v1\)" width="(\d+)" '
                  r'height="(\d+)" style="width:100.0%"></span><span class="name">Test supply \(prototype v1\)</span></a>',
                  index)
    assert m, index
    with Image.open(site / m.group(1)) as im:
        assert im.size == (int(m.group(2)), int(m.group(3))) == (305, 204)
        assert im.convert("RGBA").getpixel((0, 0))[3] == 0                 # no backdrop: the page shows through
    # a board without a render is its name, no picture and no box
    assert '<a class="board empty" href="boards/old-design/index.html"' in index and index.count("<img") == 1
    assert "USD" not in index and "<table" not in index and "phases" not in index
    # the board's page opens with the same board (top side only), enlarged on a click
    page = (site / "boards/test-supply/index.html").read_text()
    hero = page.split('<section class="hero"', 1)[1].split("</section>")[0]
    assert page.index('<section class="hero"') < page.index("<h1>")
    top = f"img/board_top{Path(m.group(1)).suffix}"
    assert re.findall(r'href="(img/[^"]+)" data-zoom', hero) == [top] == re.findall(r'<img src="([^"]+)"', hero)
    assert (site / "boards/test-supply" / top).is_file() and "board_bottom" not in page
    assert sorted(p.name for p in (site / "boards/test-supply/img").iterdir()) == \
        sorted([Path(top).name, Path(m.group(1)).name])                     # the board and its smaller copy
    assert "No board to show yet" in (site / "boards/old-design/index.html").read_text()
    # the renders are made once: a rebuild takes them from the cache until the board file changes
    assert calls == ["board.kicad_pcb"]
    assert build(tmp_path, entries)[1] == 0 and calls == ["board.kicad_pcb"]
    pcb.write_text("(kicad_pcb (changed))\n")
    assert build(tmp_path, entries)[1] == 0 and calls == ["board.kicad_pcb"] * 2
    # a picture named in the registry takes the place of the render on the index only
    Image.new("RGB", (2400, 1800), (90, 90, 90)).save(cfg.parent / "photo.png")
    entries[0]["cover"] = "photo.png"
    site, code, log = build(tmp_path, entries)
    assert code == 0, log
    index = (site / "index.html").read_text()
    m = re.search(r'<img src="(boards/test-supply/img/cover_given\.\w+)"', index)
    with Image.open(site / m.group(1)) as im:
        assert max(im.size) == media.COVER_PX
    assert 'href="img/board_top' in (site / "boards/test-supply/index.html").read_text()
    # pictures after the first rows load when they are scrolled to
    entry = json.loads((site / "boards/test-supply/entry.json").read_text())
    assert 'loading="lazy"' in site_mod.board_tile(entry, lazy=True) and 'loading="lazy"' not in index


def test_boards_are_drawn_to_one_scale(tmp_path, monkeypatch):
    """A small board looks small beside a large one, on the index and on its own page; nothing on a page says so."""
    pytest.importorskip("PIL.Image")
    from agentic_pcb.gallery import media, site as site_mod
    monkeypatch.setattr(media, "render_board", fake_render([], mm=(38.0, 24.0)))
    cfg = project(tmp_path, inject=[])
    e, res, out = run(cfg, until="pcb")
    (cfg.parent / "hardware").mkdir()
    (cfg.parent / "hardware/board.kicad_pcb").write_text("(kicad_pcb)\n")
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent)}])
    assert code == 0, log
    small = json.loads((site / "boards/test-supply/entry.json").read_text())
    assert small["board"] == {"board_mm": [38.0, 24.0], "image_mm": [38.0, 24.0]}       # recorded with the render
    # the only board of a site fills its cell; its own page shows it at the size of a largest board
    assert 'style="width:100.0%"' in (site / "index.html").read_text()
    assert 'style="width:520px"' in (site / "boards/test-supply/index.html").read_text()
    # beside a board of 100 x 124 mm (parts stand over its edge) it is drawn at 38 / 124 of the cell
    big = {**small, "slug": "big", "board": {"board_mm": [100.0, 100.0], "image_mm": [100.0, 124.0]}}
    top = site_mod.largest_mm([small, big])
    assert top == 124.0
    assert 'style="width:80.6%"' in site_mod.board_tile(big, top=top)
    assert 'style="width:30.6%"' in site_mod.board_tile(small, top=top)
    css = (site / "assets/style.css").read_text()
    assert "min-width: min(120px, 100%)" in css                             # a very small board stays visible
    # the board's own page: the largest board 520 px on its longer side, a small one smaller but at least 300 px
    assert 'style="width:419px"' in site_mod.hero(big, top)
    assert 'style="width:300px"' in site_mod.hero(small, top)
    assert ".hero img { display: block; width: auto; height: auto; max-width: 100%;" in css    # never wider than the page
    # a board whose size is not known is drawn like a largest board
    assert 'style="width:100.0%"' in site_mod.board_tile({**small, "board": None}, top=top)
    assert "mm" not in text_of(site_mod.index_page([small, big], {**site_mod.DEFAULT_SITE, "generated": "x"}))


def test_schematic_has_its_own_page_and_photos_are_not_published(tmp_path, monkeypatch):
    pytest.importorskip("PIL.Image")
    from PIL import Image
    from agentic_pcb.gallery import media

    def export_schematic(sch, out_dir, stem="sch", mask=None, **kw):       # stands in for kicad-cli sch export svg
        out_dir.mkdir(parents=True, exist_ok=True)
        out = []
        for n, name in enumerate(("top sheet", "power"), 1):
            f = out_dir / f"{stem}_{n:02d}.svg"
            f.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297.0 210.0"><path d="M0 0h9"/></svg>')
            out.append((name, f))
        return out
    monkeypatch.setattr(media, "export_schematic", export_schematic)
    cfg = project(tmp_path, inject=[])
    e, res, out = run(cfg, until="schematic")
    assert res["status"] == "target-reached", out
    (cfg.parent / "hardware").mkdir(exist_ok=True)
    (cfg.parent / "hardware/board.kicad_sch").write_text("(kicad_sch)\n")
    Image.new("RGB", (800, 600), (90, 90, 90)).save(cfg.parent / "photo.png")
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent),
                                        "images": [{"file": "photo.png", "kind": "photo", "caption": "The built board"}]}])
    assert code == 0, log
    board = site / "boards/test-supply"
    page = (board / "index.html").read_text()
    # the board's page only links the schematic; the sheets are on a page of their own, one under the other
    assert 'href="schematic.html">Schematic</a>' in page and "<img" not in page
    sch = (board / "schematic.html").read_text()
    assert re.findall(r'<img src="(img/[^"]+)" alt="([^"]+)"', sch) == [("img/sch_01.svg", "Schematic: top sheet"),
                                                                        ("img/sch_02.svg", "Schematic: power")]
    assert sch.count('width="2970" height="2100"') == 2 and 'href="index.html"' in sch
    # a photo stays in the entry that was made from the project, but the site does not publish it
    kept = json.loads((tmp_path / "site-cache/test-supply/entry.json").read_text())
    assert [i["kind"] for i in kept["images"]] == ["photo", "schematic", "schematic"]
    assert sorted(f.name for f in (board / "img").iterdir()) == ["sch_01.svg", "sch_02.svg"]
    assert {i["kind"] for i in json.loads((board / "entry.json").read_text())["images"]} == {"schematic"}
    assert "The built board" not in page + sch


def test_real_render_of_a_small_board(tmp_path, kicad, monkeypatch):
    """With KiCad installed: a board is rendered on a copy, cut out, and nothing is left in its folder."""
    Image = pytest.importorskip("PIL.Image")
    from agentic_pcb.gallery import media
    monkeypatch.setattr(media, "RENDER_CANVAS", (480, 480))                # the ray tracer takes seconds at this size
    hw = tmp_path / "proj" / "hardware"
    hw.mkdir(parents=True)
    (hw / "board.kicad_pcb").write_text(BOARD)
    before = sorted(p.name for p in hw.iterdir())
    files, size = media.render_board(hw / "board.kicad_pcb", tmp_path / "img")
    made = dict(files)
    assert sorted(made) == ["cover", "render_top"]                         # the top side only
    assert size["board_mm"] == [pytest.approx(40, abs=0.2), pytest.approx(20, abs=0.2)]     # the outline ...
    assert size["image_mm"] == [pytest.approx(40, abs=1.5), pytest.approx(20, abs=1.5)]     # ... and what is shown
    assert sorted(p.name for p in hw.iterdir()) == before
    with Image.open(made["render_top"]) as im:
        alpha = im.convert("RGBA").getchannel("A")
        assert 1.9 < im.width / im.height < 2.1                            # cropped to the 40 x 20 mm outline
        assert alpha.getpixel((im.width // 2, im.height // 2)) == 255      # the board is opaque ...
        assert alpha.getpixel((0, 0)) == 0                                 # ... and has no backdrop
        soft = sum(1 for v in alpha.get_flattened_data() if 0 < v < 255)
        assert soft <= 2 * (im.width + im.height)                          # no shadow: only the edge is soft
    with Image.open(made["cover"]) as im:
        assert max(im.size) <= media.COVER_PX


BOARD = """(kicad_pcb (version 20241229) (generator "pcbnew") (generator_version "9.0")
  (general (thickness 1.6))
  (paper "A4")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup (pad_to_mask_clearance 0))
  (net 0 "")
  (gr_rect (start 100 100) (end 140 120) (stroke (width 0.1) (type default)) (fill no) (layer "Edge.Cuts"))
)
"""


# ------------------------------------------------------------------ cost card

def test_cost_card_of_a_finished_run(tmp_path, capsys):
    cfg = project(tmp_path)
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    entry = gallery.snapshot_run(cfg.parent, None)                     # reads only: nothing is written
    card = entry["cost_card"]
    sessions = len(events(e, "session_start"))

    # design cost: the numbers of `summary`, split by role, model and phase; failed attempts are part of it
    d = card["design"]
    assert d["api_usd"] == e.summary()["cost_usd"] == sessions * USD
    assert round(sum(d["by_phase"].values()), 4) == d["api_usd"] == round(sum(d["by_role"].values()), 4)
    assert d["by_phase"]["pcb"] == 4 * USD                             # work, review FAIL, work, review PASS
    assert d["by_phase"]["schematic"] == 3 * USD                       # work (gate failed), work, review
    assert d["failed_attempts_usd"] == 3 * USD                         # schematic attempt 1, pcb attempt 1
    assert (d["attempts"], d["failed_attempts"], d["human_inputs"]) == (9, 2, 0)
    assert d["sessions"]["total"] == sessions
    # status: every phase passed and the order package is there
    assert card["status"]["step"] == "ready to order"
    ready = card["status"]["steps"][2]
    assert ready["reached"] and ready["detail"] == "stock data of 2027-01-09"
    # manufacturing: what docs/cost_summary.json says, nothing more
    m = card["manufacturing"]
    assert (m["kind"], m["currency"], m["units"], m["per_unit"], m["total"]) == ("estimate", "CHF", 5, 6.2, 31.0)
    assert m["items"] == COST["items"] and m["invoice"] is None
    assert m["quantity_breaks"] == [{"units": 20, "per_unit": 3.4, "total": 68.0}]
    # total: two currencies stay side by side
    tot = card["total"]
    assert [(p["amount"], p["currency"]) for p in tot["parts"]] == [(sessions * USD, "USD"), (31.0, "CHF")]
    assert tot["sum"] is None and tot["complete"] and "not converted" in tot["note"]

    # the command prints the same card
    assert main(["--config", str(cfg), "costs", "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["design"]["api_usd"] == d["api_usd"] and printed["status"]["step"] == "ready to order"
    assert main(["--config", str(cfg), "costs"]) == 0
    text = capsys.readouterr().out
    assert "Status: ready to order" in text and "per unit            CHF 6.20" in text
    assert "at 20 units: CHF 3.40 per unit" in text and f"USD {sessions * USD:.2f} (design, API cost)" in text

    # the owner states the order and the invoice (registry): ladder, invoice and a total in one currency
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(cfg.parent), "ordered": "2027-01-15",
                                        "built": True,
                                        "invoice": {"total": 41.2, "currency": "USD", "units": 5,
                                                    "date": "2027-01-15", "note": "boards and parts"}}])
    assert code == 0, log
    entry = json.loads((site / "boards/test-supply/entry.json").read_text())
    assert entry["status"]["stage"] == "built"
    tot = entry["cost_card"]["total"]
    assert tot["sum"] == round(sessions * USD + 41.2, 2) and tot["currency"] == "USD" and not tot["note"]
    steps = {s_["name"]: (s_["reached"], s_.get("date")) for s_ in entry["status"]["ladder"]["steps"]}
    assert steps["ready to order"] == (True, None) and steps["ordered"] == (True, "2027-01-15")
    assert steps["built"][0] and not steps["measured"][0]
    assert entry["numbers"]["manufacturing"]["invoice"]["total"] == 41.2
    assert entry["cost_card"]["manufacturing"]["items"]["extended_part_fees"] == 3.0
    # the board's page says it in three lines of its list; the whole card is in the data
    t = text_of((site / "boards/test-supply/index.html").read_text())
    assert "Status ✓ built Models" in t                                # stated without a date
    assert f"Design cost USD {sessions * USD:.2f} API cost Manufacturing" in t
    assert "Manufacturing CHF 6.20 per unit, CHF 31.00 for 5 units (estimate); invoice USD 41.20 Design time" in t
    assert "Cost card" not in t and "Total to first working batch" not in t
    compare = text_of((site / "compare.html").read_text())
    assert "Total to first batch" in compare and "USD 41.20 invoice" in compare


def test_cost_card_before_any_cost_is_known(tmp_path, capsys):
    cfg = project(tmp_path, usd=0.0)
    assert main(["--config", str(cfg), "costs"]) == 0                  # not even started
    text = capsys.readouterr().out
    assert "Status: in progress" in text and "not yet: docs/cost_summary.json" in text
    card = gallery.snapshot_run(cfg.parent, None)["cost_card"]
    assert card["manufacturing"] is None and card["total"]["sum"] is None
    assert card["total"]["missing"] == ["design cost", "manufacturing cost"]
    assert not (cfg.parent / ".agentic-pcb").exists()                  # the command wrote nothing


# ------------------------------------------------------------------ the driver registers the entry

def test_run_registers_its_entry_at_every_milestone(tmp_path, monkeypatch):
    coll = tmp_path / "collection"
    monkeypatch.setenv(gallery.ENV, str(coll))
    cfg = project(tmp_path, extra="gallery:\n  title: Bench supply\n  category: Power\n")
    e, res, out = run(cfg, until="schematic")
    assert res["status"] == "target-reached", out
    entry = gallery.load_entry(coll / "proj")
    assert entry["title"] == "Bench supply" and entry["category"] == "Power"
    assert entry["status"]["phases_done"] == 2 and entry["status"]["stage"] == "in progress"
    assert [g["reason"] for g in events(e, "gallery_entry")] == ["phase architecture done", "phase schematic done",
                                                                "run target-reached"]
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    entry = gallery.load_entry(coll / "proj")
    assert entry["status"]["complete"] and entry["status"]["stage"] == "ready to order"
    assert not events(e, "gallery_error")
    # the site is built from the collection alone; the folder that names the project's place stays behind
    out_dir = tmp_path / "site"
    assert gallery.build(out_dir, collections=[coll], log=lambda s: None) == 0
    assert "Bench supply" in (out_dir / "index.html").read_text()
    assert not list(out_dir.rglob(".origin")) and gallery.privacy_scan(out_dir) == []
    # by hand: the same entry
    assert main(["gallery", "add", str(cfg.parent), "--to", str(tmp_path / "other")]) == 0
    assert gallery.load_entry(tmp_path / "other" / "proj")["status"]["complete"]
    assert main(["gallery", "list", "--entries", str(coll)]) == 0
    # the project folder is on another machine: the entry of the collection, with what the registry states
    site, code, log = build(tmp_path, [{"slug": "proj", "project": str(tmp_path / "elsewhere" / "proj"),
                                        "ordered": "2027-01-15", "description": "From the collection.",
                                        "invoice": {"total": 40, "currency": "USD"}}], collections=[coll])
    assert code == 0 and "using the entry of the collection" in log
    entry = json.loads((site / "boards/proj/entry.json").read_text())
    assert entry["status"]["stage"] == "ordered" and entry["description"] == "From the collection."
    assert entry["cost_card"]["manufacturing"]["invoice"]["total"] == 40.0
    assert entry["cost_card"]["manufacturing"]["per_unit"] == 6.2          # the estimate stays next to the invoice


def test_broken_gallery_folder_never_breaks_a_run(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the collection folder should be\n")
    monkeypatch.setenv(gallery.ENV, str(blocker))
    cfg = project(tmp_path)
    e, res, out = run(cfg)
    assert res["status"] == "complete" and res["exit"] == 0, out
    assert {p: s["status"] for p, s in e.state.data["phases"].items()} == dict.fromkeys(e.state.data["phases"], "done")
    errors = events(e, "gallery_error")
    assert len(errors) == 8 and not events(e, "gallery_entry")          # seven phases and the end of the run
    assert blocker.read_text().startswith("a file")


def test_error_inside_the_gallery_code_never_breaks_a_run(tmp_path, monkeypatch):
    monkeypatch.setenv(gallery.ENV, str(tmp_path / "collection"))

    def boom(*a, **kw):
        raise RuntimeError("renderer crashed")
    monkeypatch.setattr(gallery, "register", boom)
    cfg = project(tmp_path, inject=[])
    e, res, out = run(cfg)
    assert res["status"] == "complete" and res["exit"] == 0, out
    assert "renderer crashed" in events(e, "gallery_error")[0]["error"]


def test_publish_false_keeps_a_project_out(tmp_path, monkeypatch):
    coll = tmp_path / "collection"
    monkeypatch.setenv(gallery.ENV, str(coll))
    cfg = project(tmp_path, inject=[], extra="gallery:\n  publish: false\n")
    e, res, out = run(cfg, until="architecture")
    assert res["status"] == "target-reached", out
    assert not (coll / "proj").exists()
    assert events(e, "gallery_entry")[0]["published"] is False
    # the registry can keep a board out as well
    site, code, log = build(tmp_path, [{"slug": "proj", "project": str(cfg.parent), "publish": False}],
                            collections=[coll])
    assert code == 0 and "No boards yet" in (site / "index.html").read_text()
    # switched off: nothing is written, nothing is logged
    monkeypatch.setenv(gallery.ENV, "off")
    cfg2 = project(tmp_path / "second", inject=[])
    e, res, out = run(cfg2, until="architecture")
    assert not events(e, "gallery_entry") and not events(e, "gallery_error")


def test_init_writes_the_gallery_block(tmp_path):
    root = tmp_path / "new"
    assert main(["init", str(root)]) == 0
    block = yaml.safe_load((root / "agentic-pcb.yaml").read_text())["gallery"]
    assert block == {"title": "new", "description": "", "category": "Other", "publish": True}
    meta = gallery.entry.project_meta({"gallery": {**block, "ordered": "2027-01-15"}}, root)
    assert meta["ordered"] == "2027-01-15" and meta["publish"] is True
    # a project file from before the gallery has no block and still works
    assert gallery.entry.project_meta({}, root)["title"] == "new"


# ------------------------------------------------------------------ a design without a run log

def predecessor(tmp_path):
    root = tmp_path / "old-design"
    (root / "state").mkdir(parents=True)
    (root / "reviews").mkdir()
    (root / "docs").mkdir()
    (root / "state/phases.json").write_text(json.dumps({
        "schematic": {"status": "done", "deps": [], "done_at": "2026-11-20T19:50:00"},
        "pcb": {"status": "done", "deps": ["schematic"]}, "jlcpcb": {"status": "done", "deps": ["pcb"]},
        "final": {"status": "done", "deps": ["jlcpcb"]}}))
    (root / "reviews/schematic.md").write_text("# Review: schematic (attempt 2)\n\n## Summary\n\nThe second attempt "
                                               "fixes the supply sequencing that failed before.\n\nVERDICT: PASS\n")
    (root / "reviews/pcb.md").write_text("# Review: pcb (attempt 1)\n\nNo finding.\n\nVERDICT: PASS\n")
    (root / "docs/cost_summary.json").write_text(json.dumps({"units": 5, "total_chf": 312.48, "per_unit_chf": 62.5,
                                                             "items": {"main_pcb": 12.6, "parts": 52.89}}))
    return {"slug": "old-design", "kind": "predecessor", "project": str(root), "title": "Old design v1",
            "description": "Designed before agentic-pcb existed.", "category": "Audio",
            "workflow": {"label": "predecessor workflow", "note": "Not an agentic-pcb run."},
            "review_history": "from-attempt-number", "ordered": "2026-11-27", "built": True, "measured": True,
            "invoice": {"total": 143.06, "currency": "USD", "source": "paper"},
            "method": {"harness": [{"name": "Claude Code", "version": None}], "models": ["Model A", "Model B"],
                       "human_inputs": {"total": 18}, "source": "published paper"},
            "numbers": {"api_cost": {"usd": 500, "approx": True, "billed": False,
                                     "label": "design, equivalent at API list prices (not billed)"},
                        "time": {"active_s": 70560, "wall_text": "several days"}},
            "facts": [{"group": "Measured", "label": "Dynamic range", "value": "98.1 dB", "source": "paper"}]}


def test_predecessor_entry_states_what_was_not_recorded(tmp_path):
    site, code, log = build(tmp_path, [predecessor(tmp_path)])
    assert code == 0, log
    entry = json.loads((site / "boards/old-design/entry.json").read_text())
    page = (site / "boards/old-design/index.html").read_text()
    t = text_of(page)
    assert entry["workflow"]["kind"] == "predecessor" and "Workflow predecessor workflow" in t
    assert entry["workflow"]["note"] == "Not an agentic-pcb run."
    # phases and review results come from the project's files
    hist = {p["name"]: [(h["result"], bool(h.get("inferred"))) for h in p["history"]] for p in entry["phases"]}
    assert hist["schematic"] == [("FAIL", True), ("PASS", False)] and hist["pcb"] == [("PASS", False)]
    assert hist["final"] == []                                          # no review file: nothing is made up
    assert "The second attempt fixes the supply sequencing" in json.dumps(entry["phases"])
    assert "Only the last review of a phase is kept" in entry["phases_note"]
    # what no document states is not made up: no version of the harness, no sessions, no cost of failed attempts
    assert [(h["name"], h["version"]) for h in entry["method"]["harness"]] == [("Claude Code", None)]
    assert entry["numbers"]["sessions"] is None and entry["cost_card"]["design"]["failed_attempts_usd"] is None
    # ladder: no order package in this folder, so the stated steps carry the status
    assert entry["status"]["stage"] == "measured" and "Status ✓ measured Models Model A, Model B" in t
    steps = entry["status"]["ladder"]["steps"]
    assert not steps[2]["reached"] and steps[3]["date"] == "2026-11-27"
    # cost: the estimate of the project, the invoice, and a design cost that was never billed
    assert "Manufacturing CHF 62.50 per unit, CHF 312.48 for 5 units (estimate); invoice USD 143.06" in t
    assert "Design cost not billed; about USD 500 at API list prices" in t
    assert "USD 643" not in t and "USD 643" not in text_of((site / "compare.html").read_text())
    assert entry["cost_card"]["total"]["sum"] is None    # a notional cost is never added to a paid one
    assert "Design time 19.6 h active, over several days" in t and "Attempts 3, 1 failed" in t
    # stated facts (measured values) stay in the data; the page does not list them
    assert entry["facts"][0]["label"] == "Dynamic range" and "Dynamic range" not in t
    assert text_of(page.split('<p class="linkline">')[1].split("</p>")[0]) == "Data (JSON)"
    assert not (site / "boards/old-design/docs").exists()                # nothing is copied out of such a project
    assert str(tmp_path) not in page and str(tmp_path) not in json.dumps(entry)


# ------------------------------------------------------------------ the download of a board

def members(site, slug):
    """{path in the archive without its top folder: bytes} of the download of a board."""
    with zipfile.ZipFile(site / "boards" / slug / f"{slug}.zip") as z:
        assert all(n.startswith(slug + "/") for n in z.namelist())
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}


def test_download_holds_the_files_of_the_board(tmp_path):
    cfg = project(tmp_path, inject=[])
    root = cfg.parent
    e, res, out = run(cfg)
    assert res["status"] == "complete", out
    (root / "spec").mkdir()
    (root / "spec/limits.json").write_text("{}\n")
    (root / "DECISIONS.md").write_text("# Decisions\n")
    (root / "sim").mkdir()
    (root / "sim/ripple.cir").write_text("* ripple\n.end\n")
    (root / "notes.md").write_text("not one of the board's files\n")
    spec = {"slug": "test-supply", "project": str(root), "download": {"include": ["hw", "fw"]}}   # this design's names
    site, code, log = build(tmp_path, [spec], render=False)
    assert code == 0, log
    files = members(site, "test-supply")
    # the specification, the decisions, the documents, the reviews, the design files, the manufacturing package
    assert {"README.txt", "entry.json", "SPEC.md", "spec/limits.json", "DECISIONS.md", "docs/arch.md",
            "docs/cost_summary.json", "reviews/schematic.md", "reviews/final.md", "hw/board.sch", "hw/board.pcb",
            "fw/NOT_NEEDED.md", "sim/ripple.cir", "jlcpcb/gerbers.zip", "jlcpcb/bom.csv", "jlcpcb/cpl.csv",
            "jlcpcb/stock_check.csv"} <= set(files)
    assert {n.split("/")[0] for n in files if "/" in n} == {"spec", "docs", "reviews", "hw", "fw", "sim", "jlcpcb"}
    # never: the state of the run and its logs, build output, the project file, anything that was not asked for
    assert (root / ".agentic-pcb").is_dir() and (root / "build").is_dir()
    assert not any(n.startswith((".", "build/")) or "/." in n for n in files)
    assert "agentic-pcb.yaml" not in files and "notes.md" not in files
    # no file tells where the project is on this machine
    for name, data in files.items():
        assert str(tmp_path).encode() not in data and b"/home/" not in data and str(Path.home()).encode() not in data, name
    # the data of the page is the page's own file; the README says what this is
    assert files["entry.json"] == (site / "boards/test-supply/entry.json").read_bytes()
    assert json.loads(files["entry.json"])["download"] == {"file": "test-supply.zip"}
    readme = files["README.txt"].decode()
    assert readme.startswith("Test supply (prototype v1)\n==========================\n")
    assert "  hw/" in readme and "  jlcpcb/" in readme and "  SPEC.md" in readme
    assert "Workflow: agentic-pcb" in readme and "Status: ready to order" in readme
    assert "Licence: not stated yet" in readme and "Made by agentic-pcb" in readme
    assert "licence: not stated yet" in log and "download test-supply.zip" in log
    # the link is the last of the line of links
    page = (site / "boards/test-supply/index.html").read_text()
    line = page.split('<p class="linkline">')[1].split("</p>")[0]
    assert text_of(line).endswith("Data (JSON) · Download all (ZIP)")
    assert re.search(r'<a href="test-supply\.zip" download title="[\d.]+ MB, \d+ files">Download all \(ZIP\)</a>$', line)
    # the owner states the licence (registry or gallery block): the README carries it
    site, code, log = build(tmp_path, [{**spec, "license": "CERN-OHL-S-2.0"}], render=False)
    assert code == 0 and "licence: not stated yet" not in log
    assert "\nLicence: CERN-OHL-S-2.0\n" in members(site, "test-supply")["README.txt"].decode()
    assert json.loads((site / "boards/test-supply/entry.json").read_text())["license"] == "CERN-OHL-S-2.0"
    # switched off: no archive and no link
    site, code, log = build(tmp_path, [{**spec, "download": False}], render=False)
    assert code == 0 and not (site / "boards/test-supply/test-supply.zip").exists()
    page = (site / "boards/test-supply/index.html").read_text()
    assert "Download all" not in page and "no download" in log
    assert "download" not in json.loads((site / "boards/test-supply/entry.json").read_text())


def test_download_leaves_out_private_data_and_says_so(tmp_path):
    from agentic_pcb.gallery import bundle
    cfg = project(tmp_path, inject=[])
    root = cfg.parent
    e, res, out = run(cfg, until="architecture")
    hw = root / "hardware"
    hw.mkdir()
    key = "sk-" + "ant-" + "a1B2" * 8                                       # has the form of a key, is none
    # paths into the project are made relative; in a KiCad file they still work
    (root / "docs/where.md").write_text(f"The schematic is {root}/hardware/board.kicad_sch.\n")
    (hw / "board.kicad_pcb").write_text(f'(kicad_pcb (model "{root}/hardware/lib/part.step")\n'
                                        f' (model "{root}/docs/part.step") (model "/home/someone/kicad/other.step"))\n')
    # private data: the file is left out
    (root / "docs/contact.md").write_text("first line\nQuestions to jane.doe@uni-example.ch\n")
    (root / "docs/setup.md").write_text("The tools are in /home/someone/tools.\n")
    (root / "docs/windows.md").write_text("C:\\Users\\someone\\board\n")
    (root / "docs/token.md").write_text(f"export KEY={key}\n")
    (root / "docs/account.md").write_text("organization_id: 0123abcd-4567\n")
    (root / "docs/drawing.pdf").write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n"
                                            + zlib.compress(b"<< /Title (/home/someone/board.kicad_pcb) >>")
                                            + b"\nendstream\nendobj\n\x00\xff")
    (root / "jlcpcb").mkdir()
    with zipfile.ZipFile(root / "jlcpcb/gerbers.zip", "w") as z:
        z.writestr("board-F_Cu.gbr", "G04 plotted from /home/someone/board*\n")
    with zipfile.ZipFile(root / "jlcpcb/panel.zip", "w") as z:
        z.writestr("panel-F_Cu.gbr", "G04 a clean file*\n")
    (root / "docs/packed.tar.gz").write_bytes(b"\x1f\x8b\x08\x00rest")
    # never in an archive: locks, local settings, backups, logs, hidden files, links, photos
    (hw / "~board.kicad_pro.lck").write_text('{"hostname":"bench","username":"someone"}\n')
    (hw / "board.kicad_prl").write_text("{}\n")
    (hw / "board-backups").mkdir()
    (hw / "board-backups/board-2027-01-01.zip").write_text("old\n")
    (root / "docs/run.log").write_text("log\n")
    (root / "docs/.notes.md").write_text("hidden\n")
    (root / "docs/sessions").mkdir()
    (root / "docs/sessions/transcript.md").write_text("what was said\n")
    (root / "docs/photo.jpg").write_bytes(b"\xff\xd8\xff\xe0 a photo")
    (tmp_path / "outside.md").write_text("not in the project\n")
    (root / "docs/link.md").symlink_to(tmp_path / "outside.md")
    site, code, log = build(tmp_path, [{"slug": "test-supply", "project": str(root)}], render=False)
    assert code == 0, log
    files = members(site, "test-supply")
    assert files["docs/where.md"] == b"The schematic is hardware/board.kicad_sch.\n"
    assert files["hardware/board.kicad_pcb"].decode() == ('(kicad_pcb (model "${KIPRJMOD}/lib/part.step")\n'
                                                          ' (model "${KIPRJMOD}/../docs/part.step") (model "other.step"))\n')
    assert "paths into the project made relative in 2 file(s): docs/where.md, hardware/board.kicad_pcb" in log
    assert "jlcpcb/panel.zip" in files and "docs/arch.md" in files
    for name, why in (("docs/contact.md", "e-mail address (line 2)"), ("docs/setup.md", "home folder path (line 1)"),
                      ("docs/windows.md", "home folder path (line 1)"), ("docs/token.md", "key or token (line 1)"),
                      ("docs/account.md", "account, organisation or session id (line 1)"),
                      ("docs/drawing.pdf", "home folder path"),
                      ("jlcpcb/gerbers.zip", "board-F_Cu.gbr: home folder path (line 1)"),
                      ("docs/packed.tar.gz", "an archive that cannot be checked")):
        assert name not in files, name
        kind = "not checked" if "archive" in why else "private data"
        assert f"LEFT OUT, {kind}: {why}: {name}" in log, (name, log)
    # the report names the file and the kind of string, never the string
    assert "jane.doe" not in log and "/home/someone" not in log and key not in log
    for name in ("hardware/~board.kicad_pro.lck", "hardware/board.kicad_prl", "docs/run.log", "docs/.notes.md",
                 "hardware/board-backups/board-2027-01-01.zip", "docs/sessions/transcript.md", "docs/photo.jpg",
                 "docs/link.md"):
        assert name not in files, name
    assert "left out, media (photo, audio or video): 1 file(s): docs/photo.jpg" in log
    assert "left out, a link: 1 file(s): docs/link.md" in log
    for data in files.values():
        assert b"someone" not in data and b"jane" not in data and key.encode() not in data
    # the check of the finished site opens the archives as well
    with zipfile.ZipFile(site / "boards/test-supply/extra.zip", "w") as z:
        z.writestr("notes.txt", "from jane.doe@uni-example.ch\n")
    assert gallery.privacy_scan(site) == ["boards/test-supply/extra.zip: notes.txt: e-mail address (line 1)"]
    # what is no person's address, and what only looks like a path or an id, is left alone
    for ok in ("https://example.org/~me/page", "git@github.com:me/repo.git", "noreply@example.org", "C5 100n@50V",
               '(uuid "0f3a9c2e-1b7d-4e5f-9a8b-112233445566")', "password: see the manual", "${KIPRJMOD}/lib/x.step"):
        assert bundle.findings(ok) == [], ok


def test_download_of_a_design_without_a_run_log_comes_from_its_public_copy(tmp_path):
    spec = predecessor(tmp_path)
    (tmp_path / "old-design/docs/private_notes.md").write_text("only in the working folder\n")
    public = tmp_path / "old-design-public"
    for rel, text in (("LICENSE.md", "CERN-OHL-S-2.0\n"), ("LICENSES/CERN-OHL-S-2.0.txt", "the text\n"),
                      ("SPEC.md", "# SPEC\n"), ("hardware/old.kicad_pcb", "(kicad_pcb)\n"),
                      ("docs/guide.md", f"Made in {tmp_path}/old-design/docs and {public}/docs.\n"),
                      ("docs/big/scan.md", "left out by the registry\n"),
                      ("docs/design_sessions/session.html", "<p>transcript</p>\n"),
                      ("jlcpcb/bom.csv", "Comment,Designator\n"), ("images/photo.md", "not a design file\n"),
                      ("README.md", "the repository's own page\n")):
        (public / rel).parent.mkdir(parents=True, exist_ok=True)
        (public / rel).write_text(text)
    # without a public copy there is no download: the working folder is never packed
    site, code, log = build(tmp_path, [spec])
    assert code == 0 and not (site / "boards/old-design/old-design.zip").exists() and "old-design: no download" in log
    spec.update({"images_from": str(public), "license": "CERN-OHL-S-2.0 (hardware); see LICENSE.md",
                 "repository": "https://example.org/old-design",
                 "download": {"exclude": ["docs/big/*"], "note": "The full data: https://example.org/data"}})
    site, code, log = build(tmp_path, [spec], render=False)
    assert code == 0, log
    files = members(site, "old-design")
    assert set(files) == {"README.txt", "entry.json", "SPEC.md", "LICENSE.md", "LICENSES/CERN-OHL-S-2.0.txt",
                          "hardware/old.kicad_pcb", "docs/guide.md", "jlcpcb/bom.csv"}
    assert files["docs/guide.md"] == b"Made in docs and docs.\n"            # both folders of the project
    readme = files["README.txt"].decode()
    assert "Licence: CERN-OHL-S-2.0 (hardware); see LICENSE.md" in readme and "LICENSE.md" in readme.split("Not in")[0]
    assert "The full data: https://example.org/data" in readme and "Repository: https://example.org/old-design" in readme
    assert "Workflow: predecessor workflow" in readme and "Status: measured" in readme
    assert "left out, left out in the registry: 1 file(s): docs/big/scan.md" in log
    page = (site / "boards/old-design/index.html").read_text()
    assert text_of(page.split('<p class="linkline">')[1].split("</p>")[0]) == "Repository · Data (JSON) · Download all (ZIP)"


# ------------------------------------------------------------------ safety of the generated pages

def test_markdown_is_escaped_and_loads_nothing():
    html = markdown.render("# T\n\n<script>alert(1)</script> [x](javascript:alert(1)) ![pic](https://x.org/y.png)\n\n"
                           "| a | b |\n|---|---|\n| <b>1</b> | [ok](https://example.org/) |\n")
    assert "<script" not in html and "javascript:" not in html.replace("(javascript:alert(1))", "")
    assert 'href="javascript' not in html and "<img" not in html and "<b>" not in html
    assert '<a href="https://example.org/"' in html and "<table>" in html


def test_private_paths_stop_the_build(tmp_path):
    spec = predecessor(tmp_path)
    spec["description"] = "Files are in /home/somebody/secret-design."
    site, code, log = build(tmp_path, [spec])
    assert code == 1 and "PRIVATE DATA" in log and "/home/somebody" in log
    spec["description"] = "Files are in ~/designs/secret-design."           # a path from the home folder, too
    site, code, log = build(tmp_path, [spec])
    assert code == 1 and "PRIVATE DATA" in log and "~/designs" in log
    spec["description"] = "About 5 V; see https://example.org/~me/ for more."
    assert build(tmp_path, [spec])[1] == 0
    # an e-mail address, a key or an account id is named by its kind; the string is not printed again
    spec["description"] = "Questions to jane.doe@uni-example.ch."
    site, code, log = build(tmp_path, [spec])
    assert code == 1 and "PRIVATE DATA" in log and "e-mail address (line" in log and "jane.doe" not in log
    # the board's archive would carry it in its README: no archive is made, and the report says why
    public = tmp_path / "old-design-public"
    (public / "hardware").mkdir(parents=True)
    (public / "hardware/old.kicad_pcb").write_text("(kicad_pcb)\n")
    site, code, log = build(tmp_path, [{**spec, "images_from": str(public)}], render=False)
    assert code == 1 and "old-design: NO DOWNLOAD: its README.txt would hold private data: e-mail address" in log
    assert not list(site.rglob("*.zip")) and "Download all" not in (site / "boards/old-design/index.html").read_text()


def test_paths_inside_the_project_become_project_relative(tmp_path, monkeypatch):
    """What a tool printed about the project (ERC: "Saved report to <project>/build/erc.json") does not show
    where the project is on the machine."""
    from agentic_pcb.gallery import entry as entry_mod
    home = tmp_path / "home"
    root = home / "runs" / "pilot"
    root.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    said = {"detail": f"Saved ERC Report to {root}/build/erc.json", "list": [f"~/runs/pilot/hardware, {root}"],
            "other": f"{root}-old/x", "n": 3}
    assert entry_mod.public(said, root) == {"detail": "Saved ERC Report to build/erc.json", "list": ["hardware, ."],
                                            "other": "~/runs/pilot-old/x", "n": 3}
    assert entry_mod.public(f"{root}/a") == "~/runs/pilot/a"                 # without the project: masked only


def test_missing_project_is_an_error_unless_skipped(tmp_path):
    entries = [{"slug": "gone", "project": str(tmp_path / "nowhere")}]
    site, code, log = build(tmp_path, entries)
    assert code == 2 and "project folder not found" in log and not (site / "index.html").exists()
    site, code, log = build(tmp_path, entries, skip_missing=True)
    assert code == 0 and "No boards yet" in (site / "index.html").read_text()
    # a folder that this command did not make is not overwritten
    other = tmp_path / "mine"
    other.mkdir()
    (other / "keep.txt").write_text("x")
    assert main(["gallery", "build", "--out", str(other), "--registry", str(registry(tmp_path, []))]) == 2
    assert (other / "keep.txt").read_text() == "x"


def test_review_summary_is_a_sentence_of_the_review_or_nothing():
    assert review_summary("# Review\n\n## Summary\n\nAll limits are met and the layout follows the plan. More.\n\n"
                          "VERDICT: PASS\n") == "All limits are met and the layout follows the plan."
    assert review_summary("# Review\n\n| a | b |\n|---|---|\n\nVERDICT: FAIL\n") == ""
    assert review_summary("") == ""


def test_old_step_name_production_ready_is_read_as_ready_to_order(tmp_path):
    """Entries written before 2026-12-19 call the step production-ready; they load with the new name."""
    from agentic_pcb.gallery import costs, entry as entry_mod
    assert costs.step_name("production-ready") == "ready to order"
    assert costs.rank("production-ready") == costs.rank("ready to order") == 2
    e = {"schema": entry_mod.SCHEMA, "slug": "old",
         "status": {"stage": "production-ready",
                    "ladder": {"step": "production-ready", "steps": [{"name": "production-ready", "reached": True}]}}}
    (tmp_path / "entry.json").write_text(json.dumps(e), encoding="utf-8")
    st = entry_mod.load_entry(tmp_path)["status"]
    assert st["stage"] == st["ladder"]["step"] == st["ladder"]["steps"][0]["name"] == "ready to order"
