"""Aggregation on synthetic results (offline, no KiCad)."""
import csv
import json

import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the bench scripts are plain files

import aggregate as ag  # noqa: E402


def test_quantile_and_wilson():
    assert ag.quantile([1, 2, 3, 4], 0.5) == 2.5
    assert ag.quantile([10], 0.9) == 10
    assert ag.quantile([], 0.5) is None
    lo, hi = ag.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    lo, hi = ag.wilson(0, 20)
    assert lo == 0 and hi == pytest.approx(0.1611, abs=1e-3)


def test_percentile_rank_counts_ties_half():
    r = ag.percentile_rank([10, 20, 43.5, 43.5, 60, 70], 43.5)
    assert (r["below"], r["ties"], r["above"]) == (2, 2, 2)
    assert r["percentile"] == 50.0


def project(repo, score, symbols, cats=None, status="ok", **metrics):
    m = {"off_grid": 0, "overlaps": 0, "wire_crossings": 0, "outside_frame": 0, "unannotated": 0,
         "power_symbols_misoriented": 0, "titles_too_long": 0, "wired_ratio": 0.7, "interface_visibility": 1.0}
    m.update(metrics)
    return {"kind": "project", "repo": repo, "project": f"{repo}-{symbols}.kicad_sch", "status": status,
            "score": score, "symbols": symbols, "sheets": 1, "kicad_major": "8", "created_year": 2023,
            "categories": cats or {"clutter": score, "connections": score}, "subscores": {"wired_ratio": 1.0},
            "metrics": m, "measured_at": "2026-12-18T10:00:00+00:00"}


def repo_line(repo, status="ok", t="2026-12-18T10:00:00+00:00", reason="", created="2023-05-01T00:00:00Z"):
    return {"kind": "repo", "repo": repo, "status": status, "skip_reason": reason, "measured_at": t,
            "created_at": created, "created_year": int(created[:4])}


def write_results(tmp_path):
    res = tmp_path / "results"
    (res / "tasks").mkdir(parents=True)
    lines = []
    for i, sc in enumerate([20, 35, 50, 65, 85, 90]):
        lines += [project(f"o/r{i}", sc, 40), repo_line(f"o/r{i}")]
    # a repository with two projects: the larger one counts in the main distribution
    lines += [project("o/multi", 95, 10), project("o/multi", 30, 120), repo_line("o/multi")]
    # one that failed on the first try and worked later (latest record wins)
    lines += [repo_line("o/retry", "clone_error", "2026-12-18T09:00:00+00:00")]
    lines += [project("o/retry", 70, 30, overlaps=3), repo_line("o/retry", t="2026-12-18T11:00:00+00:00")]
    lines += [repo_line("o/old", "skipped", reason="legacy_kicad5_only")]
    lines += [project("o/tiny", 100, 2, status="skipped"), repo_line("o/tiny", "skipped", reason="no_usable_project: too_small")]
    # created in 2026: a separate group, never pooled with the human baseline
    p26 = project("o/new2026", 40, 60)
    p26["commit_date"] = "2026-08-01T00:00:00+00:00"
    lines += [p26, repo_line("o/new2026", created="2026-07-01T00:00:00Z")]
    p_late = project("o/latecommit", 99, 50)
    p_late["commit_date"] = "2026-03-01T00:00:00+00:00"
    lines += [p_late, repo_line("o/latecommit", created="2024-02-02T00:00:00Z")]
    (res / "tasks" / "task-0000.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines) + "{broken\n")
    ref = project("bass-interface", 43.5, 443, wired_ratio=0.0, overlaps=146)
    ref["kind"] = "reference"
    (res / "reference.jsonl").write_text(json.dumps(ref) + "\n")
    names = [f"o/r{i}" for i in range(6)] + ["o/multi", "o/retry", "o/old", "o/tiny", "o/notyet", "o/new2026",
                                             "o/latecommit"]
    with open(tmp_path / "sample.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["idx", "full_name"])
        w.writeheader()
        w.writerows({"idx": i, "full_name": n} for i, n in enumerate(names))
    return res


def test_analyse_end_to_end(tmp_path):
    res = write_results(tmp_path)
    d = ag.analyse(res, tmp_path / "sample.csv", tmp_path / "missing.json", None)
    cov = d["coverage"]
    assert cov["repositories_measured"] == 12 and cov["not_yet_measured"] == 1
    assert cov["usable_repositories"] == 9 and cov["usable_repositories_recent"] == 1
    assert cov["repository_status"] == {"ok": 10, "skipped": 2}
    assert cov["skip_reasons"]["legacy_kicad5_only"] == 1
    scores = sorted(d["_scores"])
    assert scores == [20, 30, 35, 50, 65, 70, 85, 90, 99]      # o/multi counts with its 120-symbol project
    assert d["_scores_recent"] == [40]                           # the 2026 repository is not in the baseline
    assert d["score_all_projects"]["n"] == 10
    rk = d["reference"]["rank"]
    assert (rk["below"], rk["above"]) == (3, 6)
    assert d["recent"]["reference_rank"]["below"] == 1         # 40 < 43.5
    assert d["recent"]["label"] == "2026, may include AI-generated designs"
    mc = d["main_commit_before_recent"]                          # only o/latecommit has a 2026 commit date
    assert mc["n"] == 0 and mc["excluded_commit_on_or_after"] == 9   # the others carry no commit_date here
    assert d["gate_pass"]["score"]["k"] == 3                     # 85, 90 and 99
    assert d["gate_pass"]["overlaps <= 0"]["k"] == 8             # o/retry has overlaps
    assert d["reference"]["gate"]["all"] is False
    assert any("unreadable line" in n for n in d["notes"])
    md = ag.markdown(d)
    assert "**This is a sample.**" in md and "bass-interface" in md
    assert "## 2026, may include AI-generated designs" in md


def test_main_writes_outputs(tmp_path):
    res = write_results(tmp_path)
    out = tmp_path / "summary"
    ag.main(["--results", str(res), "--sample", str(tmp_path / "sample.csv"), "--meta", str(tmp_path / "x.json"),
             "--gate", "", "--out", str(out)])
    d = json.loads((out / "summary.json").read_text())
    assert d["score"]["n"] == 9 and d["recent"]["usable_repositories"] == 1 and d["gate"]["min_score"] == 80
    assert (out / "summary.md").read_text().startswith("# Human-design baseline")
