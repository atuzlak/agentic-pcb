"""Library symbols for a circuit that comes without a drawing.

A netlist names its symbols (``Device:R``); a schematic file must carry a copy of each of them.
This module finds a symbol in the KiCad libraries (the installed ones, plus any library file or
folder given), resolves ``extends`` the way KiCad does when it embeds a derived symbol, and builds
the ``(symbol ...)`` node of a placed unit. Library files are read as text and only the wanted
symbol is parsed: some of the installed libraries are tens of megabytes.

A symbol can also come from a schematic that already embeds it (``embedded``): that is how a
hierarchy the engine cannot keep is redrawn from its netlist.
"""
from __future__ import annotations

import os
import re
import uuid as _uuid
from pathlib import Path

from ..kicad import schematic as ksch
from . import sx

MANDATORY = ("Reference", "Value", "Footprint", "Datasheet", "Description")
HEAD = re.compile(r'^\t\(symbol\s+"((?:[^"\\]|\\.)*)"', re.M)
NS = _uuid.UUID("0b0e6a52-6f4e-4d0a-8a39-1c9a5b7d2e11")


class LibraryError(Exception):
    pass


def system_dirs() -> list[Path]:
    out = []
    for var in ("KICAD10_SYMBOL_DIR", "KICAD_SYMBOL_DIR"):
        if os.environ.get(var):
            out.append(Path(os.environ[var]))
    out += [Path("/usr/share/kicad/symbols"), Path("/usr/local/share/kicad/symbols")]
    return [d for d in out if d.is_dir()]


class SymbolLibs:
    """Symbols by ``Library:Name``. ``extra``: library files or folders that come before the
    installed libraries; ``embedded``: symbols already in embedded form, by lib_id."""

    def __init__(self, extra: list | tuple = (), embedded: dict | None = None, system: bool = True):
        self.dirs: list[Path] = []
        self.files: dict[str, Path] = {}
        for p in [Path(x) for x in extra]:
            if p.is_dir() and p.suffix != ".kicad_symdir":
                self.dirs.append(p)
            elif p.exists():
                self.files.setdefault(p.stem, p)
            else:
                raise LibraryError(f"symbol library not found: {p}")
        if system:
            self.dirs += system_dirs()
        self.embedded = dict(embedded or {})
        self._text: dict[Path, tuple[str, dict]] = {}
        self._flat: dict[str, list] = {}
        self._used: set[str] = set()

    # ---- files
    def file_of(self, lib: str) -> Path | None:
        if lib in self.files:
            return self.files[lib]
        for d in self.dirs:
            for cand in (d / f"{lib}.kicad_sym", d / f"{lib}.kicad_symdir"):
                if cand.exists():
                    self.files[lib] = cand
                    return cand
        return None

    def extra_files(self, system: list[Path] | None = None) -> dict[str, Path]:
        """Libraries that were used and are not in an installed folder (for the project's table)."""
        sysd = [d.resolve() for d in (system if system is not None else system_dirs())]
        return {n: p for n, p in self.files.items() if p.resolve().parent not in sysd and n in self._used}

    def _index(self, path: Path) -> tuple[str, dict]:
        if path not in self._text:
            text = path.read_text(encoding="utf-8", errors="replace")
            idx = {m.group(1).replace('\\"', '"'): m.start() + 1 for m in HEAD.finditer(text)}
            if not idx:                                      # not formatted by KiCad: read it all
                tree = sx.parse(text)
                idx = {str(n[1]): n for n in sx.children(tree, "symbol")}
            self._text[path] = (text, idx)
        return self._text[path]

    def names(self, lib: str) -> list[str]:
        path = self.file_of(lib)
        if path is None:
            return []
        if path.is_dir():
            return sorted(f.stem for f in path.glob("*.kicad_sym"))
        return list(self._index(path)[1])

    def raw(self, lib: str, name: str) -> list | None:
        """The symbol as the library file has it (a derived symbol still says ``extends``)."""
        path = self.file_of(lib)
        if path is None:
            return None
        if path.is_dir():                                    # one file per symbol
            f = path / f"{name}.kicad_sym"
            if not f.is_file():
                return None
            return next((n for n in sx.children(sx.parse_file(f), "symbol") if str(n[1]) == name), None)
        text, idx = self._index(path)
        at = idx.get(name)
        if at is None:
            return None
        return at if isinstance(at, list) else sx.parse_at(text, at)

    # ---- symbols as a schematic embeds them
    def has(self, lib_id: str) -> bool:
        try:
            self.get(lib_id)
            return True
        except LibraryError:
            return False

    def get(self, lib_id: str) -> list:
        if lib_id in self._flat:
            return self._flat[lib_id]
        if lib_id in self.embedded:
            node = self.embedded[lib_id]
        else:
            lib, _, name = lib_id.partition(":")
            if not name:
                raise LibraryError(f"'{lib_id}' is not of the form Library:Symbol")
            if self.file_of(lib) is None:
                raise LibraryError(f"no symbol library '{lib}' (looked in {', '.join(map(str, self.dirs)) or 'no folder'})")
            node = self._flatten(lib, name, 0)
            node[1] = sx.Q(lib_id)
            self._used.add(lib)
        self._flat[lib_id] = node
        return node

    def _flatten(self, lib: str, name: str, depth: int) -> list:
        node = self.raw(lib, name)
        if node is None:
            raise LibraryError(f"no symbol '{name}' in library '{lib}' ({self.file_of(lib)})")
        parent_name = sx.value(node, "extends")
        if parent_name is None:
            return sx.clone(node)
        if depth > 8:
            raise LibraryError(f"{lib}:{name}: 'extends' chain is too deep")
        out = self._flatten(lib, str(parent_name), depth + 1)
        old = str(out[1])
        out[1] = sx.Q(name)
        for sub in sx.children(out, "symbol"):
            if str(sub[1]).startswith(old + "_"):
                sub[1] = sx.Q(name + str(sub[1])[len(old):])
        # KiCad's rule: a mandatory field the derived symbol leaves empty is inherited; every other
        # field of the derived symbol replaces the parent's field of that name or is added
        for p in sx.children(node, "property"):
            pname = str(p[1])
            empty = len(p) < 3 or str(p[2]) == ""
            if empty and (pname in MANDATORY or pname in ("ki_keywords", "ki_fp_filters")):
                continue
            mine = [i for i, c in enumerate(out) if isinstance(c, list) and c and c[0] == "property" and str(c[1]) == pname]
            if mine:
                out[mine[0]] = sx.clone(p)
            else:
                last = max(i for i, c in enumerate(out) if isinstance(c, list) and c and c[0] == "property")
                out.insert(last + 1, sx.clone(p))
        return out


def geometry(node: list, style: int = 1) -> ksch.LibSymbol:
    """Pins and outline of an embedded symbol in one body style; the other style (De Morgan) is
    left out, so that no pin is there twice."""
    keep = []
    for c in node:
        if isinstance(c, list) and c and c[0] == "symbol":
            tail = str(c[1]).rsplit("_", 2)
            if len(tail) == 3 and tail[2].isdigit() and int(tail[2]) not in (0, style):
                continue
        keep.append(c)
    return ksch.parse_lib_symbol(keep)


def unit_names(lib: ksch.LibSymbol) -> list[int]:
    return sorted({p.unit for p in lib.pins if p.unit} | {u for u in lib.body if u}) or [1]


def new_uuid(*key) -> str:
    return str(_uuid.uuid5(NS, "/".join(str(k) for k in key)))


def _prop(name: str, text: str, hidden: bool) -> list:
    n = ["property", sx.Q(name), sx.Q(text), ["at", "0", "0", "0"]]
    if hidden:
        n.append(["hide", "yes"])
    n.append(["effects", ["font", ["size", "1.27", "1.27"]]])
    return n


def instance(lib_node: list, lib: ksch.LibSymbol, lib_id: str, ref: str, unit: int, fields: dict, flags: tuple,
             uid: str, project: str, path: str) -> list:
    """The (symbol ...) node of one placed unit. ``fields``: name -> text, Reference and Value
    included; fields the library shows are shown, the others hidden."""
    shown = {}
    for p in sx.children(lib_node, "property"):
        eff = sx.first(p, "effects")
        shown[str(p[1])] = not (sx.value(p, "hide") == "yes" or bool(eff and sx.value(eff, "hide") == "yes"))
    yes = lambda f: "no" if f in flags else "yes"          # noqa: E731
    n = ["symbol", ["lib_id", sx.Q(lib_id)], ["at", "0", "0", "0"], ["unit", str(unit)],
         ["exclude_from_sim", "yes" if "exclude_from_sim" in flags else "no"], ["in_bom", yes("exclude_from_bom")],
         ["on_board", yes("exclude_from_board")], ["dnp", "yes" if "dnp" in flags else "no"],
         ["uuid", sx.Q(uid)]]
    if "exclude_from_pos_files" in flags:
        n.insert(7, ["in_pos_files", "no"])
    for name, text in fields.items():
        n.append(_prop(name, text, hidden=not (name in ("Reference", "Value") and shown.get(name, True))))
    for i, p in enumerate(p for p in lib.pins if p.unit in (0, unit)):
        n.append(["pin", sx.Q(p.number), ["uuid", sx.Q(new_uuid(uid, "pin", i, p.number))]])
    n.append(["instances", ["project", sx.Q(project), ["path", sx.Q(path), ["reference", sx.Q(ref)],
                                                         ["unit", str(unit)]]]])
    return n
