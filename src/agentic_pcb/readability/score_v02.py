"""Readability score v0.2 (2026-12-18): wiring-centred, from the stored metrics.

Why: the first blind rating (30 schematics, rater A) showed that score v0.1 tracks
human judgement only weakly (Spearman 0.34). The judgement followed one thing:
how many pins are connected only through a label instead of a wire, i.e. how many
look-ups a reader needs per page (Spearman of label-only pins per sheet: -0.84).
Grid, orientation, annotation style, crossings and four-way junctions carried no
signal; they are reported as hygiene findings, not scored.

v0.2 is a fixed formula, chosen before the second (validation) rating round:

  lookups    0.70  label-only pins per sheet with parts; 100 at <= 5, 0 at >= 150, log scale
  wiring     0.15  wired ratio (pins wired to another part / signal pins); 0 -> 0, >= 0.8 -> 100
  density    0.10  symbols on the fullest sheet; 100 at <= 40, 0 at >= 150, log scale
  overlaps   0.05  overlaps per 10 symbols; 100 at 0, 0 at >= 5

Interfaces between sheets (sheet pins on the top sheet) stay a separate gate rule
for multi-sheet designs; the first round had too few multi-sheet designs to weigh them.
v0.1 (metrics.score) is unchanged and still used by the gates until v0.2 is validated.
"""
from __future__ import annotations

import math

VERSION = "0.2"
WEIGHTS = {"lookups": 0.70, "wiring": 0.15, "density": 0.10, "overlaps": 0.05}


def _log_sub(v: float, good: float, bad: float) -> float:
    """1 at v <= good, 0 at v >= bad, linear in log(1 + v) between."""
    if v <= good:
        return 1.0
    if v >= bad:
        return 0.0
    lg, lb, lv = math.log1p(good), math.log1p(bad), math.log1p(v)
    return (lb - lv) / (lb - lg)


def _lin_sub(v: float, good: float, bad: float) -> float:
    return max(0.0, min(1.0, (v - bad) / (good - bad)))


def components(m: dict) -> dict:
    sheets = max(1, int(m.get("sheets_with_parts") or m.get("sheets") or 1))
    lookups = float(m.get("pins_label_only", 0)) / sheets
    return {
        "lookups": _log_sub(lookups, 5, 150),
        "wiring": _lin_sub(float(m.get("wired_ratio", 0.0)), 0.8, 0.0),
        "density": _log_sub(float(m.get("max_symbols_per_sheet", 0)), 40, 150),
        "overlaps": _lin_sub(float(m.get("overlaps_per_10_symbols", 0.0)), 0.0, 5.0),
        "_lookups_per_sheet": lookups,
    }


def score_v02(m: dict) -> dict:
    c = components(m)
    s = sum(WEIGHTS[k] * c[k] for k in WEIGHTS)
    return {"version": VERSION, "score": round(100 * s, 1),
            "components": {k: round(100 * c[k], 1) for k in WEIGHTS},
            "lookups_per_sheet": round(c["_lookups_per_sheet"], 1)}
