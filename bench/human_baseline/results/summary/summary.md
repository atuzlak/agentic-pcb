# Human-design baseline: schematic readability of open KiCad projects

Generated 2026-12-18T13:58:58+00:00 by `bench/human_baseline/aggregate.py`.

**This is a sample.** The repositories were drawn at random (fixed seed, stratified by creation year) from a GitHub repository search for KiCad repositories (Linguist language KiCad Schematic or KiCad Layout, or topic `kicad`). It describes public GitHub repositories that this search finds, not KiCad designs in general. Only KiCad 6 or newer projects are measured. The score is the agentic-pcb readability score (deterministic metrics, weights as first proposed); no human rated these schematics.

**Human baseline = repositories created before 2026-01-01.** Repositories created from 2026-01-01 on are a separate stratum, reported in its own section as "2026, may include AI-generated designs": the number of new KiCad repositories rose sharply in 2026, and some of them may have been designed with AI tools.

## Sample

- Frame: 10489 repositories (search run 2026-12-18T13:35:48+00:00), 5496 eligible, 1750 candidates drawn (seed 20261218): 1500 created before 2026-01-01, 250 from 2026-01-01 on.
- Measured: 1750 repositories.
- Usable (at least one KiCad 6+ project that could be analysed): **837 repositories created before 2026-01-01** (1403 projects) and 146 created from 2026-01-01 on (252 projects).

| repository status | count |
|---|---|
| ok | 983 |
| skipped | 764 |
| parse_error | 3 |

| why a repository was not used | count |
|---|---|
| no_kicad_files | 367 |
| legacy_kicad5_only | 249 |
| no usable project (too_small) | 68 |
| kicad_pro_without_schematic | 34 |
| kicad_sch_without_kicad_pro | 33 |
| no usable project (pre_kicad6) | 9 |
| no usable project (unsafe_path) | 3 |
| parse_error: no_usable_project: kicad-cli netlist export failed (decoupli | 2 |
| parse_error: no_usable_project: not a kicad_sch file | 1 |
| no usable project (lfs_pointer) | 1 |

## Score distribution: human baseline (created before 2026-01-01, one project per repository)

n = 837; mean 69.6 (SD 11.4); median 70.1 (95 % CI 69.1-71.0, bootstrap); range 34.9-98.8.

| P5 | P10 | P25 | median | P75 | P90 | P95 |
|---|---|---|---|---|---|---|
| 49.3 | 54.2 | 62.0 | 70.1 | 77.5 | 84.0 | 87.9 |

![score histogram](score_histogram.png)

All usable projects of these repositories (several per repository possible): n = 1403, median 70.1, P25-P75 61.8-77.8.

## The AI-designed reference: bass-interface

Measured with the same pipeline: score **43.5** (status ok, KiCad file version 20260306, 10 sheets, 443 symbols; kicad-cli 10.0.9).

- Human baseline (created before 2026-01-01): 11 of 837 score lower, 826 higher (0 equal): percentile **1.3** (share lower, 95 % CI 0.7-2.3 %).
- Human baseline, all usable projects: percentile 1.5 (n = 1403).
- Human baseline restricted to schematics whose measured commit is also before 2026-01-01 (n = 575, 262 left out): 8 of 575 score lower, 567 higher (0 equal): percentile **1.4** (share lower, 95 % CI 0.7-2.7 %).
- 2026, may include AI-generated designs: 0 of 146 score lower, 146 higher (0 equal): percentile **0.0** (share lower, 95 % CI 0.0-2.6 %).

## Gate (human baseline, created before 2026-01-01)

Current gate (variants/default.yaml): score >= 80 plus the metric limits below. Shares of the sampled human designs that meet each condition:

| condition | human designs meeting it | bass-interface |
|---|---|---|
| score >= 80 | 19.4 % (162 of 837; 95 % CI 16.8-22.2 %) | no |
| off_grid <= 0 | 71.3 % (597 of 837; 95 % CI 68.2-74.3 %) | yes |
| overlaps <= 0 | 18.8 % (157 of 837; 95 % CI 16.3-21.5 %) | no |
| wire_crossings <= 0 | 28.9 % (242 of 837; 95 % CI 25.9-32.1 %) | yes |
| outside_frame <= 0 | 90.3 % (756 of 837; 95 % CI 88.1-92.1 %) | yes |
| unannotated <= 0 | 97.7 % (818 of 837; 95 % CI 96.5-98.5 %) | yes |
| power_symbols_misoriented <= 0 | 31.4 % (263 of 837; 95 % CI 28.4-34.6 %) | no |
| titles_too_long <= 0 | 100.0 % (837 of 837; 95 % CI 99.5-100.0 %) | no |
| wired_ratio >= 0.5 | 77.5 % (649 of 837; 95 % CI 74.6-80.2 %) | no |
| interface_visibility >= 0.8 | 91.9 % (769 of 837; 95 % CI 89.8-93.5 %) | no |
| all conditions (the full gate) | 2.5 % (21 of 837; 95 % CI 1.6-3.8 %) | no |

Share of human designs at or above a score threshold:

| threshold | share |
|---|---|
| 30 | 100.0 % (837 of 837; 95 % CI 99.5-100.0 %) |
| 40 | 99.6 % (834 of 837; 95 % CI 99.0-99.9 %) |
| 50 | 93.9 % (786 of 837; 95 % CI 92.1-95.3 %) |
| 60 | 80.2 % (671 of 837; 95 % CI 77.3-82.7 %) |
| 70 | 50.8 % (425 of 837; 95 % CI 47.4-54.2 %) |
| 80 | 19.4 % (162 of 837; 95 % CI 16.8-22.2 %) |
| 90 | 3.2 % (27 of 837; 95 % CI 2.2-4.7 %) |

Score that a given share of the sampled human designs reaches:

| share reaching it | score |
|---|---|
| 90% | 54.2 |
| 75% | 62.0 |
| 50% | 70.1 |
| 25% | 77.5 |
| 10% | 84.0 |

## By category (human baseline)

| category | median | P25-P75 | bass-interface | its percentile |
|---|---|---|---|---|
| grid & geometry | 70.0 | 60.8-100.0 | 100.0 | 84.8 |
| clutter | 50.0 | 31.1-67.9 | 45.8 | 43.5 |
| connections | 85.7 | 76.2-100.0 | 21.3 | 1.1 |
| hierarchy | 100.0 | 76.3-100.0 | 0.0 | 0.8 |
| orientation | 57.6 | 44.4-100.0 | 44.4 | 27.4 |
| annotation & fields | 77.9 | 63.6-100.0 | 100.0 | 80.9 |
| placement | 20.0 | 0.0-100.0 | 0.0 | 20.8 |
| documentation | 75.0 | 50.0-100.0 | 50.0 | 24.7 |

## Scored metrics (human baseline)

| metric | category | median | P25-P75 | full sub-score | bass-interface |
|---|---|---|---|---|---|
| off_grid_ratio | grid & geometry | 0.000 | 0.000-0.007 | 71.3 % | 0.000 |
| dangling_per_sheet | grid & geometry | 4.000 | 0.000-14.000 | 36.1 % | 0.000 |
| diagonal_wires | grid & geometry | 0.000 | 0.000-0.000 | 94.1 % | 0 |
| crossings_per_sheet | clutter | 3.000 | 0.000-12.000 | 28.9 % | 0.000 |
| four_way_junctions | clutter | 2.000 | 0.000-5.000 | 33.6 % | 0 |
| overlaps_per_10_symbols | clutter | 1.613 | 0.435-3.333 | 18.8 % | 3.296 |
| wires_through_symbols | clutter | 0.000 | 0.000-2.000 | 53.5 % | 6 |
| outside_frame | clutter | 0.000 | 0.000-0.000 | 90.3 % | 0 |
| wired_ratio | connections | 0.731 | 0.535-0.909 | 68.0 % | 0.000 |
| short_hop_ratio | connections | 0.000 | 0.000-0.000 | 85.8 % | 0.189 |
| single_sheet_global_ratio | connections | 0.000 | 0.000-1.000 | 61.2 % | 0.000 |
| supply_labels | connections | 0.000 | 0.000-3.000 | 61.8 % | 22 |
| interface_visibility | hierarchy | 1.000 | 1.000-1.000 | 90.7 % | 0.000 |
| max_symbols_per_sheet | hierarchy | 35.000 | 20.000-59.000 | 57.2 % | 95 |
| power_orientation_ok | orientation | 0.889 | 0.676-1.000 | 31.4 % | 0.755 |
| ic_upright_ratio | orientation | 1.000 | 1.000-1.000 | 78.3 % | 1.000 |
| annotation_by_sheet | annotation & fields | 1.000 | 1.000-1.000 | 75.6 % | 1.000 |
| unannotated | annotation & fields | 0.000 | 0.000-0.000 | 97.7 % | 0 |
| values_visible_ratio | annotation & fields | 1.000 | 0.884-1.000 | 53.6 % | 1.000 |
| small_text | annotation & fields | 0.000 | 0.000-0.000 | 85.2 % | 0 |
| decoupling_near_ratio | placement | 0.500 | 0.154-1.000 | 38.7 % | 0.051 |
| title_block_ratio | documentation | 0.750 | 0.000-1.000 | 49.8 % | 1.000 |
| titles_too_long | documentation | 0.000 | 0.000-0.000 | 100.0 % | 9 |

## By kicad version that wrote the root schematic (human baseline)

| group | n | median | P25-P75 | score >= 80 |
|---|---|---|---|---|
| 0 | 1 | 93.0 | 93.0-93.0 | 100.0 % |
| 6 | 220 | 69.2 | 62.3-77.7 | 22.3 % |
| 7 | 183 | 69.2 | 60.9-75.5 | 14.2 % |
| 8 | 162 | 72.7 | 63.9-79.4 | 23.5 % |
| 8 nightly | 1 | 72.6 | 72.6-72.6 | 0.0 % |
| 9 | 191 | 71.3 | 63.8-79.2 | 22.0 % |
| 9 nightly | 7 | 59.6 | 59.6-64.8 | 0.0 % |
| 10 | 71 | 66.9 | 56.5-74.9 | 8.5 % |
| 10 nightly | 1 | 61.9 | 61.9-61.9 | 0.0 % |

## By repository creation year (human baseline)

| group | n | median | P25-P75 | score >= 80 |
|---|---|---|---|---|
| 2014 | 1 | 86.5 | 86.5-86.5 | 100.0 % |
| 2015 | 2 | 67.7 | 58.5-76.8 | 50.0 % |
| 2016 | 4 | 54.5 | 50.8-59.8 | 0.0 % |
| 2017 | 6 | 65.8 | 64.7-68.8 | 0.0 % |
| 2018 | 8 | 66.5 | 58.6-70.8 | 12.5 % |
| 2019 | 17 | 69.4 | 54.5-73.2 | 11.8 % |
| 2020 | 31 | 65.4 | 57.0-72.2 | 16.1 % |
| 2021 | 66 | 64.8 | 57.0-73.3 | 6.1 % |
| 2022 | 133 | 68.9 | 61.9-77.6 | 22.6 % |
| 2023 | 162 | 70.0 | 61.6-76.1 | 14.8 % |
| 2024 | 193 | 70.9 | 63.6-78.7 | 22.3 % |
| 2025 | 214 | 72.8 | 65.9-79.4 | 23.8 % |

## By project size (symbols) (human baseline)

| group | n | median | P25-P75 | score >= 80 |
|---|---|---|---|---|
| 5-19 | 181 | 79.0 | 72.5-85.0 | 48.1 % |
| 20-49 | 275 | 72.8 | 66.8-78.7 | 21.8 % |
| 50-99 | 215 | 65.1 | 59.2-72.8 | 4.7 % |
| 100-199 | 117 | 60.4 | 50.7-67.7 | 4.3 % |
| 200+ | 49 | 59.6 | 52.4-64.3 | 0.0 % |

## By sheets (human baseline)

| group | n | median | P25-P75 | score >= 80 |
|---|---|---|---|---|
| 1 sheet | 616 | 73.0 | 65.4-80.0 | 25.5 % |
| 2-4 sheets | 103 | 60.1 | 53.5-67.5 | 1.9 % |
| 5-9 sheets | 86 | 61.9 | 54.7-69.4 | 2.3 % |
| 10+ sheets | 32 | 60.5 | 58.0-66.1 | 3.1 % |

## 2026, may include AI-generated designs (created from 2026-01-01 on)

Reported apart from the human baseline and not pooled with it. The stratum is sampled with its own size, so its share here says nothing about its share on GitHub.

n = 146 repositories (252 projects); median 70.8 (95 % CI 68.4-73.6), P25-P75 63.5-77.9, range 45.9-93.7.

- bass-interface in this group: 0 of 146 score lower, 146 higher (0 equal): percentile **0.0** (share lower, 95 % CI 0.0-2.6 %).

- score >= 80: 22.6 % (33 of 146; 95 % CI 16.6-30.0 %)
- full gate: 1.4 % (2 of 146; 95 % CI 0.4-4.9 %)

| category | median (this group) | median (human baseline) |
|---|---|---|
| grid & geometry | 100.0 | 70.0 |
| clutter | 56.0 | 50.0 |
| connections | 83.9 | 85.7 |
| hierarchy | 100.0 | 100.0 |
| orientation | 75.6 | 57.6 |
| annotation & fields | 100.0 | 77.9 |
| placement | 0.0 | 20.0 |
| documentation | 50.0 | 75.0 |

## Limits of this baseline

- Sample of what GitHub's repository search returns for these queries; repositories without the topic or a KiCad primary language are not in the frame, and public repositories may differ from professional designs.
- The split at 2026-01-01 uses the repository's creation date. An older repository can hold a schematic changed later; the commit-date restriction above shows how much that matters.
- Only KiCad 6+ projects; repositories with only KiCad 5 files are counted as skipped.
- One project per repository (the largest by symbols) in the main distribution.
- Text extents are estimated from font sizes, so overlap counts are approximate (same as for bass-interface).
- The weights and limits of the score are a first proposal and have not been calibrated against human ratings; this baseline places designs on that scale, it does not validate the scale.
