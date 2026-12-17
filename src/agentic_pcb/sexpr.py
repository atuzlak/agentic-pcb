"""Minimal s-expression reader for KiCad files (.kicad_sch, .kicad_pcb, .net, lib tables).

Taken over from the bass-interface check script. A node is a Python list whose first item is
its keyword; strings are unquoted. Kept dependency-free on purpose: it reads every KiCad
version from 6 to 10 the same way, which the version-pinned object models (kiutils, KiCad's
own Python bindings) do not, and it is fast enough for multi-megabyte boards.
"""
from __future__ import annotations

import re
from typing import Iterator

TOKEN = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')

Node = list


def parse(text: str) -> Node:
    stack: list[list] = [[]]
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
        else:
            if t.startswith('"'):
                t = t[1:-1].replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
            stack[-1].append(t)
    return stack[0][0] if stack[0] else []


def parse_file(path) -> Node:
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse(f.read())


def children(node: Node, name: str) -> list[Node]:
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def first(node: Node, name: str) -> Node | None:
    for c in node:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None


def value(node: Node, name: str, default=None):
    """Second item of the first child called `name`: (name value ...) -> value."""
    c = first(node, name)
    return c[1] if c is not None and len(c) > 1 else default


def walk(node: Node) -> Iterator[Node]:
    for c in node:
        if isinstance(c, list):
            yield c
            yield from walk(c)


def node_layers(node: Node) -> list[str]:
    out: list[str] = []
    for key in ("layer", "layers"):
        for c in children(node, key):
            out += [x for x in c[1:] if isinstance(x, str)]
    return out


def floats(node: Node | None, n: int, default: float = 0.0) -> tuple[float, ...]:
    """First n numeric items after the keyword, e.g. (at 1 2 90) -> (1.0, 2.0, 90.0)."""
    vals: list[float] = []
    if node is not None:
        for x in node[1:]:
            if len(vals) == n:
                break
            try:
                vals.append(float(x))
            except (TypeError, ValueError):
                continue
    return tuple(vals + [default] * (n - len(vals)))


def flag(node: Node, name: str) -> bool:
    """True for (name yes) or a bare `name` token, as KiCad writes booleans both ways."""
    c = first(node, name)
    if c is not None:
        return len(c) < 2 or c[1] in ("yes", "true")
    return name in [x for x in node if isinstance(x, str)]
