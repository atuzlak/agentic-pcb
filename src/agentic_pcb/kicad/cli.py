"""Thin wrappers around kicad-cli (KiCad 10). Every output goes to a path the caller chooses;
nothing is written next to the design files."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .. import sexpr


def run(cmd: list[str], cwd: str | Path | None = None, timeout: int = 1800) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except FileNotFoundError:
        return 127, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def kicad_cli() -> str:
    return shutil.which("kicad-cli") or "kicad-cli"


def version() -> tuple[int, str]:
    return run([kicad_cli(), "version"])


def major_version() -> int | None:
    code, out = version()
    m = re.search(r"(\d+)\.(\d+)", out)
    return int(m.group(1)) if code == 0 and m else None


def erc(sch: Path, out_json: Path) -> tuple[int, str]:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    return run([kicad_cli(), "sch", "erc", "--format", "json", "--severity-error",
                "--exit-code-violations", "-o", str(out_json), str(sch)])


def drc(pcb: Path, out_json: Path, parity: bool = True, refill: bool = True,
        severity: str = "error") -> tuple[int, str]:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    cmd = [kicad_cli(), "pcb", "drc", "--format", "json", f"--severity-{severity}", "--exit-code-violations"]
    if parity:
        cmd.append("--schematic-parity")
    if refill:
        cmd.append("--refill-zones")   # fills in memory only; the board is saved only with --save-board
    return run(cmd + ["-o", str(out_json), str(pcb)])


def export_netlist(sch: Path, out: Path) -> tuple[int, str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    return run([kicad_cli(), "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch)])


def export_pdf(sch: Path, out: Path) -> tuple[int, str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    return run([kicad_cli(), "sch", "export", "pdf", "-o", str(out), str(sch)])


def export_svg(sch: Path, out_dir: Path) -> tuple[int, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    return run([kicad_cli(), "sch", "export", "svg", "-o", str(out_dir), str(sch)])


def read_netlist(path: Path) -> dict:
    """{'components': {ref: {'value', 'sheet', 'lib'}}, 'nets': {name: [(ref, pin, pintype)]}}"""
    tree = sexpr.parse_file(path)
    comps, nets = {}, {}
    cs = sexpr.first(tree, "components")
    for c in sexpr.children(cs, "comp") if cs else []:
        ref = sexpr.value(c, "ref", "")
        sp = sexpr.first(c, "sheetpath")
        libsrc = sexpr.first(c, "libsource")
        comps[ref] = {"value": sexpr.value(c, "value", ""),
                      "sheet": sexpr.value(sp, "names", "/") if sp else "/",
                      "lib": (f"{sexpr.value(libsrc, 'lib', '')}:{sexpr.value(libsrc, 'part', '')}"
                              if libsrc else "")}
    ns = sexpr.first(tree, "nets")
    for n in sexpr.children(ns, "net") if ns else []:
        name = sexpr.value(n, "name", "")
        nets[name] = [(sexpr.value(nd, "ref", ""), sexpr.value(nd, "pin", ""), sexpr.value(nd, "pintype", ""))
                      for nd in sexpr.children(n, "node")]
    return {"components": comps, "nets": nets}


def rasterize_pdf(pdf: Path, out_dir: Path, dpi: int = 100, tiles: int = 0, tile_dpi: int = 200) -> list[Path]:
    """PDF -> one PNG per page (+ optional tiles x tiles zoomed crops) with poppler's pdftoppm."""
    exe = shutil.which("pdftoppm")
    if not exe:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    run([exe, "-png", "-r", str(dpi), str(pdf), str(out_dir / "page")])
    pngs = sorted(out_dir.glob("page-*.png"))
    if tiles > 1:
        code, info = run(["pdfinfo", str(pdf)])
        m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", info)
        n = re.search(r"Pages:\s+(\d+)", info)
        if m and n:
            wpt, hpt = float(m.group(1)), float(m.group(2))
            W, H = int(wpt / 72 * tile_dpi), int(hpt / 72 * tile_dpi)
            for page in range(1, int(n.group(1)) + 1):
                for i in range(tiles):
                    for j in range(tiles):
                        stem = out_dir / f"tile-{page:02d}-{j}{i}"
                        run([exe, "-png", "-singlefile", "-r", str(tile_dpi), "-f", str(page), "-l", str(page),
                             "-x", str(i * W // tiles), "-y", str(j * H // tiles),
                             "-W", str(W // tiles), "-H", str(H // tiles), str(pdf), str(stem)])
            pngs += sorted(out_dir.glob("tile-*.png"))
    return pngs
