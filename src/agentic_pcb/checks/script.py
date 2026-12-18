"""Run a project script (self-tests, builds) and gate on its exit code. Also the firmware rule
of the reference workflow: either a NOT_NEEDED note or a build script that succeeds."""
from __future__ import annotations

import shlex

from . import register
from ..kicad.cli import run


@register("script")
def script(ctx, command, name: str, cwd: str = ".", timeout: int = 1800, requires: str | None = None,
           requires_name: str | None = None, report_requires: bool = True):
    """command: list or string; '{python}' is the project's interpreter, '{root}' the project root.
    requires: a file that must exist first (reported as its own result unless report_requires is false)."""
    if requires is not None:
        rel = ctx.fmt(requires)
        present = ctx.path(rel).is_file()
        if report_requires:
            ctx.check(present, requires_name or f"{rel} exists")
        if not present:
            return
    cmd = shlex.split(command) if isinstance(command, str) else list(command)
    cmd = [ctx.fmt(c).replace("{root}", str(ctx.root)) for c in cmd]
    code, out = run(cmd, cwd=ctx.path(cwd), timeout=timeout)
    ctx.out("logs", name.replace("/", "_").replace(" ", "_")[:80] + ".log").write_text(out)
    ctx.check(code == 0, name, out.strip()[-1500:])


@register("firmware")
def firmware(ctx, dir: str = "firmware", not_needed: str = "NOT_NEEDED.md", build: str = "build.sh",
             timeout: int = 3600, required: bool = False):
    """Firmware builds, or a note says why none is needed. ``required``: the note is not accepted
    (device types that always have firmware)."""
    d = ctx.fmt(dir).rstrip("/")
    nn = f"{d}/{not_needed}"
    if required:
        ctx.check(not ctx.path(nn).is_file(), f"{d}: firmware is required for this device type",
                  f"{nn} is not accepted")
    elif ctx.path(nn).is_file():
        from .files import nonempty
        nonempty(ctx, [nn])
        return
    from .files import nonempty
    nonempty(ctx, [f"{d}/README.md"])
    if ctx.check(ctx.path(f"{d}/{build}").is_file(), f"{d}/{build} or {nn} exists"):
        code, out = run(["bash", build], cwd=ctx.path(d), timeout=timeout)
        ctx.out("logs", "firmware_build.log").write_text(out)
        ctx.check(code == 0, "firmware builds", out.strip()[-1500:])
