"""ngspice decks in batch mode; every .meas result is compared with the limits file.

The decks run in a scratch copy under build/, so whatever a deck writes (raw files, wrdata)
never lands in the sources. Format of the limits file:
``{"deck.cir": {"meas_name": {"min": x, "max": y}}}``.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import register
from ..kicad.cli import run

MEAS = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)")


def scratch_copy(src, dst, max_file_mb: float = 50):
    """Copy the simulation folder (models, includes, decks) without big generated files."""
    if dst.exists():
        shutil.rmtree(dst)

    def ignore(d, names):
        skip = []
        for n in names:
            p = Path(d) / n
            if p.is_dir() and n in ("validation", "out", "build", "__pycache__", ".git"):
                skip.append(n)
            elif p.is_file() and p.stat().st_size > max_file_mb * 1e6:
                skip.append(n)
        return skip

    shutil.copytree(src, dst, ignore=ignore, symlinks=True)


def parse_meas(output: str) -> dict[str, float]:
    values = {}
    for line in output.splitlines():
        m = MEAS.match(line)
        if m:
            values[m.group(1).lower()] = float(m.group(2))
    return values


@register("ngspice_meas")
def ngspice_meas(ctx, sim_dir: str = "sim", limits: str = "sim/limits.json", min_decks: int = 4,
                 timeout: int = 600):
    src = ctx.path(sim_dir)
    rel_dir = ctx.fmt(sim_dir).rstrip("/")
    decks = sorted(src.glob("*.cir"))
    ctx.check(len(decks) >= min_decks, f"at least {min_decks} ngspice decks in {rel_dir}/", f"found {len(decks)}")
    limits_p = ctx.path(limits)
    if not ctx.check(limits_p.is_file(), f"{ctx.fmt(limits)} exists"):
        return
    try:
        lim = json.loads(limits_p.read_text())
    except json.JSONDecodeError as e:
        ctx.fail(f"{ctx.fmt(limits)} is valid JSON", str(e))
        return
    for deck in decks:
        ctx.check(deck.name in lim, f"limits defined for {deck.name}")
    work = ctx.build / "sim_run"
    work.parent.mkdir(parents=True, exist_ok=True)
    scratch_copy(src, work)
    results = {}
    for deck_name, meas in lim.items():
        if not ctx.check((src / deck_name).is_file(), f"deck {deck_name} exists"):
            continue
        code, out = run(["ngspice", "-b", deck_name], cwd=work, timeout=timeout)
        (ctx.out("sim_logs", deck_name + ".log")).write_text(out)
        values = parse_meas(out)
        ctx.check(code == 0, f"ngspice runs {deck_name}", out.strip()[-600:] if code else "")
        if not meas:
            ctx.fail(f"{deck_name} has at least one limit")
        for name, l in meas.items():
            v = values.get(name.lower())
            results[f"{deck_name}:{name}"] = v
            if v is None:
                ctx.fail(f"{deck_name}: {name} measured", "no .meas output with this name")
                continue
            lo, hi = l.get("min"), l.get("max")
            good = (lo is None or v >= lo) and (hi is None or v <= hi)
            ctx.check(good, f"{deck_name}: {name} = {v:g}", f"limits min={lo} max={hi}")
    ctx.out("sim_results.json").write_text(json.dumps(results, indent=1))
