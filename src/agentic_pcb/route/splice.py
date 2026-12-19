# Portions Copyright 2026 Copperhead Private Limited, licensed under the Apache License, Version 2.0
# (http://www.apache.org/licenses/LICENSE-2.0). Ported to Python from copperhead's
# src/routing-engine/splice.ts at commit 95f401bb71b65c0c514bc0ac6ae3a4f387415a1f
# (https://github.com/copperheadhq/copperhead). MODIFIED by agentic-pcb (2026-12-19), see NOTICE:
# translated to Python; `only`/`exclude` select the nets whose new copper is spliced (for agentic-pcb's
# per-net pruning); the result lists the new items per net; `strip_copper` (removal of top-level copper
# by net, for --rip-up and for the evaluation boards) and `copper_items`/`net_names` are new.
"""The copper splice: put the tracks, arcs and vias a router added into the original board's text.

The router's result comes back as a whole board that KiCad imported the session into and saved. That file
is only read. Into the original board's text this module inserts the top-level ``segment``, ``arc`` and
``via`` items the import has and the original does not, written in the original's syntax, before the
board's closing parenthesis. Every other byte of the original stays as it was. Items are matched by
geometry, never by text.
"""
from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass, field

from .. import sexpr

#: Oldest board format the splice writes into (KiCad 8's), as in copperhead.
MIN_SPLICE_VERSION = 20231120
COPPER = ("segment", "arc", "via")
_NS = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/atuzlak/agentic-pcb/route")


class SpliceError(Exception):
    """The splice cannot be done safely; nothing was spliced."""


@dataclass
class CopperItem:
    kind: str                 # segment | arc | via
    key: str                  # geometry, size, layer(s) and net: the same copper whatever the file syntax
    node: list
    net: str

    def length_mm(self) -> float:
        if self.kind == "via":
            return 0.0
        s, e = _xy(self.node, "start"), _xy(self.node, "end")
        if self.kind == "arc":
            m = _xy(self.node, "mid")
            return _arc_length(s, m, e)
        return math.dist(s, e)

    def points(self) -> list[tuple[float, float]]:
        if self.kind == "via":
            return [_xy(self.node, "at")]
        pts = [_xy(self.node, "start"), _xy(self.node, "end")]
        if self.kind == "arc":
            pts.insert(1, _xy(self.node, "mid"))
        return pts


@dataclass
class Board:
    version: int
    net_by_code: dict           # code -> name (KiCad 8/9 net table); empty on KiCad 10
    copper: list


@dataclass
class Splice:
    text: str
    added: dict = field(default_factory=lambda: {"segments": 0, "arcs": 0, "vias": 0})
    by_net: dict = field(default_factory=dict)       # net -> [CopperItem] spliced in
    left_out: dict = field(default_factory=dict)     # net -> number of new items not spliced (only/exclude)


def _atom(node, i):
    v = node[i] if node is not None and len(node) > i else None
    return v if isinstance(v, str) else None


def _xy(node, tag) -> tuple[float, float]:
    c = sexpr.first(node, tag)
    return float(c[1]), float(c[2])


def _arc_length(s, m, e) -> float:
    ax, ay = s
    bx, by = m
    cx, cy = e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return math.dist(s, e)
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.dist((ux, uy), s)
    a1, a2, a3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (s, m, e))
    sweep = (a3 - a1) % (2 * math.pi)
    if not ((a2 - a1) % (2 * math.pi) <= sweep):          # the arc goes the other way round
        sweep = 2 * math.pi - sweep
    return r * sweep


def _num(s) -> str:
    """A coordinate or size as a canonical number string, rounded to 1 nm."""
    try:
        v = float(s)
    except (TypeError, ValueError):
        raise SpliceError(f"unreadable number in copper item: {s}") from None
    if not math.isfinite(v):
        raise SpliceError(f"unreadable number in copper item: {s}")
    return str(int(round(v * 1e6)))


def _pt(node) -> str:
    return f"{_num(_atom(node, 1))},{_num(_atom(node, 2))}"


def key_of(kind: str, item: list, net: str) -> str:
    layer = _atom(sexpr.first(item, "layer"), 1) or ""
    if kind == "via":
        layers = sorted(x for x in (sexpr.first(item, "layers") or [])[1:] if isinstance(x, str))
        flags = [x for x in item if isinstance(x, str) and x in ("blind", "micro")]
        return "|".join(["via", _pt(sexpr.first(item, "at")), _num(_atom(sexpr.first(item, "size"), 1)),
                         _num(_atom(sexpr.first(item, "drill"), 1)), "+".join(layers), "+".join(flags), net])
    ends = sorted([_pt(sexpr.first(item, "start")), _pt(sexpr.first(item, "end"))])
    mid = _pt(sexpr.first(item, "mid")) if kind == "arc" else ""
    return "|".join([kind, layer, ";".join(ends), mid, _num(_atom(sexpr.first(item, "width"), 1)), net])


def _netless(key: str) -> str:
    return key[:key.rindex("|")]


def read_board(text: str, which: str) -> Board:
    root = sexpr.parse(text)
    if not root or root[0] != "kicad_pcb":
        raise SpliceError(f"the {which} board is not a KiCad board")
    version = int(_atom(sexpr.first(root, "version"), 1) or 0)
    net_by_code = {}
    for n in sexpr.children(root, "net"):
        code, name = _atom(n, 1), _atom(n, 2)
        if code is not None and name is not None:
            net_by_code[code] = name

    def net_name(item) -> str:
        ref = _atom(sexpr.first(item, "net"), 1)
        if ref is None:
            return ""
        if net_by_code:
            if ref not in net_by_code:
                raise SpliceError(f"the {which} board has a copper item on net code {ref}, which its net table "
                                  "does not declare")
            return net_by_code[ref]
        return ref

    copper = []
    for item in root:
        if isinstance(item, list) and item and item[0] in COPPER:
            net = net_name(item)
            copper.append(CopperItem(item[0], key_of(item[0], item, net), item, net))
    return Board(version, net_by_code, copper)


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _render(item: CopperItem, net_ref: str, ident: str, eol: str) -> str:
    """One new copper item in the original's syntax: one child per line, tab-indented, as KiCad 8+ writes."""
    n = item.node
    lines = [f"\t({item.kind}"]

    def coord(tag):
        c = sexpr.first(n, tag)
        lines.append(f"\t\t({tag} {c[1]} {c[2]})")

    if item.kind == "via":
        coord("at")
        lines.append(f"\t\t(size {_atom(sexpr.first(n, 'size'), 1)})")
        lines.append(f"\t\t(drill {_atom(sexpr.first(n, 'drill'), 1)})")
        layers = [x for x in (sexpr.first(n, "layers") or [])[1:] if isinstance(x, str)]
        lines.append(f"\t\t(layers {' '.join(_quote(x) for x in layers)})")
    else:
        coord("start")
        if item.kind == "arc":
            coord("mid")
        coord("end")
        lines.append(f"\t\t(width {_atom(sexpr.first(n, 'width'), 1)})")
        lines.append(f"\t\t(layer {_quote(_atom(sexpr.first(n, 'layer'), 1) or '')})")
    lines.append(f"\t\t(net {net_ref})")
    lines.append(f"\t\t(uuid {_quote(ident)})")
    lines.append("\t)")
    return eol.join(lines) + eol


def _via_type(item: list) -> str:
    for x in item:
        if isinstance(x, str) and x in ("blind", "micro", "buried"):
            return x
    t = _atom(sexpr.first(item, "type"), 1)
    return t if t and t != "through" else "through"


_UNESCAPE = {"dblquote": '"', "quote": "'", "lt": "<", "gt": ">", "backslash": "\\", "slash": "/", "bar": "|",
             "comma": ",", "colon": ":", "space": " ", "dollar": "$", "tab": "\t", "return": "\n", "brace": "{"}


def display_name(name: str) -> str:
    """A net name as KiCad shows it (and writes it in DRC reports): the file escapes a few characters, e.g. a
    ``/`` inside a sheet-local name as ``{slash}`` (KiCad's UnescapeString)."""
    return re.sub(r"\{(\w+)\}", lambda m: _UNESCAPE.get(m.group(1), m.group(0)), name)


def net_names(text: str) -> set[str]:
    """Net names a board uses (KiCad 10: on pads and copper; KiCad 8/9: its net table), without the empty net."""
    names = {m.group(1).replace('\\"', '"').replace("\\\\", "\\")
             for m in re.finditer(r'\(net\s+"((?:[^"\\]|\\.)*)"\)', text)}
    names |= {m.group(1).replace('\\"', '"') for m in re.finditer(r'\(net\s+\d+\s+"((?:[^"\\]|\\.)*)"\)', text)}
    names.discard("")
    return names


def splice_routed_copper(original: str, imported: str, only: set | None = None,
                         exclude: set | None = None) -> Splice:
    """Splice the copper ``imported`` has and ``original`` lacks into ``original``.

    ``only`` (a set of net names) keeps new copper of those nets only; ``exclude`` leaves the new copper of
    those nets out. Raises SpliceError when the import lacks any of the original's copper (the router moved
    copper it was told was fixed), when new copper is on a net the original does not declare, when the
    import holds a blind or micro via, or when the original is older than KiCad 8's format. The same inputs
    always give byte-identical output.
    """
    orig = read_board(original, "original")
    if orig.version < MIN_SPLICE_VERSION:
        raise SpliceError(f"the board is in a format older than KiCad 8 (version {orig.version}); open and save it "
                          "in KiCad 8 or later before routing")
    imp = read_board(imported, "routed")

    pool: dict[str, list] = {}
    for c in imp.copper:
        pool.setdefault(c.key, []).append(c)
    lost, lost_items = [], []
    for c in orig.copper:
        same = pool.get(c.key)
        if same:
            same.pop()
        else:
            lost.append(f"{c.kind} on {c.net or 'no net'}")
            lost_items.append(c)
    unclaimed: dict[str, list] = {}
    for items in pool.values():
        for c in items:
            unclaimed.setdefault(_netless(c.key), []).append(c)
    renetted = []
    for c in lost_items:
        cands = unclaimed.get(_netless(c.key))
        match = cands.pop() if cands else None
        if match is not None and match.net != c.net:
            renetted.append(f"{c.kind} on {c.net or 'no net'} read as {match.net or 'no net'}")
    if renetted:
        raise SpliceError(f"KiCad gave {len(renetted)} existing copper item(s) another net "
                          f"({', '.join(list(dict.fromkeys(renetted))[:5])}): they touch a pad of that net, as tracks "
                          "a moved part leaves behind do. Delete them or move the part back, then route again; "
                          "nothing was spliced")
    if lost:
        raise SpliceError(f"the router changed copper that was fixed before routing ({len(lost)} item(s): "
                          f"{', '.join(list(dict.fromkeys(lost))[:5])}); nothing was spliced")

    rank = {"segment": 0, "arc": 1, "via": 2}
    remaining = {id(c) for items in pool.values() for c in items}
    fresh = sorted((c for c in imp.copper if id(c) in remaining), key=lambda c: (rank[c.kind], c.key))
    code_by_name = {name: code for code, name in orig.net_by_code.items()}
    declared = set(orig.net_by_code.values()) if orig.net_by_code else net_names(original)
    eol = "\r\n" if "\r\n" in original else "\n"
    out = Splice(original)
    seen: dict[str, int] = {}
    insert = []
    for c in fresh:
        if c.net and c.net not in declared:
            raise SpliceError(f'routed copper is on net "{c.net}", which the board does not have; nothing was spliced')
        if c.kind == "via" and _via_type(c.node) != "through":
            raise SpliceError(f"the router placed a {_via_type(c.node)} via, which agentic-pcb does not splice; "
                              "nothing was spliced")
        if (only is not None and c.net not in only) or (exclude and c.net in exclude):
            out.left_out[c.net] = out.left_out.get(c.net, 0) + 1
            continue
        net_ref = code_by_name.get(c.net, "0") if orig.net_by_code else _quote(c.net)
        n = seen.get(c.key, 0)
        seen[c.key] = n + 1
        insert.append(_render(c, net_ref, str(uuid.uuid5(_NS, f"route/{c.key}/{n}")), eol))
        out.added[{"segment": "segments", "arc": "arcs", "via": "vias"}[c.kind]] += 1
        out.by_net.setdefault(c.net, []).append(c)
    if not insert:
        return out
    close = _board_close(original)
    out.text = original[:close] + "".join(insert) + original[close:]
    return out


# --- spans of the top-level items (copperhead's spans.ts does the same in TypeScript) -----------------

_PAREN_OR_STRING = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"')


def top_level_spans(text: str) -> list[tuple[str, int, int]]:
    """(tag, start, end) of every direct child list of the board's ``(kicad_pcb ...)``; end is exclusive."""
    open_at = text.find("(kicad_pcb")
    if open_at < 0:
        raise SpliceError("not a KiCad board: no (kicad_pcb ...) list")
    spans, depth, start = [], 0, None
    for m in _PAREN_OR_STRING.finditer(text, open_at):
        t = m.group(0)
        if t == "(":
            depth += 1
            if depth == 2:
                start = m.start()
        elif t == ")":
            if depth == 2 and start is not None:
                tag = re.match(r"\(\s*([^\s()\"]+)", text[start:start + 64])
                spans.append((tag.group(1) if tag else "", start, m.end()))
                start = None
            depth -= 1
            if depth == 0:
                break
    return spans


def _board_close(text: str) -> int:
    """Index of the board's own closing parenthesis."""
    open_at = text.find("(kicad_pcb")
    depth = 0
    for m in _PAREN_OR_STRING.finditer(text, open_at):
        t = m.group(0)
        if t == "(":
            depth += 1
        elif t == ")":
            depth -= 1
            if depth == 0:
                return m.start()
    raise SpliceError("the board's closing parenthesis is missing")


def copper_items(text: str) -> list[tuple[CopperItem, int, int, bool]]:
    """Every top-level track, arc and via: (item, start, end, locked)."""
    board = read_board(text, "given")
    by_order = iter(board.copper)
    out = []
    for tag, s, e in top_level_spans(text):
        if tag in COPPER:
            item = next(by_order)
            locked = any(x == "locked" for x in item.node if isinstance(x, str)) or \
                _atom(sexpr.first(item.node, "locked"), 1) == "yes"
            out.append((item, s, e, locked))
    return out


def strip_copper(text: str, nets: set | None = None, keep_locked: bool = True) -> tuple[str, int, int]:
    """``text`` without its top-level tracks, arcs and vias (only those of ``nets`` when given).

    Locked items stay unless ``keep_locked`` is false. Each item is cut with the line it sits on; every other
    byte stays as it was. Returns (text, removed, locked items kept).
    """
    cut, kept_locked = [], 0
    for item, s, e, locked in copper_items(text):
        if nets is not None and item.net not in nets:
            continue
        if locked and keep_locked:
            kept_locked += 1
            continue
        cut.append((s, e))
    parts, at = [], 0
    for s, e in sorted(cut):
        start = s
        while start > at and text[start - 1] in " \t":
            start -= 1
        if start > at and text[start - 1] == "\n":
            start -= 1
        if start > at and text[start - 1] == "\r":
            start -= 1
        parts.append(text[at:start])
        at = e
    parts.append(text[at:])
    return "".join(parts), len(cut), kept_locked
