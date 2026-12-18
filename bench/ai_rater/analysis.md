# AI rater vs rater A

Protocol: `preregistration.md`. Items: 95 (sets 1-3).

| model | items | set 1 | set 2 | set 3 | all (95 % CI) | retest exact | redrawn > original | cost |
|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 95 | 0.15 | 0.22 | 0.23 | 0.23 (0.02–0.43) | 93% | 3 of 10 | $0.04 |
| claude-opus-5-5 | 95 | 0.24 | 0.07 | 0.34 | 0.25 (0.02–0.45) | 96% | 8 of 10 | $1.61 |
| claude-sonnet-5-5 | 95 | -0.07 | -0.02 | 0.35 | 0.14 (-0.10–0.35) | 95% | 7 of 10 | $0.80 |

**Result (2026-12-18): criterion not met by any model.** Agreement with rater A is low (Spearman 0.14–0.25 over all 95 items) although each model is very consistent with itself (93–96 % identical ratings on repetition). The models compress the scale to 2–4 (no 1 or 5), while rater A uses the whole scale. Opus rates the redrawn bass page above the original in 8 of 10 pairs, Sonnet 7, Haiku 3. Score v0.2 agreed better (0.52–0.84). Actual cost $2.45 (estimate $6.40). Possible reasons, untested: images downscaled to the model limit (text on A2/A1 pages barely legible), absolute 1–5 ratings instead of comparisons.
