"""The download of a board: one ZIP with all of its files.

What goes in, where it exists: SPEC.md and spec/, DECISIONS.md, docs/, reviews/, the KiCad project (hardware/),
sim/, firmware/, the manufacturing package (jlcpcb/, or the folder of another house), the licence files, the data of the board's page
(entry.json) and a README.txt. What never goes in: hidden files and folders (.git, .agentic-pcb, ...), build
output and caches, session prompts, transcripts and run logs, backups and lock files, links, large media, and
anything outside the project folder.

Every file is checked before it is written into the archive: for home folder paths, e-mail addresses, keys and
tokens, account, organisation and session ids, and the user and host name of this machine. An archive inside
(the Gerbers) is checked file by file. A path that points into the project itself is made relative first (in a
KiCad file: ``${KIPRJMOD}/...``), and the file is named in the build report. A file that still holds such a
string is left out and named in the build report with the kind of string and its line: it is never published
as it is, and the string itself is not printed.
"""
from __future__ import annotations

import fnmatch
import io
import os
import re
import textwrap
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .. import __version__, tracking

LABEL = "Download all (ZIP)"


class BundleError(ValueError):
    """The archive cannot be made: what this tool itself would write into it holds private data."""

INCLUDE = ("SPEC.md", "spec", "DECISIONS.md", "docs", "reviews", "hardware", "sim", "firmware", "jlcpcb")
LICENCE_FILES = ("LICENSE*", "LICENCE*", "COPYING*", "NOTICE*", "LICENSES", "THIRD_PARTY*")
WHAT = {"SPEC.md": "the specification", "spec": "parts of the specification that the checks read",
        "DECISIONS.md": "the design decisions with their reasons", "docs": "documents of the design",
        "reviews": "the reports of the reviewer", "hardware": "the KiCad project: schematic, board, libraries",
        "sim": "simulations", "firmware": "firmware",
        "jlcpcb": "the manufacturing package: Gerbers, parts list, placement, order settings, cost",
        **{h: "the manufacturing package: Gerbers, parts list, placement, order settings, cost"
           for h in ("fab", "pcbway", "aisler", "eurocircuits")},
        "entry.json": "the data of the board's page in the gallery", "README.txt": "this file"}
NEVER_DIRS = {"build", "__pycache__", "node_modules", "venv", "cache", "caches", "tmp", "temp", "log", "logs",
              "sessions", "design_sessions", "transcripts", "prompts", "backup", "backups"}
NEVER_DIR_ENDS = ("-backups", "-backup", ".egg-info")
NEVER_FILES = ("*.lck", "~*", "*~", "#*#", "*.bak", "*-bak", "*.kicad_prl", "fp-info-cache", "_autosave-*",
               "*.log", "*.jsonl", "*.tmp", "*.swp", "*.pyc", "*.orig", "*.rej", "*conflicted copy*")
MEDIA = {".flac", ".wav", ".mp3", ".ogg", ".m4a", ".aif", ".aiff", ".mp4", ".mov", ".mkv", ".webm", ".avi",
         ".jpg", ".jpeg", ".heic", ".heif", ".cr2", ".nef", ".dng", ".tif", ".tiff"}        # photos, audio, video
RASTER = {".png", ".webp", ".gif", ".bmp"}
RASTER_MAX_KB = 1024          # a larger picture is a render or a scan, not a diagram
FILE_MAX_MB = 32
TOTAL_MAX_MB = 250            # of files before compression
LEVEL = 6                     # deflate: 9 takes four times as long for an archive 2 % smaller
WARN_MB = 20                  # the build report says so when an archive is larger
PACKED = {".zip", ".gz", ".png", ".webp", ".jpg", ".pdf", ".uf2", ".7z", ".xz", ".bz2"}   # stored, not deflated again
KICAD = (".kicad_pro", ".kicad_pcb", ".kicad_sch", ".kicad_sym", ".kicad_mod", ".kicad_dru", ".kicad_wks")
KICAD_NAMES = ("sym-lib-table", "fp-lib-table")

# ------------------------------------------------------------------ what must not be in a published file

HOME_PATH = "home folder path"
TILDE = "path below the home folder (~/...)"
EMAIL = "e-mail address"
KEY = "key or token"
ACCOUNT = "account, organisation or session id"
_SECRET = (r"[\"']?\s*[:=]\s*[\"']?(?=[A-Za-z0-9_\-/+]{0,80}\d)[A-Za-z0-9_\-/+]{16,}")
_ID = r"[_ -]?(?:uu)?id\b[\"']?\s*[:=]\s*[\"']?"
# (kind, where a match can start, the pattern tried there, case does not matter). Looking for the short fixed
# strings first keeps the check of a board file of several megabytes well below a second.
RULES = [
    (HOME_PATH, ("/home/",), r"/home/[A-Za-z0-9_.-]+", False),
    (HOME_PATH, ("/Users/",), r"/Users/[A-Za-z0-9_.-]+", False),
    (HOME_PATH, (":\\",), r"(?<=[A-Za-z]):\\{1,2}Users\\", False),
    (TILDE, ("~/",), r"(?<![\w/.~-])~/[A-Za-z0-9_.-]+", False),
    (KEY, ("sk-",), r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}", False),
    (KEY, ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"), r"\bgh[pousr]_[A-Za-z0-9]{30,}", False),
    (KEY, ("github_pat_",), r"\bgithub_pat_[A-Za-z0-9_]{40,}", False),
    (KEY, ("AKIA", "ASIA"), r"\bA[KS]IA[0-9A-Z]{16}\b", False),
    (KEY, ("AIza",), r"\bAIza[0-9A-Za-z_-]{35}", False),
    (KEY, ("xox",), r"\bxox[abprs]-[A-Za-z0-9-]{10,}", False),
    (KEY, ("-----BEGIN",), r"-----BEGIN [A-Z ]*PRIVATE KEY-----", False),
    (KEY, ("eyJ",), r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", False),
    (KEY, ("api", "secret", "access", "auth", "bearer", "passw"),
     r"(?i)\b(?:api[_-]?key|secret[_-]?key|client[_-]?secret|access[_-]?token|auth[_-]?token|bearer|password|"
     r"passwd)\b" + _SECRET, True),
    (KEY, ("client",), r"(?i)\bclient[_-]?secret\b" + _SECRET, True),
    (ACCOUNT, ("org-",), r"\borg-[A-Za-z0-9]{16,}\b", False),
    (ACCOUNT, ("organi", "org", "account", "workspace", "tenant", "user"),
     r"(?i)\b(?:organi[sz]ation|org|account|workspace|tenant|user)" + _ID + r"[A-Za-z0-9][A-Za-z0-9_-]{5,}", True),
    (ACCOUNT, ("session", "conversation", "request"),
     r"(?i)\b(?:session|conversation|request)" + _ID + r"[0-9a-f][0-9a-f-]{15,}", True),
]
RULES = [(kind, starts, re.compile(pat), fold) for kind, starts, pat, fold in RULES]
_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}      # ASCII only: the text keeps its length
_LOCAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}$")
_DOMAIN = re.compile(r"([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24})(?![A-Za-z0-9])")
NO_PERSON = {"noreply", "no-reply", "git"}                      # addresses that are no person's
NO_PERSON_DOMAINS = {"example.com", "example.org", "example.net", "users.noreply.github.com"}
# user names that name no person: a CI runner or container (the check of a submission runs there as root, and
# "root" is also a word of many texts)
GENERIC_USERS = {"root", "runner", "ubuntu", "debian", "user", "admin", "kicad", "docker", "nobody", "builder", "ci"}


def machine_tokens() -> list[tuple[str, str]]:
    """The home folder, user name and host name of this machine (``tracking``), without a user name that names
    no person."""
    return [(a, b) for a, b in tracking._private_tokens() if not (b == "<user>" and a.lower() in GENERIC_USERS)]


def _emails(text: str, strict: bool = False):
    """(position, address) of the e-mail addresses in a text. ``strict`` (for bytes that are not text) asks for
    three characters before and six after the @, so that a chance byte pattern is not taken for an address."""
    i = text.find("@")
    while i != -1:
        left = _LOCAL.search(text[max(0, i - 64):i])
        right = _DOMAIN.match(text[i + 1:i + 256])
        if left and right:
            local, domain = left.group(0), right.group(1).lower()
            person = local.lower() not in NO_PERSON and domain not in NO_PERSON_DOMAINS
            if person and not (strict and (len(local) < 3 or len(domain) < 6)):
                yield i - len(local), f"{local}@{domain}"
        i = text.find("@", i + 1)


def findings(text: str, strict: bool = False) -> list[tuple[str, int]]:
    """What a text holds that must not be published: (kind, line), one per kind, the first place of each.
    ``strict``: the text is the bytes of a file that is not text; only strings that chance does not produce
    are looked for (no ``~/``, longer e-mail addresses)."""
    first: dict[str, int] = {}
    lower = None
    for kind, starts, pat, fold in RULES:
        if strict and kind == TILDE:
            continue
        hay = text
        if fold:
            lower = text.translate(_LOWER) if lower is None else lower
            hay = lower
        best = first.get(kind)
        for start in starts:
            i = hay.find(start)
            while i != -1 and (best is None or i < best):
                if pat.match(text, i):
                    best = i
                    break
                i = hay.find(start, i + 1)
        if best is not None:
            first[kind] = best
    for pos, _ in _emails(text, strict):
        first[EMAIL] = pos
        break
    names = {"~": HOME_PATH, "<user>": "user name of this machine", "<host>": "host name of this machine"}
    for token, name in machine_tokens():
        pos = text.find(token)
        if pos != -1:
            first[names[name]] = min(pos, first.get(names[name], pos))
    return sorted((k, text.count("\n", 0, p) + 1) for k, p in first.items())


def as_text(data: bytes) -> str | None:
    """The text of a file, or None if it is not a text file."""
    if b"\0" in data[:65536]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


SEALED = (b"\x1f\x8b", b"\xfd7zXZ", b"BZh", b"7z\xbc\xaf\x27\x1c", b"Rar!")     # gzip, xz, bzip2, 7z, rar
_PDF_STREAM = re.compile(rb"stream\r?\n(.*?)endstream", re.S)


def _pdf_parts(data: bytes) -> bytes:
    """What a PDF holds in compressed form (its metadata can be there), as far as it can be unpacked."""
    out, room = [], 64_000_000
    for m in _PDF_STREAM.finditer(data):
        try:
            part = zlib.decompressobj().decompress(m.group(1), room)
        except zlib.error:
            continue
        out.append(part)
        room -= len(part)
        if room <= 0:
            break
    return b"\n".join(out)


def check(data: bytes, depth: int = 0) -> list[str]:
    """Why a file must not be published as it is: empty if nothing was found. A ZIP archive is opened and
    checked file by file; an archive of another kind cannot be checked and is never published."""
    if data.startswith(SEALED):
        return ["an archive that cannot be checked"]
    if data[:4] == b"PK\x03\x04" and depth < 2:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = z.infolist()
                if sum(i.file_size for i in infos) > TOTAL_MAX_MB * 1e6:
                    return ["an archive too large to check"]
                out = []
                for i in infos:
                    if not i.is_dir():
                        out += [f"{i.filename}: {why}" for why in check(z.read(i), depth + 1)]
                return out
        except (zipfile.BadZipFile, RuntimeError, OSError, ValueError):
            return ["an archive that cannot be read"]
    text = as_text(data)
    if text is not None:
        return [f"{kind} (line {line})" for kind, line in findings(text)]
    if data.startswith(b"%PDF"):
        data = data + b"\n" + _pdf_parts(data)
    return [kind for kind, _ in findings(data.decode("latin-1"), strict=True)]


def _forms(roots) -> list[str]:
    home, forms = str(Path.home()), set()
    for r in roots:
        if r is None:
            continue
        for s in {str(r), str(Path(r).resolve())}:
            forms.add(s)
            if s.startswith(home + "/"):
                forms.add("~" + s[len(home):])
    return sorted(forms, key=len, reverse=True)


def clean(text: str, rel: str, roots) -> tuple[str, int]:
    """Make the paths that point into the project folders relative -> (text, number of changes). In a KiCad
    file they become ``${KIPRJMOD}/...`` and still work; a path to another place below a home folder, which
    never worked on another machine, is cut down to its file name there."""
    name = rel.rsplit("/", 1)[-1]
    kicad = name.endswith(KICAD) or name in KICAD_NAMES
    here = os.path.dirname(rel)
    up = "/".join([".."] * len(here.split("/"))) + "/" if here else ""
    n = 0
    for form in _forms(roots):
        pat = re.compile(re.escape(form) + r"(/|(?![\w.-]))")
        if kicad:
            bare = "${KIPRJMOD}" + ("/" + up[:-1] if up else "")
            text, k = pat.subn(lambda m: "${KIPRJMOD}/" + up if m.group(1) else bare, text)
        else:
            text, k = pat.subn(lambda m: "" if m.group(1) else ".", text)
        n += k
    if kicad:
        if here:
            text = text.replace("${KIPRJMOD}/" + up + here + "/", "${KIPRJMOD}/")
        text, k = re.subn(r'(?<=")(?:/home|/Users)/[^"\n]*/([^"/\n]+)(?=")', r"\1", text)
        n += k
    return text, n


# ------------------------------------------------------------------ which files

def _never_dir(name: str, never: set[str]) -> bool:
    return name.startswith(".") or name.lower() in NEVER_DIRS or name in never or name.lower().endswith(NEVER_DIR_ENDS)


def _never_file(name: str) -> bool:
    return name.startswith(".") or any(fnmatch.fnmatch(name.lower(), p) for p in NEVER_FILES)


def candidates(root: Path, include, never: set[str]) -> tuple[list[tuple[str, Path]], list[tuple[str, str]], int]:
    """The files of a project that may go into its archive -> ([(path in the archive, file)], [(path, why it
    is left out)], number of files that the rules never include)."""
    root = Path(root)
    files, out, skipped = [], [], 0
    tops = [n for n in dict.fromkeys(include) if n and not Path(n).is_absolute() and ".." not in Path(n).parts]
    for pat in LICENCE_FILES:
        tops += sorted(p.name for p in root.glob(pat) if p.name not in tops)
    for top in tops:
        p = root / top
        if p.is_symlink():
            out.append((top, "a link"))
        elif p.is_file():
            if _never_file(p.name):
                skipped += 1
            else:
                files.append((Path(top).as_posix(), p))
        elif p.is_dir() and not any(_never_dir(part, never) for part in Path(top).parts):
            for folder, dirs, names in os.walk(p, followlinks=False):
                f = Path(folder)
                for d in list(dirs):
                    if (f / d).is_symlink():
                        out.append(((f / d).relative_to(root).as_posix(), "a link"))
                        dirs.remove(d)
                    elif _never_dir(d, never):
                        skipped += sum(len(n) for _, _, n in os.walk(f / d))
                        dirs.remove(d)
                dirs.sort()
                for name in sorted(names):
                    rel = (f / name).relative_to(root).as_posix()
                    if (f / name).is_symlink():
                        out.append((rel, "a link"))
                    elif _never_file(name):
                        skipped += 1
                    elif (f / name).is_file():
                        files.append((rel, f / name))
    return files, out, skipped


def source(spec: dict, root: Path | None, base: Path | None = None) -> dict | None:
    """Where the archive of a board is made from, as arguments of ``make``: None if it is switched off
    (``download: false`` in the registry or in the project's ``gallery:`` block) or if no folder is named.
    A run: its project folder. A design without a run log (``kind: predecessor``): only the folder that
    ``download.from`` or ``images_from`` names, the public copy of the project, never the project itself."""
    from .entry import expand
    run = (spec.get("kind") or "run") == "run"
    raw = {}
    if run:
        if root is None or not (Path(root) / "agentic-pcb.yaml").is_file():
            return None
        try:
            raw = yaml.safe_load((Path(root) / "agentic-pcb.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return None
    block = raw.get("gallery") if isinstance(raw.get("gallery"), dict) else {}
    cfg = spec["download"] if "download" in spec else block.get("download", True)
    if cfg is False:
        return None
    cfg = cfg if isinstance(cfg, dict) else {}
    include = list(INCLUDE)
    if run:
        src, roots = Path(root), ()
        paths = raw.get("paths") if isinstance(raw.get("paths"), dict) else {}
        include += [Path(str(paths[k])).parts[0] for k in ("kicad_project", "schematic", "pcb", "sim")
                    if paths.get(k) and not Path(str(paths[k])).is_absolute()]
        include.append(str(raw.get("reviews") or "reviews"))
        try:                                          # the order package of the project's house (fab.py)
            from ..fab import settings
            design = raw.get("design") if isinstance(raw.get("design"), dict) else {}
            include.append(Path(str(paths.get("fab_dir") or settings(design)["dir"])).parts[0])
        except (ValueError, IndexError):
            pass
        never = {Path(str(raw.get(k) or d)).name for k, d in (("build", "build"), ("state_dir", ".agentic-pcb"))}
    else:
        given = cfg.get("from") or spec.get("images_from")
        if not given:
            return None
        src, roots, never = expand(given, base), (root,) if root is not None else (), set()
    if not src.is_dir():
        return None
    return {"root": src, "roots": roots, "include": include + [str(x) for x in cfg.get("include") or []],
            "never": never, "exclude": [str(x) for x in cfg.get("exclude") or []], "note": str(cfg.get("note") or "")}


def readme(entry: dict, tops: dict[str, int], licence: str, origin: list[str], note: str, when: datetime) -> str:
    title = str(entry.get("title") or entry.get("slug") or "board")
    lines = [title, "=" * len(title), ""]
    wrap = lambda t: textwrap.wrap(str(t), 100, break_long_words=False, break_on_hyphens=False)  # noqa: E731
    if entry.get("description"):
        lines += wrap(entry["description"]) + [""]
    lines += ["In this archive", ""]
    width = max([len(t) for t in tops] + [10]) + 3
    for top, n in tops.items():
        folder = n is not None and top not in ("SPEC.md", "DECISIONS.md", "entry.json")
        what = WHAT.get(top) or ("the licences of parts by others" if top.upper().startswith("THIRD") else
                                 "the licence texts" if folder and top.upper().startswith("LICEN") else
                                 "the licence" if top.upper().startswith(("LICEN", "COPYING", "NOTICE")) else "")
        count = f"{n} file{'s' if n != 1 else ''}" if folder else ""
        name = (top + "/" if folder else top).ljust(width)
        lines.append(f"  {name}{', '.join(x for x in (what, count) if x)}".rstrip())
    lines += ["", "Not in this archive: version control data, build output and caches, session logs, backups and",
              "large media (photos, renders, audio, video)."] + (wrap(note) if note else [])
    lines += ["", "Where it comes from", ""] + [f"  {o}" for o in origin if o]
    lines += ["", f"Licence: {licence or 'not stated yet'}", "",
              f"Made by agentic-pcb {__version__} on {when:%Y-%m-%d}."]
    return "\n".join(lines) + "\n"


def make(dest: Path, entry: dict, entry_json: str, root: Path, roots=(), include=INCLUDE, never=(), exclude=(),
         licence: str = "", origin=(), note: str = "", when: datetime | None = None) -> dict | None:
    """Write the archive of a board from its project folder ``root`` -> what was done:
    {"file", "bytes", "files", "folders", "cleaned": [paths], "left_out": [(path, why)], "skipped": n}; None
    (and no archive) if the folder holds none of the files. ``roots``: folders whose paths are made relative
    (the project folder is always one); ``exclude``: patterns of paths that are left out."""
    root = Path(root).resolve()
    when = when or datetime.now(timezone.utc)
    slug = str(entry["slug"])
    files, left_out, skipped = candidates(root, include, set(never))
    members, cleaned, total = [], [], 0
    for rel, path in files:
        ext = path.suffix.lower()
        try:
            if not path.resolve().is_relative_to(root):
                left_out.append((rel, "outside the project folder"))
                continue
            size = path.stat().st_size
            why = ("left out in the registry" if any(fnmatch.fnmatch(rel, p) for p in exclude or ()) else
                   "media (photo, audio or video)" if ext in MEDIA else
                   "large picture" if ext in RASTER and size > RASTER_MAX_KB * 1024 else
                   f"larger than {FILE_MAX_MB} MB" if size > FILE_MAX_MB * 1e6 else
                   f"the archive would hold more than {TOTAL_MAX_MB} MB" if total + size > TOTAL_MAX_MB * 1e6 else "")
            if why:
                left_out.append((rel, why))
                continue
            data = path.read_bytes()
        except OSError:
            left_out.append((rel, "could not be read"))
            continue
        text = as_text(data)
        if text is not None:
            new, n = clean(text, rel, (root, *roots))
            if n:
                data = new.encode("utf-8")
                cleaned.append(rel)
        bad = check(data)
        if bad:
            kind = "not checked" if bad[0].startswith("an archive") else "private data"
            left_out.append((rel, f"{kind}: " + "; ".join(bad[:3]) + (" ..." if len(bad) > 3 else "")))
            if rel in cleaned:
                cleaned.remove(rel)
            continue
        total += len(data)
        members.append((rel, data))
    if not members:
        return None
    tops: dict[str, int] = {}
    for rel, _ in members:
        top = rel.split("/", 1)[0]
        tops[top] = tops.get(top, 0) + 1 if "/" in rel else None
    tops["entry.json"] = None
    text = readme(entry, tops, licence, list(origin), note, when)
    extra = [("README.txt", text.encode("utf-8")), ("entry.json", entry_json.encode("utf-8"))]
    for name, data in extra:                        # what this tool writes is checked like every other file
        bad = check(data)
        if bad:
            raise BundleError(f"its {name} would hold private data: {'; '.join(bad)}")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    stamp = max(when.timetuple()[:6], (1980, 1, 1, 0, 0, 0))
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=LEVEL) as z:
        for name, data in extra[:1] + members + extra[1:]:
            info = zipfile.ZipInfo(f"{slug}/{name}", date_time=stamp)
            info.compress_type = zipfile.ZIP_STORED if Path(name).suffix.lower() in PACKED else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return {"file": dest.name, "bytes": dest.stat().st_size, "files": len(members) + len(extra),
            "folders": {k: v for k, v in tops.items() if v is not None}, "cleaned": cleaned, "left_out": left_out,
            "skipped": skipped, "licence": licence or ""}


def describe(path: Path) -> dict:
    """What ``make`` reports, for an archive that was made before (that of a submission)."""
    with zipfile.ZipFile(path) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
    return {"file": Path(path).name, "bytes": Path(path).stat().st_size, "files": len(names), "folders": {},
            "cleaned": [], "left_out": [], "skipped": 0, "licence": "", "ready": True}


def report(slug: str, r: dict, show: int = 12) -> list[str]:
    """The lines of the build report about one archive."""
    if r.get("error"):
        return [f"  {slug}: NO DOWNLOAD: {r['error']}"]
    if r.get("ready"):
        return [f"  {slug}: download {r['file']} of the submission, {r['bytes'] / 1e6:.2f} MB, {r['files']} files"]
    lines = [f"  {slug}: download {r['file']}, {r['bytes'] / 1e6:.2f} MB, {r['files']} files"
             + (f" (larger than {WARN_MB} MB)" if r["bytes"] > WARN_MB * 1e6 else "")]
    if not r.get("licence"):
        lines.append("    licence: not stated yet (set `license:` in the gallery block or the registry before the "
                     "page goes online)")
    if r["cleaned"]:
        more = f" and {len(r['cleaned']) - show} more" if len(r["cleaned"]) > show else ""
        lines.append(f"    paths into the project made relative in {len(r['cleaned'])} file(s): "
                     + ", ".join(r["cleaned"][:show]) + more)
    groups: dict[str, list[str]] = {}
    for p, w in r["left_out"]:
        if w.startswith(("private data", "not checked")):
            lines.append(f"    LEFT OUT, {w}: {p}")
        else:
            groups.setdefault(w, []).append(p)
    for w, names in groups.items():
        lines.append(f"    left out, {w}: {len(names)} file(s): " + ", ".join(names[:show])
                     + (f" and {len(names) - show} more" if len(names) > show else ""))
    return lines
