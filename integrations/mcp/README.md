# MCP server

`agentic-pcb mcp` runs a stdio MCP server built on the official MCP Python SDK (2.x, `MCPServer`;
install with `pip install 'agentic-pcb[mcp]'`). It exposes the same functions as the CLI, so any
MCP-capable agent can follow the workflow without the Claude Code plugin.

| Tool | Read-only | What it does |
|---|---|---|
| `status` | yes | phases with status and attempts, run id, cost against the caps |
| `ready` | yes | phases that can start now (empty while the run is paused by its budget) |
| `check(phase)` | no (writes build/) | the phase's gate checks, as structured results and as text |
| `done(phase)` | no | the core gate: re-runs checks, verifies frozen files, needs VERDICT: PASS |
| `review(phase)` | no (writes the prompt file) | **dry run only**: the command that would start the independent reviewer |
| `readability(schematic?)` | yes (writes build/) | score, categories and top findings of the project's or any schematic |
| `budget` | yes | run and month cost against the caps |
| `route(board?, output?, nets?, skip_nets?, max_passes?, timeout_s?, rip_up?, in_place?, ground_vias?)` | no (writes a new board and build/route/) | routes a placed board with Freerouting, keeps only copper that adds no DRC finding, returns the report; a tool, not a gate ([docs/routing.md](../../docs/routing.md)) |

A real review is never started over MCP; it needs `agentic-pcb review <phase> --execute` from a person or
the orchestrating script, because it spends API credits and must run as a separate session.

Client configuration snippets for Claude Code, Codex CLI, Grok Build/Cursor, Gemini CLI, Antigravity and
opencode are in the main README ("Use with your agent"). The project's `.mcp.json` (written by
`agentic-pcb init`) is read by Claude Code and the Grok CLI directly.
