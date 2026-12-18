# Agent adapters

The run driver (`agentic-pcb run`, [architecture.md](architecture.md)) never talks to a model itself. For
every session of work or review it asks an **adapter** for one fresh, headless session and gets back the
final message, the token usage and how the session ended. Gates, attempts, budget and the event log are
the same for every adapter.

| Adapter | What it is | Module |
|---|---|---|
| `claude-sdk` | Claude through the Claude Agent SDK. Default of the `default` and `low-cost` variants. | `adapters/claude_sdk_runner.py` |
| `claude`, `codex`, `gemini`, `opencode`, ... | The agent's own CLI in headless mode, one process per session | `adapters/cli_agent.py` + `data/launchers.yaml` |
| `replay` | No model. Copies the recorded outputs of a finished design and reviews by restating the gate checks. For proving and regression-testing the loop. | `adapters/replay.py` |

A role gets its adapter in the variant: `roles: {schematic: {agent: claude-sdk, model: opus, effort: high}}`.
A project can add or override a command template under `launchers:` in `agentic-pcb.yaml`.

## What was checked, and how

Status on 2026-12-18. "Checked" means the option names were compared with the source named in the row.
**No session of any agent was started for this work**, so no row is confirmed by a real run; the first
real run is the test of the whole chain (flags, permissions, output format, cost report).

| Agent | Checked against | Installed here | Not confirmed |
|---|---|---|---|
| `claude` (Claude Code 2.1.352) | `claude --help` of the installed binary: `-p`, `--model`, `--effort`, `--output-format json`, `--permission-mode`, `--allowedTools`, `--max-budget-usd`, `--no-session-persistence` | yes | `--max-turns` is not in `--help`; it is in the binary and the Agent SDK passes it. Shape of the JSON result (`result`, `total_cost_usd`, `modelUsage`) as documented. |
| `claude-sdk` (claude-agent-sdk 0.2.199, MIT) | the installed package: `query()`, `ClaudeAgentOptions(cwd, model, effort, permission_mode, allowed_tools, setting_sources, max_turns, max_budget_usd, env)`, `ResultMessage(result, total_cost_usd, usage, model_usage, num_turns, is_error, subtype)`. A test builds the options with the real class (`tests/test_adapters.py`). | yes, from the source distribution (1.4 MB; without the bundled CLI it uses `claude` on PATH, the same 2.1.352 the SDK bundles) | A real query; which credential is billed (below). |
| `codex` (openai/codex main c52c62b, 2026-12-18) | option definitions in the source (`codex-rs/exec/src/cli.rs`, `exec_events.rs`): `exec`, `-m`, `-C`, `--sandbox read-only\|workspace-write`, `--skip-git-repo-check`, `--ephemeral`, `--json`, `-o` | no | everything at run time; a reasoning-effort option (not passed) |
| `gemini` (google-gemini/gemini-cli main d2cc59a, 2026-12-17) | `docs/cli/cli-reference.md`, `headless.md`: `-p`, `-m`, `--output-format json`, `--approval-mode plan\|yolo`, `--skip-trust` | no | everything at run time; field names inside `stats.models.<model>.tokens` |
| `opencode` (anomalyco/opencode main acd3edb, 2.6.4) | `run` command in the source: `run`, `-m provider/model`, `--agent`, `--format json`, `--auto`; JSON events `text`, `step_finish` (cost, tokens) | no | everything at run time |
| `antigravity`, `grok`, `cursor-agent`, `copilot`, `goose`, `mini-swe-agent`, `qwen` | vendor documentation, looked up on 2026-12-17, not checked again | no | everything; they have no usage parser, so the driver cannot count their cost (it records `usage_unknown`) |

The sample outputs in `tests/test_adapters.py` are written by hand in the documented shapes; they are not
captures of real sessions.

## Claude through the Agent SDK

```
pip install 'agentic-pcb[claude]'        # claude-agent-sdk, MIT
export ANTHROPIC_API_KEY=...             # or: export AGENTIC_PCB_CLAUDE_AUTH=login
agentic-pcb run                          # dry run: prints every command
agentic-pcb run --execute
```

- One session = one process: `python -m agentic_pcb.adapters.claude_sdk_runner --prompt-file ... --cwd <project>
  --model ... --effort ... --permission-mode ... --allowed-tools ... --max-turns ... --max-budget-usd ...`.
  It calls the SDK's `query()` once and prints one JSON object in the shape of
  `claude -p --output-format json`, so one parser reads both.
- Work sessions: permission mode `acceptEdits`, tools `Read, Grep, Glob, Edit, Write, Bash, mcp__agentic-pcb`.
  Review sessions: `dontAsk`, tools `Read, Grep, Glob, Bash(agentic-pcb check *)`; the driver writes
  `reviews/<phase>.md` from the final message. Only the project's own settings are loaded
  (`setting_sources: project`, i.e. the design repository's CLAUDE.md and `.mcp.json`).
- **Credential.** Without `ANTHROPIC_API_KEY` the runner refuses to start (exit code 2, nothing is spent),
  because the session would then run on the Claude Code login of the machine, and what that is billed to
  depends on the account. `AGENTIC_PCB_CLAUDE_AUTH=login` allows the login on purpose. Which of the two
  draws on a plan's SDK credits is a property of the account, not of this code; check it for one cheap
  session before a long run (`agentic-pcb budget` shows what the run recorded, the provider's usage page
  shows what was charged).
- **Budget.** The driver passes what the run may still spend as `--max-budget-usd`, so a single session
  cannot run past the cap; after every session the reported token usage is priced with
  `data/token_prices.csv` and added to the ledger.
- The SDK starts the Claude Code CLI as a subprocess. Installed from a wheel it brings its own copy
  (about 155 MB for linux x86_64); installed from the source distribution
  (`pip install --no-binary claude-agent-sdk claude-agent-sdk`) it uses the `claude` on PATH.

`claude` (the CLI in print mode) remains available as an agent name: same sessions, same output, billed
as Claude Code usage.

## What the driver reads from a session

| Parser (`usage:` in `launchers.yaml`) | Final message | Usage | Cost reported by the agent |
|---|---|---|---|
| `claude_json` | `result` | `modelUsage` per model, else `usage` | `total_cost_usd` (recorded; the ledger prices the tokens itself) |
| `codex_jsonl` | last `agent_message` item, or the `-o` file | `turn.completed.usage` per turn (cached input split off) | none |
| `gemini_json` | `response` | `stats.models.<model>.tokens` | none |
| `opencode_jsonl` | text parts of the last assistant message | sum of `step_finish.tokens` | sum of `step_finish.cost` |

A model without a row in the price table is charged what the agent reported (`priced_by: agent report`);
with neither, the session is recorded with USD 0 and `priced_by: unpriced`, and the budget caps cannot
hold for it. Add the model to the price table before such a run.

## How a session can end

| Outcome | What the driver does |
|---|---|
| ran, gate passes | review by a fresh session |
| ran, gate fails (also after a timeout, or when the session ended with an error after using the model, e.g. its turn or budget limit) | counts as an attempt; the failed checks go back to the role |
| did not run (command not found, the SDK runner refused, an error result without any token use such as missing credentials or a rate limit, a crash without a readable result) | one retry, then the run stops with status `error` (exit code 5); no attempt is used |
| reviewer gives no `VERDICT:` line | one retry, then status `error`; never treated as a pass |
| budget cap reached | status `paused` (exit code 3), state saved; `agentic-pcb resume`, then `agentic-pcb run --execute` |

## Known gaps

- `agentic-pcb review --execute` (a single review without the driver) still uses the older path that reads
  only the `result:` key (usage is recorded for `claude` and `claude-sdk`); for agents whose result is an
  event stream (codex, opencode) use the driver.
- Sessions of two phases that run in parallel share one working copy; the commit of one attempt can
  contain unfinished files of the other phase. One clone per run is the unit of isolation, not per phase.
- The Claude Code plugin's hooks (edit guard, tool-call log) are loaded only if the project's own settings
  load them. The gates do not depend on them: frozen files are compared by hash at `done`.
- Whether a headless session loads the project's `.mcp.json` (the `agentic-pcb` MCP server) without an
  approval step is not confirmed. The prompts therefore name the CLI (`agentic-pcb check <phase>`), which
  needs only the shell.
- No adapter for hosted agent services; the user decided against Claude Managed Agents (2026-12-18).
