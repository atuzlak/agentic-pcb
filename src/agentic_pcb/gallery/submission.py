"""Boards from other people: a submission folder, made by ``gallery export``, checked by ``gallery check``.

A submission is one folder ``submissions/<slug>/`` of the gallery repository, sent as a pull request. Nothing is
ever uploaded by a command here: the submitter copies the folder into a clone of the gallery repository and
opens the pull request.

::

    submission.yaml   who submits it (a name or a GitHub handle, optional homepage), the licence (required),
                      where the KiCad files are, and what the submitter states about the power (optional)
    entry.json        the page's data from the run's records (status, models, cost, time, attempts): reported
    img/              the board render (top side, cut out) and the schematic pages (SVG)
    docs/             SPEC.md, DECISIONS.md and the reviews, as Markdown
    kicad/            the KiCad project files that the check needs: project, every sheet, board, rules, tables
    <slug>.zip        the download of the board (``bundle``: every file checked for private data)

``check`` validates the schema, the licence, privacy (the rules of the site build: no e-mail addresses, keys,
home folder paths, account or session ids), the kinds and sizes of the files, and re-runs ERC and DRC (with
schematic parity) on the KiCad files. The site marks those results and the board facts (computed from the
same files) as verified, and the run figures as reported by the submitter.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import yaml

from .. import __version__
from . import boardfacts, bundle, costs, media
from .entry import (CATEGORIES, DOC_MAX_BYTES, OVERRIDE_KEYS, EntryError, _load_project, expand, slugify,
                    snapshot_declared, snapshot_run)

SCHEMA = 1
VERIFY = 2                    # raise when the re-check changes: a kept result is not used then
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
HANDLE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")            # a GitHub user name
FILE_MAX_MB = 25              # GitHub warns at 50 MB and refuses 100 MB
TOTAL_MAX_MB = 60             # one submission folder
MAX_FILES = 1500
IMG_MAX_MB = 3
IMAGE_EXT = {".webp", ".png", ".jpg", ".svg"}
IMAGE_KINDS = ("render_top", "cover", "schematic")                   # what the site shows
KICAD_EXT = (".kicad_pro", ".kicad_sch", ".kicad_pcb", ".kicad_dru", ".kicad_sym", ".kicad_mod", ".kicad_wks")
KICAD_NAMES = ("sym-lib-table", "fp-lib-table")
REPORTED = ("status", "phases", "method", "numbers", "cost_card", "workflow", "spec", "run", "facts")
# rules that KiCad 10 switches off in a new project (seen in the reports of a project that changes none): only
# rules a project switches off beyond these are named
DEFAULT_IGNORED = {"erc": {"single_global_label", "four_way_junction", "simulation_model_issue", "footprint_filter"},
                   "drc": {"missing_courtyard", "track_not_centered_on_via", "tuning_profile_track_geometries",
                           "footprint_filters_mismatch", "footprint_type_mismatch"}}
_SVG_BAD = re.compile(r"<script|<foreignObject|<iframe|<embed|<object|<!ENTITY|\son\w+\s*=|javascript:|"
                      r"(?:xlink:)?href\s*=\s*[\"'](?!#)", re.I)


class SubmissionError(ValueError):
    pass


# ------------------------------------------------------------------ small helpers

def today() -> str:
    return dt.date.today().isoformat()


def _sha(files: list[Path], root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _is_url(s) -> bool:
    return isinstance(s, str) and re.match(r"https?://[^\s\"'<>@]+$", s) is not None and len(s) <= 300


def kicad_version() -> str | None:
    from ..kicad import cli as kcli
    if not shutil.which("kicad-cli"):
        return None
    code, out = kcli.version()
    m = re.search(r"\d+\.\d+(?:\.\d+)?", out or "")
    return m.group(0) if code == 0 and m else None


def submitter_text(s: dict) -> str:
    return str(s.get("name") or (f"@{s['github']}" if s.get("github") else ""))


def submitter_url(s: dict) -> str | None:
    return s.get("homepage") or (f"https://github.com/{s['github']}" if s.get("github") else None)


# ------------------------------------------------------------------ validation of the two data files

def _type_name(t) -> str:
    names = {str: "text", int: "a whole number", float: "a number", bool: "true or false", list: "a list",
             dict: "a mapping", type(None): "empty"}
    return " or ".join(names.get(x, x.__name__) for x in (t if isinstance(t, tuple) else (t,)))


NUM = (int, float)
OPT_NUM = (int, float, type(None))
OPT_STR = (str, type(None))
# path -> (types, required). A path ``a.b`` is looked up in a mapping; ``a[]`` is every item of a list.
ENTRY_SPEC = {
    "schema": (int, True), "slug": (str, True), "title": (str, True), "description": (str, True),
    "category": (str, True), "license": (OPT_STR, False), "generated": (OPT_STR, False),
    "workflow": (dict, True), "workflow.kind": (str, True), "workflow.label": (str, True),
    "workflow.version": (OPT_STR, False), "workflow.note": (OPT_STR, False),
    "status": (dict, True), "status.stage": (str, True), "status.phases_done": (int, True),
    "status.phases_total": (int, True), "status.complete": (bool, True), "status.run": (str, True),
    "status.ladder": ((dict, type(None)), False), "status.ladder.steps": (list, False),
    "status.ladder.steps[].name": (str, True), "status.ladder.steps[].reached": (bool, True),
    "phases": (list, True), "phases[]": (dict, True), "phases[].name": (str, True), "phases[].status": (str, True),
    "phases[].history": (list, True), "phases[].attempts": ((int, type(None)), False),
    "phases[].history[].result": (str, True),
    "method": (dict, True), "method.models": (list, False), "method.models[]": (str, True),
    "method.human_inputs": ((dict, type(None)), False),
    "numbers": (dict, True),
    "numbers.api_cost": ((dict, type(None)), False), "numbers.api_cost.usd": (OPT_NUM, False),
    "numbers.api_cost.billed": (bool, False), "numbers.api_cost.approx": (bool, False),
    "numbers.time": ((dict, type(None)), False), "numbers.time.active_s": (OPT_NUM, False),
    "numbers.time.wall_s": (OPT_NUM, False), "numbers.time.wall_text": (OPT_STR, False),
    "numbers.sessions": ((dict, type(None)), False),
    "numbers.manufacturing": ((dict, type(None)), False), "numbers.manufacturing.per_unit": (OPT_NUM, False),
    "numbers.manufacturing.total": (OPT_NUM, False), "numbers.manufacturing.currency": (OPT_STR, False),
    "numbers.manufacturing.invoice": ((dict, type(None)), False),
    "numbers.manufacturing.invoice.total": (NUM, True), "numbers.manufacturing.invoice.currency": (str, True),
    "spec": ((dict, type(None)), False), "spec.variant": (OPT_STR, False),
    "board": ((dict, type(None)), False), "board.image_mm": (list, False), "board.image_mm[]": (NUM, True),
    "images": (list, True), "images[]": (dict, True), "images[].file": (str, True), "images[].kind": (str, True),
    "images[].width": ((int, type(None)), False), "images[].height": ((int, type(None)), False),
    "docs": (list, True), "docs[]": (dict, True), "docs[].file": (str, True), "docs[].kind": (str, True),
    "docs[].title": (str, True),
    "links": (list, True), "links[]": (dict, True), "links[].label": (str, True), "links[].url": (str, True),
    "facts": (list, False), "facts[]": (dict, True),
}
SUBMISSION_SPEC = {
    "schema": (int, True), "submitter": (dict, True), "submitter.name": (OPT_STR, False),
    "submitter.github": (OPT_STR, False), "submitter.homepage": (OPT_STR, False),
    "license": (str, True), "kicad": (dict, True), "kicad.schematic": (str, True), "kicad.pcb": (OPT_STR, False),
    "kicad.project": (OPT_STR, False), "power": ((dict, type(None)), False),
    "power.input": ((str, int, float), False), "power.output": ((str, int, float), False),
    "power.current": ((str, int, float), False),
}


def validate(data, spec: dict, where: str) -> list[str]:
    """Problems of ``data`` against a spec of paths -> (types, required); bool is no number here."""
    out = []

    def values(obj, parts: list[str], at: str):
        if not parts:
            yield at, obj, True
            return
        part = parts[0]
        many = part.endswith("[]")
        key = part[:-2] if many else part
        if not isinstance(obj, dict) or key not in obj:
            yield at + ("." if at else "") + key, None, False
            return
        val = obj[key]
        here = at + ("." if at else "") + key
        if many:
            for i, item in enumerate(val if isinstance(val, list) else []):
                yield from values(item, parts[1:], f"{here}[{i}]") if parts[1:] else [(f"{here}[{i}]", item, True)]
        else:
            yield from values(val, parts[1:], here)

    for path, (types, required) in spec.items():
        parts = path.split(".")
        parent_ok = True
        if len(parts) > 1:                          # only checked where its parent exists and is not empty
            parent = ".".join(parts[:-1])
            parent_ok = any(v is not None and ok for _, v, ok in values(data, parent.split("."), ""))
        if not parent_ok:
            continue
        for at, val, present in values(data, parts, ""):
            if not present:
                if required:
                    out.append(f"{where}: `{at}` is missing")
                continue
            ok = isinstance(val, types) and not (isinstance(val, bool) and bool not in
                                                (types if isinstance(types, tuple) else (types,)))
            if not ok:
                out.append(f"{where}: `{at}` must be {_type_name(types)}")
    return out


def check_entry(entry: dict, folder: Path) -> list[str]:
    out = validate(entry, ENTRY_SPEC, "entry.json")
    if out:
        return out
    slug = folder.name
    if entry["schema"] != 1:
        out.append(f"entry.json: schema {entry['schema']} is not known (1)")
    if entry["slug"] != slug:
        out.append(f"entry.json: slug `{entry['slug']}` differs from the folder name `{slug}`")
    if not 0 < len(entry["title"].strip()) <= 120:
        out.append("entry.json: the title must have 1 to 120 characters")
    if len(entry["description"]) > 400:
        out.append("entry.json: the description has more than 400 characters")
    if entry["category"] not in CATEGORIES:
        out.append(f"entry.json: category `{entry['category']}` is not one of: {', '.join(CATEGORIES)}")
    for i, img in enumerate(entry["images"]):
        if not re.fullmatch(r"img/[\w.\-]+", img["file"]) or Path(img["file"]).suffix.lower() not in IMAGE_EXT:
            out.append(f"entry.json: images[{i}] `{img['file']}` must be a picture in img/")
        elif img["kind"] not in IMAGE_KINDS:
            out.append(f"entry.json: images[{i}] has the kind `{img['kind']}`; the site shows only "
                       f"{', '.join(IMAGE_KINDS)}")
        elif not (folder / img["file"]).is_file():
            out.append(f"entry.json: images[{i}] `{img['file']}` is not in the folder")
    for i, d in enumerate(entry["docs"]):
        if not re.fullmatch(r"docs/[\w.\-]+\.md", d["file"]):
            out.append(f"entry.json: docs[{i}] `{d['file']}` must be a Markdown file in docs/")
        elif not (folder / d["file"]).is_file():
            out.append(f"entry.json: docs[{i}] `{d['file']}` is not in the folder")
    for i, l in enumerate(entry["links"]):
        if not _is_url(l["url"]):
            out.append(f"entry.json: links[{i}] must be an http(s) address")
    listed = {i["file"] for i in entry["images"]} | {d["file"] for d in entry["docs"]}
    for sub in ("img", "docs"):
        for f in sorted((folder / sub).rglob("*")) if (folder / sub).is_dir() else []:
            if f.is_file() and not f.is_symlink() and not f.name.startswith(".") \
                    and f.relative_to(folder).as_posix() not in listed:              # (those are reported already)
                out.append(f"{f.relative_to(folder).as_posix()}: in the folder but not named in entry.json")
    return out


def check_submission(sub: dict, folder: Path) -> list[str]:
    out = validate(sub, SUBMISSION_SPEC, "submission.yaml")
    if out:
        return out
    if sub["schema"] != 1:
        out.append(f"submission.yaml: schema {sub['schema']} is not known (1)")
    s = sub["submitter"]
    if not (s.get("name") or s.get("github")):
        out.append("submission.yaml: `submitter` needs a `name` or a `github` handle")
    if s.get("name") and (len(s["name"]) > 80 or "@" in s["name"] or "://" in s["name"]):
        out.append("submission.yaml: `submitter.name` is a name of at most 80 characters, without @ or address")
    if s.get("github") and not HANDLE.match(s["github"]):
        out.append("submission.yaml: `submitter.github` is not a GitHub user name")
    if s.get("homepage") and not _is_url(s["homepage"]):
        out.append("submission.yaml: `submitter.homepage` must be an http(s) address")
    extra = set(s) - {"name", "github", "homepage"}
    if extra:
        out.append(f"submission.yaml: `submitter` may hold only name, github and homepage (not {', '.join(sorted(extra))})")
    lic = " ".join(sub["license"].split())
    if not lic or lic.lower() in ("none", "unknown", "not stated", "not stated yet", "tbd", "-") or len(lic) > 300:
        out.append("submission.yaml: `license` is required: the licence of everything in this folder "
                   "(e.g. CERN-OHL-S-2.0, or one per kind of file)")
    k = sub["kicad"]
    for key in ("project", "schematic", "pcb"):
        rel = k.get(key)
        if not rel:
            continue
        ext = {"project": ".kicad_pro", "schematic": ".kicad_sch", "pcb": ".kicad_pcb"}[key]
        if not re.fullmatch(r"kicad/[\w.\-/]+", rel) or ".." in rel or not rel.endswith(ext):
            out.append(f"submission.yaml: `kicad.{key}` must be a {ext} file in kicad/")
        elif not (folder / rel).is_file():
            out.append(f"submission.yaml: `kicad.{key}` {rel} is not in the folder")
    return out


# ------------------------------------------------------------------ the check

def _files(folder: Path):
    for base, dirs, names in os.walk(folder, followlinks=False):
        b = Path(base)
        for d in sorted(dirs):
            if (b / d).is_symlink():
                yield b / d
        dirs[:] = sorted(d for d in dirs if not (b / d).is_symlink())
        for n in sorted(names):
            yield b / n


def _layout(folder: Path, slug: str) -> tuple[list[str], list[Path], int]:
    """Problems of the folder's files (names, kinds, sizes, links) -> (problems, files, bytes)."""
    out, files, total = [], [], 0
    top = {"submission.yaml", "entry.json", "img", "docs", "kicad", f"{slug}.zip"}
    for f in _files(folder):
        rel = f.relative_to(folder).as_posix()
        first_part = rel.split("/", 1)[0]
        if f.is_symlink():
            out.append(f"{rel}: a link (not allowed)")
            continue
        if any(p.startswith(".") for p in rel.split("/")):
            out.append(f"{rel}: a hidden file (not allowed)")
            continue
        if first_part not in top or (first_part in ("img", "docs", "kicad") and "/" not in rel):
            out.append(f"{rel}: not part of a submission (allowed: {', '.join(sorted(top))})")
            continue
        size = f.stat().st_size
        total += size
        files.append(f)
        name, ext = f.name, f.suffix.lower()
        if size > FILE_MAX_MB * 1e6:
            out.append(f"{rel}: {size / 1e6:.1f} MB, larger than {FILE_MAX_MB} MB")
        if first_part == "img":
            if ext not in IMAGE_EXT or "/" in rel[4:]:
                out.append(f"{rel}: img/ holds only pictures (.webp, .png, .jpg, .svg), no folders")
            elif size > IMG_MAX_MB * 1e6:
                out.append(f"{rel}: a picture larger than {IMG_MAX_MB} MB")
        elif first_part == "docs":
            if ext != ".md" or "/" in rel[5:]:
                out.append(f"{rel}: docs/ holds only Markdown files (.md), no folders")
            elif size > DOC_MAX_BYTES * 1.05:
                out.append(f"{rel}: a document larger than {DOC_MAX_BYTES // 1000} kB")
        elif first_part == "kicad":
            if not (name.endswith(KICAD_EXT) or name in KICAD_NAMES):
                out.append(f"{rel}: kicad/ holds only KiCad files ({', '.join(KICAD_EXT)}, sym-lib-table, "
                           "fp-lib-table)")
    if len(files) > MAX_FILES:
        out.append(f"{len(files)} files, more than {MAX_FILES}")
    if total > TOTAL_MAX_MB * 1e6:
        out.append(f"{total / 1e6:.1f} MB in all, more than {TOTAL_MAX_MB} MB")
    return out, files, total


def _picture(f: Path, rel: str) -> list[str]:
    data = f.read_bytes()
    ext = f.suffix.lower()
    if ext == ".svg":
        text = bundle.as_text(data)
        if text is None:
            return [f"{rel}: not a text SVG file"]
        bad = _SVG_BAD.search(text)
        return [f"{rel}: the SVG holds scripts, event handlers or links to elsewhere ({bad.group(0).strip()[:20]})"] \
            if bad else []
    magic = {".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".webp": (b"RIFF",)}[ext]
    if not data.startswith(magic) or (ext == ".webp" and data[8:12] != b"WEBP"):
        return [f"{rel}: not a {ext[1:].upper()} picture"]
    if media.has_exif(data):
        return [f"{rel}: the picture carries EXIF metadata (where and when it was taken); save it without"]
    return []


def _report(path: Path, kind: str) -> dict:
    """Counts of a KiCad ERC or DRC report. ERC is read at the severity error. DRC is run at every severity:
    errors and unconnected items that are errors fail, and so does every difference between board and schematic
    whatever its severity (as agentic-pcb's own gate ``schematic_parity``); warnings are only counted."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if kind == "erc":
        items = [v for s in data.get("sheets") or [] for v in s.get("violations") or []]
        fail = {"errors": [v for v in items if v.get("severity", "error") == "error"]}
        warn = [v for v in items if v.get("severity", "error") != "error"]
    else:
        items = (data.get("violations") or []) + (data.get("unconnected_items") or [])
        fail = {"errors": [v for v in data.get("violations") or [] if v.get("severity") == "error"],
                "unconnected": [v for v in data.get("unconnected_items") or [] if v.get("severity") == "error"],
                "parity": data.get("schematic_parity") or []}
        warn = [v for v in items if v.get("severity") != "error"]
    count = lambda vs: {t: sum(1 for v in vs if str(v.get("type", "?")) == t)  # noqa: E731
                        for t in sorted({str(v.get("type", "?")) for v in vs})}
    ignored = sorted({str(i.get("key")) for i in data.get("ignored_checks") or [] if i.get("key")})
    return {**{k: len(v) for k, v in fail.items()}, "by_type": count([v for vs in fail.values() for v in vs]),
            "warnings": len(warn), "warnings_by_type": count(warn), "ignored_checks": ignored,
            "ignored_beyond_defaults": [k for k in ignored if k not in DEFAULT_IGNORED[kind]],
            "kicad": data.get("kicad_version")}


def recheck(folder: Path, sub: dict, version: str) -> dict:
    """ERC (errors) and DRC (every severity, with schematic parity, zones refilled in memory) on a copy of the
    KiCad files."""
    from ..kicad import cli as kcli
    k = sub["kicad"]
    out = {"kicad": version, "date": today(), "tool": f"agentic-pcb {__version__} gallery check"}
    failed = lambda r: sum(r.get(x, 0) for x in ("errors", "unconnected", "parity"))  # noqa: E731
    with tempfile.TemporaryDirectory(prefix="apcb-check-") as t:
        work = Path(t) / "kicad"
        shutil.copytree(folder / "kicad", work)
        sch = work / Path(k["schematic"]).relative_to("kicad")
        code, text = kcli.erc(sch, Path(t) / "erc.json")
        rep = _report(Path(t) / "erc.json", "erc")
        out["erc"] = {"ran": True, "ok": not failed(rep), **rep} if rep else \
            {"ran": False, "ok": False, "error": (text.strip().splitlines() or [""])[-1][:200]}
        if k.get("pcb"):
            pcb = work / Path(k["pcb"]).relative_to("kicad")
            code, text = kcli.drc(pcb, Path(t) / "drc.json", parity=True, refill=True, severity="all")
            rep = _report(Path(t) / "drc.json", "drc")
            out["drc"] = {"ran": True, "ok": not failed(rep), "parity_checked": True, **rep} if rep else \
                {"ran": False, "ok": False, "error": (text.strip().splitlines() or [""])[-1][:200]}
        else:
            out["drc"] = None
    return out


def check(folder: str | Path, kicad: bool | str = "auto", cache: Path | None = None) -> dict:
    """Check one submission folder -> {"ok", "slug", "problems", "notes", "verify", "facts", "files", "bytes",
    "submission"}. ``kicad``: True needs kicad-cli (as in CI), "auto" uses it if it is installed, False skips the
    re-check. ``cache``: a folder where the result of ERC and DRC is kept for the same files and KiCad version."""
    folder = Path(folder)
    res = {"ok": False, "slug": folder.name, "problems": [], "notes": [], "verify": None, "facts": None,
           "files": 0, "bytes": 0, "submission": None}
    p = res["problems"]
    if not folder.is_dir():
        p.append(f"{folder}: not a folder")
        return res
    slug = folder.name
    if not SLUG.match(slug):
        p.append(f"folder name `{slug}`: use lower-case letters, digits and dashes (it is the address of the page)")
    layout, files, total = _layout(folder, slug)
    p += layout
    res["files"], res["bytes"] = len(files), total
    # privacy: every file, an archive file by file (the rules of the site build)
    for f in files:
        rel = f.relative_to(folder).as_posix()
        if f.stat().st_size > FILE_MAX_MB * 1e6:
            continue
        data = f.read_bytes()
        for why in bundle.check(data):
            p.append(f"{rel}: private data: {why}" if not why.startswith("an archive") else f"{rel}: {why}")
        if rel.startswith("img/") and f.suffix.lower() in IMAGE_EXT:
            p += _picture(f, rel)
    # the two data files
    sub = entry = None
    try:
        sub = yaml.safe_load((folder / "submission.yaml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        p.append("submission.yaml is missing (made by `agentic-pcb gallery export`)")
    except (OSError, yaml.YAMLError) as ex:
        p.append(f"submission.yaml cannot be read: {str(ex).splitlines()[0][:160]}")
    try:
        entry = json.loads((folder / "entry.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        p.append("entry.json is missing (made by `agentic-pcb gallery export`)")
    except (OSError, ValueError) as ex:
        p.append(f"entry.json cannot be read: {str(ex)[:160]}")
    if sub is not None:
        if isinstance(sub, dict):
            p += check_submission(sub, folder)
        else:
            p.append("submission.yaml: expected a mapping")
    if entry is not None:
        if isinstance(entry, dict):
            p += check_entry(entry, folder)
        else:
            p.append("entry.json: expected a mapping")
    zipf = folder / f"{slug}.zip"
    if not zipf.is_file():
        res["notes"].append(f"no {slug}.zip: the page has no download")
    ok_sub = isinstance(sub, dict) and not check_submission(sub, folder)
    res["submission"] = sub if ok_sub else None
    # the KiCad files: ERC and DRC again, and the facts of the board
    if ok_sub:
        k = sub["kicad"]
        pcb = folder / k["pcb"] if k.get("pcb") else None
        try:
            res["facts"] = boardfacts.compute(pcb, folder / k["schematic"], stated=sub.get("power"))
        except (OSError, ValueError, IndexError) as ex:
            p.append(f"the board facts could not be read from the KiCad files: {ex}")
        if not pcb:
            res["notes"].append("no board file (kicad.pcb): a design without a layout yet")
        version = kicad_version() if kicad else None
        if kicad is True and version is None:
            p.append("kicad-cli is not installed: ERC and DRC cannot be re-checked")
        elif version is None:
            res["notes"].append("ERC and DRC not re-checked: kicad-cli is not installed" if kicad else
                                "ERC and DRC not re-checked (switched off)")
        elif not layout:
            kfiles = [f for f in files if f.relative_to(folder).parts[0] == "kicad"]
            key = {"sha": _sha(kfiles, folder), "kicad": version, "agentic_pcb": __version__, "method": VERIFY}
            cached = None
            if cache is not None:
                try:
                    c = json.loads((Path(cache) / "verify.json").read_text(encoding="utf-8"))
                    cached = c["result"] if c.get("key") == key else None
                except (OSError, ValueError, KeyError):
                    cached = None
            res["verify"] = cached or recheck(folder, sub, version)
            if cache is not None and not cached:
                Path(cache).mkdir(parents=True, exist_ok=True)
                (Path(cache) / "verify.json").write_text(json.dumps({"key": key, "result": res["verify"]}, indent=1))
            for what, label in (("erc", "ERC"), ("drc", "DRC with schematic parity")):
                r = res["verify"].get(what)
                if r is None:
                    continue
                if not r.get("ran"):
                    p.append(f"{label} did not run: {r.get('error') or 'no report'}")
                elif not r.get("ok"):
                    n = sum(r.get(x, 0) for x in ("errors", "unconnected", "parity"))
                    types = ", ".join(f"{t} ×{c}" for t, c in sorted(r["by_type"].items(), key=lambda x: -x[1])[:6])
                    p.append(f"{label}: {n} error{'s' if n != 1 else ''} ({types})")
                if r.get("ignored_beyond_defaults"):
                    res["notes"].append(f"{label}: the project switches off {', '.join(r['ignored_beyond_defaults'])}")
    res["ok"] = not p
    return res


def report(res: dict) -> list[str]:
    """The lines that ``gallery check`` prints for one folder."""
    sub = res.get("submission") or {}
    lines = [f"{res['slug']}: {'OK' if res['ok'] else 'NOT ACCEPTED'}",
             f"  files: {res['files']}, {res['bytes'] / 1e6:.2f} MB (limits: {FILE_MAX_MB} MB a file, "
             f"{TOTAL_MAX_MB} MB in all)"]
    if sub:
        s = sub["submitter"]
        lines.append(f"  submitted by: {submitter_text(s)}" + (f" ({submitter_url(s)})" if submitter_url(s) else ""))
        lines.append(f"  licence: {' '.join(sub['license'].split())}")
    v = res.get("verify")
    if v:
        for what, label in (("erc", "ERC"), ("drc", "DRC with schematic parity")):
            r = v.get(what)
            if r is None:
                lines.append(f"  {label}: no board file")
            elif r.get("ran"):
                n = sum(r.get(x, 0) for x in ("errors", "unconnected", "parity"))
                w = f", {r['warnings']} warning{'s' if r['warnings'] != 1 else ''}" if r.get("warnings") else ""
                lines.append(f"  {label}: {'no errors' if not n else f'{n} errors'}{w} (re-checked with KiCad "
                             f"{v['kicad']})")
    for k, t in ((res.get("facts") or {}).get("text") or {}).items():
        lines.append(f"  {k}: {t}")
    lines += [f"  note: {n}" for n in res["notes"]]
    lines += [f"  PROBLEM: {x}" for x in res["problems"]]
    return lines


# ------------------------------------------------------------------ what the site makes of a submission

def load(folder: Path, res: dict) -> dict:
    """The entry of a checked submission for the site: the reported data of entry.json, with what the check
    verified (ERC, DRC, the board facts) and what the submitter states (name, licence, power) put in."""
    entry = json.loads((folder / "entry.json").read_text(encoding="utf-8"))
    sub = res["submission"]
    s = {k: str(v) for k, v in sub["submitter"].items() if k in ("name", "github", "homepage") and v}
    entry.update({"slug": folder.name, "license": " ".join(sub["license"].split()), "publish": True,
                  "submission": {"submitter": s, "schema": sub["schema"]},
                  "board_facts": res.get("facts"),
                  "verified": res.get("verify") or {"kicad": None, "note": "not re-checked: KiCad was not "
                                                                            "available when this page was made"},
                  "reported": [k for k in REPORTED if k in entry]})
    entry.pop("download", None)
    entry["images"] = [i for i in entry.get("images") or [] if i.get("kind") in IMAGE_KINDS]
    entry["links"] = [l for l in entry.get("links") or [] if _is_url(l.get("url"))]
    entry["cost_card"] = costs.cost_card(entry)
    return entry


# ------------------------------------------------------------------ export

def _lib_files(folder: Path) -> list[Path]:
    """Project libraries that the library tables of a KiCad project name with ${KIPRJMOD} (symbols and
    footprints; 3D models are left out: the check does not need them, and the board's archive has them)."""
    out = []
    for table in KICAD_NAMES:
        try:
            text = (folder / table).read_text(encoding="utf-8")
        except OSError:
            continue
        for uri in re.findall(r'\(uri\s+"?\$\{KIPRJMOD\}/([^")]+)"?\)', text):
            p = folder / uri
            if p.is_file() and p.name.endswith(".kicad_sym"):
                out.append(p)
            elif p.is_dir():
                out += sorted(x for x in p.glob("*.kicad_mod") if x.is_file())
    return out


def kicad_files(pcb: Path | None, sch: Path | None, pro: Path | None) -> tuple[Path, list[Path]]:
    """(the KiCad project folder, the files of the project that the check needs)."""
    folder = (pcb or sch).parent.resolve()
    files = []
    for f in [pro, pcb] + (boardfacts._sheet_files(sch.resolve()) if sch else []):
        if f is not None and Path(f).is_file():
            files.append(Path(f).resolve())
    stem = (pcb or sch).stem
    for f in [folder / f"{stem}.kicad_dru"] + [folder / n for n in KICAD_NAMES]:
        if f.is_file():
            files.append(f.resolve())
    files += [f.resolve() for f in _lib_files(folder)]
    seen, out = set(), []
    for f in files:
        if f in seen:
            continue
        seen.add(f)
        if not f.is_relative_to(folder):
            raise SubmissionError(f"{f.name}: a KiCad file outside the project folder {folder.name}/")
        out.append(f)
    return folder, out


def _what(root: Path | None, spec: dict | None, base: Path | None):
    """(slug, kind, root, the spec of the registry or {}) of what is exported."""
    if spec:
        slug = slugify(spec.get("slug") or Path(str(spec.get("project") or "board")).name)
        kind = spec.get("kind") or "run"
        root = expand(spec["project"], base).resolve() if spec.get("project") else None
        return slug, kind, root, spec
    root = Path(root).resolve()
    if not (root / "agentic-pcb.yaml").is_file():
        raise SubmissionError(f"{root.name}: no agentic-pcb.yaml (not an agentic-pcb project); a design of another "
                              "kind is exported from a registry entry (--registry, --slug)")
    raw = yaml.safe_load((root / "agentic-pcb.yaml").read_text(encoding="utf-8")) or {}
    block = raw.get("gallery") if isinstance(raw.get("gallery"), dict) else {}
    return slugify(block.get("slug") or root.name), "run", root, {}


def _kicad_paths(kind: str, root: Path | None, spec: dict, base: Path | None):
    if kind == "run":
        project = _load_project(root / "agentic-pcb.yaml")
        paths = (project.paths if project else None) or {}
        if not paths:
            raw = yaml.safe_load((root / "agentic-pcb.yaml").read_text(encoding="utf-8")) or {}
            paths = raw.get("paths") or {}
        src = root
    else:
        src = expand(spec["images_from"], base).resolve() if spec.get("images_from") else root
        paths = spec.get("paths") or {}
    if src is None:
        return None, None, None
    pcb = src / str(paths["pcb"]) if paths.get("pcb") else src / "hardware/board.kicad_pcb"
    sch = src / str(paths["schematic"]) if paths.get("schematic") else pcb.with_suffix(".kicad_sch")
    pro = src / str(paths["kicad_project"]) if paths.get("kicad_project") else (pcb if pcb.is_file() else sch) \
        .with_suffix(".kicad_pro")
    return (pcb if pcb.is_file() else None), (sch if sch.is_file() else None), (pro if pro.is_file() else None)


SUBMISSION_HEAD = """\
# A board for the agentic-pcb gallery (https://github.com/atuzlak/agentic-pcb-gallery), made by
# `agentic-pcb gallery export`. Read it and correct it if needed; then `agentic-pcb gallery check <this folder>`
# and open a pull request. Name yourself only as you want to be named in public: a name or a GitHub handle, and
# a homepage if you like. No e-mail address: the check refuses one anywhere in this folder.
"""


def export(out: str | Path, root: str | Path | None = None, spec: dict | None = None, base: Path | None = None,
           site: dict | None = None, submitter: dict | None = None, license: str | None = None,
           power: dict | None = None, cache: str | Path | None = None, render: bool = True,
           kicad: bool | str = "auto", log=print) -> int:
    """Write the submission folder ``out/<slug>/`` of a project (or of a registry entry ``spec``) and check it.
    Returns the exit code (0: ready for a pull request)."""
    from .site import DEFAULT_SITE, origin_lines
    slug, kind, root, spec = _what(Path(root) if root else None, spec, base)
    dest = Path(out) / slug
    marker = dest / "submission.yaml"
    if dest.exists() and any(dest.iterdir()) and not marker.is_file():
        raise SubmissionError(f"{dest} is not empty and holds no earlier submission: name another --out folder")
    cache = Path(cache) if cache else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / \
        "agentic-pcb" / "gallery-export"
    work = cache / slug
    over = {k: spec[k] for k in OVERRIDE_KEYS if k in spec}
    if kind == "run":
        if root is None or not (root / "agentic-pcb.yaml").is_file():
            raise SubmissionError(f"{slug}: project folder not found")
        entry = snapshot_run(root, work, overrides=over, render=render, slug=slug)
        raw = yaml.safe_load((root / "agentic-pcb.yaml").read_text(encoding="utf-8")) or {}
        block = raw.get("gallery") if isinstance(raw.get("gallery"), dict) else {}
    else:
        entry = snapshot_declared({**spec, "slug": slug}, work, base=base, render=render)
        block = {}
    # who submits it, under which licence
    given = {}
    for src in (block.get("submitter"), spec.get("submitter"), submitter):
        given.update({k: v for k, v in (src if isinstance(src, dict) else {}).items() if v})
    who = {k: str(given[k]).strip() for k in ("name", "github", "homepage") if given.get(k)}
    if who.get("github", "").startswith("@"):
        who["github"] = who["github"][1:]
    lic = " ".join(str(license or entry.get("license") or "").split())
    if not lic:
        raise SubmissionError("a licence is required: set `license:` in the project's gallery block (or the registry), "
                              "or pass --license (for example CERN-OHL-S-2.0)")
    if not (who.get("name") or who.get("github")):
        raise SubmissionError("name yourself: --name \"Your Name\" or --github your-handle (and --homepage if you like)")
    stated = power or block.get("power") or spec.get("power")
    # the folder, made anew
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "kicad").mkdir(parents=True)
    pcb, sch, pro = _kicad_paths(kind, root, spec, base)
    if sch is None:
        raise SubmissionError(f"{slug}: no schematic found: the check needs the KiCad files")
    folder, kfiles = kicad_files(pcb, sch, pro)
    bad = []
    for f in kfiles:
        rel = f.relative_to(folder).as_posix()
        data = f.read_bytes()
        text = bundle.as_text(data)
        if text is not None:
            text, _ = bundle.clean(text, rel, (folder,))
            data = text.encode("utf-8")
        why = bundle.check(data)
        if why:
            bad.append(f"kicad/{rel}: {'; '.join(why[:3])}")
            continue
        (dest / "kicad" / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / "kicad" / rel).write_bytes(data)
    if bad:
        for b in bad:
            log(f"PRIVATE DATA in a KiCad file: {b}")
        raise SubmissionError("a KiCad file holds private data (above): change the file in the project, then export "
                              "again")
    rel_of = lambda p: ("kicad/" + Path(p).resolve().relative_to(folder).as_posix()) if p else None  # noqa: E731
    # pictures and documents that the site shows
    for i in entry.get("images") or []:
        if i.get("kind") in IMAGE_KINDS and (work / i["file"]).is_file():
            (dest / "img").mkdir(exist_ok=True)
            shutil.copy2(work / i["file"], dest / i["file"])
    for d in entry.get("docs") or []:
        if (work / d["file"]).is_file():
            (dest / "docs").mkdir(exist_ok=True)
            shutil.copy2(work / d["file"], dest / d["file"])
    entry["images"] = [i for i in entry.get("images") or [] if (dest / i["file"]).is_file()]
    entry["docs"] = [d for d in entry.get("docs") or [] if (dest / d["file"]).is_file()]
    entry["license"] = lic
    entry["board_facts"] = boardfacts.compute(dest / rel_of(pcb) if pcb else None, dest / rel_of(sch), stated)
    sub = {"schema": SCHEMA, "submitter": who, "license": lic,
           "kicad": {k: v for k, v in (("project", rel_of(pro)), ("schematic", rel_of(sch)), ("pcb", rel_of(pcb))) if v}}
    if boardfacts.clean_stated(stated):
        sub["power"] = boardfacts.clean_stated(stated)
    (dest / "submission.yaml").write_text(SUBMISSION_HEAD + yaml.safe_dump(sub, sort_keys=False, allow_unicode=True, width=1000),
                                          encoding="utf-8")
    text = json.dumps(entry, indent=1, ensure_ascii=False) + "\n"
    (dest / "entry.json").write_text(text, encoding="utf-8")
    # the download of the board
    src = bundle.source(spec, root, base)
    if src:
        cfg = {**DEFAULT_SITE, "repository": "https://github.com/atuzlak/agentic-pcb", **(site or {})}
        got = bundle.make(dest / f"{slug}.zip", {**entry, "download": {"file": f"{slug}.zip"}}, text, licence=lic,
                          origin=origin_lines(entry, cfg), **src)
        for line in bundle.report(slug, got) if got else [f"  {slug}: no download (no files of the board found)"]:
            log(line)
    else:
        log(f"  {slug}: no download (switched off, or no public copy of the project is named)")
    res = check(dest, kicad=kicad)
    for line in report(res):
        log(line)
    if res["ok"]:
        log(f"ready: {dest}. Copy it to submissions/{slug}/ of a clone of the gallery repository and open a pull "
            "request (see its CONTRIBUTING.md).")
    return 0 if res["ok"] else 1
