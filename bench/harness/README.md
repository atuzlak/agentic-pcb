# bench/harness: benchmark runs as a Slurm array on Euler

> **Not run.** These files were written on 2026-12-18 from [docs/euler.md](../../docs/euler.md) and the
> pattern of [human_baseline/](../human_baseline/README.md). Nothing here has been submitted, no image has
> been built, no agent has been started. Expect to fix details at the first submission.

One array task = one benchmark run = one arm (workflow variant) × one device spec × one repetition, in a
fresh workspace, driven by `agentic-pcb run --execute`. The outer loop is plain Slurm; the inner loop
(phases, gates, retries, budget) is the run driver.

| File | Purpose |
|---|---|
| `setup_euler.sh` | once on a login node: Python venv with agentic-pcb, the KiCad image, wrapper commands, `bench.env` |
| `apcb-kicad.def` | Apptainer definition on top of `docker://kicad/kicad:10.0.9` (the image `setup_euler.sh` pulls is the same base without the label and the self-test) |
| `matrix.py` | writes `matrix.csv`: one row per run, arms interleaved in time |
| `bench_run.sbatch` | one array task: workspace, `agentic-pcb init --spec-dir`, `agentic-pcb run --execute`, results |
| `submit.sh` | submits the array sized to `matrix.csv` with a concurrency limit; safe to submit again |
| `progress.sh` | state of every row (complete, paused, blocked, error, missing) |
| `collect.py` | one `results.csv` and one SQLite file from all finished runs |
| `make_bundle.sh` | tarball of this checkout (`git archive`) to copy to Euler |

## Before the first submission

1. **Permission.** ETH asks users to keep command confirmation on for AI agents. Ask
   cluster-support@id.ethz.ch before any unattended agent run on Euler (docs/euler.md). Until then use this
   harness only with the `replay-*` variants (no model) or run agent arms on a machine of your own.
2. **No GPUs on the public share:** arms with open-weight models need a GPU share.
3. **Credentials** never go into the repository or a log. `bench_run.sbatch` reads
   `$HOME/.config/agentic-pcb/env` (mode 600) if it exists; put `export ANTHROPIC_API_KEY=...` there.
4. **Budget.** All tasks add to one ledger (`AGENTIC_PCB_LEDGER` in `bench.env`), so the month and provider
   caps of the variants hold across the whole array. A task that reaches a cap ends as `paused`.
5. Compute nodes reach the internet only through `module load eth_proxy` (the job loads it).

## Steps

```sh
# local: pack and copy
bash bench/harness/make_bundle.sh                       # -> build/agentic-pcb-bench.tar.gz
scp build/agentic-pcb-bench.tar.gz euler:               # then unpack on Euler, cd agentic-pcb/bench/harness

# Euler, login node
bash setup_euler.sh                                     # venv, image, wrappers, bench.env
python3 matrix.py --variants low-cost,default --specs ../specs/01-usbc-3v3-supply,../specs/02-buck-5v-2a \
        --repetitions 3                                 # -> matrix.csv
bash submit.sh                                          # sbatch --array
bash progress.sh
python3 collect.py                                      # -> $BENCH_RESULTS/results.csv, runs.sqlite
```

## How KiCad is reached

The checks and the agents call `kicad-cli` and `ngspice` by name. `setup_euler.sh` writes two wrapper
scripts with these names into `$BENCH_HOME/bin` that run the program inside the KiCad image
(`apptainer exec`), with the workspace and scratch bound. `bench_run.sbatch` puts that folder first on
`PATH`. The image is pinned by tag and its digest is recorded in every run's `harness.json`.
