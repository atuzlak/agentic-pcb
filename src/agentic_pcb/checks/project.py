"""Project parameters: a gate that needs a value from the project file fails clearly when it is not set."""
from __future__ import annotations

from . import register


@register("project_parameters")
def project_parameters(ctx, needed_by: str = "", source: str = "", missing=()):
    """Stands in for a check whose parameters come from the project file (``from: design.<key>`` in the
    profile's phases.yaml) while required values are not set there. Always fails, naming what to add."""
    keys = ", ".join(f"{source}.{k}" for k in missing)
    ctx.fail(f"project file sets the limits for the {needed_by} check",
             f"not set in agentic-pcb.yaml: {keys}. Take the values from SPEC.md (they are frozen with the "
             "project file when the run starts).")
    return False
