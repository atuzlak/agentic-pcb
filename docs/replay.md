# Replay: the whole loop without a model

The replay answers one question: **does the loop work?** Init, start, every phase, the gates, a failed
attempt and its retry, a failed review and its retry, the budget pause and the resume, the commits, the
recorder and the summary. It does not answer whether a model can design a board. No model is called and
nothing leaves the machine.

## How it works

The replay agent (`src/agentic_pcb/adapters/replay.py`, agent `replay` in a variant) stands in for both
kinds of session:

- **Work session:** copies the files that the phase produced in the recorded project into the fresh
  project. Which files belong to which phase is listed in a manifest
  ([bench/replay/bass-interface.yaml](../bench/replay/bass-interface.yaml): 10 phases, 677 files,
  131 MB). The copies are byte-identical.
- **Review session:** runs nothing new. It writes `reviews/<phase>.md` with the result of the gate checks
  and derives the verdict from them. The file says that it was written by the replay agent, not by a model
  or a person, and that it is not a design review.
- **Injected failures** come from the variant
  ([variants/replay-bass-interface.yaml](../variants/replay-bass-interface.yaml)): in the schematic phase
  the first attempt leaves out `docs/04_schematic_notes.md`, so the gate fails; in the jlcpcb phase the
  first review says FAIL. (The profiles call that phase `release` since 2026-12-19; the variant
  `baseline-bass-interface` pins the old name `jlcpcb`, so the replay and its results keep it.)
- **Cost** is synthetic: a fixed amount per session under the model name `local/replay-synthetic`, zero by
  default. A non-zero amount with a low cap shows the budget pause.

Everything else is the real thing: the engine, the gates of the `baseline-bass-interface` variant
(ERC, 14 ngspice decks, DRC with schematic parity, the split-plane report, the firmware build, the JLCPCB
package checks, the enclosure and document checks), the frozen files, the commits and the recorder.

## Result of 2026-12-18

Run with [bench/replay/replay_end_to_end.sh](../bench/replay/replay_end_to_end.sh) on the recorded files
of bass-interface prototype v1, under a bubblewrap overlay so that nothing could be written to the
checkout. KiCad 10.0.9 and ngspice 45.2 of the local machine. Wall time 21 min 55 s; the project folder
grew to 220 MB.

| Step | What happened | Result |
|---|---|---|
| 1 | `python -m agentic_pcb.adapters.replay <manifest> <dir>`: new project with SPEC.md, the project file and a git repository | exit 0 |
| 2 | `agentic-pcb run` (dry run): the plan, nothing started | exit 0 |
| 3 | `agentic-pcb start --offline`: toolchain gate | 8/8 checks, exit 0 |
| 4 | `agentic-pcb run --execute` with a cap of USD 12 and a synthetic USD 1 per session | architecture 9/9 checks, review PASS, done. Schematic attempt 1: 205/206 checks (injected), no review; attempt 2: 206/206, PASS, done. Firmware (3/3) and pcb (13/13) in parallel, both PASS, done. Jlcpcb 15/15, review FAIL (injected). Enclosure 14/14. Then **paused**: "run budget reached: USD 12.00 of 12" after 12 sessions, exit 3 |
| 5 | `agentic-pcb status`, `budget`, `resume` without new budget | status PAUSED; resume refused ("still no budget"), exit 1 |
| 6 | cap raised to USD 100 in the variant, `agentic-pcb resume`, `agentic-pcb run --execute` | resumed; enclosure review PASS, done (its work session was not repeated). Jlcpcb attempt 2: 15/15, PASS, done. Docs 12/12, final 272/272, measurement_kit 6/6, sim_validation 6/6, all PASS, done. **Complete** after 10 more sessions, exit 0 |
| 7 | `agentic-pcb summary --write`, `status`, `git log` | 10 of 10 phases done; schematic and jlcpcb after 2 attempts, the others after 1; 23 commits (1 for the inputs, 12 for the attempts, 10 for the finished phases); working tree clean |
| 8 | recorder | 165 events: 22 sessions with their usage, 23 recorded check runs, 11 attempts, 1 attempt with failed checks, 11 review verdicts (10 PASS, 1 FAIL), 1 budget pause, 1 resume, 22 commits, 10 phases done, 1 run complete |

The synthetic cost of the run was USD 22.00 (22 sessions at USD 1): a made-up number that exercises the
budget, not a cost of anything. After the run, `git status` of the bass-interface checkout was the same
as before (same hash of its output).

## What it proves and what it does not

- **Proves:** the driver takes a project from an empty folder through all phases in the right order,
  runs independent phases at the same time, turns a failing gate and a failing review into a new attempt
  with the findings, stops at the cap, refuses to continue without budget, continues from the saved state
  without repeating a paid session, commits every attempt and phase, and records it all.
- **Does not prove:** anything about a model or about the adapters for real agents (none was started), or
  about the prompts. The gates are those of the bass-interface run; the stricter gates of the `default`
  variant (readability, project hygiene) are not part of this replay, because the recorded schematic does
  not pass them.
- **Limits:** the files are copied as they are today in the checkout, not as they were at the end of
  each phase in 2026. The firmware gate builds inside the replay project with the dependency cache of the
  checkout (`firmware/.deps`, linked, not copied). The gates use the Python environment of the checkout
  (`python:` in the project file) for its own scripts.

## Run it

```sh
export AGENTIC_PCB_REFERENCE=~/bass-interface            # a checkout of github.com/atuzlak/bass-interface, set up
bash bench/replay/replay_end_to_end.sh                   # the eight steps above, about 22 minutes

# or by hand
.venv/bin/python -m agentic_pcb.adapters.replay bench/replay/bass-interface.yaml /tmp/replay
cd /tmp/replay && agentic-pcb run --execute              # 22 sessions, no pause (synthetic cost is zero)

# as a test (skipped without AGENTIC_PCB_REFERENCE): up to the schematic phase, about 4 minutes
.venv/bin/python -m pytest tests/test_replay_reference.py
AGENTIC_PCB_REPLAY_FULL=1 .venv/bin/python -m pytest tests/test_replay_reference.py     # all ten phases
```

Both forms of the test passed in the night of 2026-12-18 (up to the schematic phase in 272 s; all ten
phases in 29 min while other tests ran on the same machine). The first try of the test found a defect: `start`
crashed in a folder that has `docs/` or `firmware/`, because the role of that name was looked up as a
path. It is fixed and has its own test.

The same loop with small made-up projects (no KiCad, a few seconds) is in `tests/test_driver.py`: the
injected gate failure and review failure, parallel phases, a blocked phase, the budget pause and resume,
a pause between gate and review, the session limit, and the commits.
