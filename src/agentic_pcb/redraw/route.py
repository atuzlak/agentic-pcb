"""Connectivity of a drawing, a small maze router for the connections the placement left open,
labels where a wire would be too long, and the clean-up of wires into segments and junctions.

All on the integer grid (50 mil). A wire may cross a wire of another net at a right angle; it never
runs along another wire, never turns on one, never touches a pin, a symbol or a text.
"""
from __future__ import annotations

import heapq
from collections import defaultdict

from .draw import Group, Label, LRect, Pend, Pwr, WRect, Wire
from .model import CHAR, D, L, R, U, Net

DIRS = (R, D, L, U)


class Conn:
    """Which points of a drawing are joined by wires. ``terminals`` are (x, y, net) of pins,
    power symbols and sheet pins."""

    def __init__(self, g: Group, terminals: list):
        self.g = g
        self.terminals = terminals
        self.parent: dict = {}
        pts = {(t[0], t[1]) for t in terminals} | {(p.x, p.y) for p in g.pends} | {(l.x, l.y) for l in g.labels}
        for w in g.wires:
            pts.add((w.x1, w.y1))
            pts.add((w.x2, w.y2))
        self.pts = pts
        for w in g.wires:
            self.add_wire(w)

    def find(self, a):
        p = self.parent
        p.setdefault(a, a)
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb

    def add_wire(self, w: Wire) -> None:
        a = (w.x1, w.y1)
        for c in w.points():
            if c in self.pts:
                self.union(a, c)

    def shorts(self) -> list[str]:
        """Pieces that hold pins of more than one net, or the name of another net (a name joins too)."""
        nets = defaultdict(set)
        for x, y, net in self.terminals:
            nets[self.find((x, y))].add(net.name)
        for l in self.g.labels:
            nets[self.find((l.x, l.y))].add(l.net.name)
        return [f"wires join {sorted(v)}" for v in nets.values() if len(v) > 1]

    def comp_nets(self) -> dict:
        out = {}
        for x, y, net in self.terminals:
            out[self.find((x, y))] = net
        for p in self.g.pends:
            out.setdefault(self.find((p.x, p.y)), p.net)
        return out


class _Point:
    """A connection point that is not a symbol pin (a sheet pin), for the checks below."""

    def __init__(self, net, x, y):
        self.net, self.x, self.y = net, x, y

    def __repr__(self) -> str:
        return f"sheet pin {self.net.short if self.net else '?'}"


def sanitize(g: Group, warnings: list, where: str = "", extra: list | None = None) -> int:
    """Last line of defence of the placement: a wire that would touch a pin or a wire of another
    net is taken out again (its two sides are then joined by name), and reported. Returns how many.
    ``extra``: more connection points as (x, y, net), e.g. sheet pins."""
    pins = {}
    for s in g.syms:
        for p in s.part.pins:
            pins.setdefault(s.pin_at(p), []).append(p)
    for x, y, net in extra or []:
        pins.setdefault((x, y), []).append(_Point(net, x, y))
    for at, ps in pins.items():
        if len({id(p.net) for p in ps}) > 1 or (len(ps) > 1 and ps[0].net is None):
            raise RuntimeError(f"{where}: pins of different nets on one point {at}: {ps}")
    for p in g.pwrs:
        pins.setdefault((p.x, p.y), []).append(p)
    h, v, ends = {}, {}, set()
    keep, out = [], 0
    for w in g.wires:
        pts = w.points()
        along, across = (h, v) if w.y1 == w.y2 else (v, h)
        bad = None
        for c in pts:
            t = pins.get(c)
            if t is not None and t[0].net is not w.net:
                bad = f"{t[0]} at {c}"
            elif c in along and along[c] is not w.net:
                bad = f"a wire of {along[c].name} at {c}"
            elif c in across and across[c] is not w.net and (c in ends or c in (pts[0], pts[-1])):
                bad = f"the end of a wire of {across[c].name} at {c}"
            if bad:
                break
        if bad:
            out += 1
            warnings.append(f"{where}: a wire of {w.net.name if w.net else '?'} "
                            f"({w.x1},{w.y1})-({w.x2},{w.y2}) would touch {bad}; replaced by labels")
            continue
        keep.append(w)
        for c in pts:
            along[c] = w.net
        ends.update((pts[0], pts[-1]))
    g.wires = keep
    if out:
        # an open end of a wire that was taken out must not be wired from: it may lie on the other net
        def own(p) -> bool:
            c = (p.x, p.y)
            t = pins.get(c)
            if t is not None:
                return t[0].net is p.net
            there = [d[c] for d in (h, v) if c in d]
            return bool(there) and all(n is p.net for n in there)
        g.pends = [p for p in g.pends if own(p)]
        g.labels = [l for l in g.labels if own(l)]      # a name on a wire that is gone would name what lies there now
    # a supply pin that lost its wire gets its symbol directly at the pin
    conn = Conn(g, [(x, y, ps[0].net) for (x, y), ps in pins.items() if ps[0].net is not None])
    fed = {(p.net, conn.find((p.x, p.y))) for p in g.pwrs}
    for (x, y), ps in sorted(pins.items()):
        net = ps[0].net
        if net is not None and net.rail is not None and (net, conn.find((x, y))) not in fed:
            g.pwrs.append(Pwr(net, x, y))
            fed.add((net, conn.find((x, y))))
            warnings.append(f"{where}: supply symbol of {net.name} placed directly on {ps[0]}")
    alive = {conn.find(at) for at, ps in pins.items() if not isinstance(ps[0], Pwr)}
    kinds = defaultdict(set)
    for p in g.pwrs:
        kinds[conn.find((p.x, p.y))].add(p.flag)
    alive |= {c for c, k in kinds.items() if len(k) == 2}            # a flag on a supply symbol
    g.pwrs = [p for p in g.pwrs if conn.find((p.x, p.y)) in alive]   # symbols whose wire was taken out
    return out


class Router:
    def __init__(self, g: Group, terminals: list, max_cost: int = 60, clear: float = 0.0):
        self.g = g
        self.conn = Conn(g, terminals)
        nets = self.conn.comp_nets()                 # the net of a wire is what it is connected to
        for w in g.wires:
            w.net = nets.get(self.conn.find((w.x1, w.y1)), w.net)
        self.max_cost = max_cost
        self.hard: set = set()
        self.soft: dict = defaultdict(set)
        pend_rect = {id(p.rect): p for p in g.pends if p.rect is not None}
        for r in g.rects:
            if isinstance(r, WRect):
                continue
            owner = pend_rect.get(id(r))
            m = 0.55 + clear if owner is None else 0.25      # a label keeps its own row, not the next pin's
            x0, x1 = int(-(-(r[0] - m) // 1)), int((r[2] + m) // 1)
            y0, y1 = int(-(-(r[1] - m) // 1)), int((r[3] + m) // 1)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    if owner is None:
                        self.hard.add((x, y))
                    else:
                        self.soft[(x, y)].add(id(owner))
        self.fixed = {(x, y) for x, y, _ in terminals} | {(l.x, l.y) for l in g.labels}
        self.reach = int(clear) + 2 if clear else 0        # cells a pin may cross to leave its own symbol
        self.h: dict = {}
        self.v: dict = {}
        self.ends: set = set()
        for w in g.wires:
            self.mark(w)
        b = g.bbox()
        xs = [b[0], b[2]] + [t[0] for t in terminals] + [p.x for p in g.pends]
        ys = [b[1], b[3]] + [t[1] for t in terminals] + [p.y for p in g.pends]
        self.box = (int(min(xs)) - 4, int(min(ys)) - 4, int(max(xs)) + 4, int(max(ys)) + 4)

    def mark(self, w: Wire) -> None:
        d = self.h if w.y1 == w.y2 else self.v
        for c in w.points():
            d[c] = w
        self.ends.add((w.x1, w.y1))
        self.ends.add((w.x2, w.y2))

    def route_all(self) -> int:
        """Wire pending points to the rest of their net where a short, clean path exists."""
        done = 0
        by_net = defaultdict(list)
        for p in self.g.pends:
            by_net[p.net].append(p)
        for net in sorted(by_net, key=lambda n: n.name):
            pends = by_net[net]
            progress = True
            while progress:
                progress = False
                for p in pends:
                    if getattr(p, "used", False):
                        continue
                    if self.route(p, pends):
                        progress = True
                        done += 1
        return done

    def route(self, p: Pend, pends: list) -> bool:
        conn = self.conn
        me = conn.find((p.x, p.y))
        goal_pend = {}
        for q in pends:
            if q is not p and conn.find((q.x, q.y)) != me:
                goal_pend[(q.x, q.y)] = q
        allowed = {id(p)} | {id(q) for q in goal_pend.values()}
        net = p.net
        if not goal_pend and not any(w.net is net and conn.find((w.x1, w.y1)) != me for w in self.g.wires):
            return False                               # nothing of this net to reach on this page
        max_cost = min(self.max_cost, p.limit)
        way_out = set()
        for q in [p] + list(goal_pend.values()):
            way_out.update((q.x + k * q.d[0], q.y + k * q.d[1]) for k in range(1, self.reach + 1))

        def wire_goal(c, d):
            for layer, ok in ((self.v, d[0] != 0), (self.h, d[1] != 0)):
                w = layer.get(c)
                if w is not None and w.net is net and ok and c not in self.ends \
                        and conn.find((w.x1, w.y1)) != me and c not in (self.h if layer is self.v else self.v):
                    return True
            return False

        start = (p.x, p.y)
        heap = [(0, 0, start, p.d, 0)]
        best = {(start, p.d): 0}
        prev = {}
        n = 0
        found = None
        x0, y0, x1, y1 = self.box
        while heap:
            cost, _, c, d, crossing = heapq.heappop(heap)
            if best.get((c, d), 1e9) < cost:
                continue
            if c != start:
                q = goal_pend.get(c)
                if (q is not None and d == (-q.d[0], -q.d[1]) and cost <= q.limit) or wire_goal(c, d):
                    found = (c, d)
                    break
                if q is not None:
                    continue
            for nd in DIRS:
                if nd == (-d[0], -d[1]):
                    continue
                if (c == start or crossing) and nd != d:
                    continue
                nc = (c[0] + nd[0], c[1] + nd[1])
                if not (x0 <= nc[0] <= x1 and y0 <= nc[1] <= y1):
                    continue
                q = goal_pend.get(nc)
                is_goal = (q is not None and nd == (-q.d[0], -q.d[1])) or wire_goal(nc, nd)
                cross = 0
                if not is_goal:
                    if nc in self.fixed or (nc in self.hard and nc not in way_out):
                        continue
                    owners = self.soft.get(nc)
                    if owners and not owners <= allowed:
                        continue
                    along, across = (self.h, self.v) if nd[0] else (self.v, self.h)
                    if nc in along:
                        continue
                    w = across.get(nc)
                    if w is not None:
                        if w.net is net or nc in self.ends:
                            continue
                        cross = 1
                ncost = cost + 1 + (3 if nd != d else 0) + 5 * cross
                if ncost > max_cost or best.get((nc, nd), 1e9) <= ncost:
                    continue
                best[(nc, nd)] = ncost
                prev[(nc, nd)] = (c, d)
                n += 1
                heapq.heappush(heap, (ncost, n, nc, nd, cross))
        if found is None:
            return False
        path = [found[0]]
        k = found
        while k in prev:
            k = prev[k]
            path.append(k[0])
        path.reverse()
        corners = [path[0]]
        for i in range(1, len(path) - 1):
            a, b, c = path[i - 1], path[i], path[i + 1]
            if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
                corners.append(b)
        corners.append(path[-1])
        for a, b in zip(corners, corners[1:]):
            self.g.wire(a[0], a[1], b[0], b[1], net)
            w = self.g.wires[-1]
            self.mark(w)
            conn.pts.update((a, b))
            conn.union(a, b)
        conn.union(start, path[-1])
        tw = self.v.get(path[-1]) if path[-1] not in goal_pend else None
        if path[-1] not in goal_pend:
            for layer in (self.h, self.v):
                w = layer.get(path[-1])
                if w is not None and w.net is net and (w.x1, w.y1) != path[-1]:
                    conn.union(path[-1], (w.x1, w.y1))
        p.used = True
        q = goal_pend.get(path[-1])
        if q is not None:
            q.used = True
        return True


def finish_nets(g: Group, terminals: list, needs_port, kind_of, warnings: list, stub: int = 2,
                keep_names=None) -> dict:
    """Give every piece of a net that is not wired to the rest a label. ``needs_port(net)``:
    the net leaves the sheet; ``kind_of(net)``: "local" or "hier". A net for which
    ``keep_names(net)`` holds, that is wired completely and shows its name nowhere, gets it written
    on one of its wires, so that the name the designer gave it is not replaced by one KiCad makes
    up. Returns statistics."""
    conn = Conn(g, terminals)
    comps = defaultdict(set)
    for x, y, net in terminals:
        if net.rail is None:                       # supplies are joined by their power symbols
            comps[net].add(conn.find((x, y)))
    pend_of = defaultdict(list)
    live = {c for cs in comps.values() for c in cs}
    for p in g.pends:
        if conn.find((p.x, p.y)) not in live:      # a piece of wire without a pin: nothing to name
            continue
        if not getattr(p, "used", False):
            pend_of[(p.net, conn.find((p.x, p.y)))].append(p)
    labelled = {(l.net, conn.find((l.x, l.y))) for l in g.labels}
    taken = {(t[0], t[1]) for t in terminals} | {(l.x, l.y) for l in g.labels}
    for s in g.syms:
        taken.update(s.pin_at(p) for p in s.part.pins)
    for w in g.wires:
        taken.update(w.points())
    stats = {"labels": 0, "wired_nets": 0}
    for net in sorted(comps, key=lambda n: n.name):
        cs = comps[net]
        port = needs_port(net)
        if len(cs) == 1 and not port:
            stats["wired_nets"] += 1
            if (keep_names is None or not keep_names(net) or net.name.startswith(("Net-(", "unconnected-"))
                    or any(l.net is net for l in g.labels) or _name_on_wire(g, net)):
                continue
            if sum(1 for t in terminals if t[2] is net) > 1:
                warnings.append(f"{net.name} is drawn as wires with no room for its name; KiCad will name it after a pin")
                continue
            # a name on a single pin: the pin stays connected to something, as in the source
        kind = kind_of(net)
        for c in sorted(cs):
            if (net, c) in labelled and not port:
                continue
            if port and any(l.net is net and l.kind == "hier" and conn.find((l.x, l.y)) == c for l in g.labels):
                continue
            cands = pend_of.get((net, c), [])
            if cands:
                p = sorted(cands, key=lambda p: (p.rect is None, p.d[0] == 0, p.x if p.d == R else -p.x))[0]
                n = stub                                # the stub must not reach anything else
                while n and any((p.x + k * p.d[0], p.y + k * p.d[1]) in taken for k in range(1, n + 2)):
                    n -= 1
                ax, ay = p.x + n * p.d[0], p.y + n * p.d[1]
                if n:
                    g.wire(p.x, p.y, ax, ay, net)
                    taken.update((p.x + k * p.d[0], p.y + k * p.d[1]) for k in range(1, n + 1))
                else:
                    warnings.append(f"label for {net.name} sits directly on its pin or wire at {(ax, ay)}")
                g.labels.append(Label(net, ax, ay, p.d, kind))
            else:
                pt = next(((x, y) for x, y, n in terminals if n is net and conn.find((x, y)) == c), None)
                if pt is None:
                    continue
                g.labels.append(Label(net, pt[0], pt[1], R, kind))
                warnings.append(f"label for {net.name} sits directly on a pin at {pt}")
            stats["labels"] += 1
    g.pends = []
    conn = Conn(g, terminals)
    live = {conn.find((x, y)) for x, y, _ in terminals}
    g.labels = [l for l in g.labels if conn.find((l.x, l.y)) in live]
    return stats


def _name_on_wire(g: Group, net: Net, margin: float = 0.6) -> bool:
    """Write the name of a net above one of its horizontal wires, where the text is clear of
    everything else. The frame of the block and the room that was kept for a name on this very
    wire are no obstacles."""
    w = len(net.short) * CHAR + 0.4
    segs = [(min(x.x1, x.x2), max(x.x1, x.x2), x.y1) for x in g.wires if x.net is net and x.y1 == x.y2]

    def clear(q0, q1, q2, q3, y) -> bool:
        for r in g.rects:
            if isinstance(r, WRect):
                mx = my = 0.0
            elif isinstance(r, LRect):
                if r[1] < y < r[3]:
                    continue                           # room kept on this wire
                mx, my = margin, 0.0
            else:
                if r[0] <= q0 and r[1] <= q1 and r[2] >= q2 and r[3] >= q3:
                    continue                           # the frame round the block
                mx = my = margin
            if q0 - mx < r[2] and q2 + mx > r[0] and q1 - my < r[3] and q3 + my > r[1]:
                return False
        return True

    for x0, x1, y in sorted(segs, key=lambda s: (-(s[1] - s[0]), s[2], s[0])):
        ax = int(-(-x0 // 1))                           # first grid point on the wire
        while ax + w <= x1:
            if clear(ax, y - 1.55, ax + w, y - 0.45, y):
                g.labels.append(Label(net, ax, y, R, "local", tag=True))
                g.rects.append(LRect([ax, y - 1.55, ax + w, y - 0.2]))
                return True
            ax += 1
    return False


def normalize(g: Group, terminals: list) -> tuple[list, list, int]:
    """Wires as maximal straight segments between nodes, the junction dots, and the number of
    four-way junctions. Wires of one net are merged; crossings of different nets stay crossings."""
    conn = Conn(g, terminals)
    term = {(t[0], t[1]) for t in terminals}
    keep = term | {(l.x, l.y) for l in g.labels}
    edges = defaultdict(set)
    for w in g.wires:
        pts = w.points()
        root = conn.find((w.x1, w.y1))
        for a, b in zip(pts, pts[1:]):
            edges[root].add((min(a, b), max(a, b)))
    segs, dots, four = [], [], 0
    for root in sorted(edges):
        adj = defaultdict(list)
        for a, b in edges[root]:
            adj[a].append(b)
            adj[b].append(a)
        loose = [pt for pt, nb in adj.items() if len(nb) == 1 and pt not in keep]
        while loose:                                 # wire ends that lead nowhere are taken back
            pt = loose.pop()
            if len(adj.get(pt, ())) != 1 or pt in keep:
                continue
            other = adj.pop(pt)[0]
            adj[other].remove(pt)
            if len(adj[other]) == 1 and other not in keep:
                loose.append(other)
            elif not adj[other]:
                del adj[other]
        nodes = set()
        for pt, nb in adj.items():
            straight = len(nb) == 2 and (nb[0][0] + nb[1][0] == 2 * pt[0]) and (nb[0][1] + nb[1][1] == 2 * pt[1])
            if not straight or pt in term:
                nodes.add(pt)
            deg = len(nb) + (1 if pt in term else 0)
            if deg >= 3:
                dots.append(pt)
            if deg >= 4:
                four += 1
        seen = set()
        for a in sorted(nodes):
            for b in sorted(adj[a]):
                if (a, b) in seen:
                    continue
                p, q = a, b
                seen.add((p, q))
                while q not in nodes:
                    nxt = [n for n in adj[q] if n != p][0]
                    p, q = q, nxt
                seen.add((q, p))
                segs.append((a, q))
    return segs, sorted(set(dots)), four
