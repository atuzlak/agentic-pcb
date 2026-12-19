# agentic-pcb

A gated, recorded workflow in which AI coding agents design printed circuit boards from a written
specification, from architecture to schematic, layout, manufacturing files and documentation. Each phase
has deterministic checks and an independent review, and a phase only counts as done when both pass. The
schematic has to be readable and editable by a human, not only correct. Every run records its cost, time
and human interventions, so that models, agent products and workflow variants can be compared as a
benchmark.

It generalises the workflow that produced **bass-interface** (github.com/atuzlak/bass-interface), a bass
DI and USB audio interface designed by AI agents, built and measured.

> **Status: alpha.** The first run with models is complete: **pilot-01**, a USB-C 3.3 V supply, went from
> its written spec through all seven phases (architecture, schematic, board, firmware, order package, docs,
> final review) with Claude Sonnet designing and Claude Opus reviewing, for USD 30.21 of API cost and 2.8 h
> of agent time; 10 of 18 attempts failed review and were redone, and a person stepped in twice. It has
> not been built yet. Its predecessor, **bass-interface**, was designed by agents, built and measured.
> Every board, with method and costs: [the gallery](https://atuzlak.github.io/agentic-pcb-gallery/). Designed a board with agentic-pcb? [Submit it](https://github.com/atuzlak/agentic-pcb-gallery/blob/main/CONTRIBUTING.md) (`agentic-pcb gallery export`, then a pull request).
> The extracted checks reproduce the reference design's results exactly
> ([docs/regression_bass_interface.md](docs/regression_bass_interface.md)), and the whole loop also runs
> without a model as a replay ([docs/replay.md](docs/replay.md)). Licence: [Apache-2.0](LICENSE).

## How it works

```
general (default), seven phases:
SPEC.md ──> architecture ──> schematic ──> pcb ──> release ──> docs ──> final
                                  └──> firmware ─────────────────┘
general-fine, eleven smaller phases:
SPEC.md ──> requirements ──> architecture ──> parts ──> schematic ──> simulation ──> placement ──> routing
                                                            └──> firmware ──┐                       │
                                                       final <── docs <─────┴────── release <───────┘
each phase:  agent works ─> agentic-pcb check ─> independent review (fresh session) ─> agentic-pcb done
```

- **Gates in the core.** `agentic-pcb done <phase>` re-runs the phase's checks, verifies that the spec and
  frozen limits are unchanged (limits can only be tightened), and needs `VERDICT: PASS` from a review. It
  works the same whichever agent did the work.
- **Readable schematics as a gate.** The `schematic_readability` check measures label soup, hidden
  interfaces, overlaps, crossings, orientation, decoupling placement and more, renders the pages, and the
  reviewer judges the renders ([docs/schematic_readability.md](docs/schematic_readability.md)). The
  bass-interface schematic scores 43.5/100 ([baseline](docs/baseline_bass_interface.md)); the default
  gate is 80.
- **Any board house, any part of the design.** The house, the assembly mode and the parts source are set in
  the project file; JLCPCB with its assembly service is the default and has worked well so far. `scope:
  schematic` (or `pcb`, `release`) makes a project that stops there and is complete when that is done
  ([docs/manufacturing_and_scope.md](docs/manufacturing_and_scope.md)).
- **Coarse or fine phases.** The `general-fine` profile splits the same work into eleven smaller gated
  phases (requirements, architecture, parts, schematic, simulation, placement, routing, firmware, release,
  docs, final), so a failure is caught earlier and a retry redoes less. The variant chooses per phase who
  reviews: the strong reviewer, a cheaper one, or the gates alone ([docs/workflow_fine.md](docs/workflow_fine.md)).
- **A public gallery.** Every finished board gets a page with its facts, costs and files; anyone can submit
  theirs by pull request, and the gallery's CI re-checks ERC and DRC ([docs/gallery.md](docs/gallery.md)).
- **Newest stable tools.** The first gate of a run compares installed versions with the latest stable
  releases and reports them; it never upgrades anything by itself.
- **Budget.** Caps per run, per month and per provider; at a cap the run pauses with its state saved and
  resumes later.
- **Tracking.** Append-only event log, run configuration with hashes, per-attempt git commits and renders,
  agent-log and OpenTelemetry ingestion, one SQLite table across runs ([docs/tracking.md](docs/tracking.md)).

More: [architecture](docs/architecture.md) · [related work](docs/related_work.md) ·
[comparison with Copperhead](docs/related/copperhead.md) · [model benchmark](docs/model_benchmark.md) ·
[DEVLOG](DEVLOG.md)

## Install (development)

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev,mcp]'   # add ,claude for Claude through the Agent SDK
.venv/bin/agentic-pcb doctor          # KiCad 10+, ngspice, poppler, git, disk, write access
.venv/bin/python -m pytest -q
```

Needs KiCad 10 or newer (`kicad-cli`), ngspice and poppler (`pdftoppm`) for the full set of checks.

## Quick start

```sh
agentic-pcb init my-board --git      # general profile (any device); --profile mixed-signal-audio for the audio reference
                                     # --scope schematic: only architecture and schematic
cd my-board
$EDITOR SPEC.md agentic-pcb.yaml     # the requirements; cost and board limits in the `design:` block

# the whole loop unattended (work, checks, independent review, retries, commits; pauses at the budget cap)
agentic-pcb run                      # dry run: the plan and every command; nothing is started
agentic-pcb run --execute            # starts agent sessions; agents that call a model spend API credits

# or step by step, with any agent or by hand
agentic-pcb start                    # toolchain gate, freezes SPEC.md and the project file, records the configuration
agentic-pcb ready                    # -> architecture
agentic-pcb check architecture
agentic-pcb review architecture      # dry run: prints the reviewer command; --execute starts it
agentic-pcb done architecture
agentic-pcb status; agentic-pcb budget; agentic-pcb summary
agentic-pcb readability path/to/any.kicad_sch    # works on any KiCad 10 schematic, no project needed
agentic-pcb redraw src/root.kicad_sch out_dir     # redraw with wires, framed blocks and sheet pins; proves the same circuit
agentic-pcb redraw circuit.yaml out_dir           # the same without a drawing: a KiCad XML netlist or a description (--describe)
```

## Use with your agent

All agents get the same rules (`AGENTS.md`, generated by `agentic-pcb rules`) and the same functions,
through the CLI or the MCP server `agentic-pcb mcp` (tools: status, ready, check, done, review, readability,
budget). Configuration formats were looked up on 2026-12-17.

### Claude Code

```sh
claude --plugin-dir /path/to/agentic-pcb/integrations/claude-code     # or add the repo as a local marketplace:
claude plugin marketplace add /path/to/agentic-pcb && claude plugin install agentic-pcb@agentic-pcb
```

The plugin brings the role agents, skills (`/agentic-pcb:status`, `check`, `review`, `done`), the MCP server
and hooks: never weaken a check (limits, frozen files, state), reviews written only by the reviewer, a stop
guard while phases are open, and recording of tool calls, prompts and usage. `CLAUDE.md` contains
`@AGENTS.md` (Claude Code reads AGENTS.md itself only when there is no CLAUDE.md). Without the plugin:
`claude mcp add --transport stdio --scope project agentic-pcb -- agentic-pcb mcp`, or the `.mcp.json` that
`init` writes.

### Codex CLI

Codex reads `AGENTS.md` (root to current folder). Add the MCP server:

```sh
codex mcp add agentic-pcb -- agentic-pcb mcp
```

or in `~/.codex/config.toml` (or `.codex/config.toml` of a trusted project):

```toml
[mcp_servers.agentic-pcb]
command = "agentic-pcb"
args = ["mcp"]
```

### Grok Build (formerly Cursor)

Cursor reportedly became Grok Build on 2026-11-30 (unverified beyond the vendor's announcement). It reads
`AGENTS.md`; project rules can also go to `.cursor/rules/*.mdc`. MCP in `.cursor/mcp.json`:

```json
{"mcpServers": {"agentic-pcb": {"type": "stdio", "command": "agentic-pcb", "args": ["mcp"]}}}
```

The `grok` terminal agent also loads `.mcp.json`. The legacy `cursor-agent` CLI may still exist on older
installs.

### Gemini CLI and Antigravity CLI

Gemini CLI: in `.gemini/settings.json`

```json
{"context": {"fileName": ["AGENTS.md", "GEMINI.md"]},
 "mcpServers": {"agentic-pcb": {"command": "agentic-pcb", "args": ["mcp"]}}}
```

Google moved personal accounts from Gemini CLI to the Antigravity CLI (`agy`); it reads MCP servers from
`.agents/mcp_config.json` (same `mcpServers` shape). Gemini CLI keeps working with a paid API key or
Vertex.

### Open-source harnesses (opencode, goose, mini-swe-agent, Qwen Code)

They read `AGENTS.md`; opencode and goose take the MCP server in their own config (opencode: `"mcp":
{"agentic-pcb": {"type": "local", "command": ["agentic-pcb", "mcp"]}}` in `opencode.json`). mini-swe-agent
has no MCP and uses the CLI. They are the fixed harnesses of the model benchmark; see
[docs/model_benchmark.md](docs/model_benchmark.md).

### The reviewer, from any agent

`agentic-pcb review <phase>` starts the reviewer as a **fresh headless session** of the agent configured
for the reviewer role in the variant (for example Codex reviewing Claude's work in
`variants/cross-vendor-review.yaml`), with read-only tools. By default it only prints the command; it starts
the agent (and spends credits) only with `--execute`. Templates: `src/agentic_pcb/data/launchers.yaml`.

## Repository

```
src/agentic_pcb/   engine, checks, readability metrics, redraw engine, budget, recorder, run driver, agent adapters, MCP server
profiles/          general (default, any small device), general-fine (general in eleven smaller gated phases, docs/workflow_fine.md), mcu-board (draft, built on general), mixed-signal-audio (bass-interface reference): phases, toolchain policy, spec template, limits schema, rules, prompts
variants/          default, low-cost, pilot, redraw, redraw-auto, cross-vendor-review, baseline and replay of bass-interface, benchmark arms
agents/            role templates (the reviewer includes the visual schematic review)
integrations/      Claude Code plugin; MCP notes
bench/             benchmark: device specs (01, the USB-C supply, was pilot-01's), replay manifest, Euler harness (not run), human-design baseline
tests/             pytest; tests/regression compares against the reference design
docs/              architecture, finer workflow, manufacturing and scope, gallery, related work (incl. Copperhead),
                   agent adapters, replay, readability, tracking, benchmark, baseline, regression
```

Generated files go to `build/` (ignored by git).

## Authors

Aleksandar Tuzlak, with Claude Code.

## Licence

Apache-2.0, see [LICENSE](LICENSE).
