"""A circuit that comes without a drawing: a KiCad XML netlist, or a circuit description.

Two inputs give the same thing, a ``Circuit`` (parts, nets, hints for sheets and blocks):

- a KiCad XML netlist (``kicad-cli sch export netlist --format kicadxml``, also what SKiDL and
  other generators can write): components with all fields, nets, sheet paths, no-connect flags;
- a circuit description in JSON or YAML that an agent can write by hand (see ``DESCRIPTION``).

``to_design`` turns it into the engine's ``Design`` with symbols from the KiCad libraries. Sheets
and blocks come from the hints where there are any (``sheet`` and ``block`` per part, or the
sheet paths of the netlist and a ``Block`` field), otherwise from ``group.py``. Units of a
multi-unit part go where their neighbours are.
"""
from __future__ import annotations

import json
import re
import textwrap
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..kicad import netlist as knl
from . import group, library, source, sx
from .model import GROUND_NAME, RAIL_NAME, Block, Design, Net, Part, Pin, Rail, SheetModel

DESCRIPTION = """\
name: preamp                      # project and file name
title: Microphone preamplifier    # title block of the top sheet (optional: rev, date, company)
symbols: [lib/my.kicad_sym]       # optional: library files or folders besides the installed ones
sheets:                           # optional: order, titles and notes of the sheets
  input: {title: Input stage, notes: ["Gain 20 dB"]}
blocks:                           # optional: title and notes of a block, by "sheet/block" or "block"
  input/buffer: {title: Hi-Z buffer}
parts:
  R1: {lib: "Device:R", value: 10k, footprint: "Resistor_SMD:R_0603_1608Metric", sheet: input, block: buffer,
       fields: {MPN: RC0603FR-0710KL}}
  U1: {lib: "Amplifier_Operational:TL072", sheet: input, block: buffer}
nets:
  IN: [J1.1, R1.1]                # net name: pins as REF.PIN (pin number)
  GND: [J1.2, U1.4]
no_connect: [U1.7]                # pins that are left open on purpose
power_flags: [GND]                # nets fed from outside the drawing (PWR_FLAG); "auto" = every supply without a source
rails: [VREF]                     # optional: more nets to draw with power symbols
net_classes: {Audio: [IN]}        # optional
"""

SUPPLY_NAME = re.compile(r"^\d+V\d*\w*$|^(VCC|VDD|VSS|VEE|VBUS|VBAT|AVDD|DVDD|AVCC|DVCC|VDDA|VSSA)\w*$")
BLOCK_FIELDS = ("Block", "block", "Group")
FLAG_NAMES = ("dnp", "exclude_from_bom", "exclude_from_board", "exclude_from_sim", "exclude_from_pos_files")
SUFFIXES = (".xml", ".json", ".yaml", ".yml")


class CircuitError(Exception):
    pass


@dataclass
class CPart:
    ref: str
    lib_id: str
    value: str | None = None
    footprint: str | None = None
    datasheet: str | None = None
    description: str | None = None
    fields: dict[str, str] = field(default_factory=dict)        # the user's own fields, in order
    flags: tuple[str, ...] = ()
    sheet: str = ""
    block: str = ""


@dataclass
class Circuit:
    name: str
    parts: dict[str, CPart] = field(default_factory=dict)
    nets: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    no_connect: set = field(default_factory=set)
    power_flags: list | str = field(default_factory=list)
    rails: list[str] = field(default_factory=list)
    title_block: dict = field(default_factory=dict)             # title, rev, date, company, comments {n: text}
    sheets: dict[str, dict] = field(default_factory=dict)       # name -> title, notes, description, title_block
    blocks: dict[str, dict] = field(default_factory=dict)       # "sheet/block" or "block" -> title, notes
    notes: list[str] = field(default_factory=list)
    net_classes: dict[str, list[str]] = field(default_factory=dict)
    net_class_of: dict[str, str] = field(default_factory=dict)
    symbols: list[Path] = field(default_factory=list)
    reference: knl.Netlist | None = None                        # the netlist the drawing is compared with
    origin: str = ""


def is_circuit_file(path: Path) -> bool:
    return Path(path).suffix.lower() in SUFFIXES


def load(path: Path) -> Circuit:
    path = Path(path)
    if path.suffix.lower() == ".xml":
        return from_xml(path)
    if path.suffix.lower() in (".json", ".yaml", ".yml"):
        return from_description(path)
    raise CircuitError(f"{path.name}: not a netlist (.xml) or a circuit description (.json, .yaml)")


# ---------------------------------------------------------------- KiCad XML netlist

def _sheet_names(paths: list[str]) -> dict[str, str]:
    """Sheet paths ("/a/b/") -> flat, unique sheet names; the root is ""."""
    parts = {p: [x for x in p.split("/") if x] for p in paths}
    last = [v[-1] for v in parts.values() if v]
    out = {}
    for p, v in parts.items():
        out[p] = "" if not v else (v[-1] if last.count(v[-1]) == 1 else "_".join(v))
    return out


def from_xml(path: Path) -> Circuit:
    nl = knl.read_xml(path)
    root = ET.parse(path).getroot()
    src = root.findtext("design/source", "") or ""
    name = Path(src).stem if src else re.sub(r"\.netlist$", "", Path(path).stem)
    c = Circuit(name=name or "circuit", reference=nl, origin=str(path))
    paths = [s.get("name", "/") for s in root.iterfind("design/sheet")]
    paths += [comp.sheet for comp in nl.components.values() if comp.sheet not in paths]
    names = _sheet_names(paths)
    for s in sorted(root.iterfind("design/sheet"), key=lambda s: int(s.get("number", "0") or 0)):
        tb = s.find("title_block")
        d = {"title": "", "rev": "", "date": "", "company": "", "comments": {}}
        if tb is not None:
            for k in ("title", "rev", "date", "company"):
                d[k] = tb.findtext(k, "") or ""
            d["comments"] = {int(x.get("number", "0")): x.get("value", "") for x in tb.iterfind("comment")
                             if x.get("value")}
        sname = names.get(s.get("name", "/"), "")
        if sname == "":
            c.title_block = d
        else:
            c.sheets[sname] = {"title_block": d, "title": d["title"], "description": d["title"]}
    for ref, comp in nl.components.items():
        own = {k: v for k, v in comp.fields.items() if k not in ("Footprint", "Datasheet", "Description")}
        blk = next((own[k] for k in BLOCK_FIELDS if own.get(k)), "")
        c.parts[ref] = CPart(ref=ref, lib_id=comp.lib.lstrip(":"), value=comp.value, footprint=comp.footprint,
                             datasheet=comp.fields.get("Datasheet", ""), description=comp.fields.get("Description", ""),
                             fields=own, flags=comp.flags, sheet=names.get(comp.sheet, ""), block=blk)
    for nname, nodes in nl.nets.items():
        c.nets[nname] = [(r, p) for r, p, _ in nodes]
        for r, p, t in nodes:
            if t.endswith("+no_connect"):
                c.no_connect.add((r, p))
        if nl.net_class.get(nname, "") not in ("", "Default"):
            c.net_class_of[nname] = nl.net_class[nname]
    return c


# ---------------------------------------------------------------- circuit description

def _pin_ref(text: str) -> tuple[str, str]:
    ref, sep, pin = str(text).partition(".")
    if not sep or not ref or not pin:
        raise CircuitError(f"'{text}' is not of the form REF.PIN")
    return ref, pin


def from_description(path: Path) -> Circuit:
    text = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.lower() == ".json":
        data = json.loads(text)
    else:
        import yaml
        data = yaml.safe_load(text)
    if not isinstance(data, dict) or not isinstance(data.get("parts"), dict) or not isinstance(data.get("nets"), dict):
        raise CircuitError(f"{Path(path).name}: a circuit description needs 'parts' and 'nets' (see `agentic-pcb redraw "
                           "--describe`)")
    c = Circuit(name=str(data.get("name") or Path(path).stem), origin=str(path))
    c.title_block = {"title": str(data.get("title", c.name)), "rev": str(data.get("rev", "")),
                     "date": str(data.get("date", "")), "company": str(data.get("company", "")),
                     "comments": {int(k): str(v) for k, v in (data.get("comments") or {}).items()}}
    c.symbols = [(Path(path).parent / p) if not Path(p).is_absolute() else Path(p) for p in data.get("symbols") or []]
    for sname, s in (data.get("sheets") or {}).items():
        c.sheets[str(sname)] = dict(s or {})
    c.blocks = {str(k): dict(v or {}) for k, v in (data.get("blocks") or {}).items()}
    c.notes = [str(n) for n in data.get("notes") or []]
    for ref, p in data["parts"].items():
        p = p or {}
        lib_id = p.get("lib") or p.get("lib_id") or p.get("symbol")
        if not lib_id:
            raise CircuitError(f"part {ref}: no library symbol ('lib: Library:Symbol')")
        opt = lambda k: None if p.get(k) is None else str(p[k])       # noqa: E731
        flags = tuple(f for f in FLAG_NAMES if p.get(f))
        c.parts[str(ref)] = CPart(ref=str(ref), lib_id=str(lib_id), value=opt("value"), footprint=opt("footprint"),
                                  datasheet=opt("datasheet"), description=opt("description"),
                                  fields={str(k): str(v) for k, v in (p.get("fields") or {}).items()}, flags=flags,
                                  sheet=str(p.get("sheet") or ""), block=str(p.get("block") or ""))
    for nname, pins in data["nets"].items():
        c.nets[str(nname)] = [_pin_ref(x) for x in pins or []]
    c.no_connect = {_pin_ref(x) for x in data.get("no_connect") or []}
    pf = data.get("power_flags") or []
    c.power_flags = "auto" if pf == "auto" else [str(x) for x in pf]
    c.rails = [str(x) for x in data.get("rails") or []]
    c.net_classes = {str(k): [str(x) for x in v or []] for k, v in (data.get("net_classes") or {}).items()}
    for cls, nets in c.net_classes.items():
        for n in nets:
            c.net_class_of[n] = cls
    return c


# ---------------------------------------------------------------- circuit -> design

def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "sheet"


def _title_block(d: dict, title: str = "") -> list:
    tb = ["title_block", ["title", sx.Q(d.get("title") or title)]]
    for k in ("date", "rev", "company"):
        if d.get(k):
            tb.append([k, sx.Q(str(d[k]))])
    for n, text in sorted((d.get("comments") or {}).items()):
        tb.append(["comment", str(n), sx.Q(str(text))])
    return tb


def _rail(libs: library.SymbolLibs, value: str, donors: dict) -> Rail | None:
    """The power symbol for a supply net: the library's own if it has one of that name."""
    lib_id = f"power:{value}"
    synth = False
    ground = bool(GROUND_NAME.search(value))
    up = not (ground or value.startswith("-"))
    if not libs.has(lib_id):
        synth = True
        lib_id = next((d for d in (donors["gnd"] if ground else donors["down"] if not up else donors["up"])
                       if libs.has(d)), "")
        if not lib_id:
            return None
    lib = library.geometry(libs.get(lib_id))
    ys = [y for pts in lib.body.values() for _, y in pts]
    drawn_up = (sum(ys) / len(ys) >= 0) if ys else True
    return Rail(value=value, lib_id=lib_id, up=up, flip=drawn_up != up, synthesized=synth)


DONORS = {"gnd": ["power:GND"], "up": ["power:+5V", "power:VCC"], "down": ["power:-5V", "power:VEE"]}


def to_design(c: Circuit, libs: library.SymbolLibs, opts: dict | None = None) -> Design:
    opts = opts or {}
    name = _safe(str(opts.get("name") or c.name))
    marked = set(opts.get("marked_pins") or ())     # no-connect marks of the drawing the netlist came from
    design = Design(name=name, root_file=f"{name}.kicad_sch", root_uuid=library.new_uuid(name, "root"))
    design.from_netlist = True
    root = SheetModel(name="", file=design.root_file, path="/", uuid=design.root_uuid, page="1", paper="A4",
                      title_block=_title_block(c.title_block, c.name))
    root.notes = list(c.notes)
    design.sheets.append(root)
    by_name: dict[str, SheetModel] = {"": root}

    def sheet(sname: str) -> SheetModel:
        if sname not in by_name:
            info = c.sheets.get(sname, {})
            tb = dict(info.get("title_block") or {})
            if not tb:
                tb = {k: c.title_block.get(k, "") for k in ("rev", "date", "company")}
                tb["title"] = str(info.get("title") or sname)
                tb["comments"] = {2: f"Sheet: {sname}"}
            sm = SheetModel(name=sname, file=f"{_safe(sname)}.kicad_sch", path=f"/{sname}/",
                            uuid=library.new_uuid(name, "sheet", sname), sheet_uuid=library.new_uuid(name, "sym", sname),
                            page=str(len(by_name) + 1), paper="A4", title_block=_title_block(tb, sname))
            sm.notes = [str(n) for n in info.get("notes") or []]
            desc = str(info.get("description") or info.get("title") or "")
            if desc and desc != sname:
                root.sheet_notes[sname] = "\n".join(textwrap.wrap(desc, 38))
            by_name[sname] = sm
            design.sheets.append(sm)
        return by_name[sname]

    for sname in c.sheets:
        sheet(sname)

    # ---- parts and pins
    pin_of: dict[tuple[str, str], list[Pin]] = {}
    hidden: dict[tuple[str, str], object] = {}
    units: dict[str, list[Part]] = {}
    shared: dict[str, list] = {}
    for order, cp in enumerate(c.parts.values()):
        try:
            node = libs.get(cp.lib_id)
        except library.LibraryError as e:
            raise CircuitError(f"{cp.ref}: {e}") from None
        lib = library.geometry(node)
        shared[cp.lib_id] = node
        sm = sheet(cp.sheet) if cp.sheet else root
        if cp.value is None:
            cp.value = next((str(p[2]) for p in sx.children(node, "property") if str(p[1]) == "Value" and len(p) > 2), "")
        for unit in library.unit_names(lib):
            part = Part(ref=cp.ref, unit=unit, lib_id=cp.lib_id, value=cp.value, raw=[], sheet=sm,
                        body_mm=lib.body.get(0, []) + lib.body.get(unit, []), lib_fields=source._lib_fields(node),
                        units_total=lib.unit_count, order=order * 64 + unit)
            for lp in lib.pins:
                if lp.unit not in (0, unit):
                    continue
                if lp.hidden:
                    hidden[(cp.ref, lp.number)] = lp
                    continue
                pin = Pin(part=part, number=lp.number, name=lp.name, lx=lp.x, ly=lp.y, angle=int(lp.angle),
                          etype=lp.etype)
                pin.nc = (cp.ref, lp.number) in c.no_connect or (cp.ref, lp.number) in marked
                part.pins.append(pin)
                pin_of.setdefault((cp.ref, lp.number), []).append(pin)
            units.setdefault(cp.ref, []).append(part)
    for s in design.sheets:
        s.lib_symbols = shared
    design.all_libs = dict(shared)

    # ---- nets
    forced: dict[str, str] = {}                # net -> the name a hidden supply pin gives it
    for nname, nodes in c.nets.items():
        unknown = [f"{r}.{p}" for r, p in nodes if r not in c.parts]
        if unknown:
            raise CircuitError(f"net {nname}: unknown part in {', '.join(unknown[:5])}")
        missing = [f"{r}.{p}" for r, p in nodes if (r, p) not in pin_of and (r, p) not in hidden]
        if missing:
            raise CircuitError(f"net {nname}: the library symbol has no pin {', '.join(missing[:5])}")
        if len(nodes) < 2 and (nname.startswith("unconnected-") or tuple(nodes[0]) in c.no_connect):
            continue                           # a net of one pin exists only if the pin carries a name
        net = design.nets[nname] = Net(name=nname, net_class=c.net_class_of.get(nname, ""))
        for r, p in nodes:
            for pin in pin_of.get((r, p), []):
                pin.net = net
                net.pins.append(pin)
            lp = hidden.get((r, p))
            if lp is not None and (r, p) not in pin_of:
                stacked = [q for u in units[r] for q in u.pins if (q.lx, q.ly) == (lp.x, lp.y)]
                if stacked:                    # a hidden pin on a visible one: KiCad joins them where they sit
                    if (r, stacked[0].number) not in nodes:
                        design.warnings.append(f"{r}.{p} is hidden on pin {stacked[0].number}, which is not on {nname}")
                elif lp.etype == "power_in":
                    if forced.setdefault(nname, lp.name) != lp.name:
                        design.warnings.append(f"net {nname}: hidden supply pins with different names "
                                               f"({forced[nname]}, {lp.name}) cannot be drawn as one net")
                else:
                    design.warnings.append(f"{r}.{p} is a hidden pin and cannot be wired; it is left out of {nname}")

    # ---- supplies
    wanted = set(c.rails)
    given = opts.get("rail_libs") or {}            # power symbols of the drawing the netlist came from
    for nname, net in design.nets.items():
        short = nname[1:] if nname.startswith("/") else nname
        if nname in given and nname not in forced and libs.has(given[nname]) and nname not in design.rails:
            lib = library.geometry(libs.get(given[nname]))
            ys = [y for pts in lib.body.values() for _, y in pts]
            up = not (GROUND_NAME.search(nname) or nname.startswith("-"))
            net.rail = design.rails[nname] = Rail(value=nname, lib_id=given[nname], up=up,
                                                  flip=((sum(ys) / len(ys) >= 0) if ys else True) != up)
            design.all_libs[given[nname]] = libs.get(given[nname])
            continue
        if nname in forced:
            value = forced[nname]
        elif "/" in short or (nname.startswith("/") and nname not in wanted and short not in wanted):
            continue
        else:
            value = short
        named = nname in wanted or short in wanted or nname in forced
        if not (named or libs.has(f"power:{value}") or GROUND_NAME.search(value) or RAIL_NAME.match(value)
                or SUPPLY_NAME.match(value)):
            continue
        if value in design.rails or value == "PWR_FLAG":
            continue
        rail = _rail(libs, value, DONORS)
        if rail is None:
            continue
        net.rail = design.rails[value] = rail
        design.all_libs[rail.lib_id] = libs.get(rail.lib_id)

    # ---- units go where their neighbours are; sheets and blocks
    subs_given = any(cp.sheet for cp in c.parts.values())
    all_parts = [p for ps in units.values() for p in ps]
    if not subs_given and len(c.parts) > int(opts.get("auto_sheet_parts", 70)):
        used: set[str] = set()
        for blocks in group.auto_sheets(group.auto_blocks(all_parts), int(opts.get("sheet_parts", 60))):
            sm = sheet(group.sheet_name(blocks, used))
            for b in blocks:
                blk = Block(title=group.title_of(b), sheet=sm)
                for p in b:
                    p.sheet, p.block = sm, blk
                blk.parts = list(b)
                sm.blocks.append(blk)
            titles = [b.title for b in sm.blocks]
            sx.set_child(sm.title_block, ["title", sx.Q("; ".join(titles[:3]) + (" ..." if len(titles) > 3 else ""))])
            root.sheet_notes[sm.name] = "\n".join(textwrap.wrap("; ".join(titles), 38)[:4])
    else:
        if opts.get("rehome_units", True):
            _rehome_sheets(all_parts)
        for sm in design.sheets:
            mine = [p for p in all_parts if p.sheet is sm]
            if not mine:
                continue
            hinted: dict[str, Block] = {}
            loose = []
            for p in mine:
                bname = c.parts[p.ref].block
                if not bname:
                    loose.append(p)
                    continue
                if bname not in hinted:
                    info = c.blocks.get(f"{sm.name}/{bname}") or c.blocks.get(bname) or {}
                    hinted[bname] = Block(title=str(info.get("title") or bname), sheet=sm,
                                          notes=[str(n) for n in info.get("notes") or []])
                    sm.blocks.append(hinted[bname])
                p.block = hinted[bname]
                hinted[bname].parts.append(p)
            for b in group.auto_blocks(loose) if loose else []:
                blk = Block(title=group.title_of(b), sheet=sm, parts=list(b))
                for p in b:
                    p.block = blk
                sm.blocks.append(blk)
            source._rehome(sm)
            if len(sm.blocks) == 1 and not hinted and sm is not root:
                sm.blocks[0].title = str(sx.value(sm.title_block, "title", sm.name))

    # ---- the placed symbols
    for cp in c.parts.values():
        node = shared[cp.lib_id]
        lib = library.geometry(node)
        props = {str(p[1]): (str(p[2]) if len(p) > 2 else "") for p in sx.children(node, "property")}
        text = lambda v, k: props.get(k, "") if v is None else v       # noqa: E731
        fields = {"Reference": cp.ref, "Value": text(cp.value, "Value"), "Footprint": text(cp.footprint, "Footprint"),
                  "Datasheet": text(cp.datasheet, "Datasheet"), "Description": text(cp.description, "Description")}
        fields.update(cp.fields)
        cp.value, cp.footprint = fields["Value"], fields["Footprint"]
        cp.datasheet, cp.description = fields["Datasheet"], fields["Description"]
        for part in units[cp.ref]:
            sm = part.sheet
            path = f"/{design.root_uuid}" if sm is root else f"/{design.root_uuid}/{sm.sheet_uuid}"
            part.value = fields["Value"]
            part.raw = library.instance(node, lib, cp.lib_id, cp.ref, part.unit, fields, cp.flags,
                                        library.new_uuid(name, cp.ref, part.unit), name, path)
    design.sheets = [s for s in design.sheets if s is root or s.blocks]
    for i, s in enumerate(design.sheets[1:], start=2):
        s.page = str(i)

    # ---- power flags
    flags, more = c.power_flags, opts.get("power_flags") or []
    if flags == "auto" or more == "auto" or "auto" in more:
        # every supply that no pin drives: fed from outside the drawing as far as ERC is concerned
        # (a power symbol is itself a supply input, so a net drawn with power symbols counts too)
        auto = [n for n, net in design.nets.items()
                if (net.rail is not None or any(p.etype == "power_in" for p in net.pins))
                and not any(p.etype == "power_out" for p in net.pins)]
        flags = auto + [n for n in (flags if flags != "auto" else []) if n not in auto]
        more = [n for n in more if n != "auto"] if not isinstance(more, str) else []
    for nname in list(flags) + [n for n in more if n not in flags]:
        net = design.nets.get(nname) or design.nets.get("/" + nname)
        if net is None:
            design.warnings.append(f"power flag: no net '{nname}'")
            continue
        homes = sorted(net.sheets(), key=lambda s: (not any(p.part.prefix in ("J", "P") and p.part.sheet is s
                                                            for p in net.pins), design.sheets.index(s)))
        homes[0].flags.add(net.name)
    if any(s.flags for s in design.sheets):
        try:
            design.flag_lib = ("power:PWR_FLAG", libs.get("power:PWR_FLAG"))
            design.all_libs["power:PWR_FLAG"] = design.flag_lib[1]
        except library.LibraryError as e:
            raise CircuitError(f"power flags need the KiCad power library: {e}") from None
    if c.reference is None:
        c.reference = reference_netlist(c, design, units, hidden)
    return design


def _rehome_sheets(parts: list[Part]) -> None:
    """A unit whose every signal neighbour is on another sheet moves there; a unit without
    signals (the supply unit of an op-amp) stays with the first unit of its part."""
    for _ in range(3):
        moved = False
        for part in parts:
            if part.units_total <= 1:
                continue
            votes: dict = {}
            for p in part.pins:
                if p.net is None or p.net.rail is not None or len(p.net.pins) > 12:
                    continue
                for q in p.net.pins:
                    if q.part.ref != part.ref:
                        votes[id(q.part.sheet)] = (votes.get(id(q.part.sheet), (0, None))[0] + 1, q.part.sheet)
            if not votes or id(part.sheet) in votes:
                continue
            part.sheet = max(votes.values(), key=lambda v: v[0])[1]
            moved = True
        if not moved:
            break


def unit_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def reference_netlist(c: Circuit, design: Design, units: dict, hidden: dict) -> knl.Netlist:
    """The circuit of a description in the form KiCad's netlist has it, for the comparison."""
    nl = knl.Netlist(source=c.origin)
    etype: dict[tuple[str, str], str] = {}
    for ref, cp in c.parts.items():
        fields = {"Footprint": cp.footprint or "", "Datasheet": cp.datasheet or "", "Description": cp.description or ""}
        fields.update(cp.fields)
        lib = library.geometry(design.all_libs[cp.lib_id])
        us = {}
        for i, u in enumerate(library.unit_names(lib)):
            us[unit_letter(i)] = tuple(p.number for p in lib.pins if p.unit in (0, u))
        for p in lib.pins:
            etype[(ref, p.number)] = p.etype
        nl.components[ref] = knl.Comp(ref=ref, value=cp.value or "", footprint=cp.footprint or "", lib=cp.lib_id,
                                      fields=fields, flags=tuple(sorted(cp.flags)), units=us)
    for nname, nodes in c.nets.items():
        nl.nets[nname] = [(r, p, etype.get((r, p), "")) for r, p in nodes]
        nl.net_class[nname] = c.net_class_of.get(nname, "Default")
    for r, p in sorted(c.no_connect):
        if not any((r, p) in nodes for nodes in c.nets.values()):
            nl.nets[f"unconnected-({r}-Pad{p})"] = [(r, p, etype.get((r, p), "") + "+no_connect")]
    return nl
