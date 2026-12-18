# Pre-registration: AI rater vs rater A (2026-12-18)

Written before any model output was seen.

**Question:** do Claude models rate schematic readability like the human rater? If one does, it can serve as the readability judge in the agentic-pcb reviewer (score v0.2 only reached 0.52–0.84).

**Items:** the 95 items rater A rated in sets 1–3 (set 2 without its 5 repeats; 104 page images), the same question and 1–5 scale as the rating page, no names or scores. Images downscaled to the models' limit (≤ 2576 px, ≤ 4784 image tokens per page). Models: claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5; effort medium; 2 independent repetitions per item; Message Batches API. Estimated cost about $6.40 (`ai_rater.py estimate`); hard cap passed with `--max-usd`.

**Criterion** for "usable as the readability judge": Spearman with rater A over all 95 items ≥ 0.70 with the lower 95 % bootstrap bound ≥ 0.50, **and** redrawn bass-interface page rated above its original in ≥ 8 of 10 pairs. Reported for every model whatever the result, with test-retest agreement and cost.

**Limits:** one human rater; set 1 was used to design v0.2 (not the models); the 20 bass pages were not rated blind by the human; the images sent are the same renders the human saw, downscaled.
