"""Board gallery: a static website of the boards designed with agentic-pcb, generated from recorded run data.

* ``entry``   one self-contained folder per board, made from a project's event log, state and files
* ``media``   KiCad renders and schematic pages (made on a copy of the project), photos without metadata
* ``site``    the website: plain HTML and CSS, relative links only, nothing loaded from elsewhere
* ``bundle``  the download of a board: one ZIP with its files, each checked for private data first
* ``boardfacts`` size, layers, parts, solder joints, rails, chips and connectors, from the KiCad files
* ``submission`` boards from other people: ``gallery export`` writes a submission folder, ``gallery check``
              validates it and re-runs ERC and DRC on its KiCad files
* ``build``   (here) registry file + collection folders, or a folder of submissions -> site

``agentic-pcb gallery build|add|list|export|check``; the run driver calls ``register`` at every milestone. Nothing
is ever uploaded. See docs/gallery.md.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from . import bundle, submission
from .entry import (CATEGORIES, ENV, OVERRIDE_KEYS, EntryError, apply_overrides, collection_dir, expand,  # noqa: F401
                    init_block, load_entry, register, slugify, snapshot_declared, snapshot_run)
from .site import SiteError, build_site, privacy_scan  # noqa: F401


def load_registry(path: str | Path) -> dict:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or not isinstance(data.get("entries") or [], list):
        raise EntryError(f"{path}: expected `site:` and a list `entries:`")
    return data


def build(out: str | Path, registry: str | Path | None = None, collections: list | None = None,
          cache: str | Path | None = None, render: bool = True, site_url: str | None = None,
          repo_url: str | None = None, skip_missing: bool = False, force: bool = False,
          submissions: str | Path | None = None, verify: bool | str = "auto", log=print) -> int:
    """Build the site into ``out`` from the registry file and the entry folders of the collections, or from a
    folder of submissions.

    A registry entry with a ``project`` folder on this machine is read again from its recorded data, so a
    rebuild shows the phases that were finished since. Entries that runs registered in the collection are
    added, with the registry's values on top where both name the same board. With ``submissions`` every
    subfolder is checked like ``gallery check`` (``verify``: True needs KiCad for ERC and DRC) and becomes a
    board; the collection of this machine is not read then, and a registry entry without a project only orders
    the boards (and may add what a tool cannot know). Returns the exit code."""
    out = Path(out)
    reg = load_registry(registry) if registry else {}
    base = Path(registry).resolve().parent if registry else Path.cwd()
    site = dict(reg.get("site") or {})
    if site_url:
        site["home"] = site_url
    if repo_url:
        site["repository"] = repo_url
    cache = Path(cache) if cache else out.parent / (out.name + "-cache")
    found: dict[str, tuple[dict, Path]] = {}
    dirs = [Path(d).expanduser() for d in (collections or [])]
    default = collection_dir() if submissions is None else None      # a gallery of submissions is only those
    if default is not None and default not in dirs:
        dirs.insert(0, default)
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            e = load_entry(f) if f.is_dir() else None
            if e:
                found[e["slug"]] = (e, f)
    order, problems = [], []
    sources: dict[str, dict] = {}            # per board: the folder its download is made from
    ready: dict[str, Path] = {}              # per board: the archive of its submission
    if submissions is not None:
        subs = Path(submissions)
        if not subs.is_dir():
            raise EntryError(f"{subs}: no folder of submissions")
        for folder in sorted(f for f in subs.iterdir() if f.is_dir() and not f.name.startswith(".")):
            res = submission.check(folder, kicad=verify, cache=cache / folder.name)
            if not res["ok"]:
                problems += [f"submission {folder.name}: {x}" for x in res["problems"]]
                continue
            for n in res["notes"]:
                log(f"{folder.name}: {n}")
            e = submission.load(folder, res)
            found[e["slug"]] = (e, folder)
            if (folder / f"{e['slug']}.zip").is_file():
                ready[e["slug"]] = folder / f"{e['slug']}.zip"
    for slug, (_, folder) in found.items():  # a board that a run registered: its project, if it is on this machine
        try:
            origin = Path((folder / ".origin").read_text(encoding="utf-8").strip())
        except OSError:
            continue
        src = bundle.source({}, origin) if origin.is_absolute() else None
        if src:
            sources[slug] = src
    for spec in reg.get("entries") or []:
        slug = slugify(spec.get("slug") or Path(str(spec.get("project") or "board")).name)
        sources.pop(slug, None)
        if spec.get("publish") is False:
            found.pop(slug, None)
            log(f"{slug}: publish is false, left out")
            continue
        root = expand(spec["project"], base) if spec.get("project") else None
        try:
            if (spec.get("kind") or "run") == "run":
                if root is not None and (root / "agentic-pcb.yaml").is_file():
                    e = snapshot_run(root, cache / slug, overrides={k: spec[k] for k in OVERRIDE_KEYS if k in spec},
                                     render=render, slug=slug)
                    found[slug] = (e, cache / slug)
                elif slug in found:
                    found[slug] = (apply_overrides(found[slug][0], spec), found[slug][1])
                    if spec.get("project") or slug not in ready:
                        log(f"{slug}: its project folder is not on this machine, using the entry of the collection")
                else:
                    raise EntryError(f"{slug}: project folder not found and no entry in a collection")
            elif root is None or root.is_dir():
                found[slug] = (snapshot_declared({**spec, "slug": slug}, cache / slug, base=base, render=render),
                               cache / slug)
            elif slug in found:
                log(f"{slug}: its project folder is not on this machine, using the entry of the collection")
            else:
                raise EntryError(f"{slug}: project folder not found and no entry in a collection")
        except EntryError as ex:
            if skip_missing:
                log(f"skipped: {ex}")
                continue
            problems.append(str(ex))
            continue
        src = bundle.source(spec, root, base)
        if src:
            sources[slug] = src
        order.append(slug)
    if problems:
        for p in problems:
            log(f"error: {p}")
        log("nothing was built (use --skip-missing to build without these boards)")
        return 2
    rest = sorted((s for s in found if s not in order), key=lambda s: str(found[s][0].get("title", s)).lower())
    entries = [found[s] for s in order + rest if found[s][0].get("publish", True)]
    stats = build_site(entries, out, site, force=force, sources=sources, ready=ready)
    for e, _ in entries:
        st = e["status"]
        log(f"  {e['slug']}: {st['stage']}, {st['phases_done']} of {st['phases_total']} phases done, "
            f"{len(e.get('images') or [])} pictures, {len(e.get('docs') or [])} documents"
            + "".join(f"\n    note: {n}" for n in e.get("notes") or []))
        if e["slug"] in stats["downloads"]:
            for line in bundle.report(e["slug"], stats["downloads"][e["slug"]]):
                log(line)
        else:
            log(f"  {e['slug']}: no download (switched off, or its files are not on this machine)")
    log(f"{stats['boards']} boards, {stats['files']} files, {stats['bytes'] / 1e6:.2f} MB -> {out / 'index.html'}")
    bad = privacy_scan(out)
    if bad:
        for b in bad:
            log(f"PRIVATE DATA in the output: {b}")
        log("the site must not be published as it is")
        return 1
    return 0
