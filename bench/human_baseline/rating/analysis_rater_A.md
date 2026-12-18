# Blind rating, rater A (2026-12-18): first calibration of the readability score

30 schematics from the human baseline (created before 2026, 15–200 symbols, at most 3 sheets), stratified by score (seed 20261218), shown blind in random order; ratings 1–5 ("how easy to read and understand"). Rater A is the project author (EE student, took the ETH PCB course). Ratings: `../ratings/rater_A.jsonl`.

- Ratings: 1×1, 3×2, 8×3, 12×4, 6×5; median 6 s per schematic (first-impression judgement), 12 min in total.
- **Readability score v0.1 vs rating: Spearman 0.34** (t = 1.90, n = 30, p ≈ 0.07): weak. Extremes agree (lowest score rated 1, highest rated 5), the middle does not.
- Categories vs rating: connections +0.39, hierarchy +0.29, documentation +0.21, placement +0.18, orientation +0.12, grid & geometry +0.08, clutter +0.03, annotation & fields −0.03.
- Single metrics: **pins_label_only −0.86**, **wired_ratio +0.66**; size-related counts −0.4 to −0.5 (grid_items, symbols, max_symbols_per_sheet); grid, crossings, four-way junctions, power-symbol orientation, IC orientation and annotation style ≈ 0.
- Reading: for this rater, readability is almost entirely "wires instead of labels" (and size). Grid, orientation and annotation-style metrics carry no signal and should leave the score or get small weights.
- bass-interface on this axis: wired_ratio 0.0 (753 label-only pins, 0 pins wired to another part). Among 49 human designs with 200+ symbols the lowest wired_ratio is 0.40 (median 0.76), so under the rater's criterion bass-interface stays at the bottom.

Limits: one rater, 30 schematics, first impressions; about 50 metrics were tested, so weaker correlations (|rho| < 0.4) can be chance. The −0.86 is far beyond chance (t ≈ −8.9). Next: score v0.2 built around wiring, validated on a fresh blind set and further raters.
