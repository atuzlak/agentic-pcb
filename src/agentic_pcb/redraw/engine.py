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
from . import circuit, library, pack as pk, source, sx, top, write
from .draw import Frame, Group, Label, NoConn, Note, Pend, label_rect
from .layout import SheetLayout
from .model import CHAR, G, L, R, Design, Net, SheetModel
from .pack import MARGIN, PAPERS
from .route import Conn, Router, finish_nets, sanitize

LINE = 1.65                    # line pitch of a note, grid units
NOTE_CHAR = 0.86
TREE_GAP = 4                   # between the pieces of a block
BLOCK_GAP = 5                  # between framed blocks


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


def size_of(g: Group) -> tuple[int, int]:
    b = g.bbox()
    return math.ceil(b[2] - b[0]), math.ceil(b[3] - b[1])


def arrange(groups: list[Group], pos: list[tuple[int, int]]) -> Group:
    """Move every group to its position (top left corner of its area) and merge them."""
    out = Group()
    for g, (x, y) in zip(groups, pos):
        b = g.bbox()
        g.shift(x - math.floor(b[0]), y - math.floor(b[1]))
        out.add(g)
    return out


def pack(groups: list[Group], width: float, gap: int = TREE_GAP) -> Group:
    """Reading order within ``width``: rows from left to right, small groups under one another."""
    pos, _, _ = pk.flow([size_of(g) for g in groups], width, gap)
    return arrange(groups, pos)


@dataclass
class Draft:
    """A block whose pieces are laid out but not yet packed: it can still take several shapes."""
    block: object
    trees: list
    title: str
    notes: list
    where: str
    widths: list = field(default_factory=list)          # width limit of each shape
    shapes: list = field(default_factory=list)          # (w, h) of the framed block for each width


def frame_size(w: float, h: float, title: str, notes: list[str]) -> tuple[int, int]:
    """Size of a block of content w x h once it has its frame, title and notes (see frame_block)."""
    if not title:
        return math.ceil(w), math.ceil(h)
    fw = max(w + 4, len(title) * NOTE_CHAR * 1.6 + 4, *(note_size(n)[0] + 4 for n in notes or [""]))
    fh = 6 + h + 2 + sum(note_size(n)[1] + 1 for n in notes) + 0.5
    return math.ceil(fw), math.ceil(fh)


def shapes_of(sizes: list[tuple[int, int]], title: str, notes: list[str], grow: int = 2):
    """The shapes a block can take: its pieces flowed into several widths. Returns (widths, shapes),
    without shapes that are no smaller than another in both directions."""
    if not sizes:
        return [0], [frame_size(0, 0, title, notes)]
    widest = max(w for w, _ in sizes)
    area = sum((w + TREE_GAP) * (h + TREE_GAP) for w, h in sizes)
    cands = {widest, sum(w + TREE_GAP for w, _ in sizes)}
    cands |= {max(widest, math.ceil(math.sqrt(area * k))) for k in (0.35, 0.6, 1.0, 1.6, 2.5, 4.0, 7.0)}
    seen: dict = {}
    for c in sorted(cands):
        _, tw, th = pk.flow(sizes, c, TREE_GAP)
        seen.setdefault(frame_size(tw + grow, th + grow, title, notes), c)
    keep = [(sh, c) for sh, c in seen.items()
            if not any(o != sh and o[0] <= sh[0] and o[1] <= sh[1] for o in seen)]
    keep.sort()
    return [c for _, c in keep], [sh for sh, _ in keep]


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
    def drafts(self, sheet: SheetModel) -> list[Draft]:
        """Every block of the sheet laid out piece by piece, with the shapes it can take."""
        lay = SheetLayout(self.design, sheet, self.opts)
        out = []
        for i, block in enumerate(sheet.blocks):
            trees = lay.layout_block(block)
            # a power flag must not go with a wire that the last check takes out: it gets a row of its own
            trial = pack(trees, 10 ** 6)
            had = {p.net for p in trial.pwrs if p.flag}
            if had:
                sanitize(trial, [], "")
                lost = had - {p.net for p in trial.pwrs if p.flag}
                trees += [lay.flag_row(net) for net in sorted(lost, key=lambda n: n.name)]
            if i == len(sheet.blocks) - 1:
                trees += lay.flag_rows()
            d = Draft(block, trees, block.title, [self.note(n) for n in block.notes],
                      f"{sheet.name or 'top sheet'}, block {i + 1}")
            d.widths, d.shapes = shapes_of([size_of(t) for t in trees], d.title, d.notes)
            out.append(d)
        return out

    def build(self, d: Draft, k: int) -> Group:
        """The block in its k-th shape: pieces packed, open connections wired, frame and notes."""
        g = pack(d.trees, d.widths[k])
        sanitize(g, self.design.warnings, d.where)
        if self.opts.get("route", True):
            Router(g, terminals_of(g), self.opts.get("max_route", 70)).route_all()
        if d.title:
            g = frame_block(g, d.title, d.notes)
        return g

    def blocks(self, sheet: SheetModel, limit: float = 330) -> tuple[list[Group], None]:
        """Blocks in one middle shape each (used where the page is shared with other things)."""
        out = []
        for d in self.drafts(sheet):
            ok = [k for k, w in enumerate(d.widths) if w <= limit] or [0]
            out.append(self.build(d, ok[len(ok) // 2]))
        return out, None

    def page(self, groups: list[Group], extra_h: float = 0, pos: list | None = None,
             paper: str | None = None, top: bool = True) -> tuple[Group, str]:
        """Put the groups on the smallest paper that holds them, clear of the title block.
        ``extra_h`` is kept free above (``top``) or below them; ``pos`` and ``paper``: a planned
        arrangement, kept if the groups still fit it."""
        sizes = [size_of(g) for g in groups]
        if pos is not None and paper is not None:
            w, h = pk.usable(next(p for p in PAPERS if p[0] == paper), extra_h)
            clear = all(a[0] + sa[0] + BLOCK_GAP <= b[0] or b[0] + sb[0] + BLOCK_GAP <= a[0]
                        or a[1] + sa[1] + BLOCK_GAP <= b[1] or b[1] + sb[1] + BLOCK_GAP <= a[1]
                        for i, (a, sa) in enumerate(zip(pos, sizes)) for b, sb in list(zip(pos, sizes))[i + 1:])
            if not (clear and pk.fits(sizes, pos, w, h)):
                pos = None
        if pos is None:
            res = pk.choose([[s] for s in sizes], extra_h, BLOCK_GAP)
            if res is None:
                paper = "A0"
                pos, _, _ = pk.flow(sizes, pk.usable(PAPERS[-1])[0], BLOCK_GAP)
                self.design.warnings.append("the drawing is larger than an A0 sheet")
            else:
                paper, _, pos = res
        g = arrange(groups, pos)
        g.shift(MARGIN, MARGIN + (math.ceil(extra_h) if top else 0))
        return g, paper

    def sub_sheet(self, sheet: SheetModel, no: int) -> tuple[list, dict]:
        drafts = self.drafts(sheet)
        notes = [self.note(n) for n in sheet.notes]
        notes_h = sum(note_size(n)[1] + 1 for n in notes) + (3 if notes else 0)
        plan = pk.choose([d.shapes for d in drafts], notes_h, BLOCK_GAP)
        if plan is None:
            groups = [self.build(d, len(d.shapes) // 2) for d in drafts]
            g, paper = self.page(groups, notes_h, top=False)
        else:
            groups = [self.build(d, k) for d, k in zip(drafts, plan[1])]
            g, paper = self.page(groups, notes_h, pos=plan[2], paper=plan[0], top=False)
        y = math.ceil(g.bbox()[3]) + 3
        for n in notes:
            g.notes.append(Note(n, MARGIN, y))
            y += note_size(n)[1] + 1
        terms = terminals_of(g)
        warn: list = []
        stats = finish_nets(g, terms, lambda net: len(net.sheets()) > 1,
                            lambda net: "hier" if len(net.sheets()) > 1 else "local", warn,
                            keep_names=lambda net: True)
        keep_marks(g)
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
        descs = {s: self.note(root.sheet_notes.get(s.name, "")) for s in self.order}

        def box_size(s, n_left, n_right):
            names = self.texts.get(s, {})
            nets = self.ports.get(s, [])
            longest = max([len(names.get(n, n.short)) for n in nets] or [0])
            both = n_left and n_right
            w = max(26, math.ceil(longest * CHAR * (2 if both else 1) + 8), math.ceil(len(s.name) * 1.4) + 2)
            dw, dh = note_size(descs[s]) if descs[s] else (0, 0)
            return max(w, math.ceil(dw) + 1), 2 * max(n_left, n_right, 1) + 2, (math.ceil(dh) + 1 if descs[s] else 0) + 3

        tp = top.plan(self.order, self.ports, self.driver, box_size, self.opts)
        g = Group()
        boxes = []
        for nd in tp.boxes:
            s, names = nd.sheet, self.texts.get(nd.sheet, {})
            if descs[s]:
                dh = math.ceil(note_size(descs[s])[1]) + 1
                g.notes.append(Note(descs[s], nd.x, nd.y - 2.6 - dh))
                g.rect(nd.x, nd.y - 2.6 - dh, nd.x + nd.w, nd.y)
            pins = [(n, nd.x, nd.pin_y(n, "l"), L) for n in nd.left] + [(n, nd.x + nd.w, nd.pin_y(n, "r"), R) for n in nd.right]
            boxes.append({"sheet": s, "x": nd.x, "y": nd.y, "w": nd.w, "h": nd.h, "pins": pins, "names": names})
            g.rect(nd.x, nd.y - 2.5, nd.x + nd.w, nd.y + nd.h + 2.5)
        for x1, y1, x2, y2, net in tp.wires:
            g.wire(x1, y1, x2, y2, net)
        # last check, as for every block: a wire that would touch another net is taken out again
        sanitize(g, design.warnings, "top sheet", [(x, y, n) for b in boxes for n, x, y, _ in b["pins"]])
        conn = Conn(g, terminals_of(g, boxes))
        for b in boxes:
            for n, px, py, d in b["pins"]:
                pieces = {conn.find((x, y)) for bb in boxes for m, x, y, _ in bb["pins"] if m is n}
                if n in tp.open or len(pieces) > 1 or groups:
                    r = label_rect(px + 2 * d[0], py, d, b["names"].get(n, n.short), "local")
                    g.rects.append(r)
                    g.pends.append(Pend(n, px, py, d, key=("sheet pin", b["sheet"].name, n.name), rect=r))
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
        if self.opts.get("route", True) and g.pends:
            Router(g, terms, self.opts.get("max_route_root", 200), clear=1.0).route_all()
        warn: list = []
        stats = finish_nets(g, terms, lambda net: False, lambda net: "local", warn,
                            keep_names=lambda net: net.sheets() == {root})     # not the wires between sheets
        keep_marks(g)
        self.label_texts(g, root)
        shorts = Conn(g, terms).shorts()
        tree, st = write.sheet_tree(design, root, g, terms, design.all_libs, paper, boxes=boxes,
                                    shape_of=self.shape_of, sheet_no=0)
        st.update(stats, paper=paper, shorts=shorts, warnings=warn)
        return tree, st


def keep_marks(g: Group) -> None:
    """A no-connect mark on a pin that is on a net all the same stays on the pin: pins stacked on
    one point, a supply symbol on a pin that is left open, two pins tied together and left open.
    KiCad reads the mark as "this net needs no driver"."""
    have = {(c.x, c.y) for c in g.ncs}
    for s in g.syms:
        for p in s.part.pins:
            if p.nc and p.net is not None and s.pin_at(p) not in have:
                have.add(s.pin_at(p))
                g.ncs.append(NoConn(*s.pin_at(p)))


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
        # a class given by a directive label on a wire, or by a wildcard the new name no longer matches
        wanted = {}
        for name, cls in ref_nl.net_class.items():
            now = res.renamed.get(name, name)
            if cls not in ("", "Default") and now in new_nl.nets and new_nl.net_class.get(now, "Default") != cls:
                wanted[now] = cls
        if (res.renamed or wanted) and patch_net_classes(out_dir / (design.name + ".kicad_pro"), res.renamed, wanted):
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
            variant = str(sx.value(n, "lib_name") or "")
            if variant and variant in libs and variant not in out:
                # the drawing's own variant of a library symbol: KiCad's netlist names it without a library
                out[variant] = sx.clone(libs[variant])
            node = libs.get(variant or lib_id)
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
        o["marked_pins"] = source.marked_pins(sch_root)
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


def _add_classes(ns: dict, names: set) -> None:
    """Net classes the project does not define yet. Membership comes from the netlist; the rules
    of a class are not in it and start as the default's."""
    classes = ns.setdefault("classes", [])
    have = {k.get("name") for k in classes}
    default = next((k for k in classes if k.get("name") == "Default"), DEFAULT_CLASS)
    for i, cls in enumerate(sorted({one for n in names for one in n.split(",")} - have)):
        classes.append({**default, "name": cls, "priority": i})


def write_project(design: Design, c, libs, out_dir: Path, opts: dict) -> None:
    """Project file and library table for a design that has no source project."""
    pro = out_dir / (design.name + ".kicad_pro")
    base = opts.get("project")
    data = json.loads(Path(base).read_text()) if base else {"meta": {"version": 3}}
    data.setdefault("meta", {})["filename"] = pro.name
    if c.net_class_of:
        ns = data.setdefault("net_settings", {})
        _add_classes(ns, set(c.net_class_of.values()))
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


def patch_net_classes(pro: Path, renamed: dict, wanted: dict | None = None) -> bool:
    """Net-class patterns that name a net exactly follow the net to its new name. ``wanted``
    (net -> class) are nets that would lose their class in the redraw; each gets a pattern of its own."""
    if not pro.is_file():
        return False
    data = json.loads(pro.read_text())
    pats = (data.get("net_settings") or {}).get("netclass_patterns") or []
    hit = False
    for p in pats:
        if p.get("pattern") in renamed:
            p["pattern"] = renamed[p["pattern"]]
            hit = True
    if wanted:
        ns = data.setdefault("net_settings", {})
        _add_classes(ns, set(wanted.values()))
        pats = ns.setdefault("netclass_patterns", [])
        done = {(p.get("netclass"), p.get("pattern")) for p in pats}
        for net, cls in sorted(wanted.items()):
            for one in cls.split(","):
                if (one, net) not in done:
                    pats.append({"netclass": one, "pattern": net})
                    hit = True
    if hit:
        pro.write_text(json.dumps(data, indent=2) + "\n")
    return hit
