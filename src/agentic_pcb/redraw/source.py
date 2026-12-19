"""Read a KiCad schematic as a circuit: parts, pins, nets, rails, blocks and notes.

Connectivity comes from KiCad itself (the XML netlist of ``kicad-cli``); the source drawing is
used for what a netlist does not carry: the library symbols, every field of every symbol, the
no-connect flags, the power flags, the frames with their titles and notes, and the title blocks.
Where the source has no frames, each sheet is one block.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..kicad import netlist as knl
from ..kicad import schematic as ksch
from ..readability.metrics import SheetNet, key
from . import library, sx
from .model import GROUND_NAME, RAIL_NAME, Block, Design, Net, Part, Pin, Rail, SheetModel

FLAG_VALUES = ("PWR_FLAG",)


class SourceError(Exception):
    pass


def _text_nodes(tree) -> list[dict]:
    out = []
    for n in sx.children(tree, "text"):
        at = sx.first(n, "at")
        eff = sx.first(n, "effects")
        font = sx.first(eff, "font") if eff else None
        size = float(sx.first(font, "size")[1]) if font and sx.first(font, "size") else 1.27
        bold = bool(font and (sx.first(font, "bold") is not None or "bold" in font))
        out.append({"text": str(n[1]), "x": float(at[1]), "y": float(at[2]), "size": size, "bold": bold})
    return out


def _rects(tree) -> list[tuple[float, float, float, float]]:
    out = []
    for r in sx.children(tree, "rectangle"):
        s, e = sx.first(r, "start"), sx.first(r, "end")
        x0, x1 = sorted((float(s[1]), float(e[1])))
        y0, y1 = sorted((float(s[2]), float(e[2])))
        if (x1 - x0) > 20 and (y1 - y0) > 15:            # a frame, not a small graphic
            out.append((x0, y0, x1, y1))
    return sorted(out, key=lambda b: (round(b[1] / 25), b[0]))       # reading order: rows, then left to right


def _inside(b, x, y) -> bool:
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def _lib_fields(node) -> dict:
    out = {}
    for p in sx.children(node, "property"):
        at = sx.first(p, "at") or ["at", "0", "0", "0"]
        eff = sx.first(p, "effects")
        j = sx.first(eff, "justify") if eff else None
        hidden = sx.value(p, "hide") == "yes" or bool(eff and sx.value(eff, "hide") == "yes")
        out[str(p[1])] = (float(at[1]), float(at[2]), int(float(at[3])) if len(at) > 3 else 0,
                          tuple(str(x) for x in j[1:]) if j else (), hidden)
    return out


def load(root_sch: Path, work: Path, netlist: knl.Netlist | None = None) -> Design:
    root_sch = Path(root_sch)
    sch = ksch.load(root_sch)
    if sch.errors:
        raise SourceError("; ".join(sch.errors))
    nl = netlist or knl.load(root_sch, work)
    pin_net = nl.pin_net()
    # a no-connect mark may sit at the end of a wire, not on the pin: the netlist knows the pin
    open_pins = {(r, p) for nodes in nl.nets.values() if len(nodes) == 1 for r, p, t in nodes if t.endswith("+no_connect")}
    root_tree = sx.parse_file(root_sch)
    design = Design(name=root_sch.stem, root_file=root_sch.name, root_uuid=str(sx.value(root_tree, "uuid", "")),
                    version=str(sx.value(root_tree, "version", "20260306")))

    files = [s.path.resolve() for s in sch.sheets]
    if len(set(files)) != len(files):
        raise SourceError("a sheet file is used more than once; repeated sheets are not supported yet")

    # sheet symbols of every parent: name -> (uuid, page)
    sheet_syms: dict[str, tuple[str, str]] = {}
    trees = {}
    for s in sch.sheets:
        tree = root_tree if s.path.resolve() == root_sch.resolve() else sx.parse_file(s.path)
        trees[id(s)] = tree
        for n in sx.children(tree, "sheet"):
            props = {str(p[1]): str(p[2]) for p in sx.children(n, "property")}
            page = ""
            inst = sx.first(n, "instances")
            for proj in sx.children(inst, "project") if inst else []:
                for pth in sx.children(proj, "path"):
                    page = str(sx.value(pth, "page", ""))
            sheet_syms[f"{s.name.rstrip('/')}/{props.get('Sheetname', '')}"] = (str(sx.value(n, "uuid", "")), page)
    if any(s.depth > 1 for s in sch.sheets):
        raise SourceError("hierarchies deeper than one level are not supported yet")

    def net_of(name: str) -> Net:
        if name not in design.nets:
            design.nets[name] = Net(name=name, net_class=nl.net_class.get(name, ""))
        return design.nets[name]

    flags: list[tuple[SheetModel, object, object]] = []
    power_values: dict[str, tuple[str, list, object]] = {}
    hidden_supply: dict[tuple[str, str], str] = {}     # hidden supply pins: KiCad joins them to the net of their name
    for s in sch.sheets:
        tree = trees[id(s)]
        name = s.name.strip("/")
        paper = sx.first(tree, "paper")
        sm = SheetModel(name=name, file=s.path.name, path=s.name if s.name == "/" else s.name + "/",
                        uuid=str(sx.value(tree, "uuid", "")), title_block=sx.clone(sx.first(tree, "title_block")),
                        paper=str(paper[1]) if paper else "A4")
        sm.sheet_uuid, sm.page = sheet_syms.get(s.name, ("", "1" if s.depth == 0 else ""))
        ls = sx.first(tree, "lib_symbols")
        sm.lib_symbols = {str(n[1]): n for n in sx.children(ls, "symbol")} if ls else {}
        design.sheets.append(sm)

        raw_syms = sx.children(tree, "symbol")
        if len(raw_syms) != len(s.symbols):
            raise SourceError(f"{s.path.name}: symbol count differs between the two readers")
        rects = _rects(tree) if s.depth > 0 else []
        texts = _text_nodes(tree)
        blocks = [Block(title="", sheet=sm) for _ in rects]
        loose = Block(title="", sheet=sm)
        used = set()
        for bi, b in enumerate(rects):
            inside = [t for t in texts if _inside(b, t["x"], t["y"])]
            if inside:
                head = max(inside, key=lambda t: (t["bold"], t["size"], -t["y"]))
                blocks[bi].title = head["text"].replace("\n", " ")
                blocks[bi].notes = [t["text"] for t in sorted(inside, key=lambda t: t["y"]) if t is not head]
                used.update(id(t) for t in inside)
        sm.notes = [t["text"] for t in texts if id(t) not in used]
        if s.depth == 0:                       # a short text inside a sheet symbol describes that sheet
            for ss in s.sheets:
                box = (ss.x, ss.y, ss.x + ss.w, ss.y + ss.h)
                mine = [t for t in texts if _inside(box, t["x"], t["y"]) and id(t) not in used
                        and max(len(l) for l in t["text"].split("\n")) * t["size"] * 0.75 <= ss.w]
                if mine:
                    first = min(mine, key=lambda t: (t["y"], t["x"]))
                    sm.sheet_notes[ss.name] = first["text"]
                    used.add(id(first))
            sm.notes = [t["text"] for t in texts if id(t) not in used]
        ncs = {(round(x * 100), round(y * 100)) for x, y in s.no_connects}

        for order, (sym, raw) in enumerate(zip(s.symbols, raw_syms)):
            lib_node = sm.lib_symbols.get(str(sx.value(raw, "lib_name") or sym.lib_id))
            if sym.is_power:
                if sym.value in FLAG_VALUES:
                    flags.append((sm, s, sym))
                    design.flag_lib = (sym.lib_id, lib_node)
                elif sym.value not in power_values:
                    power_values[sym.value] = (sym.lib_id, lib_node, sym.lib)
                continue
            if sym.lib is None or lib_node is None:
                raise SourceError(f"{s.path.name}: no library symbol embedded for {sym.ref} ({sym.lib_id})")
            if sym.ref.startswith("#"):
                design.warnings.append(f"{sym.ref} ({sym.lib_id}) is a virtual symbol and was left out")
                continue
            # the body style the symbol is placed in (a De Morgan symbol has its pins once per style)
            style = sx.value(raw, "body_style") or sx.value(raw, "convert") or "1"
            geo = library.geometry(lib_node, int(style) if str(style).isdigit() else 1)
            body = geo.body.get(0, []) + geo.body.get(sym.unit, [])
            part = Part(ref=sym.ref, unit=sym.unit, lib_id=sym.lib_id, value=sym.value, raw=raw, body_mm=body,
                        sheet=sm, src_rot=int(sym.rot), src_mirror=sym.mirror, lib_fields=_lib_fields(lib_node),
                        units_total=sym.lib.unit_count, order=order)
            for lp in geo.pins:
                if lp.unit in (0, sym.unit) and lp.hidden and lp.etype == "power_in":
                    hidden_supply[(sym.ref, lp.number)] = lp.name
                if lp.unit not in (0, sym.unit) or lp.hidden:
                    continue
                pin = Pin(part=part, number=lp.number, name=lp.name, lx=lp.x, ly=lp.y, angle=int(lp.angle),
                          etype=lp.etype)
                x, y = sym.to_sheet(lp.x, lp.y)
                pin.nc = (round(x * 100), round(y * 100)) in ncs or (sym.ref, lp.number) in open_pins
                nname = pin_net.get((sym.ref, lp.number))
                # a lone pin that is left open has no net; one that carries a name (a label, a supply symbol) has
                nodes = nl.nets.get(nname, [])
                lone_open = len(nodes) == 1 and (nname.startswith("unconnected-") or nodes[0][2].endswith("+no_connect"))
                if nname is not None and not lone_open:
                    pin.net = net_of(nname)
                    pin.net.pins.append(pin)
                part.pins.append(pin)
            blk = next((blocks[i] for i, b in enumerate(rects) if _inside(b, sym.x, sym.y)), loose)
            part.block = blk
            blk.parts.append(part)
        if loose.parts:
            loose.title = "" if blocks else _plain_title(sm)
            blocks.append(loose)
        sm.blocks = [b for b in blocks if b.parts]

    for sm in design.sheets:
        _rehome(sm)

    # rails: nets drawn with power symbols in the source, and global nets named after a voltage
    for value, (lib_id, node, lib) in power_values.items():
        ys = [y for pts in lib.body.values() for _, y in pts] if lib else []
        drawn_up = (sum(ys) / len(ys) >= 0) if ys else True
        up = not (GROUND_NAME.search(value) or value.startswith("-"))
        design.rails[value] = Rail(value=value, lib_id=lib_id, up=up, flip=drawn_up != up)
    donors = [r for r in design.rails.values() if r.up and not r.flip]
    donor = next((r for r in donors if r.lib_id.startswith("power:")), donors[0] if donors else None)
    for s in design.sheets:
        for k, v in s.lib_symbols.items():
            design.all_libs.setdefault(k, v)
    for name, net in list(design.nets.items()):
        if name in design.rails:
            net.rail = design.rails[name]
        elif "/" not in name and RAIL_NAME.match(name) and donor is not None:
            # a supply drawn as a global label in the source: same symbol as the other supplies,
            # the net name is the value of the symbol
            up = not name.startswith("-")
            net.rail = design.rails[name] = Rail(value=name, lib_id=donor.lib_id, up=up,
                                                 flip=(not up) != donor.flip, synthesized=True)

    # a net that holds hidden supply pins must be drawn with the symbol of their name, or they fall off it
    for name, nodes in nl.nets.items():
        names = sorted({hidden_supply[(r, p)] for r, p, _ in nodes if (r, p) in hidden_supply})
        net = design.nets.get(name)
        if not names or net is None or (net.rail is not None and net.rail.value in names):
            continue
        rail = design.rails.get(names[0])
        if rail is None and donor is not None:
            up = not (GROUND_NAME.search(names[0]) or names[0].startswith("-"))
            rail = Rail(value=names[0], lib_id=donor.lib_id, up=up, flip=(not up) != donor.flip, synthesized=True)
        if len(names) > 1 or rail is None or names[0] in nl.nets or any(n.rail is rail for n in design.nets.values()):
            design.warnings.append(f"net {name}: hidden supply pins named {', '.join(names)} cannot be drawn on it")
            continue
        net.rail = design.rails[names[0]] = rail

    # power flags: which net does each one sit on?
    by_sheet: dict[int, SheetNet] = {}
    for sm, s, sym in flags:
        sn = by_sheet.setdefault(id(s), SheetNet(s))
        name = _flag_net(sn, sym, pin_net, nl, sm.path)
        if name:
            sm.flags.add(name)
        else:
            design.warnings.append(f"{sm.file}: a PWR_FLAG is on no known net and was dropped")
    return design


def _flag_net(sn: SheetNet, sym, pin_net: dict, nl: knl.Netlist, path: str) -> str | None:
    """The net a PWR_FLAG symbol sits on, by what it is wired to on its sheet."""
    me = [it for it in sn.items if it[1] == "power" and it[4][0] is sym]
    if not me:
        return None
    root = sn.uf.find(me[0][0])
    for it in sn.items:
        if sn.uf.find(it[0]) != root or it is me[0]:
            continue
        name = None
        if it[1] == "pin":
            name = pin_net.get((it[4][0].ref, it[4][1]))
        elif it[1] == "power" and it[4][0].value not in FLAG_VALUES:
            name = it[4][0].value
        elif it[1] == "label":
            lab = it[4]
            cands = [lab.text] if lab.kind == "global" else [path + lab.text, "/" + lab.text, lab.text]
            name = next((c for c in cands if c in nl.nets), None)
        if name:
            return name
    # a power symbol whose pin is hidden (libraries from before KiCad 6) still connects where the pin is
    for s in sn.sh.symbols:
        if not s.is_power or s.value in FLAG_VALUES:
            continue
        for _, _, x, y, p in s.pins():
            if not p.hidden:
                continue
            touching = [("w", j) for j in sn.ends.get(key(x, y), []) + sn.interior(x, y)] + list(sn.at_point.get(key(x, y), []))
            if any(sn.uf.find(t) == root for t in touching):
                return s.value
    return None


def marked_pins(root_sch: Path) -> set:
    """Pins (reference, number) that carry a no-connect mark in a drawing. Works for any hierarchy."""
    sch = ksch.load(Path(root_sch))
    trees: dict = {}
    out = set()
    for s in sch.sheets:
        if not s.no_connects:
            continue
        ncs = {(round(x * 100), round(y * 100)) for x, y in s.no_connects}
        if s.path not in trees:
            trees[s.path] = sx.parse_file(s.path)
        tree = trees[s.path]
        ls = sx.first(tree, "lib_symbols")
        libs = {str(n[1]): n for n in sx.children(ls, "symbol")} if ls else {}
        raws = sx.children(tree, "symbol")
        if len(raws) != len(s.symbols):
            continue
        for sym, raw in zip(s.symbols, raws):
            node = libs.get(str(sx.value(raw, "lib_name") or sym.lib_id))
            if sym.is_power or node is None:
                continue
            style = sx.value(raw, "body_style") or sx.value(raw, "convert") or "1"
            for lp in library.geometry(node, int(style) if str(style).isdigit() else 1).pins:
                if lp.unit in (0, sym.unit) and not lp.hidden:
                    x, y = sym.to_sheet(lp.x, lp.y)
                    if (round(x * 100), round(y * 100)) in ncs:
                        out.add((sym.ref, lp.number))
    return out


def power_hints(root_sch: Path, nl: knl.Netlist) -> tuple[dict, list]:
    """What a netlist does not say about the supplies of a drawing: the power symbols it uses
    (net name -> lib_id) and the nets that carry a PWR_FLAG. Works for any hierarchy."""
    sch = ksch.load(Path(root_sch))
    pin_net = nl.pin_net()
    rails: dict[str, str] = {}
    flagged: list[str] = []
    for s in sch.sheets:
        flags = []
        for sym in s.symbols:
            if not sym.is_power:
                continue
            if sym.value in FLAG_VALUES:
                flags.append(sym)
            else:
                rails.setdefault(sym.value, sym.lib_id)
        if flags:
            sn = SheetNet(s)
            for sym in flags:
                name = _flag_net(sn, sym, pin_net, nl, s.name if s.name == "/" else s.name + "/")
                if name and name not in flagged:
                    flagged.append(name)
    return rails, flagged


def _rehome(sm: SheetModel) -> None:
    """A part drawn in one frame whose every neighbour is in another frame moves there (units of
    a multi-unit part are often drawn together although they work in different stages)."""
    if len(sm.blocks) < 2:
        return
    for _ in range(3):
        moved = False
        for part in sm.parts():
            votes: dict = {}
            for p in part.pins:
                if p.net is None or len(p.net.pins) > 12:          # supplies and ground do not vote
                    continue
                for q in p.net.pins:
                    if q.part is not part and q.part.sheet is sm and q.part.ref != part.ref:
                        votes[id(q.part.block)] = votes.get(id(q.part.block), 0) + 1
            if not votes or id(part.block) in votes:
                continue
            best = max(sm.blocks, key=lambda b: votes.get(id(b), 0))
            part.block.parts.remove(part)
            best.parts.append(part)
            part.block = best
            moved = True
        if not moved:
            break
    sm.blocks = [b for b in sm.blocks if b.parts]


def _plain_title(sm: SheetModel) -> str:
    t = sx.value(sm.title_block, "title", "") if sm.title_block else ""
    return str(t) or sm.name


TRAILING_REFS = re.compile(r"\s*(\[[^\]]*\])\s*$")


def tidy_title_block(design: Design, max_chars: int = 60, replace: dict | None = None,
                     drop_comments: tuple[str, ...] = ()) -> list[str]:
    """Titles that overflow the title block, and comments that are no longer true.

    The project name is taken off sheet titles (the company field has it), a trailing
    ``[...]`` reference list moves to a free comment line, and comments matching
    ``drop_comments`` (regular expressions) are removed. Returns what was changed.
    """
    changes = []
    root_title = str(sx.value(design.root.title_block, "title", "")) if design.root.title_block else ""
    project = root_title.split(" - ")[0] if " - " in root_title else ""
    for sm in design.sheets:
        tb = sm.title_block
        if tb is None:
            continue
        for c in list(sx.children(tb, "comment")):
            text = str(c[2]) if len(c) > 2 else ""
            new = text
            for old, rep in (replace or {}).items():
                new = new.replace(old, rep)
            if any(re.search(p, new, re.I) for p in drop_comments):
                tb.remove(c)
                changes.append(f"{sm.file}: title-block comment {c[1]} removed: {text!r}")
            elif new != text:
                c[2] = sx.Q(new)
                changes.append(f"{sm.file}: title-block comment {c[1]}: {text!r} -> {new!r}")
        t = sx.first(tb, "title")
        if t is None or len(t) < 2:
            continue
        title = old_title = str(t[1])
        if sm is not design.root and project and title.startswith(project + " - "):
            title = title[len(project) + 3:]
        m = TRAILING_REFS.search(title)
        if len(title) > max_chars and m:
            used = {str(c[1]) for c in sx.children(tb, "comment")}
            free = next((n for n in ("2", "3", "5", "6", "7", "8", "9") if n not in used), None)
            if free:
                title = title[:m.start()]
                tb.append(["comment", free, sx.Q(f"References: {m.group(1)}")])
        if title != old_title:
            t[1] = sx.Q(title)
            changes.append(f"{sm.file}: title {old_title!r} -> {title!r}")
    return changes
