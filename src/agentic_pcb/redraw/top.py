"""The top sheet: one box per sheet, placed and wired as a layered diagram.

The sheets stand in columns by signal flow (a sheet right of the sheets that drive it). A net
leaves the leftmost of its sheets on the right side and enters the others on the left; where it
has to pass a column it gets a lane of its own between two boxes. Boxes and lanes are ordered
within their column to reduce crossings (barycentre sweeps), pins are ordered by where their net
comes from, so the nets between two sheets run in parallel, and a box is moved down until its
first connection is a straight line where that is possible. Between two columns every net that
changes its height gets a vertical track of its own; the order of the tracks is chosen for the
fewest crossings. Wires never share a line: a net that cannot get a clean track is left to the
labels.

Everything is on the integer grid; nothing here knows about a particular design.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .model import CHAR

PITCH = 2                      # between pins, lanes and tracks
ALIGN = 30                     # a box moves down at most this far to make a connection straight


@dataclass(eq=False)
class Node:
    """A box (a sheet) or a lane (a net passing a column)."""
    layer: int
    sheet: object = None                                 # box
    net: object = None                                   # lane
    left: list = field(default_factory=list)             # nets on the left side, top to bottom
    right: list = field(default_factory=list)
    pos: float = 0.0                                     # order within the column
    x: int = 0
    y: int = 0                                           # box: top edge; lane: the line
    w: int = 0
    h: int = 0
    above: int = 0                                       # room for the description and the name above the box
    below: int = 3

    @property
    def box(self) -> bool:
        return self.sheet is not None

    def pin_y(self, net, side: str) -> int:
        if not self.box:
            return self.y
        pins = self.left if side == "l" else self.right
        return self.y + 2 + PITCH * pins.index(net)


@dataclass
class Plan:
    boxes: list = field(default_factory=list)            # Node (box) with x, y, w, h and pin lists
    wires: list = field(default_factory=list)            # (x1, y1, x2, y2, net)
    open: set = field(default_factory=set)               # nets that got no wire: joined by name
    width: int = 0
    height: int = 0


def layers_of(order: list, nets: dict, driver: dict) -> dict:
    """Column of every sheet: right of the sheets that drive it (sheet order breaks cycles)."""
    idx = {s: i for i, s in enumerate(order)}
    layer = {s: 0 for s in order}
    for _ in range(len(order)):
        for s in order:
            for n, members in nets.items():
                d = driver.get(n)
                if s in members and d in idx and d is not s and d in members and idx[d] < idx[s]:
                    layer[s] = max(layer[s], layer[d] + 1)
    used = sorted(set(layer.values()))                   # no empty columns
    return {s: used.index(l) for s, l in layer.items()}


def _crossings(cols: list[list[Node]], links: dict) -> int:
    total = 0
    for i in range(len(cols) - 1):
        pos = {n: k for k, n in enumerate(cols[i])}
        pos.update({n: k for k, n in enumerate(cols[i + 1])})
        edges = [(pos[a], pos[b]) for a in cols[i] for b in links.get(a, ()) if b in pos]
        for j, (a1, b1) in enumerate(edges):
            for a2, b2 in edges[j + 1:]:
                if (a1 - a2) * (b1 - b2) < 0:
                    total += 1
    return total


def plan(order: list, ports: dict, driver: dict, box_size, opts: dict | None = None) -> Plan:
    """``ports``: sheet -> nets with a sheet pin; ``box_size(sheet, n_left, n_right)`` ->
    (w, h, above): size of the sheet symbol and the room its texts need above it."""
    opts = opts or {}
    out = Plan()
    nets: dict = {}
    for s in order:
        for n in ports.get(s, []):
            nets.setdefault(n, []).append(s)
    layer = layers_of(order, nets, driver)
    k = max(layer.values(), default=0)
    cols: list[list[Node]] = [[] for _ in range(k + 1)]
    box: dict = {}
    for s in order:
        box[s] = Node(layer=layer[s], sheet=s)
        cols[layer[s]].append(box[s])
    lo = {n: min(layer[s] for s in ss) for n, ss in nets.items()}
    hi = {n: max(layer[s] for s in ss) for n, ss in nets.items()}
    lane: dict = {}
    for n in sorted(nets, key=lambda n: n.name):
        if len(nets[n]) < 2:
            out.open.add(n)                              # one sheet only: the other end is on the top sheet itself
        for s in nets[n]:
            (box[s].right if layer[s] == lo[n] and len(nets[n]) > 1 else box[s].left).append(n)
        for l in range(lo[n] + 1, hi[n]):
            lane[(n, l)] = Node(layer=l, net=n)
            cols[l].append(lane[(n, l)])

    def nodes_of(n, l) -> list[Node]:
        """What carries net n in column l."""
        got = [box[s] for s in nets[n] if layer[s] == l]
        if (n, l) in lane:
            got.append(lane[(n, l)])
        return got

    nxt: dict = {}                                       # node -> nodes it is joined to in the next column
    prv: dict = {}
    for n in nets:
        for l in range(lo[n], hi[n]):
            src = [a for a in nodes_of(n, l) if not a.box or l == lo[n]]
            for a in src:
                for b in nodes_of(n, l + 1):
                    nxt.setdefault(a, []).append(b)
                    prv.setdefault(b, []).append(a)

    # ---- order within the columns: barycentre sweeps, the best order found is kept
    for c in cols:
        for i, nd in enumerate(c):
            nd.pos = i
    best = (_crossings(cols, nxt), [list(c) for c in cols])
    for sweep in range(8):
        rng = range(1, k + 1) if sweep % 2 == 0 else range(k - 1, -1, -1)
        nb = prv if sweep % 2 == 0 else nxt
        for l in rng:
            for i, nd in enumerate(cols[l]):
                peers = nb.get(nd, [])
                nd.pos = sum(p.pos for p in peers) / len(peers) if peers else float(i)
            cols[l].sort(key=lambda nd: nd.pos)
            for i, nd in enumerate(cols[l]):
                nd.pos = i
        c = _crossings(cols, nxt)
        if c < best[0]:
            best = (c, [list(col) for col in cols])
    cols = best[1]
    for c in cols:
        for i, nd in enumerate(c):
            nd.pos = i

    # ---- pin order: by where the net goes, so nets between two boxes stay parallel
    mean = lambda nodes: sum(p.pos for p in nodes) / len(nodes) if nodes else 1e6          # noqa: E731
    for c in cols:
        for nd in c:
            if nd.box:
                nd.right.sort(key=lambda n: (mean([b for b in nodes_of(n, nd.layer + 1)]), n.name))
    for c in cols:
        for nd in c:
            if not nd.box:
                continue

            def come(n):
                src = [a for a in nodes_of(n, nd.layer - 1) if not a.box or nd.layer - 1 == lo[n]]
                if not src:
                    return (1e6, 0, n.name)              # a net of this column only, or without a wire
                a = min(src, key=lambda a: a.pos)
                return (a.pos, a.right.index(n) if a.box else 0, n.name)
            nd.left.sort(key=come)

    # ---- sizes and places
    x = 0
    col_x, col_w = [], []
    for c in cols:
        for nd in c:
            if nd.box:
                nd.w, nd.h, nd.above = box_size(nd.sheet, len(nd.left), len(nd.right))
        col_w.append(max([nd.w for nd in c if nd.box] or [0]))
        for nd in c:
            if nd.box:
                nd.w = col_w[-1]
    terminals: dict = {}

    def src_ys(nd: Node) -> list[int]:
        """Heights at which the nets of a node arrive from the column before."""
        ys = []
        for n in (nd.left if nd.box else [nd.net]):
            for a in nodes_of(n, nd.layer - 1):
                if a.box and nd.layer - 1 != lo[n]:
                    continue
                want = a.pin_y(n, "r") - (2 + PITCH * nd.left.index(n) if nd.box else 0)
                ys.append(want)
        return ys

    for l, c in enumerate(cols):
        y = 0
        for nd in c:
            top = y + (nd.above if nd.box else 0)
            ys = sorted(v for v in src_ys(nd) if top <= v <= top + ALIGN) if l else []
            if ys:
                top = ys[0]                              # moved down until its first net arrives in a straight line
            nd.y = top
            y = top + (nd.h + nd.below + 2 if nd.box else PITCH)
            # a lane next to a box keeps clear of the texts of the box
            if not nd.box and c.index(nd) + 1 < len(c) and c[c.index(nd) + 1].box:
                y += 1
        out.height = max(out.height, y)

    # ---- channels
    for l in range(k + 1):
        col_x.append(x)
        for nd in cols[l]:
            nd.x = x
        xr = x + col_w[l]
        for nd in cols[l]:                               # lanes cross their column
            if not nd.box:
                out.wires.append((x, nd.y, xr, nd.y, nd.net))
        chan = []                                        # (net, left ys, right ys)
        for n in sorted(nets, key=lambda n: n.name):
            if n in out.open or not (lo[n] <= l <= hi[n]):
                continue
            lys = [a.pin_y(n, "r") for a in nodes_of(n, l) if not a.box or l == lo[n]]
            rys = [b.pin_y(n, "l") for b in nodes_of(n, l + 1)] if l < hi[n] else []
            if len(lys) + len(rys) >= 2:
                chan.append((n, sorted(lys), sorted(rys)))
        straight = [c for c in chan if len(c[1]) == 1 and c[1] == c[2]]
        bent = [c for c in chan if c not in straight]
        order_, dropped = _tracks(bent, straight)
        for n in dropped:
            out.open.add(n)
        width = max(8, PITCH * len(order_) + 4) if l < k or order_ else 0
        for n, lys, rys in straight:
            out.wires.append((xr, lys[0], xr + width, lys[0], n))
        for i, (n, lys, rys) in enumerate(order_):
            tx = xr + 3 + PITCH * i
            ys = lys + rys
            out.wires.append((tx, min(ys), tx, max(ys), n))
            out.wires += [(xr, y, tx, y, n) for y in lys] + [(tx, y, xr + width, y, n) for y in rys]
        x = xr + width
    out.width = x
    out.wires = [w for w in out.wires if w[4] not in out.open and (w[0], w[1]) != (w[2], w[3])]
    out.boxes = [nd for c in cols for nd in c if nd.box]
    return out


def _cost(order_: list, straight: list) -> tuple[int, int]:
    """(wires that would lie on one another, crossings) for tracks in this order, left to right."""
    bad = cross = 0
    span = [(min(l + r), max(l + r)) for _, l, r in order_]
    for i, (_, li, ri) in enumerate(order_):
        for j in range(i + 1, len(order_)):
            _, lj, rj = order_[j]
            # i is left of j: i's branches to the right and j's branches to the left pass the other's track;
            # at the same height they would lie on one another
            if set(ri) & set(lj):
                bad += 1
            cross += sum(1 for y in ri if span[j][0] < y < span[j][1])
            cross += sum(1 for y in lj if span[i][0] < y < span[i][1])
    for _, ls, _ in straight:
        cross += sum(1 for lo, hi in span if lo < ls[0] < hi)
    return bad, cross


def _pairs(bent: list, straight: list) -> tuple[dict, dict]:
    """What ``_cost`` adds up, once for every two nets of a channel: ``pair[a, b]`` = (wires on one
    another, crossings) if a's track is left of b's, and ``alone[a]`` = crossings of a's track with
    the straight wires. The cost of an order is the sum over its pairs, so moving one track changes
    it only by the pairs with the tracks it passes."""
    span = {id(c): (min(c[1] + c[2]), max(c[1] + c[2])) for c in bent}
    pair: dict = {}
    for a_ in bent:
        ra, sa = a_[2], span[id(a_)]
        sra = set(ra)
        for b_ in bent:
            if a_ is b_:
                continue
            lb, sb = b_[1], span[id(b_)]
            pair[id(a_), id(b_)] = (1 if sra.intersection(lb) else 0,
                                    sum(1 for y in ra if sb[0] < y < sb[1]) + sum(1 for y in lb if sa[0] < y < sa[1]))
    alone = {id(c): sum(1 for _, ls, _ in straight if span[id(c)][0] < ls[0] < span[id(c)][1]) for c in bent}
    return pair, alone


def _tracks(bent: list, straight: list) -> tuple[list, list]:
    """Order of the vertical tracks of a channel, and the nets that cannot have one.

    Three starting orders, each improved by moving one track at a time to the first place that
    lowers (wires on one another, crossings); the search is the one ``_cost`` would give, but a
    move is rated from the pairs it changes, which keeps a channel with a hundred nets fast."""
    dropped = []
    bent = list(bent)
    while True:
        pair, alone = _pairs(bent, straight)
        base = sum(alone.values())
        starts = [sorted(bent, key=lambda c: (min(c[1] + c[2]), c[0].name)),
                  sorted(bent, key=lambda c: (-max(c[1] + c[2]), c[0].name)),
                  sorted(bent, key=lambda c: (min(c[1] or c[2]), c[0].name))]
        best = None
        for cur in starts:
            n = len(cur)
            ids = [id(c) for c in cur]
            bad = sum(pair[ids[i], ids[j]][0] for i in range(n) for j in range(i + 1, n))
            cross = base + sum(pair[ids[i], ids[j]][1] for i in range(n) for j in range(i + 1, n))
            improved = True
            while improved:
                improved = False
                for i in range(n):
                    j = 0
                    while j < n:
                        a_ = ids[i]
                        hit = None
                        if j < i:                              # to the left: it passes ids[k..i-1]
                            db = dc = 0
                            left = [None] * i
                            for k in range(i - 1, -1, -1):
                                x, y = pair[a_, ids[k]], pair[ids[k], a_]
                                db, dc = db + x[0] - y[0], dc + x[1] - y[1]
                                left[k] = (db, dc)
                            hit = next((k for k in range(j, i) if left[k] < (0, 0)), None)
                            if hit is not None:
                                db, dc = left[hit]
                        if hit is None:                        # to the right: it passes ids[i+1..k]
                            db = dc = 0
                            for k in range(i + 1, n):
                                x, y = pair[ids[k], a_], pair[a_, ids[k]]
                                db, dc = db + x[0] - y[0], dc + x[1] - y[1]
                                if k >= j and (db, dc) < (0, 0):
                                    hit = k
                                    break
                        if hit is None:
                            break
                        cur.insert(hit, cur.pop(i))
                        ids.insert(hit, ids.pop(i))
                        bad, cross, improved = bad + db, cross + dc, True
                        j = hit + 1
            if best is None or (bad, cross) < best[0]:
                best = ((bad, cross), cur)
        if best is None or best[0][0] == 0:
            return (best[1] if best else []), dropped
        # two nets would lie on one another whatever the order: the one whose removal helps most gets no wire
        order_ = [id(c) for c in best[1]]
        without = {}
        for i, a_ in enumerate(order_):
            db = sum(pair[b_, a_][0] for b_ in order_[:i]) + sum(pair[a_, b_][0] for b_ in order_[i + 1:])
            dc = sum(pair[b_, a_][1] for b_ in order_[:i]) + sum(pair[a_, b_][1] for b_ in order_[i + 1:])
            without[a_] = (best[0][0] - db, best[0][1] - dc - alone[a_])
        worst = min(bent, key=lambda c: (without[id(c)], c[0].name))
        bent.remove(worst)
        dropped.append(worst[0])


def box_width(names: list[str], title: str, desc_w: float) -> int:
    longest = max([len(t) for t in names] or [0])
    return max(26, math.ceil(longest * 2 * CHAR + 8), math.ceil(len(title) * 1.4) + 2, math.ceil(desc_w) + 1)
