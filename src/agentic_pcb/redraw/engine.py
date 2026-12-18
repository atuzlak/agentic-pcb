"""Redraw a KiCad schematic: same circuit, drawn to the rules.

    source project  ->  circuit (source.py)  ->  placement per block (layout.py)
                    ->  short open connections wired, the rest labelled (route.py)
                    ->  blocks framed and packed on the page, top sheet with sheet pins
                    ->  KiCad files (write.py)  ->  netlist compared with the source

The result is only kept as "equivalent" if KiCad's own netlist of the new files matches the
netlist of the source; that comparison is part of the run, not an optional extra.
"""
from __future__ import annotations

import json
import math
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .. import netlist_equivalence as neq
from ..kicad import netlist as knl
from . import circuit, library, source, sx, write
from .draw import Frame, Group, Label, Note, Pend, label_rect
from .layout import SheetLayout
from .model import CHAR, G, L, R, Design, Net, SheetModel
from .route import Conn, Router, finish_nets, sanitize

PAPERS = [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841)]
MARGIN = 12                    # grid units from the sheet edge to the drawing
TITLE_BLOCK = 30               # grid units kept free at the bottom for the title block
LINE = 1.65                    # line pitch of a note, grid units
NOTE_CHAR = 0.86


@dataclass
class Result:
    out_root: Path
    design: Design
    sheets: dict = field(default_factory=dict)          # sheet name -> statistics
    warnings: list = field(default_factory=list)
    comparison: neq.Comparison | None = None
    renamed: dict = field(default_factory=dict)

    @property
    def equivalent(self) -> bool:
        return self.comparison is not None and self.comparison.equivalent


def terminals_of(g: Group, boxes: list | None = None) -> list:
    out = []
    for s in g.syms:
        for p in s.part.pins:
            if p.net is not None:
                x, y = s.pin_at(p)
                out.append((x, y, p.net))
    out += [(p.x, p.y, p.net) for p in g.pwrs]
    for b in boxes or []:
        out += [(x, y, net) for net, x, y, _ in b["pins"]]
    return out


def pack(groups: list[Group], width: float, gap: int = 4) -> Group:
    """Shelf packing in the given order: rows from left to right, top to bottom."""
    out = Group()
    x = y = 0
    row_h = 0
    for g in groups:
        b = g.bbox()
        w, h = math.ceil(b[2] - b[0]), math.ceil(b[3] - b[1])
        if x > 0 and x + w > width:
            x, y, row_h = 0, y + row_h + gap, 0
        g.shift(x - math.floor(b[0]), y - math.floor(b[1]))
        out.add(g)
        x += w + gap
        row_h = max(row_h, h)
    return out


def target_width(groups: list[Group], aspect: float, limit: float) -> float:
    area = widest = 0.0
    for g in groups:
        b = g.bbox()
        area += (b[2] - b[0] + 4) * (b[3] - b[1] + 4)
        widest = max(widest, b[2] - b[0])
    return max(widest, min(limit, math.sqrt(area * aspect)))


def note_size(text: str, size: float = 1.0) -> tuple[float, float]:
    lines = text.split("\n")
    return max(len(l) for l in lines) * NOTE_CHAR * size, len(lines) * LINE * size


def frame_block(g: Group, title: str, notes: list[str]) -> Group:
    """Frame, title and notes around a laid-out block. The content keeps its grid."""
    b = g.bbox()
    g.shift(-math.floor(b[0]) + 2, -math.floor(b[1]) + 6)
    b = g.bbox()
    w = max(b[2] + 2, len(title) * NOTE_CHAR * 1.6 + 4, *(note_size(n)[0] + 4 for n in notes or [""]))
    y = math.ceil(b[3]) + 2
    g.notes.append(Note(title, 1.5, 1.2, size=2.0, bold=True))
    for n in notes:
        g.notes.append(Note(n, 1.5, y))
        y += note_size(n)[1] + 1
    w, h = math.ceil(w), math.ceil(y + 0.5)
    g.frames.append(Frame(0, 0, w, h))
    g.rect(0, 0, w, h)
    return g


class Engine:
    def __init__(self, design: Design, opts: dict | None = None):
        self.design = design
        self.opts = opts or {}
        subs = [s for s in design.sheets[1:]]
        self.order = sorted(subs, key=lambda s: (int(s.page) if s.page.isdigit() else 999, s.name))
        self.driver: dict[Net, SheetModel] = {}
        for net in design.nets.values():
            sheets = [s for s in [design.root] + self.order if s in net.sheets()]
            if len(sheets) < 2:
                continue
            drv = [s for s in sheets if any(p.etype in ("output", "power_out") and p.part.sheet is s for p in net.pins)]
            self.driver[net] = (drv or sheets)[0]
        self.ports: dict[SheetModel, list[Net]] = {}
        self.texts: dict = {}

    # -- names
    def shape_of(self, net: Net, sheet: SheetModel) -> str:
        return "output" if self.driver.get(net) is sheet else "input"

    def label_texts(self, g: Group, sheet: SheetModel) -> dict:
        """One text per net on a sheet; two nets never share one."""
        used: dict[str, Net] = {}
        names: dict[Net, str] = {}
        for l in sorted(g.labels, key=lambda l: (l.kind != "hier", l.net.name)):
            if l.net not in names:
                t = l.net.short
                if t.startswith("Net-(") or t.startswith("unconnected-"):
                    t = "N_" + re.sub(r"[^A-Za-z0-9]+", "_", t.split("(", 1)[-1]).strip("_")
                base, k = t, 1
                while t in used:
                    k += 1
                    t = f"{base}_{k}"
                used[t] = l.net
                names[l.net] = t
            l.text = names[l.net]
        return names

    def note(self, text: str) -> str:
        for old, new in (self.opts.get("text_replace") or {}).items():
            text = text.replace(old, new)
        return text

    # -- one sheet with parts
    def blocks(self, sheet: SheetModel, limit: float = 330) -> tuple[list[Group], SheetLayout]:
        lay = SheetLayout(self.design, sheet, self.opts)
        out = []
        for i, block in enumerate(sheet.blocks):
            trees = lay.layout_block(block)
            if i == len(sheet.blocks) - 1:
                trees += lay.flag_rows()
            g = pack(trees, target_width(trees, self.opts.get("block_aspect", 1.6), limit))
            sanitize(g, self.design.warnings, f"{sheet.name or 'top sheet'}, block {i + 1}")
            if self.opts.get("route", True):
                Router(g, terminals_of(g), self.opts.get("max_route", 70)).route_all()
            if block.title:
                g = frame_block(g, block.title, [self.note(n) for n in block.notes])
            out.append(g)
        return out, lay

    def page(self, groups: list[Group], extra_h: float = 0) -> tuple[Group, str]:
        for name, pw, ph in PAPERS:
            w, h = pw / G - 2 * MARGIN, ph / G - 2 * MARGIN - TITLE_BLOCK - extra_h
            if any(g.bbox()[2] - g.bbox()[0] > w for g in groups):
                continue
            g = pack(groups, w, gap=5)
            if g.bbox()[3] <= h:
                break
        else:
            name = "A0"
            g = pack(groups, PAPERS[-1][1] / G - 2 * MARGIN, gap=5)
            self.design.warnings.append("the drawing is larger than an A0 sheet")
        g.shift(MARGIN, MARGIN + math.ceil(extra_h))
        return g, name

    def sub_sheet(self, sheet: SheetModel, no: int) -> tuple[list, dict]:
        groups, _ = self.blocks(sheet)
        notes = [self.note(n) for n in sheet.notes]
        g, paper = self.page(groups)
        y = math.ceil(g.bbox()[3]) + 3
        for n in notes:
            g.notes.append(Note(n, MARGIN, y))
            y += note_size(n)[1] + 1
        terms = terminals_of(g)
        warn: list = []
        stats = finish_nets(g, terms, lambda net: len(net.sheets()) > 1,
                            lambda net: "hier" if len(net.sheets()) > 1 else "local", warn)
        names = self.label_texts(g, sheet)
        self.ports[sheet] = sorted({l.net for l in g.labels if l.kind == "hier"}, key=lambda n: n.name)
        self.texts[sheet] = names
        shorts = Conn(g, terms).shorts()
        tree, st = write.sheet_tree(self.design, sheet, g, terms, self.design.all_libs, paper,
                                    shape_of=self.shape_of, sheet_no=no)
        st.update(stats, paper=paper, shorts=shorts, warnings=warn)
        return tree, st

    # -- the top sheet
    def root_sheet(self) -> tuple[list, dict]:
        design, root = self.design, self.design.root
        groups, _ = self.blocks(root) if root.blocks else ([], None)
        # columns by signal flow: a sheet stands right of the sheets that drive it
        layer = {s: 0 for s in self.order}
        idx = {s: i for i, s in enumerate(self.order)}
        for _ in range(len(self.order)):
            for s in self.order:
                for net in self.ports.get(s, []):
                    d = self.driver.get(net)
                    if d in idx and d is not s and idx[d] < idx[s]:
                        layer[s] = max(layer[s], layer[d] + 1)
        boxes = []
        cols: dict[int, list] = {}
        for s in self.order:
            cols.setdefault(layer[s], []).append(s)
        g = Group()
        x = 0
        gap = self.opts.get("root_gap", 36)
        for c in sorted(cols):
            y = 0
            col_w = 0
            for s in cols[c]:
                nets = self.ports.get(s, [])
                names = self.texts.get(s, {})
                ins = [n for n in nets if self.shape_of(n, s) == "input"]
                outs = [n for n in nets if self.shape_of(n, s) == "output"]
                ins.sort(key=lambda n: (layer.get(self.driver.get(n), 0), idx.get(self.driver.get(n), 0), n.name))
                longest = lambda ns: max([len(names.get(n, n.short)) for n in ns] or [0])   # noqa: E731
                w = max(26, math.ceil((longest(ins) + longest(outs)) * CHAR + 8), math.ceil(len(s.name) * 1.4) + 2)
                h = 2 * max(len(ins), len(outs), 1) + 2
                desc = self.note(root.sheet_notes.get(s.name, ""))
                dh = math.ceil(note_size(desc)[1]) + 1 if desc else 0
                w = max(w, math.ceil(note_size(desc)[0]) + 1 if desc else 0)
                by = y + dh + 3
                if desc:
                    g.notes.append(Note(desc, x, by - 2.6 - dh))
                    g.rect(x, by - 2.6 - dh, x + w, by)
                pins = [(n, x, by + 2 + 2 * i, L) for i, n in enumerate(ins)]
                pins += [(n, x + w, by + 2 + 2 * i, R) for i, n in enumerate(outs)]
                boxes.append({"sheet": s, "x": x, "y": by, "w": w, "h": h, "pins": pins, "names": names})
                g.rect(x, by - 2.5, x + w, by + h + 2.5)
                for n, px, py, d in pins:
                    r = label_rect(px + 2 * d[0], py, d, names.get(n, n.short), "local")
                    p = Pend(n, px, py, d, key=("sheet pin", s.name, n.name), rect=r)
                    g.rects.append(r)
                    g.pends.append(p)
                y = by + h + 8
                col_w = max(col_w, w)
            x += col_w + gap
        head = [self.note(n) for n in root.notes]
        head_h = sum(note_size(n)[1] + 1 for n in head)
        marker = g.rect(0, 0, 1, 1)
        m0 = tuple(marker)
        g, paper = self.page([g] + groups, extra_h=head_h + 2 if head else 0)
        y = MARGIN
        for n in head:
            g.notes.append(Note(n, MARGIN, y))
            y += note_size(n)[1] + 1
        dx, dy = round(marker[0] - m0[0]), round(marker[1] - m0[1])      # the boxes follow their group
        for b in boxes:
            b["x"] += dx
            b["y"] += dy
            b["pins"] = [(n, px + dx, py + dy, d) for n, px, py, d in b["pins"]]
        terms = terminals_of(g, boxes)
        if self.opts.get("route", True):
            Router(g, terms, self.opts.get("max_route_root", 200), clear=1.0).route_all()
        warn: list = []
        stats = finish_nets(g, terms, lambda net: False, lambda net: "local", warn)
        self.label_texts(g, root)
        shorts = Conn(g, terms).shorts()
        tree, st = write.sheet_tree(design, root, g, terms, design.all_libs, paper, boxes=boxes,
                                    shape_of=self.shape_of, sheet_no=0)
        st.update(stats, paper=paper, shorts=shorts, warnings=warn)
        return tree, st


def redraw(src_root: Path, out_dir: Path, opts: dict | None = None, verify: bool = True) -> Result:
    """Draw the circuit of ``src_root`` into ``out_dir``.

    ``src_root`` is the root ``.kicad_sch`` of a project (redrawn under the same file names), a KiCad
    XML netlist, or a circuit description in JSON or YAML (``circuit.DESCRIPTION``); the last two
    need no drawing, their symbols come from the KiCad libraries. With ``verify`` the netlist of
    the new files is compared with the circuit that went in (``Result.equivalent``).
    """
    src_root, out_dir = Path(src_root).resolve(), Path(out_dir).resolve()
    if out_dir == src_root.parent:
        raise source.SourceError("the output folder must not be the source folder")
    opts = opts or {}
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / ".redraw"
    work.mkdir(exist_ok=True)
    if circuit.is_circuit_file(src_root):
        design, ref_nl, project = from_circuit(src_root, None, out_dir, opts)
    else:
        ref_nl = knl.load(src_root, work / "source")
        try:
            design = source.load(src_root, work / "source", netlist=ref_nl)
            project = lambda: copy_project(src_root, out_dir)            # noqa: E731
        except source.SourceError as e:
            if "not supported yet" not in str(e) or not opts.get("flatten", True):
                raise
            # a hierarchy the engine cannot keep: drawn from its netlist, one sheet per sheet instance
            design, _, project = from_circuit(work / "source" / (src_root.stem + ".netlist.xml"), src_root, out_dir, opts)
            design.warnings.append(f"{e}: drawn from the netlist with one sheet per sheet instance; symbols have new "
                                   "uuids, frames and notes of the source are not kept")
    changes = source.tidy_title_block(design, replace=opts.get("text_replace"),
                                      drop_comments=tuple(opts.get("drop_comments", ())))
    eng = Engine(design, opts)
    res = Result(out_root=out_dir / design.root_file, design=design)
    for i, s in enumerate(eng.order, start=1):
        tree, st = eng.sub_sheet(s, i)
        write.save(tree, out_dir / s.file)
        res.sheets[s.name] = st
    tree, st = eng.root_sheet()
    write.save(tree, res.out_root)
    res.sheets["/"] = st
    project()
    res.warnings = list(design.warnings) + changes
    for name, st in res.sheets.items():
        res.warnings += [f"{name}: {w}" for w in st.get("shorts", []) + st.get("warnings", [])]
        if st.get("four_way"):
            res.warnings.append(f"{name}: {st['four_way']} four-way junction(s)")
    if verify:
        new_nl = knl.load(res.out_root, work / "redrawn")
        cmp = neq.compare(ref_nl, new_nl, compare_net_classes=False)
        res.renamed = dict(cmp.renamed)
        if res.renamed and patch_net_classes(out_dir / (design.name + ".kicad_pro"), res.renamed):
            new_nl = knl.load(res.out_root, work / "redrawn")
        res.comparison = neq.compare(ref_nl, new_nl)
        (work / "netlist_equivalence.md").write_text(neq.markdown(res.comparison, str(src_root), str(res.out_root)))
    return res


def embedded_symbols(sch_root: Path) -> dict:
    """Every library symbol the sheets of a project embed, by lib_id."""
    out: dict = {}
    todo, seen = [Path(sch_root)], set()
    while todo:
        f = todo.pop(0)
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        tree = sx.parse_file(f)
        ls = sx.first(tree, "lib_symbols")
        libs = {str(n[1]): n for n in sx.children(ls, "symbol")} if ls else {}
        for n in sx.children(tree, "symbol"):
            lib_id = str(sx.value(n, "lib_id", ""))
            node = libs.get(str(sx.value(n, "lib_name") or lib_id))
            if node is None or lib_id in out:
                continue
            node = sx.clone(node)
            old, new = str(node[1]).split(":")[-1], lib_id.split(":")[-1]
            node[1] = sx.Q(lib_id)
            if old != new:
                for sub in sx.children(node, "symbol"):
                    if str(sub[1]).startswith(old + "_"):
                        sub[1] = sx.Q(new + str(sub[1])[len(old):])
            out[lib_id] = node
        for n in sx.children(tree, "sheet"):
            props = {str(p[1]): str(p[2]) for p in sx.children(n, "property") if len(p) > 2}
            if props.get("Sheetfile"):
                todo.append(f.parent / props["Sheetfile"])
    return out


def from_circuit(path: Path, sch_root: Path | None, out_dir: Path, opts: dict):
    """Design, reference netlist and the function that writes the project files, for a netlist
    or a circuit description. ``sch_root``: the project the netlist was exported from, if any."""
    c = circuit.load(path)
    extra = [Path(p) for p in opts.get("symbols") or []] + list(c.symbols)
    libs = library.SymbolLibs(extra, embedded_symbols(sch_root) if sch_root else None)
    o = dict(opts)
    if sch_root is not None:
        o["name"] = sch_root.stem
        o["rail_libs"], flagged = source.power_hints(sch_root, c.reference)
        o["power_flags"] = flagged + [n for n in opts.get("power_flags") or [] if n not in flagged]
    design = circuit.to_design(c, libs, o)
    ref = out_dir / ".redraw" / "source" / (design.name + ".netlist.xml")
    if sch_root is None:
        ref.parent.mkdir(parents=True, exist_ok=True)
        if Path(path).suffix.lower() == ".xml":
            shutil.copyfile(path, ref)
        else:
            knl.write_xml(c.reference, ref)

    def project() -> None:
        if sch_root is not None:
            copy_project(sch_root, out_dir)
        else:
            write_project(design, c, libs, out_dir, opts)
    return design, c.reference, project


DEFAULT_CLASS = {"bus_width": 12, "clearance": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
                 "diff_pair_width": 0.2, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
                 "name": "Default", "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647,
                 "schematic_color": "rgba(0, 0, 0, 0.000)", "track_width": 0.2, "tuning_profile": "",
                 "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6}


def write_project(design: Design, c, libs, out_dir: Path, opts: dict) -> None:
    """Project file and library table for a design that has no source project."""
    pro = out_dir / (design.name + ".kicad_pro")
    base = opts.get("project")
    data = json.loads(Path(base).read_text()) if base else {"meta": {"version": 3}}
    data.setdefault("meta", {})["filename"] = pro.name
    if c.net_class_of:
        ns = data.setdefault("net_settings", {})
        classes = ns.setdefault("classes", [])
        have = {k.get("name") for k in classes}
        default = next((k for k in classes if k.get("name") == "Default"), DEFAULT_CLASS)
        for i, cls in enumerate(sorted(set(c.net_class_of.values()) - have)):
            # membership comes from the netlist; the rules of the class are not in it and start as the default's
            classes.append({**default, "name": cls, "priority": i})
        pats = ns.setdefault("netclass_patterns", [])
        done = {(p.get("netclass"), p.get("pattern")) for p in pats}
        pats += [{"netclass": cls, "pattern": net} for net, cls in c.net_class_of.items() if (cls, net) not in done]
    pro.write_text(json.dumps(data, indent=2) + "\n")
    extra = libs.extra_files()
    if extra:
        rows = []
        for nick, f in sorted(extra.items()):
            dst = out_dir / "lib" / f.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if f.is_dir():
                shutil.copytree(f, dst, dirs_exist_ok=True)
            else:
                shutil.copyfile(f, dst)
            rows.append(f'\t(lib (name "{nick}")(type "KiCad")(uri "${{KIPRJMOD}}/lib/{f.name}")(options "")(descr ""))')
        (out_dir / "sym-lib-table").write_text("(sym_lib_table\n\t(version 7)\n" + "\n".join(rows) + "\n)\n")


def copy_project(src_root: Path, out_dir: Path) -> None:
    """Project file, library tables and the project's own libraries (not 3D models)."""
    src = src_root.parent
    for name in (src_root.stem + ".kicad_pro", "sym-lib-table", "fp-lib-table"):
        if (src / name).is_file():
            shutil.copyfile(src / name, out_dir / name)
    for table in ("sym-lib-table", "fp-lib-table"):
        if not (src / table).is_file():
            continue
        for rel in re.findall(r'\$\{KIPRJMOD\}/([^"]+)', (src / table).read_text()):
            a, b = src / rel, out_dir / rel
            if b.exists() or not a.exists():
                continue
            b.parent.mkdir(parents=True, exist_ok=True)
            if a.is_file():
                shutil.copyfile(a, b)
            elif sum(f.stat().st_size for f in a.rglob("*") if f.is_file()) < 8e6:
                shutil.copytree(a, b)


def patch_net_classes(pro: Path, renamed: dict) -> bool:
    """Net-class patterns that name a net exactly follow the net to its new name."""
    if not pro.is_file():
        return False
    data = json.loads(pro.read_text())
    pats = (data.get("net_settings") or {}).get("netclass_patterns") or []
    hit = False
    for p in pats:
        if p.get("pattern") in renamed:
            p["pattern"] = renamed[p["pattern"]]
            hit = True
    if hit:
        pro.write_text(json.dumps(data, indent=2) + "\n")
    return hit
