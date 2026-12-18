"""S-expressions that keep KiCad's quoting, so a node read from a file can be written back.

``agentic_pcb.sexpr`` drops the quotes (fine for reading); the redraw engine copies library
symbols and symbol instances from the source file into the new one, so it must write
``"Device:R"`` quoted and ``passive`` bare, exactly as it found them. A quoted string is a
``Q`` (a ``str`` subclass); everything else is a plain ``str`` token; a node is a ``list``.
"""
from __future__ import annotations

import re

TOKEN = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')
_UNESC = re.compile(r"\\(.)")
_ESC = {"n": "\n", "t": "\t", "r": "\r"}


class Q(str):
    """A string that was (or must be) written in double quotes."""
    __slots__ = ()


def parse(text: str) -> list:
    stack: list[list] = [[]]
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
        elif t[0] == '"':
            stack[-1].append(Q(_UNESC.sub(lambda k: _ESC.get(k.group(1), k.group(1)), t[1:-1])))
        else:
            stack[-1].append(t)
    return stack[0][0] if stack[0] else []


def parse_file(path) -> list:
    with open(path, encoding="utf-8") as f:
        return parse(f.read())


def parse_at(text: str, pos: int = 0) -> list:
    """The one node that starts at ``pos`` (an opening parenthesis); what follows it is not read."""
    stack: list[list] = [[]]
    for m in TOKEN.finditer(text, pos):
        t = m.group(0)
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
            if len(stack) == 1:
                return node
        elif t[0] == '"':
            stack[-1].append(Q(_UNESC.sub(lambda k: _ESC.get(k.group(1), k.group(1)), t[1:-1])))
        else:
            stack[-1].append(t)
    raise ValueError("unbalanced parentheses")


def num(v: float) -> str:
    """Coordinates as KiCad writes them: at most four decimals, no trailing zeros, no -0."""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _atom(x) -> str:
    if isinstance(x, Q):
        return '"' + x.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(x, float):
        return num(x)
    return str(x)


def _flat(node) -> bool:
    return all(not isinstance(c, list) for c in node)


_INLINE = {"at", "xy", "size", "start", "end", "mid", "center", "offset", "color", "length", "uuid", "font",
           "stroke", "fill", "pts", "effects", "justify", "width", "type", "thickness", "diameter"}


def dump(node, depth: int = 0) -> str:
    """KiCad-like layout: one child list per line, short leaf lists inline."""
    if not isinstance(node, list):
        return _atom(node)
    ind = "\t" * depth
    if _flat(node):
        return ind + "(" + " ".join(_atom(c) for c in node) + ")"
    head, rest, i = [], [], 0
    while i < len(node) and not isinstance(node[i], list):
        head.append(_atom(node[i]))
        i += 1
    for c in node[i:]:
        rest.append(dump(c, depth + 1) if isinstance(c, list) else "\t" * (depth + 1) + _atom(c))
    return ind + "(" + " ".join(head) + "\n" + "\n".join(rest) + "\n" + ind + ")"


def children(node, name: str) -> list:
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def first(node, name: str):
    for c in node:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None


def value(node, name: str, default=None):
    c = first(node, name)
    return c[1] if c is not None and len(c) > 1 else default


def set_child(node: list, child: list) -> None:
    """Replace the first child with the same keyword, or append."""
    for i, c in enumerate(node):
        if isinstance(c, list) and c and c[0] == child[0]:
            node[i] = child
            return
    node.append(child)


def drop(node: list, name: str) -> None:
    node[:] = [c for c in node if not (isinstance(c, list) and c and c[0] == name)]


def clone(node):
    return [clone(c) for c in node] if isinstance(node, list) else node
