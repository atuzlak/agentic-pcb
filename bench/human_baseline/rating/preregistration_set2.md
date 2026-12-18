# Pre-registration: validation of readability score v0.2 (rating set 2)

Written 2026-12-18, before set 2 is selected, rendered or rated. Committed together with the selection script, so the test cannot be adjusted afterwards.

**Score under test:** v0.2 exactly as in `src/agentic_pcb/readability/score_v02.py` at this commit (lookups 0.70, wiring 0.15, density 0.10, overlaps 0.05). It was designed after looking at rating set 1 (in-sample Spearman 0.82 there, against 0.34 for v0.1), so set 1 cannot validate it.

**Set 2:** 30 new projects from the human baseline (created before 2026, 15–200 symbols, at most 3 sheets), none from set 1 and none of the six examples shown with scores; stratified into 6 bins by the mean of the v0.1 and v0.2 percentile ranks (neutral between the two scores), seed 20261219. Plus 5 projects repeated from set 1 (one per set-1 rating level where possible) to measure the rater's consistency; the repeats are excluded from the validation correlation. Same page, same question, same 1–5 scale, shown blind and shuffled.

**Primary criterion:** Spearman(v0.2, rating) on the 30 new projects ≥ 0.60, and higher than Spearman(v0.1, rating) on the same projects. Reported with a bootstrap 95 % interval.

**Secondary:** rater consistency on the 5 repeats (exact agreement and mean absolute difference); per-component correlations; the projects with the largest disagreement, inspected by eye.

**If the criterion fails:** v0.2 is not adopted as the gate score; the result is recorded as is, and the next version is designed on sets 1+2 and needs a set 3.
