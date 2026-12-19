"""`agentic-pcb route`: autorouting of a placed board with Freerouting, built from copperhead's routing step.

Copied and ported from copperhead (https://github.com/copperheadhq/copperhead, Apache-2.0, commit 95f401b), see
NOTICE and docs/routing.md: ``helpers/specctra-helper.py`` and ``helpers/refill-zones.py`` (copied, run with KiCad's
Python as separate processes), ``splice.py``, ``drc.py``, ``tools.py`` and ``engine.py`` (ported from TypeScript).
Freerouting (GPL-3.0) is never vendored: the user's jar runs as a separate program.
"""
from .engine import RouteOptions, route_board
from .tools import RouteError, RouteUnavailable

__all__ = ["RouteOptions", "RouteError", "RouteUnavailable", "route_board"]
