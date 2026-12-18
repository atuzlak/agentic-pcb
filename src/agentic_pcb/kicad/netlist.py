"""KiCad's own netlist of a schematic, as data.

``kicad-cli sch export netlist --format kicadxml`` is used because it lists every symbol,
also those excluded from the board (the default s-expression netlist leaves them out), with
all fields, and every net with its pins. Power symbols and flags (references starting with
``#``) are not in it.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import cli as kcli

# attributes KiCad writes as value-less properties of a component
FLAGS = ("dnp", "exclude_from_bom", "exclude_from_board", "exclude_from_sim", "exclude_from_pos_files")


@dataclass
class Comp:
    ref: str
    value: str = ""
    footprint: str = ""
    lib: str = ""                       # "Library:Part" of the symbol
    fields: dict[str, str] = field(default_factory=dict)
    flags: tuple[str, ...] = ()
    sheet: str = "/"                    # sheet path names, e.g. "/input/"
    sheet_file: str = ""
    tstamps: str = ""                   # uuids of the symbol units
    units: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass
class Netlist:
    components: dict[str, Comp] = field(default_factory=dict)
    nets: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)   # name -> [(ref, pin, pintype)]
    net_class: dict[str, str] = field(default_factory=dict)
    source: str = ""

    def pin_net(self) -> dict[tuple[str, str], str]:
        return {(r, p): n for n, nodes in self.nets.items() for r, p, _ in nodes}


def export_xml(sch: Path, out: Path) -> tuple[int, str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    code, msg = kcli.run([kcli.kicad_cli(), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out),
                          str(sch)])
    if code == 0 and not out.is_file():
        return 1, msg or "kicad-cli wrote no netlist"
    return code, msg


def read_xml(path: Path) -> Netlist:
    root = ET.parse(path).getroot()
    nl = Netlist(source=str(path))
    for c in root.iterfind("components/comp"):
        ref = c.get("ref", "")
        props = {p.get("name", ""): p.get("value") for p in c.iterfind("property")}
        lib = c.find("libsource")
        sp = c.find("sheetpath")
        comp = Comp(ref=ref, value=c.findtext("value", ""), footprint=c.findtext("footprint", ""),
                    lib=f"{lib.get('lib', '')}:{lib.get('part', '')}" if lib is not None else "",
                    fields={f.get("name", ""): f.text or "" for f in c.iterfind("fields/field")},
                    flags=tuple(sorted(k for k in props if k in FLAGS)),
                    sheet=sp.get("names", "/") if sp is not None else "/",
                    sheet_file=props.get("Sheetfile") or "", tstamps=c.findtext("tstamps", ""),
                    units={u.get("name", ""): tuple(p.get("num", "") for p in u.iterfind("pins/pin"))
                           for u in c.iterfind("units/unit")})
        for k in ("datasheet", "description"):
            if c.findtext(k) is not None and k.capitalize() not in comp.fields:
                comp.fields[k.capitalize()] = c.findtext(k, "")
        nl.components[ref] = comp
    for n in root.iterfind("nets/net"):
        name = n.get("name", "")
        nl.nets[name] = [(nd.get("ref", ""), nd.get("pin", ""), nd.get("pintype", "")) for nd in n.iterfind("node")]
        nl.net_class[name] = n.get("class", "")
    return nl


def load(src: Path, work: Path) -> Netlist:
    """Netlist of a schematic (exported into ``work``), or of an exported .xml netlist file."""
    src = Path(src)
    if src.suffix == ".xml":
        return read_xml(src)
    out = Path(work) / (src.stem + ".netlist.xml")
    code, msg = export_xml(src, out)
    if code != 0:
        raise RuntimeError(f"kicad-cli could not export the netlist of {src}: {msg.strip()[-400:]}")
    return read_xml(out)
