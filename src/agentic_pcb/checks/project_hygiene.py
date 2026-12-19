"""Project hygiene: can an engineer open, understand and edit this project afterwards?

Structure, stray and generated files, library tables, symbol sources, BOM fields, footprints,
and whether the KiCad files are the editable source (not the output of a one-shot script).
Writes build/hygiene/report.{json,md}. Each rule fails or warns as ``severity`` says.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import register
from .. import sexpr
from ..kicad import schematic as ksch
from ..kicad.cli import run

BACKUP = ["*.bak", "*-bak", "*.kicad_sch-bak", "*.kicad_pcb-bak", "_autosave-*", "*.lck", "~*.lck", "fp-info-cache",
          "*-backups/*", "__pycache__/*", "*.pyc", "*.orig", "*.tmp", ".DS_Store", "*.kicad_prl", "#auto_saved_files#"]
GENERATED = ["*.gbr", "*.gbl", "*.gtl", "*.drl", "*.zip", "*.step", "*.stp", "*.wrl", "*.pdf", "*.svg", "*.net",
             "*.raw", "*.log", "*-drc.json", "*-erc.json", "*.rpt", "*_bom.csv", "bom*.csv", "*.pos"]
ROOT_ALLOW = ["README*", "LICENSE*", "SPEC.md", "DECISIONS.md", "CHANGELOG*", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
              ".gitignore", ".gitattributes", "agentic-pcb.yaml", ".agentic-pcb", ".claude", ".codex", ".gemini",
              ".cursor", ".mcp.json", "pyproject.toml", "hardware", "docs", "sim", "firmware", "mechanical",
              "enclosure", "jlcpcb", "production", "reviews", "build", "bringup", "scripts", "test", "tests",
              "fab", "pcbway", "aisler", "eurocircuits"]                 # order packages of other houses (fab.py)
GENERATOR_RE = re.compile(r"generated (from|by)|source of this schematic|edit (it )?there|do not edit", re.I)
OFFICIAL_URI = re.compile(r"^\$\{KICAD\d*_(SYMBOL|FOOTPRINT|3DMODEL)_DIR\}/")


def project_files(root: Path, skip_dirs: set[str]) -> list[str]:
    """Files that belong to the project: git's view (tracked + untracked, not ignored) when available."""
    if (root / ".git").exists():
        code, out = run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"], timeout=120)
        if code == 0:
            return [l for l in out.splitlines() if l and l.split("/")[0] not in skip_dirs]
    files = []
    for d, dirs, fs in os.walk(root):
        rel = os.path.relpath(d, root)
        dirs[:] = [x for x in dirs if x not in skip_dirs and x not in (".git", ".venv", "node_modules")]
        files += [os.path.normpath(os.path.join(rel, f)) for f in fs]
    return files


def official_footprint_lib(nick: str) -> bool:
    """Is `nick` one of KiCad's installed footprint libraries? (KICADn_FOOTPRINT_DIR or the usual paths)"""
    dirs = [v for k, v in os.environ.items() if re.fullmatch(r"KICAD\d*_FOOTPRINT_DIR", k)]
    dirs += ["/usr/share/kicad/footprints", "/usr/local/share/kicad/footprints",
             "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"]
    return any((Path(d) / f"{nick}.pretty").is_dir() for d in dirs)


def lib_table(path: Path) -> list[tuple[str, str]]:
    if not path.is_file():
        return []
    t = sexpr.parse_file(path)
    return [(sexpr.value(l, "name", ""), sexpr.value(l, "uri", "")) for l in sexpr.children(t, "lib")]


def norm_field(n: str) -> str:
    return re.sub(r"[^a-z0-9]", "", n.lower())


@register("project_hygiene")
def project_hygiene(ctx, required: list | None = None, source_dirs: list | None = None, build_dir: str = "build",
                    bom_fields: list | None = None, root_allow: list | None = None, skip_dirs: list | None = None,
                    severity: dict | None = None, schematic: str = "{schematic}"):
    sev = {"required": "fail", "backup_files": "fail", "generated_in_sources": "fail", "stray_root": "warn",
           "library_paths": "fail", "symbol_sources": "warn", "bom_fields": "fail", "field_names": "warn",
           "footprints": "fail", "generator_declared": "warn", **(severity or {})}
    rep: dict = {}
    skip = set(skip_dirs or []) | {build_dir, ".venv", ".git"}
    files = project_files(ctx.root, skip)

    def gate(rule: str, cond: bool, name: str, items: list):
        rep[rule] = items
        detail = "; ".join(map(str, items[:12])) + (f" … ({len(items)} in total)" if len(items) > 12 else "")
        if cond or sev.get(rule) == "fail":
            ctx.check(cond, f"hygiene: {name}", detail)
        else:
            ctx.warn(f"hygiene: {name}", detail)

    req = [ctx.fmt(r) for r in (required or [])]
    gate("required", all(ctx.path(r).exists() for r in req), "required project files present",
         [r for r in req if not ctx.path(r).exists()])
    bad = [f for f in files if any(fnmatch.fnmatch(Path(f).name, p) or fnmatch.fnmatch(f, "*/" + p) or
                                   fnmatch.fnmatch(f, p) for p in BACKUP)]
    gate("backup_files", not bad, "no editor, backup or cache files in the project", bad)
    srcs = [ctx.fmt(s).rstrip("/") for s in (source_dirs or [])]
    lib_assets = (".3dshapes", ".pretty", ".kicad_symdir")     # 3D models and footprints of a library are sources
    gen = [f for f in files if any(f.startswith(s + "/") for s in srcs)
           and not any(part.endswith(lib_assets) for part in Path(f).parts[:-1])
           and any(fnmatch.fnmatch(Path(f).name, p) for p in GENERATED)]
    gate("generated_in_sources", not gen, f"generated files only in {build_dir}/, not in source folders", gen)
    allow = root_allow or ROOT_ALLOW
    tops = sorted({f.split("/")[0] for f in files})
    stray = [t for t in tops if not any(fnmatch.fnmatch(t, p) for p in allow)]
    gate("stray_root", not stray, "no stray files or folders in the project root", stray)

    # libraries
    sch_path = ctx.path(schematic)
    hw = sch_path.parent
    tables = lib_table(hw / "sym-lib-table") + lib_table(hw / "fp-lib-table")
    badlib = [f"{n}: {u}" for n, u in tables if not (u.startswith("${KIPRJMOD}") or OFFICIAL_URI.match(u))]
    missing = [f"{n}: {u}" for n, u in tables if u.startswith("${KIPRJMOD}")
               and not (hw / u.replace("${KIPRJMOD}/", "")).exists()]
    gate("library_paths", not badlib and not missing, "library tables use project-relative or official paths",
         badlib + [f"missing {m}" for m in missing])
    if not sch_path.is_file():
        ctx.out("hygiene", "report.json").write_text(json.dumps(rep, indent=1) + "\n")
        return
    sch = ksch.load(sch_path)
    sym_nicks = {n: u for n, u in lib_table(hw / "sym-lib-table")}
    fp_nicks = {n for n, _ in lib_table(hw / "fp-lib-table")}
    real = [s for s in sch.symbols() if not s.is_virtual]
    src = Counter()
    unknown = []
    for s in sch.symbols():
        nick = s.lib_id.split(":")[0]
        uri = sym_nicks.get(nick, "")
        if uri.startswith("${KIPRJMOD}"):
            src["project"] += 1
        elif OFFICIAL_URI.match(uri) or (not uri and nick):
            src["official"] += 1
        else:
            src["other"] += 1
            unknown.append(s.lib_id)
    rep["symbol_sources"] = dict(src)
    gate("symbol_sources", not unknown, "every symbol comes from an official or the project library",
         sorted(set(unknown)))

    # BOM fields
    in_bom = [s for s in real if s.in_bom and not s.dnp]
    missing_f = defaultdict(list)
    for f in bom_fields or []:
        alts = [norm_field(a) for a in (f if isinstance(f, list) else [f])]
        for s in in_bom:
            if not any(norm_field(k) in alts and v.value.strip() for k, v in s.fields.items()):
                missing_f[alts[0]].append(s.ref)
    gate("bom_fields", not missing_f, "BOM fields complete on every fitted part",
         [f"{k}: {', '.join(sorted(v)[:8])}{' …' if len(v) > 8 else ''}" for k, v in missing_f.items()])
    spell = defaultdict(set)
    for s in real:
        for k in s.fields:
            spell[norm_field(k)].add(k)
    variants = [" / ".join(sorted(v)) for v in spell.values() if len(v) > 1]
    gate("field_names", not variants, "field names spelled consistently", variants)
    nofp, badnick = [], []
    for s in real:
        if not s.on_board:
            continue
        fp = s.fields["Footprint"].value.strip() if "Footprint" in s.fields else ""
        if not fp:
            nofp.append(s.ref)
        elif fp.split(":")[0] not in fp_nicks and not official_footprint_lib(fp.split(":")[0]):
            badnick.append(s.ref)
    gate("footprints", not nofp and not badnick, "every board part has a footprint from a known library",
         [f"no footprint: {r}" for r in nofp] + [f"unknown library: {r}" for r in badnick])
    decl = []
    for sh in sch.sheets:
        txt = [t.text for t in sh.texts] + list(sh.title_block.values())
        decl += [f"{sh.name}: '{t.strip()[:80]}'" for t in txt if GENERATOR_RE.search(t)]
    gate("generator_declared", not decl,
         "the KiCad files are the source (no note sends editors to a generator script)", decl)
    out = ctx.out("hygiene", "report.json")
    out.write_text(json.dumps(rep, indent=1) + "\n")
    md = ["# Project hygiene report", ""]
    for k, v in rep.items():
        md.append(f"## {k}\n")
        md += [f"- {x}" for x in (v if isinstance(v, list) else [f"{a}: {b}" for a, b in v.items()])] or ["- ok"]
        md.append("")
    ctx.out("hygiene", "report.md").write_text("\n".join(md))
