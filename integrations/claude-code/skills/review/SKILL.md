---
name: review
description: Prepare (dry run) or start the independent reviewer for a phase as a fresh headless session.
argument-hint: <phase>
disable-model-invocation: true
allowed-tools: Bash(agentic-pcb review *)
---
Run `agentic-pcb review $ARGUMENTS` (dry run: prints the command). Only the user starts a real review with
`--execute`, because it costs API usage. Do not review the phase yourself: the review must come from a
fresh session that did not build the work.
