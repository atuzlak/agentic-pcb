"""Packing boxes on a page, in reading order.

Used twice: for the pieces of a block (a hub with what grows from it, rows of capacitors, small
separate networks) and for the framed blocks on the sheet. Boxes keep their order: rows from
left to right, and a box may go *under* the box before it while the column stays inside the
height of its row, so the space beside a tall box is used. The sheet search picks, for every block,
one of a few shapes (narrow and tall ... wide and flat) so that everything fits the smallest
paper; the title block in the lower right corner is kept free.
"""
from __future__ import annotations

import itertools
import math

PAPERS = [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841)]
G = 1.27
MARGIN = 12                    # grid units from the sheet edge to the drawing
CORNER = (90, 27)              # the title block in the lower right corner (with clearance), grid units


def flow(sizes: list[tuple[float, float]], width: float, gap: float = 4, stack: bool = True):
    """Positions for boxes of the given sizes within ``width``. Returns (positions, w, h)."""
    pos: list[tuple[int, int]] = []
    x = y = 0
    row_h = 0                  # height of the current row
    col_x = col_w = col_h = 0  # the current (last) column of the row
    total_w = 0
    for w, h in sizes:
        w, h = math.ceil(w), math.ceil(h)
        if stack and pos and col_h and col_h + gap + h <= row_h and col_x + max(col_w, w) <= width:
            pos.append((col_x, y + col_h + gap))             # under the previous box
            col_h += gap + h
            col_w = max(col_w, w)
        else:
            nx = col_x + col_w + gap if pos and col_h else 0
            if pos and nx + w > width:                      # next row
                y += row_h + gap
                nx, row_h = 0, 0
            pos.append((nx, y))
            col_x, col_w, col_h = nx, w, h
            row_h = max(row_h, h)
        total_w = max(total_w, col_x + col_w)
    return pos, total_w, (y + row_h if pos else 0)


def usable(paper: tuple, extra_h: float = 0) -> tuple[float, float]:
    _, pw, ph = paper
    return pw / G - 2 * MARGIN, ph / G - 2 * MARGIN - extra_h


def fits(sizes, pos, w: float, h: float, corner=CORNER) -> bool:
    for (bw, bh), (x, y) in zip(sizes, pos):
        if x + bw > w or y + bh > h:
            return False
        if x + bw > w - corner[0] and y + bh > h - corner[1]:
            return False
    return True


def orders(n: int) -> list[tuple[int, ...]]:
    """Orders in which the blocks may be placed: the given one first, then those nearest to it."""
    base = tuple(range(n))
    if n <= 5:
        perms = list(itertools.permutations(base))
    else:                                                     # one block moved to another place
        perms = [base]
        for i in range(n):
            rest = base[:i] + base[i + 1:]
            perms += [rest[:j] + (i,) + rest[j:] for j in range(n) if j != i]
    inversions = lambda p: sum(1 for a in range(n) for b in range(a + 1, n) if p[a] > p[b])      # noqa: E731
    return sorted(set(perms), key=lambda p: (inversions(p), p))


def choose(options: list[list[tuple[float, float]]], extra_h: float = 0, gap: float = 5, papers=PAPERS,
           limit: int = 3000, reorder: bool = True):
    """For every block one of its shapes, so that all fit the smallest paper.

    ``options[i]``: the (w, h) shapes block i can take. The blocks keep their order where that
    fits; a smaller paper is preferred over the order. Returns (paper name, choice per block,
    position per block) or None if not even the largest paper holds them.
    """
    n = len(options)
    if not n:
        return papers[0][0], [], []
    count = 1
    for o in options:
        count *= len(o)
    if count <= limit:
        combos = list(itertools.product(*[range(len(o)) for o in options]))
    else:                                                     # too many: the same rank for every block, then single changes
        ranks = max(len(o) for o in options)
        combos = [tuple(min(r, len(o) - 1) for o in options) for r in range(ranks)]
        for b in list(combos):
            for i, o in enumerate(options):
                combos += [b[:i] + (k,) + b[i + 1:] for k in range(len(o)) if k != b[i]]
    perms = orders(n) if reorder else [tuple(range(n))]
    perms = perms[:max(1, 60000 // max(1, len(combos)))]
    smallest = sum(min(w * h for w, h in o) for o in options)
    for paper in papers:
        w, h = usable(paper, extra_h)
        if smallest > w * h:
            continue
        for order in perms:
            best = None
            for c in combos:
                sizes = [options[i][c[i]] for i in order]
                if any(s[0] > w for s in sizes):
                    continue
                pos, tw, th = flow(sizes, w, gap)
                if not fits(sizes, pos, w, h):
                    continue
                key = (round(tw * th), th)                    # the most compact arrangement
                if best is None or key < best[0]:
                    best = (key, c, pos)
            if best is not None:
                where = [None] * n
                for slot, i in enumerate(order):
                    where[i] = best[2][slot]
                return paper[0], list(best[1]), where
    return None
