# Running agentic-pcb on ETH's Euler cluster

Tested on 2026-12-17 with the check kit `agentic-pcb-euler-check` 0.1.0 (separate local repo).
Login check 12/12 PASS; compute job 25223637 35/35 PASS, 4 min 52 s on 4 cores (about 0.3 core-hours).
The full report is `report_all.txt` in the kit folder on Euler.

## What works
| Part | Result |
|---|---|
| Account | guest, public share: 48 cores, 128 GiB, **no GPUs** (GPU partitions need a shareholder group) |
| Queue | `normal.4h`, account `normal/public`; Slurm 25.05.9 |
| Container | Apptainer 1.6.1, needs group ID-HPC-SINGULARITY (`get-access`, granted 2026-12-17) |
| KiCad | `docker://kicad/kicad:10.0.9` pulled in 112 s as a 737 MB SIF; `kicad-cli` 10.0.9 headless: ERC, DRC with parity, schematic PDF/SVG, BOM, Gerbers + drill, positions, 3D render without an X server; `pcbnew` Python 10.0.9 (Python 3.13.5). The ecc83 demo gives the same ERC/DRC result as the local reference. |
| ngspice | 44.2 from the KiCad image; batch `.meas` for AC (fc 1000.97 Hz) and transient (tau 159 us) correct. Plain `v(out)` in an AC `.meas` gave 0.5005 = real part, not 0.7075 = magnitude: confirmed, the SPICE gate must reject plain `v()` in AC measurements. |
| Python | `module load stack/2024-06 python/3.12.8`; venv with kicad-splitplane 0.12.0, shapely, numpy, scipy, matplotlib, pypdfium2, pytest: 5 tests pass |
| Node and agent CLIs | official Node v26.15.0 tarball; `@anthropic-ai/claude-code` 2.1.351, `@openai/codex` 0.178.0, `@google/gemini-cli` 0.74.0 install and start (`--version` only, no login) |
| Network | login node: direct. Compute nodes: **only via `module load eth_proxy`**; through it api.anthropic.com, api.openai.com, Google's API, npm, PyPI, Docker Hub, GitLab registry, Hugging Face, GitHub and nodejs.org are reachable |
| Storage | $SCRATCH 2.5 TB (files older than 15 days are deleted), $HOME 50 GB. Kit used 4.0 GB of scratch. |

## Rules for agentic-pcb jobs
- Always `module load eth_proxy` in compute jobs.
- Keep the KiCad SIF in `$HOME` (745 MB) or re-pull it (2 min); scratch deletes files after 15 days.
- Pin the image by tag (`kicad/kicad:10.0.9`) and record its digest in the run log.
- Deterministic checks (ERC, DRC, exports, SPICE, readability) can run as Slurm array jobs on the public share.
- Agent runs on compute nodes are technically possible (API endpoints reachable via the proxy), but ETH asks users to keep command confirmation on for AI agents: ask cluster-support@id.ethz.ch before any unattended agent run on Euler.
- No GPUs on the public share: open-weight models need a GPU share (via a group), a hosted service, or are dropped from the benchmark.
