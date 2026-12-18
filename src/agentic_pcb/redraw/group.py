"""Functional blocks (and sheets) for a circuit that names none.

A block is grown around each IC, connector or other part with many connections: every other
part joins the nearest such part, counted in signal nets (supplies and wide nets do not count),
decoupling capacitors are dealt out to the ICs on their supply, and blocks too small to stand
alone join the block they are most connected to. Deterministic; hints in the input
(``block``/``sheet`` per part) always win over this.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque

from .model import Net, Part

WIDE = 12                      # a net with more pins than this does not hold a block together
RANK = {"U": 0, "IC": 0, "J": 2, "P": 2, "X": 2, "CN": 2, "Q": 3, "T": 3, "RV": 4, "SW": 4, "K": 4}


def is_seed(p: Part) -> bool:
    if p.prefix in ("U", "IC"):
        return bool(p.signal_nets()) or len(p.pins) > 4
    return len(p.signal_nets()) >= 4 or (p.prefix in ("J", "P", "X", "CN") and len(p.signal_nets()) > 2)


def _nets(p: Part) -> list[Net]:
    return [n for n in p.signal_nets() if len(n.pins) <= WIDE]


def title_of(parts: list[Part]) -> str:
    seeds = sorted((p for p in parts if is_seed(p)), key=lambda p: (RANK.get(p.prefix, 5), p.order))
    if not seeds:
        seeds = sorted((p for p in parts if p.prefix in RANK), key=lambda p: (RANK[p.prefix], p.order))
    seen, names = set(), []
    for p in seeds:
        if p.ref in seen:
            continue
        seen.add(p.ref)
        names.append(f"{p.ref} {p.value}".strip())
    if names:
        return ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
    refs = []
    for p in sorted(parts, key=lambda p: p.order):
        if p.ref not in refs:
            refs.append(p.ref)
    return ", ".join(refs[:4]) + (" ..." if len(refs) > 4 else "")


def auto_blocks(parts: list[Part], max_parts: int = 32, min_parts: int = 5) -> list[list[Part]]:
    """Partition the parts of one sheet into blocks, in drawing order."""
    parts = sorted(parts, key=lambda p: p.order)
    mine = set(parts)
    cluster: dict[Part, int] = {}
    seeds = [p for p in parts if is_seed(p)]
    for i, s in enumerate(seeds):
        cluster[s] = i
    q = deque(seeds)
    while q:                                             # every part joins the nearest seed
        p = q.popleft()
        for n in _nets(p):
            for pin in n.pins:
                o = pin.part
                if o in mine and o not in cluster:
                    cluster[o] = cluster[p]
                    q.append(o)
    nxt = len(seeds)
    for p in parts:                                      # networks without a seed
        if p in cluster or not _nets(p):
            continue
        cluster[p] = nxt
        q = deque([p])
        while q:
            a = q.popleft()
            for n in _nets(a):
                for pin in n.pins:
                    o = pin.part
                    if o in mine and o not in cluster:
                        cluster[o] = nxt
                        q.append(o)
        nxt += 1
    # supply-only parts (decoupling): dealt out to the seeds on their supply
    load: dict[tuple, int] = defaultdict(int)
    rest = []
    for p in parts:
        if p in cluster:
            continue
        done = False
        for n in p.rails():
            if not (n.rail.up or n.name.startswith("-")):
                continue
            cands = [x.part for x in n.pins if x.part in mine and x.part in cluster and is_seed(x.part)
                     and x.part.ref != p.ref]
            if cands:
                best = min(cands, key=lambda c: (load[(n, cluster[c])], c.order))
                load[(n, cluster[best])] += 1
                cluster[p] = cluster[best]
                done = True
                break
        if not done:
            rest.append(p)
    for p in rest:                                       # units of a part that is placed: with unit A
        sib = next((o for o in parts if o.ref == p.ref and o in cluster), None)
        if sib is not None:
            cluster[p] = cluster[sib]
    left = [p for p in rest if p not in cluster]
    groups: dict[int, list[Part]] = defaultdict(list)
    for p in parts:
        if p in cluster:
            groups[cluster[p]].append(p)
    # small blocks join the block they share most nets with
    while True:
        small = sorted((k for k, g in groups.items() if len(g) < min_parts), key=lambda k: (len(groups[k]), k))
        merged = False
        for k in small:
            votes: dict[int, float] = defaultdict(float)
            for p in groups[k]:
                for n in _nets(p):
                    for pin in n.pins:
                        o = pin.part
                        if o in cluster and cluster[o] != k:
                            votes[cluster[o]] += 1.0 / max(1, len(n.pins) - 1)
            cands = [(v, -j) for j, v in votes.items() if len(groups[j]) + len(groups[k]) <= max_parts]
            if not cands:
                continue
            j = -max(cands)[1]
            for p in groups.pop(k):
                cluster[p] = j
                groups[j].append(p)
            merged = True
            break
        if not merged:
            break
    out = [sorted(g, key=lambda p: p.order) for g in groups.values()]
    out.sort(key=lambda g: g[0].order)
    if left:
        out.append(left)
    return out


def auto_sheets(blocks: list[list[Part]], max_parts: int = 60) -> list[list[list[Part]]]:
    """Blocks dealt to sheets: connected blocks together, at most about ``max_parts`` a sheet."""
    todo = list(range(len(blocks)))
    owner = {p: i for i, b in enumerate(blocks) for p in b}
    link: dict[tuple[int, int], float] = defaultdict(float)
    for i, b in enumerate(blocks):
        for p in b:
            for n in _nets(p):
                for pin in n.pins:
                    j = owner.get(pin.part)
                    if j is not None and j != i:
                        link[(i, j)] += 1.0
    sheets: list[list[int]] = []
    while todo:
        cur = [todo.pop(0)]
        size = len(blocks[cur[0]])
        while todo:
            fits = [j for j in todo if size + len(blocks[j]) <= max_parts]
            if not fits:
                break
            best = max(fits, key=lambda j: (sum(link[(i, j)] for i in cur), -j))
            if sum(link[(i, best)] for i in cur) == 0 and size >= max_parts / 2:
                break
            cur.append(best)
            todo.remove(best)
            size += len(blocks[best])
        sheets.append(sorted(cur))
    return [[blocks[i] for i in s] for s in sheets]


def sheet_name(blocks: list[list[Part]], used: set[str]) -> str:
    big = max(blocks, key=len)
    seeds = sorted((p for p in big if is_seed(p)), key=lambda p: (RANK.get(p.prefix, 5), p.order))
    base = re.sub(r"[^a-z0-9]+", "_", (seeds[0].value if seeds else big[0].ref).lower()).strip("_") or "sheet"
    name, k = base, 1
    while name in used:
        k += 1
        name = f"{base}_{k}"
    used.add(name)
    return name
