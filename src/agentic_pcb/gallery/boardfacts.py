"""Facts of a board, computed from its KiCad files: nothing here is typed in by hand.

* size of the board outline (Edge.Cuts, also inside footprints; arcs and circles to their true extent),
  copper layers and thickness
* parts: footprints that are fitted (not ``board_only``, not DNP) and are SMD or through-hole; a footprint without
  a part on it (test pad, net tie, mounting hole, logo) is no part. The smallest chip size (0402, 0603, ...)
  from the footprint names
* pads of the fitted parts, and the solder joints among them: copper pads (a non-plated hole is a pad of KiCad's
  but no joint)
* supply rails from the net names (``+3V3``, ``USB_5V``, ``OUT_3V3`` -> 5 V, 3.3 V)
* main chips: ``U*`` references with their value; a plain type (buck converter, op-amp, ...) only where the
  schematic symbol's library, description or keywords say so
* connectors: ``J*`` references with a plain kind from the footprint name (USB-C, pin header 1×3, ...)

What a submitter or the registry states (input, output, current) is kept apart, as stated. Reads the files
only (the s-expression reader of the package); KiCad does not have to be installed.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from .. import sexpr
from ..sexpr import children, first, node_layers

VERSION = 1
CHIP_REF = re.compile(r"^(U|IC)\d+[A-Za-z]?$")
CONNECTOR_REF = re.compile(r"^J\d+[A-Za-z]?$")
SIZES = ("01005", "0201", "0402", "0603", "0805", "1008", "1206", "1210", "1806", "1812", "2010", "2512", "2920")
_SIZE = re.compile(r"(?:^|[_x-])(" + "|".join(SIZES) + r")(?=_|-|$|Metric)")
STATED_POWER = ("input", "output", "current")
SHOW_CHIPS = 4                  # groups of chips on the page; all of them are in entry.json
SHOW_CONNECTORS = 6
# words that make a net with a voltage in its name a signal, not a supply rail (FB_3V3 is a feedback node)
NOT_A_RAIL = {"FB", "SENSE", "SNS", "REF", "VREF", "DIV", "ADC", "MEAS", "MON", "DET", "EN", "PG", "GOOD", "BAD",
              "OK", "LED", "SW", "CLK", "TX", "RX", "SDA", "SCL"}
_VOLT = re.compile(r"^[+-]?(\d{1,3})V(\d{1,3})?[A-Z]{0,3}$|^[+-]?(\d{1,3}(?:\.\d{1,3})?)V[A-Z]{0,3}$")

# a plain type of a chip, from its symbol's library name, description and keywords (first match wins)
CHIP_TYPES = [
    (r"buck[- ]?boost", "buck-boost converter"),
    (r"\bbuck\b|step[- ]down", "buck converter"),
    (r"\bboost\b|step[- ]up", "boost converter"),
    (r"charge[- ]pump", "charge pump"),
    (r"low[- ]dropout|\bldo\b|linear regulator|regulator_linear", "linear regulator"),
    (r"shunt regulator|voltage reference|reference_voltage", "voltage reference"),
    (r"battery charger|\bcharger\b|battery_management", "battery charger"),
    (r"load switch|power switch|\befuse\b|ideal diode|hot[- ]swap", "power switch"),
    (r"\besd\b|\btvs\b|transient voltage suppress", "ESD protection"),
    (r"microcontroller|\bmcu_|\bmcu\b", "microcontroller"),
    (r"\bfpga\b", "FPGA"),
    (r"\bcodec\b", "audio codec"),
    (r"\bdac\b|digital[- ]to[- ]analog", "DAC"),
    (r"\badc\b|analog[- ]to[- ]digital", "ADC"),
    (r"comparator", "comparator"),
    (r"instrumentation amplifier", "instrumentation amplifier"),
    (r"operational amplifier|\bop[- ]?amps?\b|amplifier_operational", "op-amp"),
    (r"audio (?:power )?amplifier|class[- ]d\b|amplifier_audio", "audio amplifier"),
    (r"\bflash\b", "flash memory"),
    (r"\beeprom\b", "EEPROM"),
    (r"usb.{0,40}\b(?:uart|serial)\b|\b(?:uart|serial)\b.{0,40}\busb", "USB-serial bridge"),
    (r"power delivery|\bpd controller", "USB-C PD controller"),
    (r"\busb\b.{0,20}\bhub\b", "USB hub"),
    (r"rs-?485|can transceiver|can bus|\btransceiver\b", "transceiver"),
    (r"led driver", "LED driver"),
    (r"gate driver|mosfet driver", "gate driver"),
    (r"motor driver", "motor driver"),
    (r"supervisor|voltage (?:monitor|detector)|reset (?:ic|circuit)", "supervisor"),
    (r"level (?:shifter|translator)", "level shifter"),
    (r"optocoupler|digital isolator", "isolator"),
    (r"rf_module|wi-?fi|bluetooth|\blora\b", "radio module"),
    (r"\bsensor\b|^sensor_", "sensor"),
]
CHIP_TYPES = [(re.compile(p, re.I), t) for p, t in CHIP_TYPES]

# a plain kind of a connector, from its footprint (library and name)
CONNECTOR_KINDS = [
    (r"usb[_-]?c\b|usb_c_|type[_-]?c", "USB-C"),
    (r"micro[_-]?usb|usb[_-]micro|micro[_-]?b\b", "Micro-USB"),
    (r"mini[_-]?usb|usb[_-]mini", "Mini-USB"),
    (r"usb[_-]a\b|usb_a_", "USB-A"),
    (r"usb[_-]b\b|usb_b_", "USB-B"),
    (r"xlr", "XLR"),
    (r"6\.35\s?mm|jack[_-]?6\.35", "6.35 mm jack"),
    (r"3\.5\s?mm|jack[_-]?3\.5", "3.5 mm jack"),
    (r"2\.5\s?mm[_-]?(?:jack|stereo|mono)|jack[_-]?2\.5", "2.5 mm jack"),
    (r"barrel|dc[_-]?jack", "barrel jack"),
    (r"pinheader_(\d+)x(\d+)", "pin header {0}×{1}"),
    (r"pinsocket_(\d+)x(\d+)", "pin socket {0}×{1}"),
    (r"\bidc\b|idc[_-]|box[_-]?header", "IDC header"),
    (r"terminal[_-]?block|screw[_-]?terminal", "terminal block"),
    (r"jst[_-]?(ph|xh|sh|gh|zh|eh|pa|vh)(?![a-z0-9])", "JST {0}"),
    (r"jst", "JST"),
    (r"u\.fl|\bufl\b|ipex", "U.FL"),
    (r"(?:^|[_:-])sma(?:[_-]|$)", "SMA"),
    (r"coax", "coaxial"),
    (r"micro[_-]?sd|tf[_-]?card", "microSD"),
    (r"sd[_-]?card", "SD card"),
    (r"rj45|8p8c", "RJ45"),
    (r"hdmi", "HDMI"),
    (r"d[_-]?sub\b|dsub", "D-sub"),
    (r"\bffc\b|\bfpc\b|ffc[_-]|fpc[_-]", "FPC"),
    (r"molex", "Molex"),
]
CONNECTOR_KINDS = [(re.compile(p, re.I), k) for p, k in CONNECTOR_KINDS]


# ------------------------------------------------------------------ geometry

def _arc_extent(s, m, e) -> list[tuple[float, float]]:
    """Points that bound an arc through start, mid and end: its ends and the axis extremes it passes."""
    (x1, y1), (x2, y2), (x3, y3) = s, m, e
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [s, m, e]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    tau = 2 * math.pi
    a0 = math.atan2(y1 - uy, x1 - ux)
    rel = lambda a: (a - a0) % tau  # noqa: E731
    am, ae = rel(math.atan2(y2 - uy, x2 - ux)), rel(math.atan2(y3 - uy, x3 - ux))
    ccw = am < ae
    out = [s, e]
    for k in range(4):
        t = rel(k * math.pi / 2)
        if (ccw and t <= ae) or (not ccw and t >= ae):
            out.append((ux + r * math.cos(k * math.pi / 2), uy + r * math.sin(k * math.pi / 2)))
    return out


def _xy(node, key: str):
    n = first(node, key)
    try:
        return (float(n[1]), float(n[2])) if n else None
    except (ValueError, IndexError, TypeError):
        return None


def _shape_points(g) -> list[tuple[float, float]]:
    kind = g[0].split("_", 1)[1] if "_" in g[0] else g[0]
    if kind in ("line", "rect"):
        return [p for p in (_xy(g, "start"), _xy(g, "end")) if p]
    if kind == "circle":
        c, e = _xy(g, "center"), _xy(g, "end")
        if not (c and e):
            return []
        r = math.hypot(e[0] - c[0], e[1] - c[1])
        return [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
    if kind == "arc":
        s, m, e = _xy(g, "start"), _xy(g, "mid"), _xy(g, "end")
        return _arc_extent(s, m, e) if s and m and e else [p for p in (s, e) if p]
    if kind in ("poly", "curve"):
        pts = first(g, "pts")
        out = []
        for c in pts[1:] if pts else []:
            if isinstance(c, list) and c and c[0] == "xy":
                out.append((float(c[1]), float(c[2])))
            elif isinstance(c, list) and c and c[0] == "arc":
                s, m, e = _xy(c, "start"), _xy(c, "mid"), _xy(c, "end")
                if s and m and e:
                    out += _arc_extent(s, m, e)
        return out
    return []


def _placement(fp) -> tuple[float, float, float]:
    x, y, rot = sexpr.floats(first(fp, "at"), 3)
    return x, y, rot


def _to_board(p, place) -> tuple[float, float]:
    fx, fy, rot = place
    a = math.radians(rot)
    return (fx + p[0] * math.cos(a) + p[1] * math.sin(a), fy - p[0] * math.sin(a) + p[1] * math.cos(a))


def outline_mm(tree) -> tuple[float, float] | None:
    """Width and height of everything drawn on Edge.Cuts, in millimetres (None: no outline)."""
    pts = []
    for g in tree:
        if isinstance(g, list) and g and g[0].startswith("gr_") and "Edge.Cuts" in node_layers(g):
            pts += _shape_points(g)
    for fp in children(tree, "footprint"):
        place = None
        for g in fp:
            if isinstance(g, list) and g and g[0].startswith("fp_") and "Edge.Cuts" in node_layers(g):
                place = place or _placement(fp)
                pts += [_to_board(p, place) for p in _shape_points(g)]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return (round(w, 2), round(h, 2)) if w > 0 and h > 0 else None


# ------------------------------------------------------------------ parts

def _props(fp) -> dict[str, str]:
    out = {}
    for p in children(fp, "property"):
        if len(p) > 2 and isinstance(p[1], str) and isinstance(p[2], str):
            out[p[1]] = p[2]
    for t in children(fp, "fp_text"):                     # KiCad 7 and older
        if len(t) > 2 and t[1] in ("reference", "value"):
            out.setdefault(t[1].capitalize(), t[2])
    return out


def _attrs(fp) -> set[str]:
    a = first(fp, "attr")
    out = {x for x in (a[1:] if a else []) if isinstance(x, str)}
    if sexpr.flag(fp, "dnp"):
        out.add("dnp")
    return out


def _is_copper(pad) -> bool:
    return any(l.endswith(".Cu") for l in node_layers(pad))


def size_code(footprint: str) -> str | None:
    """Chip size of a footprint name (``R_0603_1608Metric`` -> 0603), None for other packages."""
    m = _SIZE.search(footprint.split(":", 1)[-1])
    return m.group(1) if m else None


def connector_kind(footprint: str) -> str:
    for pat, kind in CONNECTOR_KINDS:
        m = pat.search(footprint)
        if m:
            return kind.format(*[str(int(g)) if g and g.isdigit() else (g or "").upper() for g in m.groups()])
    return "connector"


def chip_type(text: str) -> str | None:
    for pat, kind in CHIP_TYPES:
        if pat.search(text):
            return kind
    return None


def rail(net: str) -> float | None:
    """Voltage of a supply net named like ``+3V3``, ``/power/USB_5V``, ``-7V8_B``, ``+3.3V``; None otherwise."""
    name = net.rsplit("/", 1)[-1].strip()
    if not name or name.startswith(("Net-(", "unconnected-")):
        return None
    tokens = [t for t in re.split(r"[_\s]+", name.upper()) if t]
    if any(t.lstrip("+-") in NOT_A_RAIL for t in tokens):
        return None
    for t in tokens:
        m = _VOLT.match(t)
        if not m:
            continue
        v = float(f"{m.group(1)}.{m.group(2)}") if m.group(1) and m.group(2) else float(m.group(1) or m.group(3))
        if 0 < v <= 1000:
            return -v if t.startswith("-") else v
    return None


def volts(v: float) -> str:
    s = f"{abs(v):.3f}".rstrip("0").rstrip(".")
    return ("−" if v < 0 else "") + s + " V"


def _num(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


# ------------------------------------------------------------------ the schematic: what kind of chip

def _sheet_files(sch: Path) -> list[Path]:
    """The root sheet and every sheet file it uses, each once."""
    out, todo = [], [sch]
    while todo:
        f = todo.pop(0)
        if f in out or not f.is_file():
            continue
        out.append(f)
        try:
            tree = sexpr.parse_file(f)
        except OSError:
            continue
        for s in children(tree, "sheet"):
            for p in children(s, "property"):
                if len(p) > 2 and p[1] in ("Sheetfile", "Sheet file"):
                    todo.append((f.parent / p[2]).resolve() if not Path(p[2]).is_absolute() else Path(p[2]))
    return out


def symbol_info(sch: Path | None) -> dict[str, dict]:
    """{reference: {"lib_id", "text"}} of the schematic's symbols; ``text`` is what says what the part is (its
    library name, description and keywords)."""
    if sch is None or not Path(sch).is_file():
        return {}
    out = {}
    for f in _sheet_files(Path(sch).resolve()):
        try:
            tree = sexpr.parse_file(f)
        except OSError:
            continue
        libs = {}
        ls = first(tree, "lib_symbols")
        for s in children(ls, "symbol") if ls else []:
            props = {p[1]: p[2] for p in children(s, "property") if len(p) > 2}
            libs[s[1]] = " ".join(props.get(k, "") for k in ("Description", "ki_description", "ki_keywords"))
        for s in children(tree, "symbol"):
            lib_id = sexpr.value(s, "lib_id", "") or ""
            props = {p[1]: p[2] for p in children(s, "property") if len(p) > 2}
            refs = {props.get("Reference", "")}
            for n in sexpr.walk(s):
                if n and n[0] == "reference" and len(n) > 1:
                    refs.add(n[1])
            text = " ".join([lib_id.split(":")[0] + "_", lib_id, props.get("Description", ""), libs.get(lib_id, "")])
            for r in refs:
                if r and not r.endswith("?"):
                    out[r] = {"lib_id": lib_id, "text": text}
    return out


# ------------------------------------------------------------------ all facts

def _group(items: list[dict], key) -> list[dict]:
    groups: dict = {}
    for it in items:
        groups.setdefault(key(it), []).append(it)
    return list(groups.values())


def _refkey(r: str):
    m = re.match(r"([A-Za-z]+)(\d+)(.*)", r)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (r, 0, "")


def compute(pcb: Path | None, sch: Path | None = None, stated: dict | None = None) -> dict | None:
    """The facts of a board from its board file (and schematic, for the kind of each chip). None if there is
    no board file or it shows neither an outline nor a part."""
    if pcb is None or not Path(pcb).is_file():
        return None
    tree = sexpr.parse_file(pcb)
    size = outline_mm(tree)
    layers = []
    lay = first(tree, "layers")
    for l in (lay[1:] if lay else []):
        if isinstance(l, list):
            layers += [x for x in l[1:2] if isinstance(x, str) and x.endswith(".Cu")]
    gen = first(tree, "general")
    thick = sexpr.floats(first(gen, "thickness"), 1, 0.0)[0] if gen else 0.0
    parts, kinds, pads, sizes, nets = [], Counter(), Counter(), set(), set()
    left_out = Counter()
    for fp in children(tree, "footprint"):
        name = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else ""
        attrs, props = _attrs(fp), _props(fp)
        fp_pads = children(fp, "pad")
        for p in fp_pads:
            n = first(p, "net")
            names = [x for x in (n[1:] if n else []) if isinstance(x, str) and not x.isdigit()]
            if names:
                nets.add(names[-1])
        kind = "smd" if "smd" in attrs else "tht" if "through_hole" in attrs else None
        if "board_only" in attrs or "dnp" in attrs or kind is None:
            left_out["not fitted (DNP)" if "dnp" in attrs else "on the board only" if "board_only" in attrs
                     else "no part (test pad, net tie, hole or graphic)"] += 1
            continue
        kinds[kind] += 1
        copper = [p for p in fp_pads if len(p) > 2 and p[2] in ("smd", "thru_hole") and _is_copper(p)]
        pads["total"] += len(fp_pads)
        pads["npth"] += sum(1 for p in fp_pads if len(p) > 2 and p[2] == "np_thru_hole")
        pads["joints"] += len(copper)
        code = size_code(name)
        if code:
            sizes.add(code)
        parts.append({"ref": props.get("Reference", ""), "value": props.get("Value", ""), "footprint": name,
                      "pads": len(copper)})
    if size is None and not parts:
        return None
    sym = symbol_info(sch)
    chips = []
    for g in _group([p for p in parts if CHIP_REF.match(p["ref"])], key=lambda p: p["value"]):
        g.sort(key=lambda p: _refkey(p["ref"]))
        types = [chip_type(sym[p["ref"]]["text"]) for p in g if p["ref"] in sym]
        chips.append({"refs": [p["ref"] for p in g], "value": g[0]["value"],
                      "type": next((t for t in types if t), None), "pads": max(p["pads"] for p in g)})
    chips.sort(key=lambda c: (-c["pads"], _refkey(c["refs"][0])))
    conns = []
    for g in _group([p for p in parts if CONNECTOR_REF.match(p["ref"])], key=lambda p: connector_kind(p["footprint"])):
        g.sort(key=lambda p: _refkey(p["ref"]))
        conns.append({"refs": [p["ref"] for p in g], "kind": connector_kind(g[0]["footprint"]),
                      "footprints": sorted({p["footprint"] for p in g})})
    conns.sort(key=lambda c: _refkey(c["refs"][0]))
    rails: dict[float, list[str]] = {}
    for n in sorted(nets):
        v = rail(n)
        if v is not None:
            rails.setdefault(v, []).append(n.rsplit("/", 1)[-1])
    rail_list = [{"volts": v, "text": volts(v), "nets": sorted(set(rails[v]))}
                 for v in sorted(rails, key=lambda v: (v < 0, -abs(v) if v > 0 else abs(v)))]
    smallest = min(sizes, key=SIZES.index) if sizes else None
    facts = {
        "version": VERSION, "pcb": Path(pcb).name, "schematic": Path(sch).name if sch and Path(sch).is_file() else None,
        "size_mm": list(size) if size else None, "copper_layers": len(layers) or None,
        "thickness_mm": round(thick, 3) if thick > 0 else None,
        "parts": {"total": len(parts), "smd": kinds["smd"], "tht": kinds["tht"], "smallest": smallest,
                  "not_counted": dict(left_out)},
        "pads": {"total": pads["total"], "npth": pads["npth"], "solder_joints": pads["joints"]},
        "rails": rail_list, "power_stated": clean_stated(stated),
        "chips": chips, "connectors": conns,
    }
    facts["text"] = lines(facts)
    return facts


def clean_stated(stated) -> dict | None:
    """What the submitter or the registry states about the power: input, output, current (short texts)."""
    if not isinstance(stated, dict):
        return None
    out = {k: " ".join(str(stated[k]).split())[:80] for k in STATED_POWER if stated.get(k) not in (None, "")}
    return out or None


def _items(groups: list[dict], show: int, one, many) -> str:
    out = [one(g) if len(g["refs"]) == 1 else many(g) for g in groups[:show]]
    rest = sum(len(g["refs"]) for g in groups[show:])
    return ", ".join(out) + (f" and {rest} more" if rest else "")


def lines(f: dict) -> dict[str, str]:
    """The lines of the page, as plain text: board, parts, power, chips, connectors (a line is left out when
    there is nothing to say)."""
    out = {}
    board = []
    if f.get("size_mm"):
        board.append(f"{_num(f['size_mm'][0])} × {_num(f['size_mm'][1])} mm")
    if f.get("copper_layers"):
        board.append(f"{f['copper_layers']} layer{'s' if f['copper_layers'] != 1 else ''}")
    if f.get("thickness_mm"):
        board.append(f"{_num(f['thickness_mm']) if f['thickness_mm'] >= 0.1 else f['thickness_mm']} mm")
    if board:
        out["board"] = ", ".join(board)
    p, pads = f.get("parts") or {}, f.get("pads") or {}
    if p.get("total"):
        split = [x for x in (f"{p['smd']} SMD" if p.get("smd") else "", f"{p['tht']} through-hole" if p.get("tht") else "") if x]
        text = f"{p['total']}" + (f" ({', '.join(split)})" if split else "")
        if p.get("smallest"):
            text += f", smallest {p['smallest']}"
        text += f", {pads.get('solder_joints', 0)} solder joints"
        out["parts"] = text
    power = ", ".join(r["text"] for r in f.get("rails") or [])
    st = f.get("power_stated") or {}
    if st:
        power += ("; " if power else "") + "stated: " + ", ".join(f"{k} {st[k]}" for k in STATED_POWER if st.get(k))
    if power:
        out["power"] = power
    if f.get("chips"):
        out["chips"] = _items(f["chips"], SHOW_CHIPS,
                              lambda g: f"{g['refs'][0]} {g['value']}" + (f" ({g['type']})" if g.get("type") else ""),
                              lambda g: f"{len(g['refs'])} × {g['value']}" + (f" ({g['type']})" if g.get("type") else ""))
    if f.get("connectors"):
        out["connectors"] = _items(f["connectors"], SHOW_CONNECTORS, lambda g: f"{g['refs'][0]} {g['kind']}",
                                   lambda g: f"{len(g['refs'])} × {g['kind']}")
    return out


def with_stated(facts: dict | None, stated) -> dict | None:
    """The facts with what is stated about the power put in (or taken out), the text made again."""
    if not facts:
        return facts
    facts = {**facts, "power_stated": clean_stated(stated)}
    facts["text"] = lines(facts)
    return facts
