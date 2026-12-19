# Tracking

agentic-pcb records everything needed to compare runs afterwards: what was configured, what every agent
did and cost, what every check and review said, and every human intervention. All of it stays on the
local disk. Nothing is sent anywhere by agentic-pcb; publication is a separate, explicit export with
masking.

## Where it goes

| What | Where |
|---|---|
| Event log, one JSON object per line, append-only | `.agentic-pcb/runs/<run>.jsonl` |
| Run configuration snapshot | `build/runs/<run>/config.json` (also in the `run_start` event) |
| Run summary | `build/runs/<run>/summary.json` (`agentic-pcb summary --write`) |
| Month ledger of priced usage | `build/ledger/YYYY-MM.jsonl` |
| Gate output per phase | `build/checks/<phase>.txt` |
| Schematic render + readability metrics per attempt | `build/attempts/<phase>-NN/` |
| Design state per attempt | a git commit in the design repository (`agentic-pcb: <phase> attempt <n>`) |
| Finished phase | a git commit `<phase>: done after <n> attempts (agentic-pcb run <run>)` (run driver) |
| Prompt, raw output and stderr of every driver session | `build/sessions/<phase>-aNN-<kind>.{prompt.md,stdout.txt,stderr.txt}` |
| Findings handed to the next attempt | `build/driver/<phase>.findings.md` (removed when the phase is done) |
| Toolchain versions | `build/toolchain.{json,md}` |
| All runs in one table | `agentic-pcb export --db build/runs.sqlite` (tables `runs`, `events`) |

## Run configuration

Recorded at `agentic-pcb start`: agentic-pcb version and git commit (with `-dirty` when the framework has
local changes), profile, the full variant (agent, model and effort per role, gates, budgets), SHA-256 of
every prompt (role templates, prompt fragments, AGENTS.md, CLAUDE.md), SHA-256 of SPEC.md, the limits file
and every frozen file, the toolchain report, the design repository's commit, and the machine (OS,
Python, CPUs, RAM, a hash of the host name instead of the name).

## Events

Every event has `t` (UTC ISO time), `type` and `run`.

| type | fields | source |
|---|---|---|
| `run_start` | profile, variant, config, frozen | `start` |
| `phase_start`, `attempt` | phase, attempt, snapshot commit | `review` |
| `check` | phase, ok, passed, failed, warnings, results (check, ok, name, detail) | `check`, `done`, `review` |
| `review_launch` | phase, attempt, role, agent, model, effort, dry_run, prompt hash | `review` |
| `review_verdict` | phase, attempt, verdict, summary (the first sentence of the review's summary or closing paragraph, empty if it has none), findings (severity, text) | `verdict`, `review --execute` |
| `phase_done`, `phase_blocked`, `run_complete` | phase, attempts, cost | `done` |
| `model_call` | model, tokens, latency, stop reason, refusal, session, sidechain | ingestion |
| `usage` | role, model, USD, priced, tokens by class, source | ingestion, `claude -p` results |
| `tool_call` | tool, short args (160 chars), duration, exit code, error, agent | hooks, ingestion |
| `api_error` | text, HTTP status, refusal | ingestion |
| `human_input` | text (verbatim), kind: design / setup / continue / other | prompt hook |
| `budget_pause`, `resume` | reason | budget |
| `guard_block`, `frozen_violation`, `refreeze` | tool, reason / files / tightened and loosened bounds | hooks, `done`, `refreeze` |
| `model_session` | agent, return code, duration, stderr tail | `review --execute` |
| `driver_start`, `driver_stop` | target phases, parallel limit, agent per role / status (complete, target-reached, paused, blocked, error, stopped), reason, state of every phase, sessions, wall time | `run --execute` |
| `session_start` | phase, kind (work, review), role, attempt, agent, model, effort, provider, budget left, prompt hash | `run --execute` |
| `model_session` (driver) | as above plus phase, kind, attempt, ok, produced, cost the agent reported, turns, log file, `synthetic` for the replay agent | `run --execute` |
| `attempt_checks_failed` | phase, attempt, failed checks (a work session that leaves the gate failing counts as an attempt) | `run --execute` |
| `phase_commit` | phase, kind (attempt, done), commit, message | `run --execute` |
| `post_step` | phase, attempt, step, ok, adopted, reason | `run --execute` |
| `gallery_entry`, `gallery_error` | reason (phase done, run status), slug, published, pictures / error text: the entry of the board gallery was written, or could not be (never stops a run; [gallery.md](gallery.md)) | `run --execute` |
| `usage_unknown`, `driver_error` | agent without a usage parser / why the driver stopped | `run --execute` |

Human prompts are classified by simple rules (`guard.classify_prompt`): "continue"-type nudges, setup
problems (sandbox, install, permission, login, network), design input (anything else that changes the
design), other. This makes "human interventions per completed board" countable, by kind.

## Time

- **Wall time:** first to last event of the run.
- **Active time:** the sum of gaps between consecutive events that are shorter than 15 minutes, the same
  rule as in the bass-interface analysis. Longer gaps count as waiting (for the user, a rate limit or the
  next day).

## Ingesting agent logs

`agentic-pcb ingest {claude|codex|gemini|otel} <file> [--role R]` turns an agent's own log into events and
priced usage. The Claude Code plugin does this automatically at every Stop and SubagentStop (incrementally,
by line offset). Entries are de-duplicated by message or request id, so ingesting twice changes nothing.

| Source | Location and format (as of 2026-12) | What is used |
|---|---|---|
| **Claude Code transcript** | `~/.claude/projects/<cwd with non-alphanumerics as "-">/<session>.jsonl`; subagents in `<session>/subagents/agent-<id>.jsonl` (hook field `agent_transcript_path`). Official caveat: the format is internal and changes between versions. | assistant lines: `message.id`, `model`, `usage` (input, output, cache read, cache creation 5 m / 1 h), `stop_reason`; `tool_use` / `tool_result` pairs for tool durations. One API response is written as several lines with the same `message.id`; they are merged, keeping the largest `output_tokens`. |
| **`claude -p --output-format json`** | the SDK result message | `modelUsage.<model>` (input, output, cache read/creation, web searches, `costUSD`), `total_cost_usd`, `duration_ms`, `num_turns`, `subtype` (success, max turns, budget). `usage` alone excludes subagents; `modelUsage` includes them. |
| **Codex CLI rollout** | `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-<time>-<uuid>.jsonl` (path from community parsers); lines `{timestamp, type, payload}` with types `session_meta`, `turn_context` (model), `event_msg`, `response_item` | `event_msg` / `token_count`: `last_token_usage` (cached tokens are part of `input_tokens`; reasoning tokens recorded separately because whether they are part of `output_tokens` is unverified), `rate_limits`; function and shell calls |
| **`gemini -p --output-format json`** | `stats.models.<model>.{api, tokens}` | prompt, cached, candidates, thoughts tokens; requests, errors, latency |
| **OpenTelemetry** | OTLP/JSON lines from a local OpenTelemetry Collector's file exporter, or the Gemini CLI `telemetry.outfile` (pretty-printed records, not JSON Lines; both are read) | `claude_code.api_request` (model, tokens, cost, duration, request id), `gemini_cli.api_response`, `*.tool_result`, `gemini_cli.tool_call`, `*.api_error`, `claude_code.api_refusal` |

### Local OpenTelemetry (optional, most robust for Claude Code)

The documented, stable source for Claude Code usage is its OpenTelemetry events. It has no file exporter
of its own, and the `console` exporter would break `-p` JSON output, so a local Collector writes files:

```yaml
# otel-collector.yaml (OpenTelemetry Collector core/contrib, file exporter)
receivers: {otlp: {protocols: {grpc: {endpoint: 127.0.0.1:4317}, http: {endpoint: 127.0.0.1:4318}}}}
exporters: {file/logs: {path: ./build/otel/logs.jsonl}, file/metrics: {path: ./build/otel/metrics.jsonl}}
service: {pipelines: {logs: {receivers: [otlp], exporters: [file/logs]},
                      metrics: {receivers: [otlp], exporters: [file/metrics]}}}
```

```sh
export CLAUDE_CODE_ENABLE_TELEMETRY=1 OTEL_LOGS_EXPORTER=otlp OTEL_METRICS_EXPORTER=otlp \
       OTEL_EXPORTER_OTLP_PROTOCOL=http/json OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318
agentic-pcb ingest otel build/otel/logs.jsonl
```

- **Codex:** `[otel]` in `config.toml` with `exporter = {otlp-http = {endpoint = "http://127.0.0.1:4318/v1/logs", protocol = "json"}}`.
  For local-only use also set `metrics_exporter` to the local collector or `"none"` and `[analytics] enabled = false`,
  because the default metrics exporter sends anonymous usage data to the vendor.
- **Gemini CLI:** `telemetry.enabled = true`, `telemetry.target = "local"`, `telemetry.outfile = "build/otel/gemini.json"`;
  set `telemetry.logPrompts = false` unless prompts are meant to be in the log.

## Privacy and publication

- Logs, ledgers and the SQLite export stay in the design repository's `.agentic-pcb/` and `build/`, both
  ignored by git.
- `agentic-pcb summary --public` and `agentic-pcb export --public` mask the home directory (`~`), the
  user name (`<user>`) and the host name (`<host>`), and drop the verbatim text of human prompts (their
  kind is kept). The machine record only ever contains a hash of the host name.
- Prompt and response contents are not logged by agentic-pcb, only their hashes and token counts. Agent
  telemetry settings that log prompts (Gemini's `logPrompts` defaults to true) should be switched off for
  runs whose logs might be shared.

## Queries

```sql
-- cost per completed board by variant
select variant, count(*) runs, sum(completed) boards, sum(cost_usd)/max(sum(completed),1) usd_per_board,
       avg(active_s)/3600 active_h, avg(human_setup + human_inputs) interventions
from runs group by variant;
-- review failures per phase
select json_extract(data_json,'$.phase') phase, count(*) from events
where type='review_verdict' and json_extract(data_json,'$.verdict')='FAIL' group by phase;
```
