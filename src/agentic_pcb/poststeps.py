"""Steps the run driver runs after a work session and before the gate checks of a phase.

Configured in the variant::

    driver:
      post_work:
        schematic:
          - {step: redraw, mode: if_needed}

A step returns a small dict for the event log (``post_step``). A step that fails never stops the run:
the gate checks that follow judge what is in the project.
"""
from __future__ import annotations

STEPS: dict = {}


def step(name):
    def reg(fn):
        STEPS[name] = fn
        return fn
    return reg


def run(engine, phase: str, attempt: int, spec: dict) -> dict:
    name = spec.get("step")
    if name not in STEPS:
        raise KeyError(f"unknown post-work step '{name}' (known: {', '.join(sorted(STEPS)) or 'none'})")
    return STEPS[name](engine, phase, attempt, spec)
