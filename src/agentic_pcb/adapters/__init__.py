"""Agent adapters: how the run driver (``agentic-pcb run``) gets one session of work or review done.

An adapter takes a :class:`Request` (phase, role, prompt, earlier findings, gate results) and returns a
:class:`Result` (final message, token usage, cost the agent reported, how it ended). Two kinds exist:

* ``cli_agent.CliAgent``: a fresh headless process of a coding agent built from the templates in
  ``data/launchers.yaml``: Claude through the Agent SDK (``claude_sdk_runner``), Claude Code, Codex CLI,
  Gemini CLI, opencode, ...;
* ``replay.ReplayAgent``: no model at all. It "does" a phase by copying the recorded outputs of a finished
  design and reviews by restating the gate checks. It exists to prove and regression-test the loop
  without any model cost.

The driver never looks inside an adapter: gates, attempts, budget and the event log are the same for all.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Request:
    kind: str                      # "work" | "review"
    phase: str
    role: str                      # role name of the variant (architect, schematic, ..., reviewer)
    attempt: int                   # 1-based number of the attempt this session belongs to
    prompt: str
    findings: str = ""             # what the previous attempt left open (work sessions)
    checks_ok: bool | None = None  # gate result just before a review
    checks_text: str = ""          # formatted gate output just before a review
    budget_usd: float | None = None   # what the run may still spend (None: no cap)
    timeout_s: int = 7200
    tag: str = ""                  # file stem for the session's prompt, output and log in build/sessions/


@dataclass
class Result:
    ok: bool                       # the session ran and ended in an orderly way
    text: str = ""                 # final message (the review, for a review session)
    usage: list = field(default_factory=list)    # [(model, usage block)]
    reported_usd: float | None = None            # cost as reported by the agent itself
    returncode: int | None = None
    duration_s: float = 0.0
    error: str = ""                # why it is not ok
    produced: bool = True          # False: nothing ran at all (not installed, no credentials, crash at start)
    synthetic: bool = False        # usage is made up for a test (replay); never a measured value
    meta: dict = field(default_factory=dict)


class Agent:
    """Interface of an adapter."""
    name = "agent"
    provider = "other"

    def describe(self, req: Request) -> str:           # one line for the dry-run plan
        return self.name

    def run(self, req: Request) -> Result:
        raise NotImplementedError


def get(project, role: str) -> Agent:
    """Adapter for the agent that the variant configures for this role."""
    from . import cli_agent, replay
    r = project.variant.role(role)
    if r["agent"] == "replay":
        return replay.ReplayAgent(project, role)
    return cli_agent.CliAgent(project, role)
