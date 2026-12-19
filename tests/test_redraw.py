"""The redraw engine: geometry helpers offline, one small design end to end with kicad-cli."""
import shutil

import pytest

import schgen
from agentic_pcb.redraw import sx
from agentic_pcb.redraw.draw import Group, Pend
from agentic_pcb.redraw.model import L, R, Net
from agentic_pcb.redraw.route import Conn, Router, finish_nets, normalize, sanitize


def test_sx_round_trip_keeps_quoting():
    text = '(a (b "1.0" 1.0) (c "x y" z) (d "say \\"hi\\""))'
    tree = sx.parse(text)
    assert isinstance(tree[1][1], sx.Q) and not isinstance(tree[1][2], sx.Q)
    assert sx.parse(sx.dump(tree)) == tree


def test_normalize_t_junction_crossing_and_dangling_end():
    a, b = Net("A"), Net("B")
    g = Group()
    g.wire(0, 0, 10, 0, a)            # trunk of A between two pins
    g.wire(5, 0, 5, 4, a)             # T to a third pin
    g.wire(7, -3, 7, 3, b)            # B crosses the trunk without touching it
    g.wire(2, 0, 2, 3, a)             # leads nowhere
    terms = [(0, 0, a), (10, 0, a), (5, 4, a), (7, -3, b), (7, 3, b)]
    segs, dots, four = normalize(g, terms)
    assert dots == [(5, 0)] and four == 0
    assert ((7, -3), (7, 3)) in segs                       # the crossing wire stays one piece
    assert not any((2, 3) in s for s in segs)              # the dangling end is gone
    assert not Conn(g, terms).shorts()


def test_four_way_junction_is_counted():
    a = Net("A")
    g = Group()
    g.wire(0, 0, 4, 0, a)
    g.wire(2, -2, 2, 0, a)
    g.wire(2, 0, 2, 2, a)
    terms = [(0, 0, a), (4, 0, a), (2, -2, a), (2, 2, a)]
    assert normalize(g, terms)[2] == 1


def test_sanitize_takes_out_a_wire_that_would_short():
    a, b = Net("A"), Net("B")
    g = Group()
    g.wire(0, 0, 10, 0, a)
    g.wire(4, 0, 4, 5, b)             # ends on the wire of A: a short
    warnings = []
    assert sanitize(g, warnings, "test") == 1
    assert len(g.wires) == 1 and g.wires[0].net is a and "would touch" in warnings[0]


def test_router_joins_two_open_points_and_finish_labels_the_rest():
    a, b = Net("A"), Net("B")
    g = Group()
    g.rect(8, -3, 12, 3)              # a body between the two points of A
    pa1, pa2 = Pend(a, 0, 0, R, key=1), Pend(a, 20, 0, L, key=2)
    pb1, pb2 = Pend(b, 0, 40, R, key=3), Pend(b, 200, 40, L, key=4)      # too far apart to wire
    g.pends += [pa1, pa2, pb1, pb2]
    terms = [(0, 0, a), (20, 0, a), (0, 40, b), (200, 40, b)]
    assert Router(g, terms, max_cost=60).route_all() == 1
    assert len({Conn(g, terms).find(t[:2]) for t in terms[:2]}) == 1      # A is one piece, around the body
    assert not any(w.y1 == w.y2 == 0 and min(w.x1, w.x2) < 10 < max(w.x1, w.x2) for w in g.wires)
    warnings = []
    finish_nets(g, terms, lambda n: False, lambda n: "local", warnings)
    assert sorted(l.net.name for l in g.labels) == ["B", "B"]            # joined by name instead
    assert not Conn(g, terms).shorts()


def test_open_end_of_a_wire_that_was_taken_out_is_not_wired_from():
    """The far end of a removed wire may lie on the other net; a wire routed from there would join the two."""
    a, b = Net("A"), Net("B")
    g = Group()
    g.wire(0, 0, 0, 10, a)
    g.wire(5, 5, 0, 5, b)             # ends on the wire of A and is taken out
    g.pends += [Pend(b, 0, 5, L, key=1), Pend(a, 0, 10, R, key=2)]
    assert sanitize(g, [], "test") == 1
    assert [p.net for p in g.pends] == [a]


def test_name_on_a_wire_that_was_taken_out_goes_with_it():
    """The wire of B lay on the wire of A and is removed; its name left behind would name A as B."""
    from agentic_pcb.redraw.draw import Label
    a, b = Net("A"), Net("B")
    g = Group()
    g.wire(0, 0, 20, 0, a)
    g.wire(4, 0, 12, 0, b)            # on the same line: taken out
    g.labels.append(Label(b, 6, 0, R, "local", tag=True))
    g.labels.append(Label(a, 15, 0, R, "local", tag=True))
    terms = [(0, 0, a), (20, 0, a)]
    assert Conn(g, terms).shorts() == ["wires join ['A', 'B']"]          # a name joins like a wire does
    assert sanitize(g, [], "test") == 1
    assert [l.net for l in g.labels] == [a] and not Conn(g, terms).shorts()


def test_mark_stays_on_a_pin_that_is_on_a_net():
    """Stacked pins or two tied pins that are left open: the pin has a net and keeps its no-connect mark."""
    from types import SimpleNamespace as NS

    from agentic_pcb.redraw.engine import keep_marks
    net = Net("X")
    pins = [NS(nc=True, net=net, at=(3, 4)), NS(nc=True, net=None, at=(3, 6)), NS(nc=False, net=net, at=(3, 8))]
    g = Group()
    g.syms.append(NS(part=NS(pins=pins), pin_at=lambda p: p.at))
    keep_marks(g)
    keep_marks(g)                     # once only; the open pin without a net gets its mark from the layout
    assert [(c.x, c.y) for c in g.ncs] == [(3, 4)]


def test_a_net_that_is_all_wire_keeps_its_name():
    """Without a label KiCad would name a wired net after one of its pins; the given name is written on a wire."""
    sig, auto = Net("/amp/SIG"), Net("Net-(R1-Pad1)")
    g = Group()
    g.wire(0, 0, 20, 0, sig)
    g.wire(0, 6, 20, 6, auto)
    g.rect(2, -3, 9, -0.5)            # something above the first part of the wire
    terms = [(0, 0, sig), (20, 0, sig), (0, 6, auto), (20, 6, auto)]
    warnings = []
    finish_nets(g, terms, lambda n: False, lambda n: "local", warnings, keep_names=lambda n: True)
    assert [(l.net, l.tag, l.y) for l in g.labels] == [(sig, True, 0)] and not warnings
    assert g.labels[0].x >= 10                                           # clear of what is above the wire
    short = Group()
    short.wire(0, 0, 2, 0, sig)       # no room for the text: reported, not squeezed in
    finish_nets(short, [(0, 0, sig), (2, 0, sig)], lambda n: False, lambda n: "local", warnings, keep_names=lambda n: True)
    assert not short.labels and "no room for its name" in warnings[0]


def soup(path):
    """Label soup: five parts, every pin on a label or a power symbol, nothing wired."""
    s = schgen.Sheet(paper="A4", title="soup")
    nets = {"U1": ("IN", "N1", None), "U2": ("N1", "N2", None), "U3": ("N2", "OUT", "N3"),
            "U4": ("N3", "IN", None), "U5": ("OUT", None, None)}
    for i, (ref, (a, b, c)) in enumerate(nets.items()):
        x, y = 50.8 + 40.64 * (i % 3), 50.8 + 50.8 * (i // 3)
        s.symbol("test:ASYM", ref, x, y, fields={"MPN": "M" + ref})
        for name, px, py, ang in ((a, x - 5.08, y - 2.54, 180), (b, x + 5.08, y + 1.27, 0)):
            if name:
                s.label(name, px, py, ang)
            else:
                s.no_connect(px, py)
        if c:
            s.label(c, x, y + 6.35, 270)
        else:
            s.symbol("power:GND", f"#PWR0{i}", x, y + 6.35, value="GND", units_pins=("1",))
    s.write(path)


def test_redraw_small_design_end_to_end(kicad, tmp_path):
    if not shutil.which("pdftoppm"):
        pytest.skip("pdftoppm not installed")
    from agentic_pcb.redraw import engine, proof
    src = tmp_path / "src" / "soup.kicad_sch"
    src.parent.mkdir()
    soup(src)
    res = engine.redraw(src, tmp_path / "out")
    assert res.equivalent, res.comparison.summary()
    text = res.out_root.read_text()
    assert text.count("(wire") >= 4                        # neighbours are wired, not labelled
    assert text.count('(label "') < 10                     # the source has ten labels
    assert '"M' + 'U3"' in text                            # fields survive
    d = proof.prove(src, res, render=False)
    assert d["ok"] and not d["erc"]["new_errors"]
    assert d["metrics"]["pins_label_only"][1] < d["metrics"]["pins_label_only"][0]
    again = engine.redraw(src, tmp_path / "out2")           # deterministic: same input, same drawing
    assert again.out_root.read_text() == text
    with pytest.raises(Exception):
        engine.redraw(src, src.parent)                     # never writes over the source


def test_flow_puts_small_boxes_under_one_another():
    from agentic_pcb.redraw import pack
    pos, w, h = pack.flow([(40, 60), (20, 20), (20, 20), (30, 50)], width=100, gap=4)
    assert pos == [(0, 0), (44, 0), (44, 24), (68, 0)]         # the third box goes under the second
    assert (w, h) == (98, 60)
    pos, w, h = pack.flow([(40, 60), (20, 20), (20, 20), (30, 50)], width=100, gap=4, stack=False)
    assert pos[2] == (68, 0) and pos[3] == (0, 64)             # plain rows need a second row


def test_choose_takes_the_smallest_paper_and_keeps_the_title_block_free():
    from agentic_pcb.redraw import pack
    a4_w, a4_h = pack.usable(pack.PAPERS[0])
    paper, choice, pos = pack.choose([[(100, 60)], [(100, 60)]])
    assert paper == "A4" and pos == [(0, 0), (105, 0)]
    # a block that only fits beside the other in its flat shape
    paper, choice, pos = pack.choose([[(140, 100)], [(140, 100), (50, 110)]])
    assert paper == "A4" and choice == [0, 1]
    # full width at full height would lie on the title block: next paper
    assert pack.choose([[(a4_w, a4_h)]])[0] == "A3"
    assert pack.choose([[(a4_w - pack.CORNER[0] - 1, a4_h)]])[0] == "A4"
    # the order is given up only when that saves a paper size: tall, wide, tall
    paper, _, pos = pack.choose([[(100, 130)], [(205, 60)], [(100, 130)]])
    assert paper == "A3" and pos == [(0, 0), (0, 135), (105, 0)]
    assert pack.choose([[(100, 130)], [(205, 60)], [(100, 130)]], reorder=False)[0] == "A2"
    assert pack.choose([[(1e5, 10)]]) is None


def _top_case():
    from agentic_pcb.redraw import top

    class S:
        def __init__(self, name):
            self.name = name

        def __repr__(self):
            return self.name
    a, b, c, d = S("a"), S("b"), S("c"), S("d")
    n = {k: Net(k) for k in ("ab1", "ab2", "ac", "ad", "bd", "cd", "solo")}
    ports = {a: [n["ab1"], n["ab2"], n["ac"], n["ad"]], b: [n["ab1"], n["ab2"], n["bd"]],
             c: [n["ac"], n["cd"]], d: [n["ad"], n["bd"], n["cd"], n["solo"]]}
    driver = {n["ab1"]: a, n["ab2"]: a, n["ac"]: a, n["ad"]: a, n["bd"]: b, n["cd"]: c}
    size = lambda s, nl, nr: (26, 2 * max(nl, nr, 1) + 2, 3)        # noqa: E731
    return top, top.plan([a, b, c, d], ports, driver, size), n, (a, b, c, d)


def test_top_sheet_plan_layers_lanes_and_parallel_pins():
    top, tp, n, (a, b, c, d) = _top_case()
    box = {nd.sheet: nd for nd in tp.boxes}
    assert [box[s].layer for s in (a, b, c, d)] == [0, 1, 1, 2]       # a drives b and c, they drive d
    assert box[a].left == [] and set(box[a].right) == {n["ab1"], n["ab2"], n["ac"], n["ad"]}
    assert n["solo"] in tp.open and n["solo"] in box[d].left           # one sheet only: left to the labels
    # the two nets from a to b keep their order at both ends, so they run in parallel
    ia, ib = box[a].right.index, box[b].left.index
    assert (ia(n["ab1"]) < ia(n["ab2"])) == (ib(n["ab1"]) < ib(n["ab2"]))
    # the net from a to d passes the middle column on a lane of its own, outside the boxes
    lanes = [w for w in tp.wires if w[4] is n["ad"] and w[1] == w[3] and w[0] == box[b].x and w[2] == box[b].x + box[b].w]
    assert len(lanes) == 1
    y = lanes[0][1]
    assert all(not (nd.y - 3 <= y <= nd.y + nd.h + 3) for nd in (box[b], box[c]))


def test_top_sheet_plan_wires_join_the_right_pins_and_nothing_else():
    top, tp, n, sheets = _top_case()
    g = Group()
    for w in tp.wires:
        g.wire(*w)
    terms = []
    for nd in tp.boxes:
        terms += [(nd.x, nd.pin_y(m, "l"), m) for m in nd.left] + [(nd.x + nd.w, nd.pin_y(m, "r"), m) for m in nd.right]
    warnings = []
    assert sanitize(g, warnings, "top", terms) == 0, warnings           # no wire touches another net
    conn = Conn(g, terms)
    assert not conn.shorts()
    for net in n.values():
        pieces = {conn.find((x, y)) for x, y, m in terms if m is net}
        assert len(pieces) == 1, net                                   # every net with two sheets is one piece


def test_track_order_is_the_one_the_full_cost_gives_and_stays_fast():
    """The order of the vertical tracks in a channel of the top sheet is found by rating each move
    from the pairs it changes. It must be the order the plain search with ``_cost`` finds, and a
    channel with a hundred nets (a bus between two sheets) must not take minutes."""
    import random
    import time
    from types import SimpleNamespace

    from agentic_pcb.redraw import top

    def plain(bent, straight):
        dropped, bent = [], list(bent)
        while True:
            starts = [sorted(bent, key=lambda c: (min(c[1] + c[2]), c[0].name)),
                      sorted(bent, key=lambda c: (-max(c[1] + c[2]), c[0].name)),
                      sorted(bent, key=lambda c: (min(c[1] or c[2]), c[0].name))]
            best = None
            for cur in starts:
                cost = top._cost(cur, straight)
                improved = True
                while improved:
                    improved = False
                    for i in range(len(cur)):
                        for j in range(len(cur)):
                            if i == j:
                                continue
                            alt = list(cur)
                            alt.insert(j, alt.pop(i))
                            c2 = top._cost(alt, straight)
                            if c2 < cost:
                                cur, cost, improved = alt, c2, True
                if best is None or cost < best[0]:
                    best = (cost, cur)
            if best is None or best[0][0] == 0:
                return (best[1] if best else []), dropped
            worst = min(bent, key=lambda c: (top._cost([b for b in best[1] if b is not c], straight), c[0].name))
            bent.remove(worst)
            dropped.append(worst[0])

    rnd = random.Random(7)

    def channel(n, m, height):
        bent = []
        for i in range(n):
            ls = rnd.sample(range(0, height, 2), rnd.randint(0, 2))
            rs = rnd.sample(range(0, height, 2), rnd.randint(0 if ls else 1, 2))
            bent.append((SimpleNamespace(name=f"N{i}"), ls, rs))
        return bent, [(SimpleNamespace(name=f"S{i}"), [y], [y]) for i, y in enumerate(rnd.sample(range(1, height, 2), m))]

    names = lambda r: ([c[0].name for c in r[0]], [d.name for d in r[1]])      # noqa: E731
    dropped_seen = False
    for _ in range(80):
        bent, straight = channel(rnd.randint(1, 8), rnd.randint(0, 3), rnd.choice([8, 14, 30]))
        want = names(plain(bent, straight))
        assert names(top._tracks(bent, straight)) == want
        dropped_seen = dropped_seen or bool(want[1])
    assert dropped_seen                                    # the case "no order works, a net gets no wire" was covered
    bent, straight = channel(120, 10, 400)
    t = time.time()
    order, _ = top._tracks(bent, straight)
    assert len(order) == 120 and time.time() - t < 20
