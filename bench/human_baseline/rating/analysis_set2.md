# Rating set 2 (2026-12-18): pre-registered validation of score v0.2

Protocol: `preregistration_set2.md` (committed before selection). 30 new schematics + 5 repeats from set 1, blind, shuffled; rater A; median 4.5 s per schematic. Ratings: `../ratings/rater_A_set2.jsonl`.

## Result
- **v0.2 vs rating: Spearman 0.52** (bootstrap 95 % CI 0.20–0.75); v0.1: 0.24 (CI −0.12–0.56); difference +0.28 (CI −0.09–+0.63).
- **Primary criterion (≥ 0.60 and better than v0.1): NOT MET.** v0.2 is better than v0.1 on new data but below the target; it is not adopted as the gate score.
- Rater consistency on the 5 repeats: 3 identical, 2 differ by one point (mean absolute difference 0.4): the rater is consistent, so the gap is in the score.
- Ratings were high in this set (16 of 30 rated 5), which limits any correlation (ceiling).

## What the disagreements show (looked at by eye)
- Rated well despite low v0.2 (e.g. a JAMMA adapter, v0.2 13.6 → rated 4; a GNSS logger board, 35.8 → rated 5): MCU and connector pins carry labels (pin-mapping style), but the sheet is organised into **framed, titled functional blocks**, and the small parts inside each block are wired.
- Rated badly in set 1 (e.g. a dual Pi Pico controller, rated 2): labels everywhere and **no block structure**.
- So "label-only pins per sheet" mixes an accepted style (labels at MCU/connector pins inside titled blocks) with the real anti-pattern (small parts floating with labels on both ends, no structure: bass-interface).

## Next (v0.3, designed on sets 1+2, needs a set 3)
- New metrics: share of 2- and 3-pin parts connected only via labels; framed and titled blocks (graphic rectangles with a text title) and the share of parts inside them; label-only pins split by part type (MCU/connector vs small parts).
- These need a re-measurement of the baseline (Euler, about 10 min). v0.2 stays as a rough indicator.
