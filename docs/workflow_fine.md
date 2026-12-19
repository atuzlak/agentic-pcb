# The finer workflow (profile `general-fine`)

A second workflow for the same kind of board, selectable per project, so that one spec can be run both ways and
the two compared. The profile `general` stays as it is. `general-fine` extends it: it splits the large phases
into smaller ones, puts a deterministic gate behind each, and lets the variant choose how each phase is reviewed.

```
agentic-pcb init <dir> --profile general-fine --variant-name pilot-fine --spec-dir bench/specs/01-usbc-3v3-supply --git
```

## Phases

| # | Phase | Role (pilot-fine model) | Depends on | Produces | In `general` this was |
|---|---|---|---|---|---|
| 1 | requirements | requirements (sonnet) | – | `docs/00_requirements.md`: numbered, testable requirements | part of architecture |
| 2 | architecture | architect (sonnet) | requirements | as in general, citing requirement IDs | architecture |
| 3 | parts | parts (sonnet) | architecture | `docs/03_key_parts.csv`: key parts with catalogue data | part of architecture and schematic |
| 4 | schematic | schematic (sonnet) | parts | as in general, with the parts of the table | schematic |
| 5 | simulation | simulation (sonnet) | schematic | ngspice decks, `sim/limits.json` (frozen when done) | part of schematic |
| 6 | placement | placement (sonnet) | simulation | board with outline, stackup and every part placed; no tracks | part of pcb |
| 7 | routing | layout (sonnet) | placement | as general's pcb (the name `pcb` still works) | pcb |
| 8 | firmware | firmware (haiku) | schematic | as in general | firmware |
| 9 | release | release (sonnet) | routing | as in general | release |
| 10 | docs | docs (haiku) | release, firmware | as in general | docs |
| 11 | final | reviewer (opus) | docs | final review of all ten phases | final |

How the profile is built (`profiles/general-fine/phases.yaml`): `extends: general` takes every phase and gate of
general; `rename_phases: {pcb: routing}` renames general's pcb phase (its old name becomes an alias, so the
variant gates written for `pcb`, such as `project_hygiene`, apply to routing, and `agentic-pcb check pcb` still
works); `order:` sets the display order. Two keys were added to the profile loader for this: `rename_phases` and
`remove_phases` (only with `extends`; an unknown name is an error), and `order`.

Scope: `scope: schematic` = requirements, architecture, parts, schematic, simulation, final; `pcb` adds placement
and routing; `release` adds release (`scope_levels` in `profiles/general-fine/profile.yaml`).

## Gates of the new phases

All deterministic, no model. Each is tested on synthetic files and boards in `tests/test_fine_workflow.py`.

**requirements** (`requirements_trace`, `checks/requirements.py`): the file exists; a table with the columns ID,
SPEC, Requirement, Verification; IDs unique and numbered (R1, REQ-01, ...); every SPEC number cited exists in
SPEC.md; every requirement has text; every requirement names a verification method (simulation, bench test,
inspection, analysis, gate check, demonstration; whole words, so "similar" is not "sim"); **every must of SPEC.md
is covered by at least one requirement, by its exact number** (a row citing "5" does not cover 5.1 to 5.7).
Uncovered shoulds are a warning. SPEC.md is parsed for lines and table rows of the form `2.1 **must** ...` and
`| 5.1 **must** | ...`; checked on all five bench specs.

**parts** (`key_parts`, `checks/key_parts.py`): a CSV with Ref/Function, MPN, Catalogue, Qty, Datasheet (column
names have synonyms). Every part has an MPN, a quantity and a datasheet (URL or a file in the project). When the
project buys from JLCPCB/LCSC (`design.parts.source`, the default) or the part is fitted by the house: the LCSC
number exists in the local catalogue (`agentic-pcb parts`), is the part the MPN names, has stock ≥ qty × units ×
`stock_margin` (5), Basic/Extended as stated matches, and the Extended types fitted by JLCPCB are within
`design.jlcpcb.max_extended_parts`. The gate fails if no catalogue is found (a stock figure from memory is not
accepted); a snapshot older than 60 days is a warning. Other parts (another source, or hand-fitted parts from
elsewhere) need a Source URL, a Checked date and Stock ≥ need, or `unverified` (a warning, not a pass in silence).

**simulation** (the schematic gate again, then `ngspice_meas` and `sim_limits_spec`, `checks/sim_spec.py`): every
deck runs and every `.meas` result lies within `sim/limits.json` (at least one deck). Every limit names the SPEC
requirement it verifies (`req` starts with a SPEC number that exists) and has a min or a max. No limit is looser
than the frozen spec: `spec/sim_limits.json` (as frozen at start) must not be loosened, and a limit citing a
requirement of `spec/limits.json` must lie within that requirement's bounds, with unit conversion (`unit` per
limit; without it the spec's unit is assumed and the failure says so). Every requirement that the spec or
`docs/00_requirements.md` verifies by simulation needs a limit. `sim/limits.json` is frozen when the phase is done.

**placement** (`checks/placement.py`, plus `schematic_parity`, `footprint_overlap`, `models_3d`, `board_stackup`
without planes, and the layout notes): the Edge.Cuts outline is closed (lines, arcs, rectangles, polygons,
circles); every footprint's pads and courtyard lie inside it (connectors may overhang); every connector (`J`, not
`JP`) is within `edge_mm` (3 mm) of the edge; every decoupling capacitor (two pads, one on ground, the other on a
supply net that an IC also uses) is within `decoupling_mm` (4 mm, pad centre to pad centre) of a supply pin of
that IC (power pins by pin type where the board has them). No routing is required. The placement check runs again
in routing, so the router cannot undo it.

**routing**: general's pcb gate unchanged (DRC with parity, overlaps, 3D models, silkscreen, marking, stackup with
planes), plus the placement check.

## Review policy

A variant may say who reviews each phase (`review_policy:`): a role name, or `gates` for no review session (the
gate checks decide alone; the engine records a `GATES PASS` verdict with reviewer `gates`, and the attempt counts
like any other). Without the key every phase has the reviewer, as before. A phase without work of its own (the
final review) cannot be set to `gates`. The policy shows in AGENTS.md ("reviewed by"), in the dry-run plan, in
`agentic-pcb review` (role from the policy unless `--role` is given) and in the MCP review tool.

| Variant | requirements, parts, simulation, placement | architecture, schematic, routing, firmware, release, docs, final |
|---|---|---|
| `pilot-fine` | reviewer-light: sonnet, read-only tools, 60 turns | reviewer: opus (as pilot) |
| `pilot-fine-gates` (optional third arm) | gates only, no review session | reviewer: opus |

`pilot-fine` extends `pilot`: same models for the work both workflows do, same reviewer, attempt limit (3),
budget (USD 35 per run, 100 per month), parallelism (1) and check options. The intermediate phases are the
cheap place to catch a problem; the milestones keep the strong reviewer, so that the review of the finished
schematic, board, release and the final review are the same in both arms.

## What pilot-01 would have hit at the new gates

Measured on copies of pilot-01's files (`~/agentic-runs/pilot-01` read only; copies in a temporary folder, the
copy's project file switched to `general-fine`, and its own state folder with pilot-01's frozen spec).

| Gate | Result on pilot-01 | What it means |
|---|---|---|
| requirements | FAIL: no `docs/00_requirements.md` (pilot-01 has no requirements list) | the phase would have made one |
| requirements, on pilot-01's test plan (T1 to T16) put into the table format | 8/9: every row well-formed, but 8 musts without a requirement: 3.1, 4.1, 7.1, 8.1, 8.2, 8.3, 10.1, 11.1 | the test plan covers section 5 and some others; musts met by design or by gates (connector, cost, documentation, licence) had no stated verification |
| parts | FAIL: no `docs/03_key_parts.csv` | the phase would have made one |
| parts, on the BOM table of pilot-01's schematic notes (15 parts) against a stand-in catalogue built from the figures pilot-01 recorded (snapshot 2026-11-26) | 10/11: no datasheet link per part; numbers, MPNs, stock (≥ 25 per board-part), Basic/Extended and the Extended count (2 fitted by JLCPCB, L201 hand-fitted) pass | the stand-in checks consistency, not the real catalogue (none was available to this session). The architect's first regulator (2 pieces in stock, `docs/parts_data.md`) would have failed the stock rule |
| simulation | 59/60: ERC, readability and hygiene pass; all 8 decks run, every `.meas` within its limit; 6 limits compared with `spec/limits.json`, none looser. FAIL: `hotplug_series_r.cir:pin5v_peak` cites no SPEC requirement (a study of a rejected 1 Ω resistor, D22) | studies belong in the notes, or the limit names the requirement it serves; the limits have no `unit` (the spec's unit was assumed) |
| placement, final board | 13/13 (2 connectors at the edge; C201 and C202 within 4 mm of U201's VIN; C205/C206 on the output have no IC pin on their net) | the final placement passes |
| placement, boards of pcb attempts 1 to 3 | 12/13: J101's 3D model is not in KiCad's library | the operator added the model after pcb was done; the placement gate would have asked the layout agent before routing |
| placement, board of pcb attempt 4 | 11/13: the J101 model, and schematic parity (Exclude-from-BOM differs on JP201, L201, J301, TP301 to TP303) | the parity finding that cost pilot-01 a reopen would have stopped placement |
| routing, final board | 27/27 | – |

The review findings of pilot-01 that the new gates now check without a model: the Extended count (architecture
review M2 → parts gate), simulation limits without a requirement (architecture review M4, sim plan → simulation
gate), board/schematic parity and the 3D model (pcb attempt 4 and the operator edit → placement gate). The
breadboard fit of the header (pcb review M1, SPEC 9.2) is a placement question the gate does not judge: it is left
to the placement review.

## Comparison plan

**Arms.** The same spec (`bench/specs/01-usbc-3v3-supply`), one fresh run per arm, run one after the other on the
same machine, the same catalogue snapshot, the same toolchain and the same code commit:

1. `pilot-02`: profile `general`, variant `pilot`. pilot-01 is not a clean baseline: gates were added during
   it and the owner reopened the pcb phase three times for them.
2. `pilot-fine-01`: profile `general-fine`, variant `pilot-fine`.
3. optional, `pilot-fine-gates-01`: variant `pilot-fine-gates`.

No person intervenes unless a run blocks; every intervention is recorded (`agentic-pcb reopen`, operator commits).

**Measures** (all from the run records: `agentic-pcb summary --write`, `agentic-pcb export`, `reviews/`):

| Measure | Source |
|---|---|
| cost, total and by role and model | summary `cost_usd`, `cost_by_role`, `cost_by_model` |
| attempts per phase and in total | state, summary |
| failed attempts: gate failures and review FAILs, per phase | check runs, `review_verdict` events |
| person inputs: change requests, operator edits | summary `human_inputs` |
| review findings by severity, and the phase in which each class was found (early or at a milestone) | `reviews/*.md`, `review_verdict` findings |
| schematic readability score | `build/readability/report.md` |
| wall time and active time | summary |
| outcome: final PASS, the release package complete, the gallery card | status, `agentic-pcb costs` |

With one run per arm the comparison shows differences in kind (what was caught where, which findings reached the
milestone reviews), not statistics; repeat runs belong on the Euler harness (`bench/harness/`).

## Cost per run (estimate)

Basis: pilot-01's ledger (USD 30.21). Work sessions USD 13.06 (schematic 6.45, layout 5.37, architect 0.58,
release 0.55, rest < 0.1); review sessions USD 17.15 for 17 priced opus reviews (mean USD 1.01). Prices from
`data/token_prices.csv` (sonnet costs half of opus per token). pcb attempts 3 to 5 (USD 2.16 work, 2.84 review)
were owner reopens for gates added during the run; without them pilot-01 would have cost about USD 25.

| | pilot (general), fresh run | pilot-fine | pilot-fine-gates |
|---|---|---|---|
| work as in pilot-01 without the reopens | 11 | 11 | 11 |
| 4 extra work sessions (each re-reads SPEC, decisions and earlier outputs; the design work itself moves from the larger sessions) | – | +1 (0.8 to 1.6) | +1 |
| strong reviews (7 phases, 14 reviews without the reopens) | 14 | 14, maybe 12 if fewer milestone FAILs | 14, maybe 12 |
| light reviews (4 phases, 4 to 6 sessions at about USD 0.5) | – | +2 to 3 | – |
| **total, USD** | **≈ 25** (21 to 30) | **≈ 27** (24 to 33) | **≈ 25** (22 to 31) |

All three are under the per-run cap of USD 35. Each project keeps its own month ledger unless
`AGENTIC_PCB_LEDGER` points every run at one folder; set it for the comparison so that the month cap of USD 100
covers all arms. pilot-01's USD 30 of this month is in its own ledger: two arms (about USD 52) fit the remaining
USD 70, three (about USD 77) do not. Active time: pilot-01 2.8 h (wall 12 h with pauses);
the fine run adds about 40 to 70 min for the four extra phases.

## Gallery and cost card

The gallery reads the phases from the project, so a fine run lists its eleven phases and their history; a gates
verdict appears as a PASS with reviewer `gates` and a summary saying so. Two gaps (not changed here; the gallery is
being reworked separately): the "designed" step of the status ladder uses a fixed list of design phases
(`architecture, schematic, pcb, firmware, enclosure`), so a full-scope fine run would show "designed" once
architecture, schematic and firmware are done, before parts, simulation, placement and routing; and the hero line
reads the status of `pcb`, so a fine run shows "no render was made" instead of the routing status. Scoped runs
(`schematic`, `pcb`) are not affected: their ladder uses every phase of the scope.
