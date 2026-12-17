# Claude Code plugin

Install for one session with `claude --plugin-dir integrations/claude-code`, or add the repository as a
local marketplace (`claude plugin marketplace add <path to agentic-pcb>`, then
`claude plugin install agentic-pcb@agentic-pcb`). The `agentic-pcb` command must be on `PATH`
(`pip install -e '.[mcp]'` in a venv and activate it, or link `.venv/bin/agentic-pcb`).

| Part | Path | What it does |
|---|---|---|
| Manifest | `.claude-plugin/plugin.json` | name, version, description |
| Role agents | `agents/*.md` | copies of the repository's `agents/` (run `sync_agents.py`; a test checks they are current) |
| Skills | `skills/{status,check,review,done}/SKILL.md` | `/agentic-pcb:status` etc.; `review` is user-invoked only, because a real review costs API usage |
| Hooks | `hooks/hooks.json` | `agentic-pcb hook pretooluse` (never weaken a check: limits only tighter, frozen files and state protected, reviews only by the reviewer), `posttooluse` (tool calls with duration and exit code), `stop` (blocks stopping while phases are open, except when the run is paused by its budget), `subagent-stop` (ingests the transcript: tokens, cost, tool calls), `prompt` (records human input, classified) |
| MCP server | `.mcp.json` | `agentic-pcb mcp` (stdio) |
| Settings template | `settings.template.json` | permissions for a project's `.claude/settings.json`: allow the agentic-pcb and KiCad commands, deny direct edits of the run state |

The hooks only add protection; the gates themselves are enforced by `agentic-pcb done` for every agent.
Validated with `claude plugin validate integrations/claude-code` (and `claude plugin validate .` for the
marketplace file); both pass.
