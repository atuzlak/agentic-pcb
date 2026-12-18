"""Are two schematics the same circuit?

Compares two KiCad netlists (see ``kicad.netlist``): the same components with the same value,
footprint, library symbol, fields and attributes, and the same partition of pins into nets.
Net *names* may differ (a redrawn schematic names a net after a sheet pin instead of a global
label, for example); the renames are reported, and ``strict_names`` turns them into
differences. Everything else is a difference, and any difference means "not equivalent".
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .kicad.netlist import Netlist

# fields KiCad adds from the drawing, not from the part
DRAWING_FIELDS = ("Sheetname", "Sheetfile")


@dataclass
class Difference:
    kind: str          # component_missing | component_extra | component_changed | net_split | net_short |
    #                    pin_missing | pin_extra | pin_type | net_class | net_renamed
    what: str
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.kind}: {self.what}" + (f" ({self.detail})" if self.detail else "")


@dataclass
class Comparison:
    differences: list[Difference] = field(default_factory=list)
    renamed: dict[str, str] = field(default_factory=dict)       # reference name -> candidate name
    components: int = 0
    nets: int = 0
    pins: int = 0

    @property
    def equivalent(self) -> bool:
        return not self.differences

    def summary(self) -> str:
        if self.equivalent:
            return (f"equivalent: {self.components} components, {self.nets} nets, {self.pins} pins"
                    + (f"; {len(self.renamed)} nets renamed" if self.renamed else ""))
        kinds: dict[str, int] = {}
        for d in self.differences:
            kinds[d.kind] = kinds.get(d.kind, 0) + 1
        return "NOT equivalent: " + ", ".join(f"{k} x{n}" for k, n in sorted(kinds.items()))

    def as_dict(self) -> dict:
        return {"equivalent": self.equivalent, "components": self.components, "nets": self.nets, "pins": self.pins,
                "differences": [{"kind": d.kind, "what": d.what, "detail": d.detail} for d in self.differences],
                "renamed": self.renamed}


def _pins(names) -> str:
    names = sorted(f"{r}.{p}" for r, p in names)
    return ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")


def compare(ref: Netlist, new: Netlist, strict_names: bool = False, compare_net_classes: bool = True,
            ignore_fields: tuple[str, ...] = DRAWING_FIELDS) -> Comparison:
    out = Comparison(components=len(ref.components), nets=len(ref.nets))
    D = out.differences

    # ---- components
    for r in sorted(set(ref.components) - set(new.components)):
        D.append(Difference("component_missing", r, f"{ref.components[r].value}"))
    for r in sorted(set(new.components) - set(ref.components)):
        D.append(Difference("component_extra", r, f"{new.components[r].value}"))
    for r in sorted(set(ref.components) & set(new.components)):
        a, b = ref.components[r], new.components[r]
        ch = []
        for attr in ("value", "footprint", "lib", "flags"):
            if getattr(a, attr) != getattr(b, attr):
                ch.append(f"{attr}: {getattr(a, attr)!r} -> {getattr(b, attr)!r}")
        fa = {k: v for k, v in a.fields.items() if k not in ignore_fields}
        fb = {k: v for k, v in b.fields.items() if k not in ignore_fields}
        for k in sorted(set(fa) | set(fb)):
            if fa.get(k) != fb.get(k):
                ch.append(f"field {k}: {fa.get(k)!r} -> {fb.get(k)!r}")
        if {u: tuple(sorted(p)) for u, p in a.units.items()} != {u: tuple(sorted(p)) for u, p in b.units.items()}:
            ch.append("units or pins of the symbol differ")
        if ch:
            D.append(Difference("component_changed", r, "; ".join(ch)))

    # ---- connectivity: the partition of pins into nets
    pa, pb = ref.pin_net(), new.pin_net()
    out.pins = len(pa)
    ta = {(r, p): t for nodes in ref.nets.values() for r, p, t in nodes}
    tb = {(r, p): t for nodes in new.nets.values() for r, p, t in nodes}
    common = [k for k in pa if k[0] in new.components]
    for k in sorted(set(common) - set(pb)):
        if len(ref.nets[pa[k]]) > 1:      # a pin alone on its net and a pin on no net are both unconnected
            D.append(Difference("pin_missing", f"{k[0]}.{k[1]}", f"was on {pa[k]}"))
    for k in sorted(k for k in set(pb) - set(pa) if k[0] in ref.components):
        if len(new.nets[pb[k]]) > 1:
            D.append(Difference("pin_extra", f"{k[0]}.{k[1]}", f"now on {pb[k]}"))
    for k in sorted(set(pa) & set(pb)):
        if ta[k] != tb[k]:
            D.append(Difference("pin_type", f"{k[0]}.{k[1]}", f"{ta[k]} -> {tb[k]}"))

    both = set(pa) & set(pb)
    a_sets = {n: frozenset((r, p) for r, p, _ in nodes if (r, p) in both) for n, nodes in ref.nets.items()}
    b_sets = {n: frozenset((r, p) for r, p, _ in nodes if (r, p) in both) for n, nodes in new.nets.items()}
    b_of = {k: n for n, s in b_sets.items() for k in s}
    a_of = {k: n for n, s in a_sets.items() for k in s}
    for n, s in sorted(a_sets.items()):
        if not s:
            continue
        parts: dict[str, set] = {}
        for k in s:
            parts.setdefault(b_of[k], set()).add(k)
        if len(parts) > 1:
            D.append(Difference("net_split", n, "in pieces: " + " | ".join(
                f"{bn}: {_pins(ks)}" for bn, ks in sorted(parts.items()))))
    for n, s in sorted(b_sets.items()):
        if not s:
            continue
        srcs = sorted({a_of[k] for k in s})
        if len(srcs) > 1:
            D.append(Difference("net_short", n, "joins " + " + ".join(srcs)))
    for n, s in sorted(a_sets.items()):
        if not s or len(s) < 2:
            continue
        bn = {b_of[k] for k in s}
        if len(bn) == 1:
            m = next(iter(bn))
            if b_sets[m] == s:
                if m != n:
                    out.renamed[n] = m
                    if strict_names:
                        D.append(Difference("net_renamed", n, f"-> {m}"))
                if compare_net_classes and ref.net_class.get(n, "") != new.net_class.get(m, ""):
                    D.append(Difference("net_class", n, f"{ref.net_class.get(n, '')!r} -> "
                                                        f"{new.net_class.get(m, '')!r} (as {m})"))
    return out


def markdown(c: Comparison, ref_name: str, new_name: str, max_items: int = 200) -> str:
    L = [f"# Netlist equivalence: {new_name} against {ref_name}", "", f"**{c.summary()}**", ""]
    if c.differences:
        L += ["## Differences", ""] + [f"- {d}" for d in c.differences[:max_items]]
        if len(c.differences) > max_items:
            L.append(f"- ... {len(c.differences) - max_items} more in the JSON report")
        L.append("")
    if c.renamed:
        L += ["## Renamed nets (same pins, other name; not a difference)", "", "| reference | redrawn |", "|---|---|"]
        L += [f"| `{a}` | `{b}` |" for a, b in sorted(c.renamed.items())]
        L.append("")
    return "\n".join(L)
