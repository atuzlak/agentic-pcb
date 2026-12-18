# Human-design baseline: schematic readability of open KiCad projects

Where does the AI-designed bass-interface schematic (readability score 43.5/100) fall among schematics
drawn by people, and what is a realistic gate threshold? The default gate of 80 was set by hand, not
calibrated. This folder measures the readability score of a random sample of open-source KiCad 6+
projects from GitHub with exactly the pipeline that scores bass-interface, on ETH's Euler cluster as a
Slurm array job. The human baseline is repositories created up to 2025-12-31; repositories created in
2026 may include AI-generated designs and are reported separately.

Only metrics are kept. Schematic files and renders are never stored, because each project keeps its own
licence; each clone is deleted right after its measurement.

## Files

| File | Runs on | What it does |
|---|---|---|
| `select_repos.py` | laptop or Euler login node | GitHub repository search → `frame.csv.gz`, stratified sample `sample.csv`, `selection_meta.json` |
| `measure.py` | compute node (or laptop for tests) | clone, find projects, readability analysis without renders, JSON lines; `reference` measures bass-interface the same way |
| `human_baseline.sbatch` | compute node | one array task = one chunk of `sample.csv` |
| `submit.sh` | Euler login node | sizes the array to the sample and submits it |
| `progress.sh` | Euler login node | finished/total, ok/skipped/errors, tasks in the queue |
| `aggregate.py` | login node or laptop | `summary.md`, `summary.json`, `score_histogram.png` |
| `make_bundle.sh` | laptop | tarball of the agentic-pcb package + this folder + the reference schematic |
| `setup_euler.sh` | Euler login node | venv, KiCad image, `hb.env`, offline tests |
| `tests/` | anywhere | offline pytest tests (selection, measurement helpers, aggregation) |

## The sample

- **Frame:** GitHub REST *repository* search (not code search), one query per kind, each split into
  creation-date windows so that no window exceeds the API's 1000-result cap: Linguist language
  `"KiCad Schematic"` (only a few dozen repositories), Linguist language `"KiCad Layout"` (GitHub labels most
  KiCad repositories this way) and topic `kicad`. Forks excluded. Unauthenticated by default (10 searches
  per minute, paced at 6.5 s); with `GITHUB_TOKEN` in the environment 30 per minute. The token is only sent
  to api.github.com, never stored or printed. User-Agent `agentic-pcb-bench`.
- **Eligible:** not a fork, pushed on or after 2021-11-01 (an older repository cannot contain a KiCad 6
  file), at most 200 MB, not bass-interface itself.
- **Two groups.** The number of new KiCad repositories jumped in 2026 (topic `kicad`: 385-544 new
  repositories per year in 2021-2025, 2815 in 2026, 2155 of them since July), so 2026 may include
  AI-generated designs. **The human baseline is therefore repositories created up to 2025-12-31.**
  Repositories created from 2026-01-01 on are a separate stratum, sampled on their own and reported in
  their own section as "2026, may include AI-generated designs", never pooled with the baseline.
  bass-interface's percentile is reported for both.
- **Sample:** before 2026, stratified by creation year with proportional allocation, 500 usable wanted,
  3 × 500 = 1500 candidates (of 2703 eligible), because many repositories hold only KiCad 5 files, tools or
  libraries; 2026: one stratum, 100 usable wanted, 2.5 × 100 = 250 candidates (of 2793 eligible). Inside
  each stratum the order is a seeded hash of the repository name (seed 20261218), so the draw is
  reproducible and a larger draw keeps the smaller one. Usability is decided at measurement time and every
  skip is recorded with its reason.
- Frame of 2026-12-18: 10489 repositories (159 requests, 17 minutes, unauthenticated), 5496 eligible.
- `sample.csv` (with `created_at`, `pushed_at`, `group`), `selection_meta.json` and `frame.csv.gz` are
  committed, so the sample is fixed. To draw more without the network (other size or seed), e.g. if
  fewer than about 500 pre-2026 repositories turn out usable:
  `python3 select_repos.py --frame frame.csv.gz --oversample 4`, then rebuild the bundle and submit again
  (measured repositories are skipped).

## The measurement (per repository)

1. `git clone --depth 1 --filter=blob:none --no-checkout --single-branch --no-recurse-submodules` into a
   fresh empty folder, with hooks, templates, credential helpers, symlinks, LFS and local protocols
   disabled and no terminal prompts; the commit SHA is recorded.
2. File list from the tree (no blobs); projects = `*.kicad_pro` with a `.kicad_sch` of the same stem. No
   project → skipped with the reason (`legacy_kicad5_only`, `kicad_sch_without_kicad_pro`,
   `kicad_pro_without_schematic`, `no_kicad_files`, `repo_unavailable`, ...).
3. Sparse checkout of only `*.kicad_pro` and `*.kicad_sch`; any symlink or path outside the clone →
   skipped.
4. Up to 10 projects per repository (largest root schematic first), each in a child process
   `python -I measure.py _one ...` started outside the clone, killed after 300 s. The child reads the
   hierarchy with agentic-pcb's own parser first; every file it opens must lie inside the clone (sheet
   paths like `../../x.kicad_sch` are refused) and be at most 64 MB. Then exactly
   `agentic_pcb.readability.report.run(sch, out, render=False)`, i.e. `agentic-pcb readability --no-render`,
   including KiCad's netlist export (needed for the decoupling metric) through a `kicad-cli` wrapper: on
   Euler `apptainer exec --containall` of `kicad/kicad:10.0.9`, locally the installed kicad-cli with an
   empty HOME.
5. Status per project: `ok`; `skipped` (pre-KiCad-6 nightly file, LFS pointer, fewer than 5 symbols,
   unsafe path); `parse_error` (a sheet could not be read, or the netlist export failed, so the score
   would not be comparable); `timeout`.
6. The clone and the child's output (netlist, report) are deleted.

Nothing from a clone is ever executed: no scripts, make files, plugins, hooks or submodules; files are
only parsed.

**Output** (`$HB_RESULTS/tasks/task-NNNN.jsonl`): one line per project (`kind: project`: repo, project
path, commit and its date, repository creation and last-push dates, group, licence, KiCad file version and
the release that wrote it, sheets, symbols, score,
category scores, sub-scores, all scalar metrics, status, error, seconds, tool versions) and one per
repository (`kind: repo`: status, skip reason, projects found/measured/usable). `reference.jsonl` holds
bass-interface measured by array task 0 through the same code path (copied into a fresh folder with
only its `.kicad_pro` and `.kicad_sch` files).

**Resumable:** a task skips repositories that already have a `repo` line; clone errors are retried at
most three times. Submitting the same array again finishes what is missing.

## Steps

`<nethz>` is your ETH user name. Commands marked **laptop** run in `~/ethEE/agentic-pcb`.

```sh
# 1. laptop: build the bundle (about 1 MB; includes sample.csv, frame.csv.gz and the bass-interface schematic)
bash bench/human_baseline/make_bundle.sh                  # -> build/hb_bundle.tar.gz
scp build/hb_bundle.tar.gz <nethz>@euler.ethz.ch:

# 2. Euler login node: unpack and set up (venv in ~/agentic-pcb-hb/venv, about 2 min)
ssh <nethz>@euler.ethz.ch
tar xzf hb_bundle.tar.gz                                   # -> ~/agentic-pcb-hb/agentic-pcb/...
bash agentic-pcb-hb/agentic-pcb/bench/human_baseline/setup_euler.sh
cd agentic-pcb-hb/agentic-pcb/bench/human_baseline

# 3. Euler login node, only if sample.csv is missing or should be redrawn (direct internet, about 25 min;
#    faster with: export GITHUB_TOKEN=...):
#    ~/agentic-pcb-hb/venv/bin/python -I select_repos.py

# 4. Euler login node: submit (88 tasks of 20 repositories, at most 20 at once = 40 cores)
bash submit.sh

# 5. Euler login node: watch (Ctrl-C stops watching only); if repositories remain after the array has
#    finished (time limit, network), run  bash submit.sh  again: it resumes
bash progress.sh

# 6. Euler login node: summarise and pack the results (metrics only)
source hb.env && $HB_VENV/bin/python -I aggregate.py --results $HB_RESULTS
tar czf ~/hb_results.tar.gz -C $HB_SCRATCH results

# 7. laptop: copy back (results/ holds tasks/*.jsonl, reference.jsonl, summary/)
scp <nethz>@euler.ethz.ch:hb_results.tar.gz build/
tar xzf build/hb_results.tar.gz -C bench/human_baseline/
```

`$SCRATCH` deletes files older than 15 days: copy the results back soon after the run. The KiCad image is
taken from `~/sif/kicad_10.0.9.sif`, else copied from the Euler check kit's scratch folder, else pulled by
the first array task (the others wait for it).

## Time and cost (estimate)

Local test (laptop, 5 repositories, 2 at a time): 14 s for the chunk, 1-11 s per repository. On Euler
each project also pays for one `apptainer exec` (about 1-2 s) and the clone goes through the proxy.
Expected for 1750 candidates: about 6-10 s per repository, so 88 tasks of 2-5 minutes, **about 15-60 min
wall time** with 20 tasks at once (plus queueing; the first task pulls the image if it is missing, 2-5
min) and **about 5-10 core-hours** on the public share (2 cores per task, billed while allocated; a few
very large repositories can add up to 20 min each). Scratch use stays below 1 GB (clones live in the
node's `$TMPDIR` and are deleted at once); the results are about 10 MB.

## Local test

```sh
.venv/bin/python -m pytest -q bench/human_baseline/tests      # offline
.venv/bin/python -I bench/human_baseline/measure.py run --results /tmp/hb --repos owner/a,owner/b
.venv/bin/python -I bench/human_baseline/measure.py reference --sch ~/bass-interface/hardware/bass-interface.kicad_sch --results /tmp/hb
HB_RESULTS=/tmp/hb bash bench/human_baseline/progress.sh --once
python3 -I bench/human_baseline/aggregate.py --results /tmp/hb    # matplotlib for the histogram
```

## Limits

- The split by creation date is a proxy: a repository created before 2026 can carry a schematic changed
  later (the summary also reports the baseline restricted to measured commits before 2026), and a 2026
  repository is not necessarily AI-made.
- The frame is what GitHub's repository search returns for these queries. Repositories without the
  `kicad` topic whose primary language GitHub reports as something else (C, Python, none) are not in it;
  `--queries kicad-schematic,kicad-layout,topic-kicad,kicad-text` adds `kicad in:name,description` for a
  broader frame.
- Public hobby and open-hardware designs dominate; professional schematics are rarely public.
- KiCad 6 files keep per-instance references in the root sheet (`symbol_instances`); agentic-pcb's
  reader uses the symbol's own Reference field, which differs only for sheets used more than once.
- The score's weights and limits are a first proposal. This baseline places human designs on that
  scale; it does not validate the scale (that needs human ratings).
