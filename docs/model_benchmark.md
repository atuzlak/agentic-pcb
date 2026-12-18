# Model benchmark (plan)

Which models and which agent products can take a specification to a finished, readable, manufacturable
board, and at what cost? The benchmark answers this with the same gates for every contestant. Nothing has
run yet; this is the plan and the launcher support that exists for it. Facts about tools, products and
Euler were looked up on 2026-12-17; anything marked **(unverified)** could not be confirmed from primary
sources.

## Two axes

**Axis 1: fixed harness, only the model changes.** One open-source agent harness, pinned, with the same
tools, prompts and gates; only the model behind it changes. This isolates the model.

**Axis 2: agent products with their native models.** Claude Code, Codex CLI, Gemini/Antigravity CLI,
Grok Build, Copilot CLI, each with its default model and its own tools. This measures what a user gets
off the shelf, harness and model together.

Both axes use the same devices, the same `agentic-pcb` gates (`done` re-runs the checks, frozen limits,
independent review), the same budget per run and the same wall-time limit.

## Axis 1: choice of harness

| Harness | Licence · stars · last commit · release | Headless | Providers | MCP / AGENTS.md | Tokens and cost |
|---|---|---|---|---|---|
| **opencode** (anomalyco/opencode, formerly sst/opencode) | MIT · 233.7k · 2026-12-17 · v2.6.0 | `opencode run -m provider/model --format json [--auto] "…"` | Anthropic, OpenAI, Google, OpenRouter, LiteLLM, vLLM, Ollama, any OpenAI-compatible endpoint | MCP local and remote; AGENTS.md (falls back to CLAUDE.md) | JSON events; `opencode stats --cost --models --json` |
| **goose** (aaif-goose/goose) | Apache-2.0 · 57.8k · 2026-12-17 · v1.63.0 | `GOOSE_PROVIDER=… GOOSE_MODEL=… GOOSE_MODE=auto goose run --no-session -t "…" --output-format stream-json` | many native + OpenAI-compatible | MCP-native; AGENTS.md, .goosehints | tokens and `cost_usd` in the final event |
| **mini-swe-agent** | MIT · 10.6k · 2026-09-03 · v2.4.6 | `mini-swe-agent --yolo --model … --task "…" --output traj.json --exit-immediately` | everything through LiteLLM | **no MCP**, bash only | `model_stats.instance_cost`, `--cost-limit` |
| OpenHands | MIT · 95.8k · v1.54.0 | the CLI is no longer maintained; the software-agent-sdk is | LiteLLM | MCP | LiteLLM metrics |
| Qwen Code | Apache-2.0 · 31.4k · v0.30.5 | `qwen -p "…" --yolo -o json` | OpenAI/Anthropic/Gemini APIs, vLLM | MCP; QWEN.md, AGENTS.md | JSON stats (unverified) |
| Crush | FSL-1.1-MIT (source-available) · 29.7k | `crush run -m … "…"` | many | MCP; AGENTS.md | unverified |
| Cline CLI, Kilo CLI, pi, Aider | Apache-2.0 / MIT / MIT / Apache-2.0 | various | many | partial; Aider has no MCP and is mostly dormant | partial |

**Recommendation: opencode as the fixed harness** (MIT, very active, any provider including a local vLLM
server, native MCP for the KiCad and kicad-splitplane servers, AGENTS.md, rule-based permissions, JSON
events and cost statistics, and an adapter in Harbor). Pin the exact 2.x version; v2 changes quickly.
**goose** is the backup. **mini-swe-agent** is worth one control arm because it is the neutral harness of
public leaderboards (SWE-bench bash-only); without MCP it uses the agentic-pcb CLI and kicad-splitplane's
command line instead.

Running every arm through **Harbor** (harbor-framework/harbor, Apache-2.0), the runner behind
Terminal-Bench, is an option: it containerises each agent × model run and logs tokens and cost in one
trajectory format. agentic-pcb would then be the task's environment and grader.

## Axis 1: candidate models

| Group | Models | Credentials | Status |
|---|---|---|---|
| Anthropic | Claude Opus 5.5, Sonnet 5.5, Haiku 5.5 | `ANTHROPIC_API_KEY` or `ant auth login` | runnable within the monthly budget |
| OpenAI | current GPT models (gpt-6.3-astra, gpt-6.2-sol per the vendor's model page) | `OPENAI_API_KEY` | needs credentials; cap 0 until then |
| Google | Gemini models | `GEMINI_API_KEY` (paid) or Vertex | needs credentials |
| xAI, Mistral, Moonshot, Zhipu, DeepSeek (hosted) | their API models | vendor keys or OpenRouter | needs credentials |
| **Open-weight on Euler (zero API cost)** | see below | ETH account in a GPU-shareholder group | needs Euler access and an approved container |

## The zero-API-cost arm: open-weight models on Euler

**Euler GPUs (docs.hpc.ethz.ch, 2026-12-17):**

| GPU (Slurm type) | VRAM | Nodes × GPUs |
|---|---|---|
| RTX 2080 Ti (`rtx_2080`) | 11 GB | 65 × 8 |
| TITAN RTX (`nvidia_titan_rtx`) | 24 GB | 14 × 8 |
| Quadro RTX 6000 (`rtx_6000`) | 24 GB | 20 × 8 |
| RTX 3090 (`rtx_3090`) | 24 GB | 32 × 8 |
| RTX 4090 (`rtx_4090`) | 24 GB | 80 × 8 |
| A100 40 GB (`a100`) | 40 GB | 3 × 8 |
| A100 80 GB (`a100_80gb`) | 80 GB | 3 × 10 + 2 × 8 |
| RTX PRO 6000 Blackwell (`pro_6000`) | 96 GB | 10 × 8 (request by name; CUDA 13 builds) |
| RTX PRO 4500 (`pro_4500`) | 32 GB | 1 × 1 |

AMD MI300A nodes are in evaluation; there are no H100/GH200, and the V100s are gone.

**Constraints that shape the plan**
- **GPUs are only available to shareholder groups**; the public share has none. Access goes through a
  group (lab or institute) that owns GPU shares. This is the first thing to arrange.
- **No internet on compute nodes** by default (`module load eth_proxy` gives limited access). The plan
  therefore runs everything inside one job: vLLM, the harness, KiCad and agentic-pcb, talking over
  `127.0.0.1`. No cloud call is needed in this arm.
- **Containers:** Apptainer with `--nv` is supported; a `vllm/vllm-openai` image for the server and one
  image with KiCad 10, ngspice, poppler, the pinned harness and agentic-pcb.
- **ETH's AI-agent guidance** (docs.hpc.ethz.ch tutorial): agents run in batch jobs, not on login nodes;
  `apptainer run --containall` as a safety harness; only public data to cloud agents (no issue here: no
  cloud, public specs). It asks users to keep command confirmation on, which conflicts with an unattended
  run; **clear this with ETH HPC support before the first run.**
- Run-time limits: default 1 h; 24 h partitions exist; the maximum is not documented (check `sinfo -s`).
- On 2026-12-17 Euler was in emergency security maintenance, so none of this could be tried.

**Models that fit** (vLLM tool-calling parsers from the vLLM docs; sizes of 2026 models from secondary
sources, unverified):

| Model | Memory | Euler GPUs | vLLM tool parser |
|---|---|---|---|
| gpt-oss-20b | ~14 GB (MXFP4) | 1 × 3090/4090 | `openai` |
| Qwen3-Coder-30B-A3B | ~61 GB BF16 / ~31 GB FP8 | 1 × A100-80 or PRO 6000; FP8 on 2 × 24 GB | `qwen3_xml` |
| Devstral Small 2 (24B) | ~48 GB BF16 | 1 × A100-80 or PRO 6000 | `mistral` |
| gpt-oss-120b | ~63 GB | 1 × A100-80 or PRO 6000 | `openai` |
| Qwen4-35B-A3B (unverified) | ~70 GB | 1 × A100-80 or PRO 6000 | `qwen4` |
| GLM-5.3-Flash, MiMo-V2.6-Flash (unverified) | 160–200 GB (4-bit) | 2–4 × PRO 6000 | `glm47`, `mimo` |
| DeepSeek-V4.1-Flash (unverified) | ~510 GB | 8 × PRO 6000 | `deepseek_v41` |

Always add `--enable-auto-tool-choice`. The A100s have no native FP8; the PRO 6000 nodes have no NVLink.
The 4090 nodes are the most numerous and suit many parallel repetitions of 20–30B models.

**Job sketch** (not tested; paths and images to be built):

```sh
#!/bin/bash
#SBATCH --gpus=pro_6000:1 --cpus-per-task=16 --mem-per-cpu=8G --time=24:00:00
apptainer run --nv vllm.sif vllm serve Qwen/Qwen3-Coder-30B-A3B-Instruct --port 8000 \
    --enable-auto-tool-choice --tool-call-parser qwen3_xml --max-model-len 131072 &
until curl -s 127.0.0.1:8000/v1/models >/dev/null; do sleep 10; done
apptainer run --containall --bind "$WORK/run:/work" bench.sif \
    agentic-pcb-bench --variant bench-opencode-euler-qwen3coder --device <device> --repetition 1
```

Cost of this arm is reported as GPU-hours (and energy if available), not USD.

## Axis 2: agent products

| Product | Headless command (from vendor docs or Harbor adapters) | Native model | Credentials | Runnable now |
|---|---|---|---|---|
| Claude Code | `claude -p … --output-format json` | Opus 5.5 by default (Sonnet 5.5 with a setup-token) | `ANTHROPIC_API_KEY` or subscription | **yes** |
| Codex CLI | `codex exec --json -m … --sandbox workspace-write` | "recommended model" (gpt-6.x) | `OPENAI_API_KEY`/`CODEX_API_KEY` or ChatGPT login | no credentials |
| Gemini CLI | `gemini -p … --output-format json` | unverified | paid `GEMINI_API_KEY` or Vertex (personal logins moved to Antigravity) | no |
| Antigravity CLI | `agy -p …` (reportedly hangs without a TTY) | Gemini models (unverified) | Google login or `GEMINI_API_KEY` | no |
| Grok Build (formerly Cursor) | `grok -p … --output-format json --always-approve` | Grok 4.6/4.7 (sources conflict) | `XAI_API_KEY` or account login | no |
| GitHub Copilot CLI | `copilot -p … --allow-all-tools --output-format=json` | not documented | Copilot plan + PAT with "Copilot Requests" | no |
| Qwen Code, Kimi CLI, Mistral Vibe | see `launchers.yaml` / Harbor | vendor's | vendor keys | no |

For context, the live Terminal-Bench leaderboard (2026-12-17) is led by Copilot, Codex and Claude Code
entries; opencode, OpenHands and goose have no entries there.

## Credentials and budget

Runs are capped by a monthly budget per provider. At the moment only Anthropic models are runnable; the
others need credentials, or Euler GPU access for open models.

- Per-provider caps live in the variant: `budget_usd_per_provider_month: {anthropic: 100, openai: 0, …}`.
  A cap of 0 means "no credentials, do not start". `agentic-pcb` checks the cap before every session and
  pauses the run (resumable) when a cap is reached.
- Run cap: `budget_usd_per_run` (25 in the benchmark arms). With a budget of about USD 100 per month, a few
  repetitions of one arm per month are possible; the first measured run fixes the real cost per run, and the
  plan is adjusted from there.
- Suggested order: (1) one development run with the `default` variant; (2) axis 1 with opencode +
  Sonnet 5.5 and the Euler arm, 3 repetitions each; (3) Claude Code native (axis 2); (4) other vendors once
  credentials or sponsorship exist.

## Fairness rules

1. Same device specs, same SPEC wording, same limits; specs are public.
2. Same tools: one container image per axis (digest recorded in the run config), same KiCad, ngspice and
   MCP server versions, same AGENTS.md (prompt hashes recorded).
3. Same gates and the same maximum of 5 review attempts per phase; `done` decides, not the agent.
4. Same budget per run and the same wall-time limit (12 h); the run stops at whichever comes first, and an
   unfinished run counts as not completed (its cost still counts).
5. **At least 3 repetitions per arm and device**, fresh workspace each time, arms interleaved in time
   (not all runs of one arm in one afternoon) to spread rate limits and service changes.
6. No human design input. Setup fixes (sandbox, installs) are allowed, logged and counted; runs with
   design input are excluded from the leaderboard and reported separately.
7. In-run reviews are part of the arm (axis 1: the arm's own model; axis 2: the product's model). The
   final score uses a **fixed judge** for every arm: the deterministic gates, the readability metrics, a
   pinned judge model with a fixed prompt, and human spot checks of a random sample.
8. Report every run, including failures and pauses; no cherry-picking of repetitions.

## Leaderboard

One row per arm (axis, harness or product, model), aggregated over devices and repetitions:

| column | definition |
|---|---|
| runs / completed | completed = every phase done within budget and time |
| **cost per completed board** | total USD of all runs of the arm / completed runs (GPU-hours for the Euler arm) |
| completion rate | completed / runs, with the spread over devices |
| gate quality | final ERC/DRC/simulation/hygiene results; readability score of the schematic |
| judge score | fixed judge, 0–100 |
| review attempts | mean number of FAIL verdicts before PASS, per phase |
| active / wall time | from the event log (gaps under 15 minutes count as active) |
| interventions | human inputs per run, by kind |
| tokens, errors | input/output/cache tokens, API errors, refusals |

Built and measured boards (a subset, because building costs money) add a "meets spec on the bench" column.

## Benchmark devices

The devices are **not chosen yet**. Selection criteria (also in `bench/README.md`): together they cover
digital, analog and power circuits; each is cheap to manufacture at JLCPCB; each is measurable with
ordinary lab equipment; bass-interface is the reference device.

## Launcher support that exists

- `src/agentic_pcb/data/launchers.yaml`: read-only review and work templates for claude, codex, gemini,
  antigravity, grok, cursor-agent, copilot, opencode, goose, mini-swe-agent and qwen, with environment
  variables (`GOOSE_PROVIDER`, `HOSTED_VLLM_API_BASE`, …), `{base_url}` for local servers and a provider per
  launcher for the caps.
- Arm variants: `variants/bench-harness-base.yaml`, `bench-opencode-sonnet.yaml`,
  `bench-opencode-euler-qwen3coder.yaml`, `bench-product-claude-code.yaml`, `bench-product-codex.yaml`.
- `agentic-pcb --variant <arm> review <phase>` prints the exact command of an arm (dry run).
- Usage ingestion for Claude, Codex, Gemini and OpenTelemetry; the SQLite export has one row per run with
  cost per completed board.

Since 2026-12-18 also: the run driver (`agentic-pcb run`, [architecture.md](architecture.md)) with adapters for
Claude through the Agent SDK and for the headless CLIs ([agent_adapters.md](agent_adapters.md)); a replay agent
that runs the whole loop without a model ([replay.md](replay.md)); five draft device specs (`bench/specs/`,
not chosen yet); a Slurm array template with setup, image definition and collector for Euler
(`bench/harness/`, files only, never submitted).

Missing: a real agent run (none has been started), a first submission of the harness on Euler (and ETH's
answer on unattended agent runs there), the container image with the pinned agent harnesses, the judge,
and the user's choice of devices.
