"""Make tests/fixtures/route/tiny.kicad_pcb with KiCad's pcbnew (run with KiCad's Python, e.g. /usr/bin/python3):

    /usr/bin/python3 -I tests/fixtures/route/make_tiny.py tests/fixtures/route/tiny.kicad_pcb

A 30 x 20 mm two-layer board, four 0805 resistors in a ring (GND - R1 - /A - R2 - /B - R3 - /C - R4 - GND), a GND
pour on B.Cu, no tracks. Small enough for Freerouting to route in seconds; used by tests/test_route.py.
"""
import sys

import pcbnew

FP_LIB = "/usr/share/kicad/footprints/Resistor_SMD.pretty"
mm = pcbnew.FromMM


def main(out):
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    nets = {}
    for name in ("GND", "/A", "/B", "/C"):
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n
    x0, y0, w, h = 100, 100, 30, 20
    corners = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pcbnew.VECTOR2I(mm(ax), mm(ay)))
        s.SetEnd(pcbnew.VECTOR2I(mm(bx), mm(by)))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)
    parts = [("R1", 106, 105, "GND", "/A"), ("R2", 124, 105, "/A", "/B"),
             ("R3", 124, 115, "/B", "/C"), ("R4", 106, 115, "/C", "GND")]
    for ref, x, y, n1, n2 in parts:
        fp = pcbnew.FootprintLoad(FP_LIB, "R_0805_2012Metric")
        fp.SetReference(ref)
        fp.SetValue("1k")
        fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
        for pad in fp.Pads():
            pad.SetNet(nets[n1] if pad.GetNumber() == "1" else nets[n2])
        board.Add(fp)
    zone = pcbnew.ZONE(board)
    zone.SetLayer(pcbnew.B_Cu)
    zone.SetNet(nets["GND"])
    for x, y in [(x0 + 0.5, y0 + 0.5), (x0 + w - 0.5, y0 + 0.5), (x0 + w - 0.5, y0 + h - 0.5), (x0 + 0.5, y0 + h - 0.5)]:
        zone.AppendCorner(pcbnew.VECTOR2I(mm(x), mm(y)), -1)
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    board.Add(zone)
    if not pcbnew.SaveBoard(out, board):
        sys.exit("SaveBoard failed")


if __name__ == "__main__":
    main(sys.argv[1])
