"""Write a laid-out sheet as a KiCad schematic file.

Symbols are the source's own nodes (every field, uuid and instance path kept, so a board made from
the source still belongs to the redrawn schematic); only position, orientation and the places of
the visible fields change. Power symbols, wires, junctions, labels, frames and notes are new.
"""
from __future__ import annotations

import uuid as _uuid
from pathlib import Path

from . import sx
from .draw import Group
from .model import D, G, L, R, U, Design, SheetModel, xform
from .route import normalize

NS = _uuid.UUID("6f0f3c0a-6c57-4f0e-9d7e-5d1d1c9f2a10")
ANGLE = {R: 0, U: 90, L: 180, D: 270}
FONT = ["font", ["size", "1.27", "1.27"]]


def mm(v: float) -> str:
    return sx.num(round(v * G, 4))


class Ids:
    def __init__(self, scope: str):
        self.scope = scope
        self.n = 0

    def __call__(self, kind: str = "") -> sx.Q:
        self.n += 1
        return sx.Q(str(_uuid.uuid5(NS, f"{self.scope}/{kind}/{self.n}")))


def _effects(just: str = "", size: float = 1.27, bold: bool = False, hide: bool = False, vert: str = "") -> list:
    font = ["font", ["size", sx.num(size), sx.num(size)]]
    if bold:
        font.append(["bold", "yes"])
    e = ["effects", font]
    j = [x for x in ({"l": "left", "r": "right"}.get(just, ""), vert) if x]
    if j:
        e.append(["justify", *j])
    if hide:
        e.append(["hide", "yes"])
    return e


def symbol_node(s) -> list:
    part = s.part
    n = sx.clone(part.raw)
    sx.set_child(n, ["at", mm(s.x), mm(s.y), str(s.rot)])
    sx.drop(n, "mirror")
    if s.mirror:
        n.insert(next(i for i, c in enumerate(n) if isinstance(c, list) and c[0] == "at") + 1, ["mirror", s.mirror])
    sx.drop(n, "fields_autoplaced")
    pos = {f.name: f for f in s.fields}
    for p in sx.children(n, "property"):
        f = pos.get(str(p[1]))
        if f is None:
            sx.set_child(p, ["at", mm(s.x), mm(s.y), "0"])
            continue
        flipped = (s.rot in (90, 180)) != (s.mirror == "y")
        just = {"l": "r", "r": "l"}.get(f.just, f.just) if flipped else f.just
        sx.set_child(p, ["at", sx.num(round(f.x * G, 3)), sx.num(round(f.y * G, 3)), "90" if s.rot in (90, 270) else "0"])
        eff = sx.first(p, "effects")
        hidden = sx.value(p, "hide") == "yes" or bool(eff and sx.value(eff, "hide") == "yes")
        font = sx.first(eff, "font") if eff else None
        e = ["effects", sx.clone(font) if font else list(FONT)]
        if just in ("l", "r"):
            e.append(["justify", "left" if just == "l" else "right"])
        if eff and sx.value(eff, "hide") == "yes":
            e.append(["hide", "yes"])
        sx.set_child(p, e)
        del hidden
    return n


def power_node(design: Design, sheet: SheetModel, libs: dict, p, ref: str, ids: Ids, path: str) -> tuple[list, str]:
    if p.flag:
        lib_id, value, rot = design.flag_lib[0], "PWR_FLAG", 0
    else:
        rail = p.net.rail
        lib_id, value, rot = rail.lib_id, rail.value, 180 if rail.flip else 0
    lib = libs[lib_id]
    fields = {str(c[1]): c for c in sx.children(lib, "property")}
    at = sx.first(fields.get("Value", []), "at") if "Value" in fields else None
    vx, vy = xform(float(at[1]), float(at[2]), rot, "") if at else (0.0, -3.5)
    x, y = p.x * G, p.y * G
    angle, eff = "0", _effects()
    if getattr(p, "side", 0) and not p.flag and at:
        # turned on its side: the name follows the symbol on the same line
        rot = next((r for r in (90, 270) if xform(float(at[1]), float(at[2]), r, "")[0] * p.side > 0), 90)
        reach = max(abs(float(at[1])), abs(float(at[2])))
        vx, vy = p.side * (reach - 0.6), 0.0
        just = "l" if p.side > 0 else "r"
        if rot == 90:                               # KiCad turns the text with the symbol
            just = {"l": "r", "r": "l"}[just]
        angle, eff = "90", _effects(just)
    n = ["symbol", ["lib_id", sx.Q(lib_id)], ["at", mm(p.x), mm(p.y), str(rot)], ["unit", "1"],
         ["exclude_from_sim", "no"], ["in_bom", "no" if p.flag else "yes"], ["on_board", "yes"], ["dnp", "no"],
         ["uuid", ids("pwr")],
         ["property", sx.Q("Reference"), sx.Q(ref), ["at", mm(p.x), mm(p.y), "0"], _effects(hide=True)],
         ["property", sx.Q("Value"), sx.Q(value), ["at", sx.num(round(x + vx, 3)), sx.num(round(y + vy, 3)), angle],
          eff]]
    for name in ("Footprint", "Datasheet", "Description"):
        text = str(fields[name][2]) if name in fields and name == "Description" else ""
        n.append(["property", sx.Q(name), sx.Q(text), ["at", mm(p.x), mm(p.y), "0"], _effects(hide=True)])
    n.append(["pin", sx.Q("1"), ["uuid", ids("pin")]])
    n.append(["instances", ["project", sx.Q(design.name), ["path", sx.Q(path), ["reference", sx.Q(ref)], ["unit", "1"]]]])
    return n, lib_id


def sheet_tree(design: Design, sheet: SheetModel, g: Group, terminals: list, libs: dict, paper: str,
               boxes: list | None = None, shape_of=None, sheet_no: int = 0) -> tuple[list, dict]:
    """The (kicad_sch ...) tree of one sheet. ``boxes``: sheet symbols of a root sheet."""
    ids = Ids(sheet.file)
    is_root = sheet is design.root
    path = f"/{design.root_uuid}" if is_root else f"/{design.root_uuid}/{sheet.sheet_uuid}"
    items: list = []
    used_libs: dict = {}
    for f in g.frames:
        items.append(["rectangle", ["start", mm(f.x0), mm(f.y0)], ["end", mm(f.x1), mm(f.y1)],
                      ["stroke", ["width", "0.15"], ["type", "dash"]], ["fill", ["type", "none"]], ["uuid", ids("frame")]])
    for t in g.notes:
        items.append(["text", sx.Q(t.text), ["exclude_from_sim", "no"], ["at", mm(t.x), mm(t.y), "0"],
                      _effects("l", t.size, t.bold, vert="top"), ["uuid", ids("text")]])
    segs, dots, four = normalize(g, terminals)
    for x, y in dots:
        items.append(["junction", ["at", mm(x), mm(y)], ["diameter", "0"], ["color", "0", "0", "0", "0"],
                      ["uuid", ids("junction")]])
    for c in g.ncs:
        items.append(["no_connect", ["at", mm(c.x), mm(c.y)], ["uuid", ids("nc")]])
    for a, b in segs:
        items.append(["wire", ["pts", ["xy", mm(a[0]), mm(a[1])], ["xy", mm(b[0]), mm(b[1])]],
                      ["stroke", ["width", "0"], ["type", "default"]], ["uuid", ids("wire")]])
    for l in g.labels:
        ang = ANGLE[l.d]
        side = "left" if ang in (0, 90) else "right"
        if l.kind == "hier":
            items.append(["hierarchical_label", sx.Q(l.text or l.net.short), ["shape", shape_of(l.net, sheet) if shape_of else "passive"],
                          ["at", mm(l.x), mm(l.y), str(ang)], ["effects", list(FONT), ["justify", side]],
                          ["uuid", ids("hlabel")]])
        else:
            items.append(["label", sx.Q(l.text or l.net.short), ["at", mm(l.x), mm(l.y), str(ang)],
                          ["effects", list(FONT), ["justify", side, "bottom"]], ["uuid", ids("label")]])
    for s in sorted(g.syms, key=lambda s: s.part.order):
        items.append(symbol_node(s))
        key = str(sx.value(s.part.raw, "lib_name") or s.part.lib_id)
        used_libs[key] = s.part.sheet.lib_symbols[key]
    npwr = nflag = 0
    for p in g.pwrs:
        if p.flag:
            nflag += 1
            ref = f"#FLG{sheet_no:02d}{nflag:02d}"
        else:
            npwr += 1
            ref = f"#PWR{sheet_no:02d}{npwr:03d}"
        node, lib_id = power_node(design, sheet, libs, p, ref, ids, path)
        items.append(node)
        used_libs[lib_id] = libs[lib_id]
    for b in boxes or []:
        sm = b["sheet"]
        n = ["sheet", ["at", mm(b["x"]), mm(b["y"])], ["size", mm(b["w"]), mm(b["h"])], ["exclude_from_sim", "no"],
             ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"], ["stroke", ["width", "0.1524"], ["type", "solid"]],
             ["fill", ["color", "0", "0", "0", "0"]], ["uuid", sx.Q(sm.sheet_uuid)],
             ["property", sx.Q("Sheetname"), sx.Q(sm.name), ["at", mm(b["x"]), sx.num(round(b["y"] * G - 0.7, 3)), "0"],
              ["effects", ["font", ["size", "1.6", "1.6"], ["bold", "yes"]], ["justify", "left", "bottom"]]],
             ["property", sx.Q("Sheetfile"), sx.Q(sm.file),
              ["at", mm(b["x"]), sx.num(round((b["y"] + b["h"]) * G + 0.6, 3)), "0"],
              ["effects", list(FONT), ["justify", "left", "top"]]]]
        for net, x, y, d in b["pins"]:
            n.append(["pin", sx.Q(b["names"].get(net, net.short)), shape_of(net, sm), ["at", mm(x), mm(y), str(ANGLE[d])],
                      ["uuid", ids("sheetpin")], ["effects", list(FONT), ["justify", "left" if d == L else "right"]]])
        n.append(["instances", ["project", sx.Q(design.name), ["path", sx.Q(f"/{design.root_uuid}"), ["page", sx.Q(sm.page)]]]])
        items.append(n)
    tree = ["kicad_sch", ["version", design.version], ["generator", sx.Q("agentic_pcb")],
            ["generator_version", sx.Q(design.generator_version)], ["uuid", sx.Q(sheet.uuid)], ["paper", sx.Q(paper)]]
    if sheet.title_block:
        tree.append(sheet.title_block)
    tree.append(["lib_symbols", *[used_libs[k] for k in sorted(used_libs)]])
    tree += items
    if is_root:
        tree.append(["sheet_instances", ["path", sx.Q("/"), ["page", sx.Q(sheet.page or "1")]]])
    tree.append(["embedded_fonts", "no"])
    stats = {"wires": len(segs), "junctions": len(dots), "four_way": four, "labels": len(g.labels),
             "power_symbols": npwr, "symbols": len(g.syms)}
    return tree, stats


def save(tree: list, path: Path) -> None:
    Path(path).write_text(sx.dump(tree) + "\n", encoding="utf-8")
