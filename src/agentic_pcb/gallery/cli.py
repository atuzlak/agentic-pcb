"""Board gallery: a static website of the boards designed with agentic-pcb, built from recorded run data.

    agentic-pcb gallery build                      # gallery/entries.yaml + this machine's collection -> build/gallery/
    agentic-pcb gallery build --out DIR --site-url https://example.org/~me/
    agentic-pcb gallery add [PROJECT]              # add or update a project's entry by hand
    agentic-pcb gallery list                       # entries in the collection
    agentic-pcb gallery export [PROJECT] --out DIR --name "Your Name" [--github HANDLE] [--homepage URL]
                                                   # a submission folder DIR/<slug>/ for the gallery repository
    agentic-pcb gallery check DIR [DIR ...]        # check submission folders (schema, licence, privacy, sizes,
                                                   # ERC and DRC again on their KiCad files)
    agentic-pcb gallery build --submissions submissions --registry gallery.yaml --out _site

A run adds or updates its own entry at every finished phase and when it pauses or ends (`gallery add` does
the same by hand). Entries go to the collection folder of this machine: $AGENTIC_PCB_GALLERY, default
~/.local/share/agentic-pcb/gallery/entries; AGENTIC_PCB_GALLERY=off switches that off. Nothing is uploaded:
the site is a folder of plain files that you copy to a web server yourself, and a submission is a folder that
you send as a pull request yourself. Details: docs/gallery.md.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _find_project(start: str) -> Path:
    here = Path(start).expanduser().resolve()
    for d in [here] + list(here.parents):
        if (d / "agentic-pcb.yaml").is_file():
            return d
    raise FileNotFoundError(f"no agentic-pcb.yaml in {start} or above (not an agentic-pcb project)")


def main(argv=None) -> int:
    from . import ENV, EntryError, SiteError, build, collection_dir, load_entry, load_registry, register
    from .entry import slugify
    from .submission import SubmissionError, check, export, report
    ap = argparse.ArgumentParser(prog="agentic-pcb gallery", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the website from the registry file and the collection")
    b.add_argument("--out", default="build/gallery", help="folder of the site (default: build/gallery)")
    b.add_argument("--registry", help="registry file (default: gallery/entries.yaml if it exists)")
    b.add_argument("--entries", action="append", metavar="DIR", help="another folder of entries (repeatable)")
    b.add_argument("--cache", metavar="DIR", help="where entries of registry projects are kept between builds "
                                                  "(default: <out>-cache)")
    b.add_argument("--no-render", action="store_true", help="do not run KiCad for renders and schematic pages")
    b.add_argument("--site-url", help="address the author's name in the footer links to")
    b.add_argument("--repo-url", help="address of the agentic-pcb repository in the footer")
    b.add_argument("--skip-missing", action="store_true", help="leave out boards whose project folder is not here")
    b.add_argument("--force", action="store_true", help="write into a folder that this command did not create")
    b.add_argument("--submissions", metavar="DIR", help="build from a folder of submissions (the gallery repository)")
    b.add_argument("--verify", choices=("auto", "yes", "no"), default="auto",
                   help="re-run ERC and DRC of the submissions: yes needs kicad-cli (default: auto, if installed)")
    x = sub.add_parser("export", help="write a submission folder for the gallery repository")
    x.add_argument("project", nargs="?", default=".", help="project folder (default: the current project)")
    x.add_argument("--out", default="build/gallery-submissions",
                   help="the submission is written to OUT/<slug>/ (default: build/gallery-submissions)")
    x.add_argument("--registry", help="a registry file whose entry --slug is exported (its project, its values)")
    x.add_argument("--slug", help="the entry of the registry to export")
    x.add_argument("--name", help="your name as it appears on the page (or --github)")
    x.add_argument("--github", metavar="HANDLE", help="your GitHub user name")
    x.add_argument("--homepage", metavar="URL", help="a page about you (optional)")
    x.add_argument("--license", help="licence of the submitted files (default: `license:` of the gallery block)")
    x.add_argument("--cache", metavar="DIR", help="where renders are kept between exports")
    x.add_argument("--no-render", action="store_true", help="do not run KiCad for renders and schematic pages")
    x.add_argument("--no-kicad", action="store_true", help="do not re-run ERC and DRC at the end")
    c = sub.add_parser("check", help="check submission folders as the gallery's pull-request check does")
    c.add_argument("folders", nargs="+", metavar="DIR")
    c.add_argument("--kicad", choices=("auto", "yes", "no"), default="auto",
                   help="re-run ERC and DRC: yes needs kicad-cli (as in CI), no skips it (default: auto)")
    a = sub.add_parser("add", help="add or update the entry of a project in the collection")
    a.add_argument("project", nargs="?", default=".", help="project folder (default: the current project)")
    a.add_argument("--to", metavar="DIR", help="collection folder (default: $AGENTIC_PCB_GALLERY or the user's "
                                               "data folder)")
    a.add_argument("--no-render", action="store_true")
    ls = sub.add_parser("list", help="entries in the collection")
    ls.add_argument("--entries", metavar="DIR")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            reg = args.registry or ("gallery/entries.yaml" if Path("gallery/entries.yaml").is_file() else None)
            return build(args.out, registry=reg, collections=args.entries, cache=args.cache,
                         render=not args.no_render, site_url=args.site_url, repo_url=args.repo_url,
                         skip_missing=args.skip_missing, force=args.force, submissions=args.submissions,
                         verify={"auto": "auto", "yes": True, "no": False}[args.verify])
        if args.cmd == "check":
            code = 0
            for f in args.folders:
                res = check(Path(f), kicad={"auto": "auto", "yes": True, "no": False}[args.kicad])
                for line in report(res):
                    print(line)
                code = code or (0 if res["ok"] else 1)
            return code
        if args.cmd == "export":
            who = {"name": args.name, "github": args.github, "homepage": args.homepage}
            kicad = False if args.no_kicad else "auto"
            if args.registry or args.slug:
                if not (args.registry and args.slug):
                    print("agentic-pcb gallery export: --registry and --slug go together", file=sys.stderr)
                    return 2
                reg = load_registry(args.registry)
                spec = next((e for e in reg.get("entries") or []
                             if slugify(e.get("slug") or Path(str(e.get("project") or "")).name) == args.slug), None)
                if spec is None:
                    print(f"agentic-pcb gallery export: no entry {args.slug} in {args.registry}", file=sys.stderr)
                    return 2
                return export(args.out, spec=spec, base=Path(args.registry).resolve().parent,
                              site=reg.get("site") or {}, submitter=who, license=args.license, cache=args.cache,
                              render=not args.no_render, kicad=kicad)
            return export(args.out, root=_find_project(args.project), submitter=who, license=args.license,
                          cache=args.cache, render=not args.no_render, kicad=kicad)
        coll = collection_dir(getattr(args, "to", None) or getattr(args, "entries", None))
        if coll is None:
            print(f"the collection is switched off ({ENV}); name a folder with --to", file=sys.stderr)
            return 1
        if args.cmd == "add":
            root = _find_project(args.project)
            info = register(root=root, collection=coll, render=not args.no_render)
            if not info["published"]:
                print(f"{info['slug']}: `publish: false` in its project file, no entry (an earlier one was removed)")
                return 0
            print(f"{info['slug']}: {info['phases_done']} of {info['phases_total']} phases done, {info['images']} "
                  f"pictures, {info['docs']} documents -> {coll / info['slug']}")
            return 0
        entries = [e for e in (load_entry(f) for f in sorted(coll.iterdir()) if f.is_dir()) if e] \
            if coll.is_dir() else []
        print(f"{len(entries)} entries in {coll}")
        for e in entries:
            st = e["status"]
            print(f"  {e['slug']:24} {st['stage']:12} {st['phases_done']}/{st['phases_total']} phases  "
                  f"{e['workflow']['label']}  {e['title']}")
        return 0
    except (EntryError, SiteError, SubmissionError, FileNotFoundError, OSError) as ex:
        print(f"agentic-pcb gallery: {ex}", file=sys.stderr)
        return 2
