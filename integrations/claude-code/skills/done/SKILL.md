---
name: done
description: Mark an agentic-pcb phase done (re-runs the checks, verifies frozen files, needs VERDICT PASS).
argument-hint: <phase>
allowed-tools: Bash(agentic-pcb done *) Bash(git add *) Bash(git commit *)
---
Run `agentic-pcb done $ARGUMENTS`. If it refuses, report why and continue with the loop in AGENTS.md. If it
succeeds, commit: `git add -A && git commit -m "<phase>: <short summary>"`.
