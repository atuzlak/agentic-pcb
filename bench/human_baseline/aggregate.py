#!/usr/bin/env python3
"""Summarise the human-design readability baseline: summary.md, summary.json, score_histogram.png.

Reads the JSON lines written by measure.py (results/tasks/*.jsonl and results/reference.jsonl) and
the sample (sample.csv, selection_meta.json). The main distribution uses one project per repository
(its largest usable project, by symbol count), so that repositories with many boards do not weigh
more; all usable projects are reported separately. Repositories created from 2026 on (they may include
AI-generated designs) are a separate group, reported apart from the human baseline.

    python3 aggregate.py --results <results folder> [--out <folder>]

Standard library only; matplotlib (optional) draws the histogram; PyYAML (optional) reads the gate
from variants/default.yaml, otherwise the built-in copy of that gate is used.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# copy of the schematic_readability gate in variants/default.yaml (used when PyYAML is missing)
DEFAULT_GATE = {"min_score": 80,
                "max": {"off_grid": 0, "overlaps": 0, "wire_crossings": 0, "outside_frame": 0, "unannotated": 0,
                        "power_symbols_misoriented": 0, "titles_too_long": 0},
                "min": {"wired_ratio": 0.5, "interface_visibility": 0.8}}
THRESHOLDS = [30, 40, 50, 60, 70, 80, 90]
DEFAULT_RECENT_FROM = "2026-01-01"   # repositories created from then on may include AI-generated designs
SIZE_BINS = [(0, 20, "5-19"), (20, 50, "20-49"), (50, 100, "50-99"), (100, 200, "100-199"), (200, 10 ** 9, "200+")]
SHEET_BINS = [(1, 2, "1 sheet"), (2, 5, "2-4 sheets"), (5, 10, "5-9 sheets"), (10, 10 ** 9, "10+ sheets")]


# ---------------------------------------------------------------------------------------- statistics

def quantile(xs: list[float], q: float) -> float | None:
    """Linear interpolation between order statistics (the common 'type 7' definition)."""
    if not xs:
        return None
    s = sorted(xs)
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def bootstrap_ci(xs: list[float], stat, n_boot: int = 2000, seed: int = 1) -> tuple[float, float] | None:
    if len(xs) < 2:
        return None
    rng = random.Random(seed)
    vals = sorted(stat([rng.choice(xs) for _ in xs]) for _ in range(n_boot))
    return vals[int(0.025 * n_boot)], vals[int(0.975 * n_boot) - 1]


def percentile_rank(xs: list[float], v: float) -> dict:
    """Share of xs below v (ties count half), with a Wilson interval for the strict share below."""
    n = len(xs)
    below = sum(1 for x in xs if x < v)
    ties = sum(1 for x in xs if x == v)
    return {"n": n, "below": below, "ties": ties, "above": n - below - ties,
            "percentile": round(100 * (below + 0.5 * ties) / n, 1) if n else None,
            "share_below_ci95": [round(100 * x, 1) for x in wilson(below, n)] if n else None}


def describe(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    n = len(xs)
    mean = sum(xs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    d = {"n": n, "mean": mean, "sd": sd, "min": min(xs), "max": max(xs)}
    for q in (5, 10, 25, 50, 75, 90, 95):
        d[f"p{q}"] = quantile(xs, q / 100)
    ci = bootstrap_ci(xs, lambda v: quantile(v, 0.5))
    d["median_ci95"] = list(ci) if ci else None
    return {k: (round(v, 3) if isinstance(v, float) else [round(x, 3) for x in v] if isinstance(v, list) else v)
            for k, v in d.items()}


def share(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None,
            "ci95": [round(100 * ci[0], 1), round(100 * ci[1], 1)] if ci else None}


# ---------------------------------------------------------------------------------------- input

def load_gate(path: Path | None) -> tuple[dict, str]:
    if path and path.is_file():
        try:
            import yaml
            v = yaml.safe_load(path.read_text())
            for c in v.get("gates", {}).get("schematic", {}).get("add", []):
                if c.get("check") == "schematic_readability":
                    return ({"min_score": c.get("min_score"), "max": c.get("max") or {}, "min": c.get("min") or {}},
                            str(path.relative_to(REPO)) if path.is_relative_to(REPO) else str(path))
        except ImportError:
            pass
    return DEFAULT_GATE, "built-in copy of variants/default.yaml"


def gate_result(p: dict, gate: dict) -> dict:
    M = p.get("metrics", {})
    res = {"score": p["score"] >= gate["min_score"]}
    for k, lim in gate["max"].items():
        res[f"{k} <= {lim:g}"] = M.get(k) is not None and M[k] <= lim
    for k, lim in gate["min"].items():
        res[f"{k} >= {lim:g}"] = M.get(k) is not None and M[k] >= lim
    res["all"] = all(res.values())
    return res


def read_results(results: Path) -> tuple[dict, list[str]]:
    """-> {repo: (repo_line, [project lines])}, keeping the latest record of each repository."""
    latest: dict = {}
    notes = []
    for f in sorted((results / "tasks").glob("*.jsonl")):
        buf = defaultdict(list)
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                notes.append(f"{f.name}:{i + 1}: unreadable line skipped")
                continue
            if r.get("kind") == "project":
                buf[r["repo"]].append(r)
            elif r.get("kind") == "repo":
                old = latest.get(r["repo"])
                if old is None or str(r.get("measured_at", "")) >= str(old[0].get("measured_at", "")):
                    latest[r["repo"]] = (r, buf.pop(r["repo"], []))
                else:
                    buf.pop(r["repo"], None)
    return latest, notes


def read_reference(results: Path) -> dict | None:
    f = results / "reference.jsonl"
    if not f.is_file():
        return None
    lines = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    return lines[-1] if lines else None


def read_sample(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def scoring_order(projects: list[dict]) -> list[tuple[str, str]]:
    try:
        sys.path.insert(0, str(REPO / "src"))
        from agentic_pcb.readability.metrics import SCORING
        return [(k, cat) for k, cat, *_ in SCORING]
    except Exception:
        keys = sorted({k for p in projects for k in p.get("subscores", {})})
        return [(k, "") for k in keys]


# ---------------------------------------------------------------------------------------- analysis

def main_project(projects: list[dict]) -> dict | None:
    ok = [p for p in projects if p.get("status") == "ok"]
    return max(ok, key=lambda p: (p.get("symbols") or 0, p.get("project", ""))) if ok else None


def bin_of(v: int, bins) -> str:
    for lo, hi, name in bins:
        if lo <= v < hi:
            return name
    return "other"


def group_table(rows: list[dict], key, order=None, thr: float = 80) -> list[dict]:
    g = defaultdict(list)
    for p in rows:
        g[key(p)].append(p["score"])
    names = order or sorted(g)
    out = []
    for name in names:
        xs = g.get(name, [])
        if not xs:
            continue
        out.append({"group": str(name), "n": len(xs), "median": round(quantile(xs, 0.5), 1),
                    "p25": round(quantile(xs, 0.25), 1), "p75": round(quantile(xs, 0.75), 1),
                    "pass_score_gate_pct": round(100 * sum(x >= thr for x in xs) / len(xs), 1)})
    return out


def group_of(rec: dict, recent_from: str) -> str:
    """'main' (created before recent_from), 'recent' (on or after) or 'unknown' (no creation date)."""
    created = rec.get("created_at") or (f"{rec['created_year']}-01-01" if rec.get("created_year") else "")
    if not created:
        return "unknown"
    return "recent" if str(created)[:10] >= recent_from else "main"


def analyse(results: Path, sample_path: Path, meta_path: Path, gate_path: Path | None,
            recent_from: str | None = None) -> dict:
    sample = read_sample(sample_path)
    in_sample = {r["full_name"] for r in sample}
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
    latest, notes = read_results(results)
    if in_sample:
        outside = [k for k in latest if k not in in_sample]
        if outside:
            notes.append(f"{len(outside)} measured repositories are not in the current sample and are ignored")
        latest = {k: v for k, v in latest.items() if k in in_sample}
    ref = read_reference(results)
    gate, gate_src = load_gate(gate_path)

    repo_status = Counter(r["status"] for r, _ in latest.values())
    skip_reasons = Counter()
    for r, projs in latest.values():
        if r["status"] == "skipped":
            reason = r.get("skip_reason") or "unknown"
            if reason.startswith("no_usable_project"):
                reason = "no usable project (" + reason.split(":", 1)[1].strip() + ")"
            skip_reasons[reason] += 1
        elif r["status"] != "ok":
            skip_reasons[f"{r['status']}: {(r.get('error') or '')[:60]}"] += 1
    proj_status = Counter(p["status"] for _, projs in latest.values() for p in projs)
    proj_reasons = Counter((p.get("error") or "").split(":")[0] for _, projs in latest.values() for p in projs
                           if p["status"] != "ok")

    # one project per usable repository, split by creation date: before recent_from = the human baseline,
    # from recent_from on = a separate group that may include AI-generated designs
    recent_from = recent_from or (meta.get("sample", {}) or {}).get("recent_from") or DEFAULT_RECENT_FROM
    usable = [(r, projs) for r, projs in latest.values() if r["status"] == "ok"]
    groups: dict = {"main": [], "recent": [], "unknown": []}
    all_ok = {"main": [], "recent": [], "unknown": []}
    for r, projs in usable:
        g = group_of(r, recent_from)
        m = main_project(projs)
        if m:
            groups[g].append(m)
        all_ok[g] += [p for p in projs if p.get("status") == "ok"]
    if groups["unknown"]:
        notes.append(f"{len(groups['unknown'])} usable repositories without a creation date are left out")
    mains = groups["main"]
    scores = [p["score"] for p in mains]
    order = scoring_order(mains)
    cats = []
    for _, c in order:
        if c and c not in cats:
            cats.append(c)
    if not cats:
        cats = sorted({c for p in mains for c in p.get("categories", {})})
    recent_label = f"{recent_from[:4]}, may include AI-generated designs"

    out: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": "Sample of public GitHub repositories (repository search frame), KiCad 6+ projects only. "
                f"Human baseline: repositories created before {recent_from}, one project per repository (the "
                f"largest usable one). Repositories created from {recent_from} on are reported separately "
                "because they may include AI-generated designs.",
        "recent_from": recent_from,
        "selection": {"frame_size": meta.get("frame", {}).get("size"), "frame_retrieved_at":
                      meta.get("frame", {}).get("retrieved_at"), "eligible": meta.get("sample", {}).get("eligible"),
                      "candidates": len(sample) or None, "seed": meta.get("sample", {}).get("seed"),
                      "candidates_main": sum(1 for r in sample if r.get("group") == "main") or None,
                      "candidates_recent": sum(1 for r in sample if r.get("group") == "recent") or None},
        "coverage": {"repositories_measured": len(latest), "not_yet_measured": (len(sample) - len(latest)) if sample else None,
                     "repository_status": dict(repo_status), "skip_reasons": dict(skip_reasons.most_common()),
                     "project_status": dict(proj_status),
                     "project_not_ok_reasons": dict(proj_reasons.most_common()),
                     "usable_repositories": len(mains), "usable_projects": len(all_ok["main"]),
                     "usable_repositories_recent": len(groups["recent"]),
                     "usable_projects_recent": len(all_ok["recent"])},
        "gate": {"source": gate_src, **gate},
        "score": describe(scores),
        "score_all_projects": describe([p["score"] for p in all_ok["main"]]),
        "notes": notes,
    }
    if ref:
        out["reference"] = {k: ref.get(k) for k in ("repo", "project", "commit", "status", "score", "categories",
                                                     "kicad_file_version", "kicad_major", "sheets", "symbols")}
        out["reference"]["tool"] = ref.get("tool")
        out["reference"]["gate"] = gate_result(ref, gate) if ref.get("metrics") and ref.get("score") is not None else None
        if ref.get("score") is not None and scores:
            out["reference"]["rank"] = percentile_rank(scores, ref["score"])
            out["reference"]["rank_all_projects"] = percentile_rank([p["score"] for p in all_ok["main"]], ref["score"])
    # gate
    res = [gate_result(p, gate) for p in mains]
    conds = list(res[0]) if res else []
    out["gate_pass"] = {c: share(sum(r[c] for r in res), len(res)) for c in conds}
    out["score_thresholds"] = {str(t): share(sum(s >= t for s in scores), len(scores)) for t in THRESHOLDS}
    out["score_for_pass_share"] = {f"{p}%": (round(quantile(scores, 1 - p / 100), 1) if scores else None)
                                   for p in (90, 75, 50, 25, 10)}
    # categories
    out["categories"] = {}
    for c in cats:
        xs = [p["categories"][c] for p in mains if c in p.get("categories", {})]
        d = {"n": len(xs), "median": round(quantile(xs, 0.5), 1) if xs else None,
             "p25": round(quantile(xs, 0.25), 1) if xs else None, "p75": round(quantile(xs, 0.75), 1) if xs else None}
        if ref and c in (ref.get("categories") or {}) and xs:
            d["reference"] = ref["categories"][c]
            d["reference_percentile"] = percentile_rank(xs, ref["categories"][c])["percentile"]
        out["categories"][c] = d
    # scored metrics
    out["metrics"] = {}
    for k, c in order:
        xs = [p["metrics"][k] for p in mains if p.get("metrics", {}).get(k) is not None]
        if not xs:
            continue
        sub = [p["subscores"][k] for p in mains if k in p.get("subscores", {})]
        out["metrics"][k] = {"category": c, "n": len(xs), "median": round(quantile(xs, 0.5), 3),
                             "p25": round(quantile(xs, 0.25), 3), "p75": round(quantile(xs, 0.75), 3),
                             "full_subscore_pct": round(100 * sum(s >= 1 for s in sub) / len(sub), 1) if sub else None,
                             "reference": (ref.get("metrics") or {}).get(k) if ref else None}
    # breakdowns
    thr = gate["min_score"]
    out["by_kicad_version"] = group_table(mains, lambda p: p.get("kicad_major") or "unknown",
                                          order=sorted({p.get("kicad_major") or "unknown" for p in mains},
                                                       key=lambda s: (len(s.split()[0]), s)), thr=thr)
    out["by_created_year"] = group_table(mains, lambda p: p.get("created_year") or "unknown", thr=thr)
    out["by_symbols"] = group_table(mains, lambda p: bin_of(p.get("symbols") or 0, SIZE_BINS),
                                    order=[b[2] for b in SIZE_BINS], thr=thr)
    out["by_sheets"] = group_table(mains, lambda p: bin_of(p.get("sheets") or 1, SHEET_BINS),
                                   order=[b[2] for b in SHEET_BINS], thr=thr)
    # sensitivity: an older repository can still carry a schematic committed after recent_from
    old_commit = [p for p in mains if p.get("commit_date") and p["commit_date"][:10] < recent_from]
    oc = [p["score"] for p in old_commit]
    out["main_commit_before_recent"] = {
        "n": len(oc), "excluded_commit_on_or_after": len(mains) - len(old_commit), "score": describe(oc),
        "reference_rank": percentile_rank(oc, ref["score"]) if ref and ref.get("score") is not None and oc else None}
    # the recent group, reported apart
    rs = [p["score"] for p in groups["recent"]]
    rres = [gate_result(p, gate) for p in groups["recent"]]
    out["recent"] = {
        "label": recent_label, "created_from": recent_from, "usable_repositories": len(rs),
        "usable_projects": len(all_ok["recent"]), "score": describe(rs),
        "reference_rank": percentile_rank(rs, ref["score"]) if ref and ref.get("score") is not None and rs else None,
        "gate_pass": {c: share(sum(r[c] for r in rres), len(rres)) for c in (["score", "all"] if rres else [])},
        "categories": {c: (round(quantile(xs, 0.5), 1) if xs else None) for c in cats
                       for xs in [[p["categories"][c] for p in groups["recent"] if c in p.get("categories", {})]]},
        "by_kicad_version": group_table(groups["recent"], lambda p: p.get("kicad_major") or "unknown", thr=thr),
    }
    out["_scores"] = scores
    out["_scores_recent"] = rs
    return out


# ---------------------------------------------------------------------------------------- output

def fmt(v, nd=1):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def ci(s: dict) -> str:
    return f"{fmt(s['pct'])} % ({s['k']} of {s['n']}; 95 % CI {s['ci95'][0]}-{s['ci95'][1]} %)" if s and s["n"] else "-"


def rank_sentence(rk: dict | None, what: str) -> str:
    if not rk:
        return f"- {what}: no data."
    return (f"- {what}: {rk['below']} of {rk['n']} score lower, {rk['above']} higher ({rk['ties']} equal): "
            f"percentile **{rk['percentile']}** (share lower, 95 % CI {rk['share_below_ci95'][0]}-"
            f"{rk['share_below_ci95'][1]} %).")


def markdown(d: dict) -> str:
    sel, cov, sc = d["selection"], d["coverage"], d["score"]
    ref = d.get("reference")
    rf = d["recent_from"]
    rec = d.get("recent") or {}
    L = ["# Human-design baseline: schematic readability of open KiCad projects", "",
         f"Generated {d['generated_at']} by `bench/human_baseline/aggregate.py`.", "",
         "**This is a sample.** The repositories were drawn at random (fixed seed, stratified by creation year) "
         "from a GitHub repository search for KiCad repositories (Linguist language KiCad Schematic or KiCad "
         "Layout, or topic `kicad`). It describes public GitHub repositories that this search finds, not KiCad "
         "designs in general. Only KiCad 6 or newer projects are measured. The score is the agentic-pcb "
         "readability score (deterministic metrics, weights as first proposed); no human rated these schematics.",
         "",
         f"**Human baseline = repositories created before {rf}.** Repositories created from {rf} on are a "
         f"separate stratum, reported in its own section as \"{rec.get('label', 'recent')}\": the number of new "
         "KiCad repositories rose sharply in 2026, and some of them may have been designed with AI tools.", "",
         "## Sample", "",
         f"- Frame: {fmt(sel['frame_size'])} repositories (search run {fmt(sel['frame_retrieved_at'])}), "
         f"{fmt(sel['eligible'])} eligible, {fmt(sel['candidates'])} candidates drawn (seed {fmt(sel['seed'])}): "
         f"{fmt(sel.get('candidates_main'))} created before {rf}, {fmt(sel.get('candidates_recent'))} from {rf} on.",
         f"- Measured: {cov['repositories_measured']} repositories"
         + (f", {cov['not_yet_measured']} not measured yet" if cov.get("not_yet_measured") else "") + ".",
         f"- Usable (at least one KiCad 6+ project that could be analysed): **{cov['usable_repositories']} "
         f"repositories created before {rf}** ({cov['usable_projects']} projects) and "
         f"{cov['usable_repositories_recent']} created from {rf} on ({cov['usable_projects_recent']} projects).", "",
         "| repository status | count |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in sorted(cov["repository_status"].items(), key=lambda x: -x[1])]
    L += ["", "| why a repository was not used | count |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in cov["skip_reasons"].items()] or ["| (none) | 0 |"]
    L += ["", f"## Score distribution: human baseline (created before {rf}, one project per repository)", ""]
    if sc.get("n"):
        L += [f"n = {sc['n']}; mean {fmt(sc['mean'])} (SD {fmt(sc['sd'])}); median {fmt(sc['p50'])} "
              f"(95 % CI {fmt(sc['median_ci95'][0])}-{fmt(sc['median_ci95'][1])}, bootstrap); "
              f"range {fmt(sc['min'])}-{fmt(sc['max'])}.", "",
              "| P5 | P10 | P25 | median | P75 | P90 | P95 |", "|---|---|---|---|---|---|---|",
              "| " + " | ".join(fmt(sc[k]) for k in ("p5", "p10", "p25", "p50", "p75", "p90", "p95")) + " |", "",
              "![score histogram](score_histogram.png)", ""]
        sa = d["score_all_projects"]
        L += [f"All usable projects of these repositories (several per repository possible): n = {sa['n']}, "
              f"median {fmt(sa.get('p50'))}, P25-P75 {fmt(sa.get('p25'))}-{fmt(sa.get('p75'))}.", ""]
    else:
        L += ["No usable projects yet.", ""]
    L += ["## The AI-designed reference: bass-interface", ""]
    if ref:
        L.append(f"Measured with the same pipeline: score **{fmt(ref.get('score'))}** (status {ref.get('status')}, "
                 f"KiCad file version {ref.get('kicad_file_version')}, {ref.get('sheets')} sheets, "
                 f"{ref.get('symbols')} symbols; kicad-cli {((ref.get('tool') or {}).get('kicad_cli'))}).")
        L.append("")
        L.append(rank_sentence(ref.get("rank"), f"Human baseline (created before {rf})"))
        if ref.get("rank_all_projects"):
            ra = ref["rank_all_projects"]
            L.append(f"- Human baseline, all usable projects: percentile {ra['percentile']} (n = {ra['n']}).")
        mc = d.get("main_commit_before_recent") or {}
        if mc.get("n"):
            L.append(rank_sentence(mc.get("reference_rank"), f"Human baseline restricted to schematics whose "
                                   f"measured commit is also before {rf} (n = {mc['n']}, "
                                   f"{mc['excluded_commit_on_or_after']} left out)"))
        L.append(rank_sentence(rec.get("reference_rank"), rec.get("label", "recent group")))
    else:
        L.append("Not measured yet (run `measure.py reference`).")
    L += ["", f"## Gate (human baseline, created before {rf})", "",
          f"Current gate ({d['gate']['source']}): score >= {d['gate']['min_score']} plus "
          "the metric limits below. Shares of the sampled human designs that meet each condition:", "",
          "| condition | human designs meeting it | bass-interface |", "|---|---|---|"]
    rg = (ref or {}).get("gate") or {}
    for c, s in d["gate_pass"].items():
        name = "all conditions (the full gate)" if c == "all" else f"score >= {d['gate']['min_score']}" if c == "score" else c
        L.append(f"| {name} | {ci(s)} | {('yes' if rg.get(c) else 'no') if rg else '-'} |")
    L += ["", "Share of human designs at or above a score threshold:", "", "| threshold | share |", "|---|---|"]
    L += [f"| {t} | {ci(s)} |" for t, s in d["score_thresholds"].items()]
    L += ["", "Score that a given share of the sampled human designs reaches:", "",
          "| share reaching it | score |", "|---|---|"]
    L += [f"| {k} | {fmt(v)} |" for k, v in d["score_for_pass_share"].items()]
    L += ["", "## By category (human baseline)", "", "| category | median | P25-P75 | bass-interface | its percentile |",
          "|---|---|---|---|---|"]
    for c, v in d["categories"].items():
        L.append(f"| {c} | {fmt(v['median'])} | {fmt(v['p25'])}-{fmt(v['p75'])} | {fmt(v.get('reference'))} | "
                 f"{fmt(v.get('reference_percentile'))} |")
    L += ["", "## Scored metrics (human baseline)", "",
          "| metric | category | median | P25-P75 | full sub-score | bass-interface |", "|---|---|---|---|---|---|"]
    for k, v in d["metrics"].items():
        L.append(f"| {k} | {v['category']} | {fmt(v['median'], 3)} | {fmt(v['p25'], 3)}-{fmt(v['p75'], 3)} | "
                 f"{fmt(v['full_subscore_pct'])} % | {fmt(v['reference'], 3)} |")
    for title, key in (("KiCad version that wrote the root schematic", "by_kicad_version"),
                       ("Repository creation year", "by_created_year"), ("Project size (symbols)", "by_symbols"),
                       ("Sheets", "by_sheets")):
        L += ["", f"## By {title.lower()} (human baseline)", "",
              f"| group | n | median | P25-P75 | score >= {d['gate']['min_score']} |", "|---|---|---|---|---|"]
        L += [f"| {g['group']} | {g['n']} | {fmt(g['median'])} | {fmt(g['p25'])}-{fmt(g['p75'])} | "
              f"{fmt(g['pass_score_gate_pct'])} % |" for g in d[key]]
    rsc = rec.get("score") or {}
    L += ["", f"## {rec.get('label', 'Recent repositories')} (created from {rf} on)", "",
          "Reported apart from the human baseline and not pooled with it. The stratum is sampled with its own "
          "size, so its share here says nothing about its share on GitHub.", ""]
    if rsc.get("n"):
        L += [f"n = {rsc['n']} repositories ({rec.get('usable_projects')} projects); median {fmt(rsc['p50'])} "
              f"(95 % CI {fmt(rsc['median_ci95'][0]) if rsc.get('median_ci95') else '-'}-"
              f"{fmt(rsc['median_ci95'][1]) if rsc.get('median_ci95') else '-'}), P25-P75 {fmt(rsc['p25'])}-"
              f"{fmt(rsc['p75'])}, range {fmt(rsc['min'])}-{fmt(rsc['max'])}.", "",
              rank_sentence(rec.get("reference_rank"), "bass-interface in this group"), ""]
        for c, s in (rec.get("gate_pass") or {}).items():
            L.append(f"- {'full gate' if c == 'all' else 'score >= ' + str(d['gate']['min_score'])}: {ci(s)}")
        L += ["", "| category | median (this group) | median (human baseline) |", "|---|---|---|"]
        L += [f"| {c} | {fmt(v)} | {fmt(d['categories'].get(c, {}).get('median'))} |"
              for c, v in (rec.get("categories") or {}).items()]
    else:
        L.append("No usable projects in this group yet.")
    L += ["", "## Limits of this baseline", "",
          "- Sample of what GitHub's repository search returns for these queries; repositories without the "
          "topic or a KiCad primary language are not in the frame, and public repositories may differ from "
          "professional designs.",
          f"- The split at {rf} uses the repository's creation date. An older repository can hold a schematic "
          "changed later; the commit-date restriction above shows how much that matters.",
          "- Only KiCad 6+ projects; repositories with only KiCad 5 files are counted as skipped.",
          "- One project per repository (the largest by symbols) in the main distribution.",
          "- Text extents are estimated from font sizes, so overlap counts are approximate (same as for bass-interface).",
          "- The weights and limits of the score are a first proposal and have not been calibrated against human "
          "ratings; this baseline places designs on that scale, it does not validate the scale.", ""]
    if d["notes"]:
        L += ["## Notes", ""] + [f"- {n}" for n in d["notes"]] + [""]
    return "\n".join(L)


def histogram(scores: list[float], recent: list[float], recent_label: str, rf: str, ref_score: float | None,
              gate: float, path: Path) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    ink, ink2, bar = "#191919", "#666666", "#257de0"
    panels = [(scores, f"Human baseline: created before {rf} (n = {len(scores)}, one project per repository)")]
    if recent:
        panels.append((recent, f"{recent_label} (n = {len(recent)}, reported separately)"))
    fig, axes = plt.subplots(len(panels), 1, figsize=(8, 3.4 * len(panels)), dpi=150, sharex=True, squeeze=False)
    from matplotlib.ticker import MaxNLocator
    for ax, (xs, title) in zip(axes[:, 0], panels):
        counts, _, _ = ax.hist(xs, bins=list(range(0, 105, 5)), color=bar, edgecolor="white", linewidth=1.5)
        peak = max(counts) if len(counts) else 1
        ax.set_ylim(0, peak * 1.4)                  # headroom: the line labels sit above the bars
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        if ref_score is not None:
            ax.axvline(ref_score, color=ink, linewidth=2)
            ax.text(ref_score + 1, peak * 1.33, f"bass-interface (AI-designed): {ref_score:g}", color=ink,
                    fontsize=9, va="top")
        ax.axvline(gate, color=ink2, linewidth=1.5, linestyle=(0, (4, 3)))
        ax.text(gate + 1, peak * 1.18, f"current gate: {gate:g}", color=ink2, fontsize=9, va="top", ha="left")
        ax.set_xlim(0, 100)
        ax.set_ylabel("repositories", color=ink)
        ax.set_title(title, fontsize=10, color=ink, loc="left")
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color("#bbbbbb")
        ax.tick_params(colors=ink2)
        ax.grid(axis="y", color="#e5e5e5", linewidth=0.8)
        ax.set_axisbelow(True)
    axes[-1, 0].set_xlabel("readability score (0-100), sample of GitHub KiCad 6+ projects", color=ink)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--sample", default=str(HERE / "sample.csv"))
    ap.add_argument("--meta", default=str(HERE / "selection_meta.json"))
    ap.add_argument("--gate", default=str(REPO / "variants" / "default.yaml"))
    ap.add_argument("--recent-from", help=f"creation date that starts the separate group (default: from "
                    f"selection_meta.json, else {DEFAULT_RECENT_FROM})")
    ap.add_argument("--out", help="output folder (default: <results>/summary)")
    a = ap.parse_args(argv)
    results = Path(a.results)
    out = Path(a.out) if a.out else results / "summary"
    out.mkdir(parents=True, exist_ok=True)
    d = analyse(results, Path(a.sample), Path(a.meta), Path(a.gate) if a.gate else None, a.recent_from)
    scores, recent = d.pop("_scores"), d.pop("_scores_recent")
    ok = histogram(scores, recent, d["recent"]["label"], d["recent_from"], (d.get("reference") or {}).get("score"),
                   d["gate"]["min_score"], out / "score_histogram.png") if scores else False
    if not ok:
        d["notes"].append("histogram not drawn (matplotlib missing or no data)")
    md = markdown(d)
    if not ok:
        md = md.replace("![score histogram](score_histogram.png)\n", "")
    (out / "summary.json").write_text(json.dumps(d, indent=1) + "\n")
    (out / "summary.md").write_text(md)
    sc, rr = d["score"], (d.get("reference") or {})
    print(f"human baseline (created before {d['recent_from']}): {d['coverage']['usable_repositories']} usable "
          f"repositories, median {sc.get('p50')}; bass-interface {rr.get('score')} at percentile "
          f"{(rr.get('rank') or {}).get('percentile')}; {d['recent']['label']}: "
          f"{d['recent']['usable_repositories']} usable, bass-interface at percentile "
          f"{(d['recent'].get('reference_rank') or {}).get('percentile')} -> {out / 'summary.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
