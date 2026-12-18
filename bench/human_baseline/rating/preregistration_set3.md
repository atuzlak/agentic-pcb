# Pre-registration: rating set 3, redrawn bass-interface sheets (2026-12-18)

Written before set 3 is rendered or rated.

**Question:** does the agentic-pcb redraw engine (Milestone 1, commit 43ed3eb) make the bass-interface schematic readable to the rater, compared with the original AI drawing and with human designs?

**Set 3:** 35 single pages, shuffled, shown on the same page with the same question and 1–5 scale:
- the 10 pages of the original bass-interface schematic (prototype v1),
- the 10 pages of the redrawn schematic (`build/engine_m1/redrawn/`, netlist-identical),
- 15 single-sheet human designs from the baseline (created before 2026, 15–200 symbols), none rated or shown before, 3 drawn from each fifth of the v0.2 distribution (seed 20261220).

**Limit:** the rater is the author of bass-interface and will recognise its pages, so this round is not blind for those 20 pages; the human pages are blind.

**Criteria:**
1. Redrawn page rated higher than its original page in at least 8 of 10 pairs (paired comparison; ties count as not higher).
2. Median rating of the redrawn pages at least the median rating of the 15 human pages.

Both are reported with the raw ratings, whatever the result. Engine improvements come only after this round, so that each later change can be measured against it.
