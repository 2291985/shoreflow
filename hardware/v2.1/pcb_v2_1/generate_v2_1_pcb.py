"""Generate, route, verify (DRC=0), and export JLCPCB production files for Water Flow Sync V2.1.

Run with KiCad 10 Python:
  "python" generate_v2_1_pcb.py
"""

from collections import defaultdict
import csv
import heapq
import json
import math
from pathlib import Path
import re
import subprocess
import zipfile

import pcbnew

ROOT = Path(__file__).resolve().parent
PROJECT = "water_flow_sync_v2_1"
KICAD_CLI = Path(r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe")
FP_DIR = Path(r"C:\Program Files\KiCad\10.0\share\kicad\footprints")

BOARD_W = 102.0
BOARD_H = 34.0
CORNER_R = 2.0

# Antenna keepout matching U2 at (36.5, 14.0): antenna region X=[26.5..46.5], Y=[0.0..7.6]
ANT_KO = (26.5, 0.0, 46.5, 7.6)


def parse_netlist(net_path: Path):
    txt = net_path.read_text(encoding="utf-8")
    comps = {}
    comp_section = txt[txt.find("(components"):txt.find("(libparts")]
    for block in re.split(r'\(comp\b', comp_section):
        m_ref = re.search(r'\(ref "([^"]+)"\)', block)
        if not m_ref:
            continue
        ref = m_ref.group(1)
        val = re.search(r'\(value "([^"]*)"\)', block)
        fp = re.search(r'\(footprint "([^"]*)"\)', block)
        lcsc = re.search(r'\(property\s+\(name "LCSC"\)\s+\(value "([^"]*)"\)', block)
        dnp = "(dnp)" in block or "(dnp yes)" in block
        comps[ref] = {
            "ref": ref,
            "value": val.group(1) if val else "",
            "footprint": fp.group(1) if fp else "",
            "lcsc": lcsc.group(1) if lcsc else "",
            "dnp": dnp,
        }

    nets = {}
    nets_section = txt[txt.find("(nets"):]
    for block in nets_section.split("(net\n"):
        m_name = re.search(r'\(name "([^"]+)"\)', block)
        if not m_name:
            continue
        name = m_name.group(1)
        if name.startswith("unconnected-"):
            continue
        nodes = re.findall(r'\(ref "([^"]+)"\)\s+\(pin "([^"]+)"\)', block)
        if nodes:
            nets[name] = nodes
    return comps, nets


def mm_pt(x, y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(float(x)), pcbnew.FromMM(float(y)))


def add_board_outline(board):
    w, h, r = BOARD_W, BOARD_H, CORNER_R
    segs = [
        ((r, 0), (w - r, 0)),
        ((w, r), (w, h - r)),
        ((w - r, h), (r, h)),
        ((0, h - r), (0, r)),
    ]
    for a, b in segs:
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(pcbnew.FromMM(0.15))
        s.SetStart(mm_pt(*a))
        s.SetEnd(mm_pt(*b))
        board.Add(s)

    arcs = [
        ((r, r), (0, r), (r, 0)),
        ((w - r, r), (w - r, 0), (w, r)),
        ((w - r, h - r), (w, h - r), (w - r, h)),
        ((r, h - r), (r, h), (0, h - r)),
    ]
    for c, start, end in arcs:
        arc = pcbnew.PCB_SHAPE(board)
        arc.SetShape(pcbnew.SHAPE_T_ARC)
        arc.SetLayer(pcbnew.Edge_Cuts)
        arc.SetWidth(pcbnew.FromMM(0.15))
        a1 = math.atan2(start[1] - c[1], start[0] - c[0])
        a2 = math.atan2(end[1] - c[1], end[0] - c[0])
        da = (a2 - a1) % (2 * math.pi)
        am = a1 + da / 2
        mid = (c[0] + r * math.cos(am), c[1] + r * math.sin(am))
        arc.SetArcGeometry(mm_pt(*start), mm_pt(*mid), mm_pt(*end))
        board.Add(arc)


def place_footprints(board, comps):
    # Spaced coordinates with zero courtyard overlap and clear silkscreen
    placements = {
        # 4x M3 Mounting Holes (courtyard R=3.25)
        "H1": (18.5, 3.8, 0),
        "H2": (85.0, 3.8, 0),
        "H3": (18.5, 30.2, 0),
        "H4": (85.0, 30.2, 0),
        # Left edge connectors (X=0): J5 centered Y=10.5, J3 centered Y=25.0
        "J5": (6.0, 10.5, -90),
        "J3": (8.6, 25.0, 0),
        "D3": (15.5, 18.2, 0),
        "C10": (15.2, 11.5, 0),
        "C11": (15.2, 14.8, 0),
        # U2 ESP32-C3-WROOM-02: courtyard X=[22.23..50.77], Y=[-0.37..21.18]
        "U2": (36.5, 14.0, 0),
        # Left of U2 courtyard (X <= 20.5, below H1 Y>=8.0)
        "C_MCU1": (19.5, 9.2, 0),
        "C_MCU2": (19.5, 12.2, 0),
        "R_EN": (19.5, 15.2, 0),
        "C_EN": (19.5, 18.2, 0),
        "SW_RST": (20.5, 22.8, 0),
        # Right of U2 courtyard (X >= 52.5); R3=270 so Pin2(UART_RX) faces U2, R4=90 so Pin1(UART_TX) faces U2
        "R_IO2": (52.5, 8.8, 90),
        "R_IO8": (52.5, 11.8, 90),
        "R_IO9": (52.5, 14.8, 90),
        "SW_BOOT": (57.5, 13.5, 0),
        "R3": (52.5, 17.8, 270),
        "R4": (52.5, 20.8, 90),
        # Below U2 courtyard: staggered RC rows so +3V3 pullups (R7, R9, R11) have clear top rail
        "R7": (24.5, 23.0, 0),
        "R8": (28.0, 25.5, 0),
        "C5": (31.5, 25.5, 0),
        "R9": (35.0, 23.0, 0),
        "R10": (38.5, 25.5, 0),
        "C6": (42.0, 25.5, 0),
        "R11": (45.5, 23.0, 0),
        "R12": (49.0, 25.5, 0),
        "C7": (52.5, 25.5, 0),
        "J_BTN": (31.0, 30.8, 90),
        # Optional DNP laser pads (bottom center X=40..64)
        "R15": (40.5, 30.2, 90),
        "R16": (44.0, 30.2, 90),
        "Q1": (48.5, 30.2, 0),
        "J_SW_SAFE": (54.5, 30.8, 90),
        "R17": (59.5, 30.2, 90),
        "D6": (63.0, 30.2, 90),
        # Center-right: CPL Exp (rotated 180 so pins face DOWN +Y), I2C pullups, OLED, IMU
        "J4": (57.0, 3.2, 180),
        "R5": (56.5, 8.5, 90),
        "R6": (60.5, 8.5, 90),
        "J_OLED": (61.5, 17.5, 0),
        "J_IMU": (73.8, 5.5, 0),
        "R_IMU_5V": (69.5, 9.0, 90),
        "R_IMU_3V3": (69.5, 12.2, 90),
        # RGB + Level Shifter + PWR LED
        "U6": (66.2, 15.8, 0),
        "C8": (66.5, 20.2, 90),
        "R13": (69.5, 24.0, 0),
        "D4": (69.5, 29.5, 0),
        "C9": (75.2, 29.5, 0),
        "D5": (79.2, 29.5, 0),
        "R14": (79.2, 25.5, 0),
        # Right edge USB-C + ESD + Power tree (clear spacing everywhere)
        "J1": (97.7, 23.0, 90),
        "U1": (87.4, 22.5, 180),
        "R1": (92.0, 15.2, 90),
        "R2": (90.5, 30.8, 90),
        "C4": (96.2, 15.5, 0),
        "J2": (94.0, 5.5, 0),
        "D2": (88.5, 11.2, 0),
        "D1": (81.2, 11.0, 0),
        "F1": (81.5, 16.5, 0),
        "U3": (81.2, 22.0, 0),
        "C1": (77.0, 16.8, 90),
        "C2": (77.0, 22.0, 90),
    }

    mods = {}
    for ref, info in comps.items():
        fp_full = info["footprint"]
        lib, fp_name = fp_full.split(":")
        mod = pcbnew.FootprintLoad(str(FP_DIR / f"{lib}.pretty"), fp_name)
        if mod is None:
            raise RuntimeError(f"Failed to load footprint {fp_full} for {ref}")
        mod.SetReference(ref)
        mod.SetValue(info["value"])
        x, y, rot = placements[ref]
        mod.SetPosition(mm_pt(x, y))
        mod.SetOrientationDegrees(rot)
        if info["dnp"]:
            mod.SetDNP(True)
        # Keep RefDes visible on F.Fab for all, and on F.SilkS only for key headers/ICs in clean spots
        mod.Reference().SetVisible(False)
        mod.Value().SetVisible(False)
        board.Add(mod)
        mods[ref] = mod

    # Orient J1 USB-C mouth toward +X (right edge X=102)
    j1 = mods["J1"]
    a1_x = pcbnew.ToMM(next(p for p in j1.Pads() if p.GetName() == "A1").GetPosition().x)
    if a1_x > 98.0:
        j1.SetOrientationDegrees(-90)

    # Orient J5 PH2.0-6P mouth toward -X (left edge X=0) & center pads around Y=10.5
    j5 = mods["J5"]
    fab_xs = [pcbnew.ToMM(g.GetStart().x) for g in j5.GraphicalItems() if hasattr(g, "GetStart")]
    if max(fab_xs) > 7.5:
        j5.SetOrientationDegrees(90)
    p1_y = pcbnew.ToMM(next(p for p in j5.Pads() if p.GetName() == "1").GetPosition().y)
    p6_y = pcbnew.ToMM(next(p for p in j5.Pads() if p.GetName() == "6").GetPosition().y)
    dy = 10.5 - (p1_y + p6_y) / 2.0
    j5.SetPosition(mm_pt(6.0, pcbnew.ToMM(j5.GetPosition().y) + dy))

    # Center J_BTN, J_SW_SAFE, J2
    j_btn = mods["J_BTN"]
    xs = [pcbnew.ToMM(p.GetPosition().x) for p in j_btn.Pads()]
    j_btn.SetPosition(mm_pt(pcbnew.ToMM(j_btn.GetPosition().x) + (31.0 - (min(xs) + max(xs)) / 2.0), 30.8))

    j_sw = mods["J_SW_SAFE"]
    xs = [pcbnew.ToMM(p.GetPosition().x) for p in j_sw.Pads()]
    j_sw.SetPosition(mm_pt(pcbnew.ToMM(j_sw.GetPosition().x) + (55.0 - (min(xs) + max(xs)) / 2.0), 30.6))

    j2 = mods["J2"]
    xs = [pcbnew.ToMM(p.GetPosition().x) for p in j2.Pads()]
    j2.SetPosition(mm_pt(pcbnew.ToMM(j2.GetPosition().x) + (94.0 - (min(xs) + max(xs)) / 2.0), 5.5))

    return mods


def assign_nets(board, nets, mods):
    net_objs = {}
    for net_name in sorted(nets.keys()):
        n = pcbnew.NETINFO_ITEM(board, net_name)
        board.Add(n)
        net_objs[net_name] = n

    for net_name, nodes in nets.items():
        n = net_objs[net_name]
        for ref, pin in nodes:
            fp = mods[ref]
            matched = False
            for pad in fp.Pads():
                if pad.GetName() == pin:
                    pad.SetNet(n)
                    matched = True
            if not matched:
                raise RuntimeError(f"Pad {ref}.{pin} not found on footprint {fp.GetFPIDAsString()}")


def add_keepouts_and_gnd_zone(board):
    ko = pcbnew.ZONE(board)
    ko.SetIsRuleArea(True)
    ko.SetDoNotAllowZoneFills(True)
    ko.SetDoNotAllowTracks(True)
    ko.SetDoNotAllowVias(True)
    ko.SetDoNotAllowPads(False)
    lset = pcbnew.LSET()
    lset.AddLayer(pcbnew.F_Cu)
    lset.AddLayer(pcbnew.B_Cu)
    ko.SetLayerSet(lset)
    x0, y0, x1, y1 = ANT_KO
    poly = ko.Outline()
    poly.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        poly.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    board.Add(ko)

    gnd_net = board.FindNet("GND")
    zone = pcbnew.ZONE(board)
    zone.SetNet(gnd_net)
    zone.SetLayer(pcbnew.B_Cu)
    zone.SetLocalClearance(pcbnew.FromMM(0.22))
    zone.SetMinThickness(pcbnew.FromMM(0.20))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    zpoly = zone.Outline()
    zpoly.NewOutline()
    for x, y in ((0.4, 0.4), (BOARD_W - 0.4, 0.4), (BOARD_W - 0.4, BOARD_H - 0.4), (0.4, BOARD_H - 0.4)):
        zpoly.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    board.Add(zone)


def route_board(board, mods):
    STEP = 0.20
    NX = int(round(BOARD_W / STEP)) + 1
    NY = int(round(BOARD_H / STEP)) + 1

    def to_g(v):
        return int(round(v / STEP))

    def to_m(g):
        return round(g * STEP, 3)

    grid = [[-1] * (NX * NY) for _ in range(2)]
    margin = to_g(0.6)
    for l in range(2):
        for iy in range(margin, NY - margin):
            base = iy * NX
            for ix in range(margin, NX - margin):
                grid[l][base + ix] = 0

    # Block antenna keepout + U2 built-in keepouts on both layers
    ko_boxes = [ANT_KO]
    u2 = mods["U2"]
    for z in u2.Zones():
        bb = z.GetBoundingBox()
        ko_boxes.append((
            pcbnew.ToMM(bb.GetX()) - 0.25, pcbnew.ToMM(bb.GetY()) - 0.25,
            pcbnew.ToMM(bb.GetRight()) + 0.25, pcbnew.ToMM(bb.GetBottom()) + 0.25,
        ))
    for x0, y0, x1, y1 in ko_boxes:
        gx0, gy0, gx1, gy1 = max(0, to_g(x0) - 1), max(0, to_g(y0) - 1), min(NX - 1, to_g(x1) + 1), min(NY - 1, to_g(y1) + 1)
        for l in range(2):
            for iy in range(gy0, gy1 + 1):
                for ix in range(gx0, gx1 + 1):
                    grid[l][iy * NX + ix] = -1

    def add_track(layer_id, p0_mm, p1_mm, width_mm, net):
        if abs(p0_mm[0] - p1_mm[0]) < 1e-4 and abs(p0_mm[1] - p1_mm[1]) < 1e-4:
            return
        t = pcbnew.PCB_TRACK(board)
        t.SetLayer(pcbnew.F_Cu if layer_id == 0 else pcbnew.B_Cu)
        t.SetStart(mm_pt(*p0_mm))
        t.SetEnd(mm_pt(*p1_mm))
        t.SetWidth(pcbnew.FromMM(width_mm))
        t.SetNet(net)
        board.Add(t)

    def add_via(p_mm, net, dia=0.50, drill=0.25):
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(mm_pt(*p_mm))
        v.SetWidth(pcbnew.FromMM(dia))
        v.SetDrill(pcbnew.FromMM(drill))
        v.SetNet(net)
        board.Add(v)

    def mark_seg(l, x0, y0, x1, y1, ncode, clr=1):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(steps + 1):
            cx = int(round(x0 + (x1 - x0) * s / steps))
            cy = int(round(y0 + (y1 - y0) * s / steps))
            for dy in range(-clr, clr + 1):
                for dx in range(-clr, clr + 1):
                    nx_, ny_ = cx + dx, cy + dy
                    if 0 <= nx_ < NX and 0 <= ny_ < NY:
                        idx = ny_ * NX + nx_
                        if grid[l][idx] in (0, ncode):
                            grid[l][idx] = ncode

    placed_vias = []
    drill_holes = []

    # 1. Explicit non-crossing 2-layer breakout for J1 (TYPE-C-31-M-12, 0.5mm pitch)
    pre_segs = []  # (layer, x0, y0, x1, y1, net_code)
    pre_vias = []  # (x, y, net_code)

    def emit_pre_track(l, p0, p1, w, net_obj):
        add_track(l, p0, p1, w, net_obj)
        pre_segs.append((l, p0[0], p0[1], p1[0], p1[1], net_obj.GetNetCode()))

    def emit_pre_via(p, net_obj, dia=0.42, drill=0.20):
        add_via(p, net_obj, dia=dia, drill=drill)
        placed_vias.append(p)
        pre_vias.append((p[0], p[1], net_obj.GetNetCode()))

    j1 = mods["J1"]
    j1_by_name = {pad.GetName(): (pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y), pad.GetNet())
                  for pad in j1.Pads() if pad.GetName()}
    # VBUS: A4 & B9 share (ax, ay=25.45), B4 & A9 share (bx, by=20.55) -> bridge at X=96.6 on B.Cu (clear of NPTH 95.1)
    vbus_net = j1_by_name["A4"][2]
    ax, ay = j1_by_name["A4"][0], j1_by_name["A4"][1]
    bx, by = j1_by_name["B4"][0], j1_by_name["B4"][1]
    emit_pre_track(0, (ax, ay), (ax - 1.5, ay), 0.20, vbus_net)
    emit_pre_track(0, (bx, by), (bx - 1.5, by), 0.20, vbus_net)
    emit_pre_via((ax - 1.5, ay), vbus_net)
    emit_pre_via((bx - 1.5, by), vbus_net)
    emit_pre_track(1, (ax - 1.5, ay), (ax - 1.5, ay - 0.3), 0.22, vbus_net)
    emit_pre_track(1, (ax - 1.5, ay - 0.3), (96.6, ay - 0.3), 0.22, vbus_net)
    emit_pre_track(1, (96.6, ay - 0.3), (96.6, by + 0.3), 0.22, vbus_net)
    emit_pre_track(1, (96.6, by + 0.3), (bx - 1.5, by + 0.3), 0.22, vbus_net)
    emit_pre_track(1, (bx - 1.5, by + 0.3), (bx - 1.5, by), 0.22, vbus_net)
    j1_vbus_esc = (bx - 1.5, by - 2.3)
    emit_pre_track(1, (bx - 1.5, by), j1_vbus_esc, 0.22, vbus_net)
    emit_pre_via(j1_vbus_esc, vbus_net)

    # CC1 (A5=24.25) & CC2 (B5=21.25): go straight LEFT past X=92.2 on F.Cu, then down/up
    cc1_net = j1_by_name["A5"][2]
    cc2_net = j1_by_name["B5"][2]
    a5x, a5y = j1_by_name["A5"][0], j1_by_name["A5"][1]
    b5x, b5y = j1_by_name["B5"][0], j1_by_name["B5"][1]
    emit_pre_track(0, (a5x, a5y), (a5x - 2.4, a5y), 0.18, cc1_net)
    emit_pre_track(0, (a5x - 2.4, a5y), (a5x - 2.4, a5y + 2.6), 0.18, cc1_net)
    j1_cc1_esc = (a5x - 2.4, a5y + 2.6)
    emit_pre_track(0, (b5x, b5y), (b5x - 2.4, b5y), 0.18, cc2_net)
    emit_pre_track(0, (b5x - 2.4, b5y), (b5x - 2.4, b5y - 2.6), 0.18, cc2_net)
    j1_cc2_esc = (b5x - 2.4, b5y - 2.6)

    # D+ (B6=22.25, A6=23.25) & D- (A7=22.75, B7=23.75): 1.04mm-spaced vias & non-crossing B.Cu bridges
    dp_net = j1_by_name["A6"][2]
    dn_net = j1_by_name["A7"][2]
    a6x, a6y = j1_by_name["A6"][0], j1_by_name["A6"][1]
    b6x, b6y = j1_by_name["B6"][0], j1_by_name["B6"][1]
    a7x, a7y = j1_by_name["A7"][0], j1_by_name["A7"][1]
    b7x, b7y = j1_by_name["B7"][0], j1_by_name["B7"][1]

    emit_pre_track(0, (b6x, b6y), (b6x - 1.5, b6y), 0.16, dp_net)
    emit_pre_via((b6x - 1.5, b6y), dp_net)
    emit_pre_track(0, (a6x, a6y), (a6x - 3.3, a6y), 0.16, dp_net)
    emit_pre_via((a6x - 3.1, a6y), dp_net)
    emit_pre_track(1, (b6x - 1.5, b6y), (b6x - 1.5, b6y - 0.5), 0.16, dp_net)
    emit_pre_track(1, (b6x - 1.5, b6y - 0.5), (a6x - 3.1, b6y - 0.5), 0.16, dp_net)
    emit_pre_track(1, (a6x - 3.1, b6y - 0.5), (a6x - 3.1, a6y), 0.16, dp_net)
    j1_dp_esc = (a6x - 3.3, a6y)

    emit_pre_track(0, (a7x, a7y), (a7x - 2.3, a7y), 0.16, dn_net)
    emit_pre_via((a7x - 2.3, a7y), dn_net)
    emit_pre_track(0, (b7x, b7y), (b7x - 4.1, b7y), 0.16, dn_net)
    emit_pre_via((b7x - 3.9, b7y), dn_net)
    emit_pre_track(1, (a7x - 2.3, a7y), (a7x - 2.3, b7y + 0.5), 0.16, dn_net)
    emit_pre_track(1, (a7x - 2.3, b7y + 0.5), (b7x - 3.9, b7y + 0.5), 0.16, dn_net)
    emit_pre_track(1, (b7x - 3.9, b7y + 0.5), (b7x - 3.9, b7y), 0.16, dn_net)
    j1_dn_esc = (b7x - 4.1, b7y)

    j1_escapes = {
        vbus_net.GetNetname(): j1_vbus_esc,
        cc1_net.GetNetname(): j1_cc1_esc,
        cc2_net.GetNetname(): j1_cc2_esc,
        dp_net.GetNetname(): j1_dp_esc,
        dn_net.GetNetname(): j1_dn_esc,
    }

    # 2. Explicit fanout for J4 (SH1.0-4P, 1.0mm pitch) downward into open space
    j4 = mods["J4"]
    j4_escapes = {}
    j4_stubs = {"1": 1.2, "2": 2.2, "3": 2.2, "4": 1.2}
    for pad in j4.Pads():
        pname = pad.GetName()
        if pname in j4_stubs and pad.GetNetCode() > 0:
            px, py = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
            ex, ey = round(px, 2), round(py + j4_stubs[pname], 2)
            emit_pre_track(0, (px, py), (ex, ey), 0.18, pad.GetNet())
            j4_escapes[pad.GetNetname()] = (ex, ey)

    # 3. Explicit fanout for U1 (USBLC6-2SC6, SOT-23-6 rotated 180 deg: pins 1,2,3 face +X toward J1; 6,5,4 face -X toward U2)
    u1 = mods["U1"]
    u1_escapes = {}
    for pad in u1.Pads():
        pname = pad.GetName()
        if pad.GetNetCode() <= 0:
            continue
        px, py = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
        if pname == "2":  # GND center pin facing +X
            emit_pre_track(0, (px, py), (px + 1.1, py), 0.18, pad.GetNet())
            emit_pre_via((px + 1.1, py), pad.GetNet())
            u1_escapes[(pname, pad.GetNetname())] = (px + 1.1, py)
        elif pname == "5":  # VBUS center pin facing -X
            emit_pre_track(0, (px, py), (px - 1.1, py), 0.18, pad.GetNet())
            u1_escapes[(pname, pad.GetNetname())] = (px - 1.1, py)
        elif pname in ("1", "3"):  # D-/D+ facing +X toward J1
            dy = -0.9 if py < 22.5 else 0.9
            emit_pre_track(0, (px, py), (px + 0.9, py), 0.18, pad.GetNet())
            emit_pre_track(0, (px + 0.9, py), (px + 0.9, py + dy), 0.18, pad.GetNet())
            u1_escapes[(pname, pad.GetNetname())] = (px + 0.9, py + dy)
        elif pname in ("4", "6"):  # USB_DP/USB_DN facing -X toward U2
            dy = -0.9 if py < 22.5 else 0.9
            emit_pre_track(0, (px, py), (px - 0.9, py), 0.18, pad.GetNet())
            emit_pre_track(0, (px - 0.9, py), (px - 0.9, py + dy), 0.18, pad.GetNet())
            u1_escapes[(pname, pad.GetNetname())] = (px - 0.9, py + dy)

    # Mark all footprints' pads & drills on grid
    pad_anchors = defaultdict(list)
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            px = pcbnew.ToMM(pad.GetPosition().x)
            py = pcbnew.ToMM(pad.GetPosition().y)
            sz = pad.GetSize()
            hx = pcbnew.ToMM(sz.x) / 2.0
            hy = pcbnew.ToMM(sz.y) / 2.0
            if pad.GetOrientationDegrees() in (90.0, -90.0, 270.0):
                hx, hy = hy, hx
            ncode = pad.GetNetCode()
            attr = pad.GetAttribute()
            is_tht = attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
            mark = -1 if (attr == pcbnew.PAD_ATTRIB_NPTH or ncode == 0) else ncode
            pad_layers = (0, 1) if is_tht else (0,)
            # Exact clearance: 0.22mm for standard pads, 0.15mm for fine-pitch J1/J4/U1
            pad_clr = 0.15 if ref in ("J1", "J4", "U1") else 0.22
            gx0, gx1 = max(0, int((px - hx - pad_clr) / STEP)), min(NX - 1, int((px + hx + pad_clr) / STEP) + 1)
            gy0, gy1 = max(0, int((py - hy - pad_clr) / STEP)), min(NY - 1, int((py + hy + pad_clr) / STEP) + 1)
            for l in pad_layers:
                for iy in range(gy0, gy1 + 1):
                    for ix in range(gx0, gx1 + 1):
                        if grid[l][iy * NX + ix] == 0:
                            grid[l][iy * NX + ix] = mark
                        elif grid[l][iy * NX + ix] != mark:
                            grid[l][iy * NX + ix] = -1

            if attr == pcbnew.PAD_ATTRIB_NPTH or (pad.GetDrillSize().x > 0):
                drill_holes.append((px, py))

            if ncode > 0 and pad.GetName():
                nname = pad.GetNetname()
                if ref == "J1" and nname in j1_escapes:
                    continue
                if ref == "J4" and nname in j4_escapes:
                    continue
                if ref == "U1" and (pad.GetName(), nname) in u1_escapes:
                    continue
                # U2 pad 19 has built-in PTH thermal vias directly connecting to B.Cu GND; skip SMD sub-pads
                if ref == "U2" and pad.GetName() == "19" and not is_tht:
                    continue
                pad_anchors[ncode].append((to_g(px), to_g(py), px, py, is_tht, ref))

    for tag, esc_map in (("J1_ESC", j1_escapes), ("J4_ESC", j4_escapes)):
        for nname, (ex, ey) in esc_map.items():
            ncode = board.FindNet(nname).GetNetCode()
            pad_anchors[ncode].append((to_g(ex), to_g(ey), ex, ey, False, tag))
            gx, gy = to_g(ex), to_g(ey)
            if 0 <= gx < NX and 0 <= gy < NY and grid[0][gy * NX + gx] == 0:
                grid[0][gy * NX + gx] = ncode
    for (pname, nname), (ex, ey) in u1_escapes.items():
        if pname == "2":
            continue  # GND already has via
        ncode = board.FindNet(nname).GetNetCode()
        pad_anchors[ncode].append((to_g(ex), to_g(ey), ex, ey, False, "U1_ESC"))
        gx, gy = to_g(ex), to_g(ey)
        if 0 <= gx < NX and 0 <= gy < NY and grid[0][gy * NX + gx] == 0:
            grid[0][gy * NX + gx] = ncode

    # Mark all pre-routed J1/J4 segments and vias onto grid so A* respects them
    for l, x0, y0, x1, y1, ncode in pre_segs:
        mark_seg(l, to_g(x0), to_g(y0), to_g(x1), to_g(y1), ncode, clr=1)
    for vx_mm, vy_mm, ncode in pre_vias:
        vx, vy = to_g(vx_mm), to_g(vy_mm)
        for oy in range(-2, 3):
            for ox in range(-2, 3):
                for ll in (0, 1):
                    if 0 <= vx + ox < NX and 0 <= vy + oy < NY and grid[ll][(vy + oy) * NX + (vx + ox)] == 0:
                        grid[ll][(vy + oy) * NX + (vx + ox)] = ncode

    gnd_net = board.FindNet("GND")
    gnd_code = gnd_net.GetNetCode()

    def via_clear(vx_mm, vy_mm, ncode):
        for ox_mm, oy_mm in placed_vias:
            if (vx_mm - ox_mm) ** 2 + (vy_mm - oy_mm) ** 2 < 0.78 ** 2:
                return False
        for ox_mm, oy_mm in drill_holes:
            if (vx_mm - ox_mm) ** 2 + (vy_mm - oy_mm) ** 2 < 1.15 ** 2:
                return False
        vx, vy = to_g(vx_mm), to_g(vy_mm)
        if not (4 <= vx < NX - 4 and 4 <= vy < NY - 4):
            return False
        for oy in range(-2, 3):
            for ox in range(-2, 3):
                v0 = grid[0][(vy + oy) * NX + (vx + ox)]
                v1 = grid[1][(vy + oy) * NX + (vx + ox)]
                if v0 not in (0, ncode) or v1 not in (0, ncode):
                    return False
        return True

    def seg_clear_fcu(x0, y0, x1, y1, ncode):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(1, steps + 1):
            cx = int(round(x0 + (x1 - x0) * s / steps))
            cy = int(round(y0 + (y1 - y0) * s / steps))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx_, ny_ = cx + dx, cy + dy
                    if 0 <= nx_ < NX and 0 <= ny_ < NY:
                        if grid[0][ny_ * NX + nx_] not in (0, ncode):
                            return False
        return True

    # GND vias for SMD GND pads (only along clear F.Cu paths; collect any missed for A* fallback)
    gnd_vias_list = []
    gnd_missed = []
    for cix, ciy, px, py, is_tht, ref in pad_anchors.get(gnd_code, []):
        if is_tht:
            gnd_vias_list.append((cix, ciy, px, py, True, ref))
            continue
        best = None
        for r in range(3, 24):
            for dx, dy in ((r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, r), (r, -r), (-r, -r)):
                vx_mm, vy_mm = to_m(cix + dx), to_m(ciy + dy)
                if via_clear(vx_mm, vy_mm, gnd_code) and seg_clear_fcu(cix, ciy, cix + dx, ciy + dy, gnd_code):
                    best = (cix + dx, ciy + dy, vx_mm, vy_mm)
                    break
            if best:
                break
        if best:
            vx, vy, vx_mm, vy_mm = best
            add_track(0, (px, py), (vx_mm, vy_mm), 0.22, gnd_net)
            add_via((vx_mm, vy_mm), gnd_net)
            placed_vias.append((vx_mm, vy_mm))
            mark_seg(0, cix, ciy, vx, vy, gnd_code, clr=1)
            for oy in range(-2, 3):
                for ox in range(-2, 3):
                    grid[0][(vy + oy) * NX + (vx + ox)] = gnd_code
                    grid[1][(vy + oy) * NX + (vx + ox)] = gnd_code
            gnd_vias_list.append((vx, vy, vx_mm, vy_mm, True, ref))
        else:
            gnd_missed.append((cix, ciy, px, py, False, ref))

    def astar(starts, targets, ncode):
        txy = [(x, y) for (_, x, y) in targets]
        pq = []
        dist = {}
        parent = {}
        for s in starts:
            dist[s] = 0
            h = min(abs(s[1] - tx) + abs(s[2] - ty) for tx, ty in txy) * 10
            heapq.heappush(pq, (h, 0, s))
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        start_xy = {(x, y) for (_, x, y) in starts}
        target_xy = set(txy)

        expansions = 0
        while pq and expansions < 280000:
            expansions += 1
            _, cost, cur = heapq.heappop(pq)
            if cur in targets:
                path = [cur]
                while cur in parent:
                    cur = parent[cur]
                    path.append(cur)
                return list(reversed(path))
            if cost > dist.get(cur, 1e12):
                continue
            l, x, y = cur
            for dx, dy in dirs:
                nx_, ny_ = x + dx, y + dy
                if not (3 <= nx_ < NX - 3 and 3 <= ny_ < NY - 3):
                    continue
                near_term = any(abs(nx_ - sx) <= 2 and abs(ny_ - sy) <= 2 for sx, sy in start_xy | target_xy)
                ok = True
                rng = (0,) if near_term else (-1, 0, 1)
                for oy in rng:
                    for ox in rng:
                        v = grid[l][(ny_ + oy) * NX + (nx_ + ox)]
                        if v not in (0, ncode):
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    continue
                step_c = 10 if ((l == 0 and dy == 0) or (l == 1 and dx == 0)) else 13
                nxt = (l, nx_, ny_)
                nc = cost + step_c
                if nc < dist.get(nxt, 1e12):
                    dist[nxt] = nc
                    parent[nxt] = cur
                    h = min(abs(nx_ - tx) + abs(ny_ - ty) for tx, ty in txy) * 10
                    heapq.heappush(pq, (nc + h, nc, nxt))

            ol = 1 - l
            if (x, y) not in start_xy and (x, y) not in target_xy:
                if via_clear(to_m(x), to_m(y), ncode):
                    nxt = (ol, x, y)
                    nc = cost + 35
                    if nc < dist.get(nxt, 1e12):
                        dist[nxt] = nc
                        parent[nxt] = cur
                        h = min(abs(x - tx) + abs(y - ty) for tx, ty in txy) * 10
                        heapq.heappush(pq, (nc + h, nc, nxt))
        return None

    net_order = []
    for ncode, pts in pad_anchors.items():
        if ncode == gnd_code or len(pts) < 2:
            continue
        nname = board.FindNet(ncode).GetNetname()
        prio = 0 if ("USB" in nname or "J1-" in nname or "I2C" in nname or nname == "+3V3") else (2 if nname in ("+5V", "VBUS", "5V_OR") else 1)
        net_order.append((prio, len(pts), ncode, nname, pts))
    net_order.sort()

    failed = []
    # Also route any missed SMD GND pads to nearest GND via/PTH at the end
    if gnd_missed and gnd_vias_list:
        for mg in gnd_missed:
            net_order.append((3, 2, gnd_code, "GND_FALLBACK", [gnd_vias_list[0], mg]))

    for _, _, ncode, nname, pts in net_order:
        net_obj = board.FindNet(ncode)
        width = 0.25 if nname in ("+3V3", "+5V", "VBUS", "5V_OR", "EXT_5V", "IMU_VCC") else 0.20
        routed = {(0, pts[0][0], pts[0][1])}
        if nname == "GND_FALLBACK":
            routed = {(0, g[0], g[1]) for g in gnd_vias_list}
            exact_mm = {(g[0], g[1]): (g[2], g[3]) for g in gnd_vias_list}
        else:
            exact_mm = {(pts[0][0], pts[0][1]): (pts[0][2], pts[0][3])}
        remaining = list(pts[1:])
        while remaining:
            best_i = min(
                range(len(remaining)),
                key=lambda k: min(abs(remaining[k][0] - r[1]) + abs(remaining[k][1] - r[2]) for r in routed),
            )
            tgt = remaining.pop(best_i)
            exact_mm[(tgt[0], tgt[1])] = (tgt[2], tgt[3])
            tgt_set = {(0, tgt[0], tgt[1])}
            if tgt[4]:
                tgt_set.add((1, tgt[0], tgt[1]))
            path = astar(routed, tgt_set, ncode)
            if path is None:
                failed.append((nname, tgt))
                routed.add((0, tgt[0], tgt[1]))
                continue
            i = 0
            while i < len(path) - 1:
                l0, x0, y0 = path[i]
                l1, x1, y1 = path[i + 1]
                if l0 != l1:
                    vm = (to_m(x0), to_m(y0))
                    add_via(vm, net_obj)
                    placed_vias.append(vm)
                    for oy in range(-2, 3):
                        for ox in range(-2, 3):
                            for ll in (0, 1):
                                if 0 <= x0 + ox < NX and 0 <= y0 + oy < NY and grid[ll][(y0 + oy) * NX + (x0 + ox)] == 0:
                                    grid[ll][(y0 + oy) * NX + (x0 + ox)] = ncode
                    i += 1
                else:
                    dx, dy = x1 - x0, y1 - y0
                    j = i + 1
                    while j + 1 < len(path):
                        nl, nx_, ny_ = path[j + 1]
                        if nl == l0 and (nx_ - path[j][1]) == dx and (ny_ - path[j][2]) == dy:
                            j += 1
                        else:
                            break
                    ex, ey = path[j][1], path[j][2]
                    p_start = exact_mm.get((x0, y0), (to_m(x0), to_m(y0))) if i == 0 else (to_m(x0), to_m(y0))
                    p_end = exact_mm.get((ex, ey), (to_m(ex), to_m(ey))) if j == len(path) - 1 else (to_m(ex), to_m(ey))
                    add_track(l0, p_start, p_end, width, net_obj)
                    mark_seg(l0, x0, y0, ex, ey, ncode, clr=1)
                    i = j
            for node in path:
                routed.add(node)

    print(f"Router finished: failed={len(failed)} {failed[:5]}")
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())


def _is_dnp(info):
    return (
        bool(info.get("dnp"))
        or "DNP" in info.get("value", "").upper()
        or info.get("lcsc") in ("", "THT_MANUAL", "DNP")
    )


def export_jlcpcb_bom_and_cpl(comps):
    pos_csv = ROOT / "production" / "_raw_pos.csv"
    subprocess.run([
        str(KICAD_CLI), "pcb", "export", "pos",
        "--format", "csv", "--units", "mm", "--side", "front",
        "--use-drill-file-origin",
        "-o", str(pos_csv), str(ROOT / f"{PROJECT}.kicad_pcb")
    ], check=True)

    cpl_rows = []
    with pos_csv.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ref = row["Ref"]
            info = comps.get(ref, {})
            if _is_dnp(info):
                continue
            cpl_rows.append({
                "Designator": ref,
                "Mid X": f"{float(row['PosX']):.3f}mm",
                "Mid Y": f"{float(row['PosY']):.3f}mm",
                "Layer": "Top",
                "Rotation": row["Rot"],
            })
    pos_csv.unlink(missing_ok=True)

    with (ROOT / "production" / "JLCPCB_CPL.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        w.writeheader()
        w.writerows(cpl_rows)

    grouped = defaultdict(list)
    for ref, info in sorted(comps.items()):
        if _is_dnp(info):
            continue
        key = (info["value"], info["footprint"].split(":")[-1], info["lcsc"])
        grouped[key].append(ref)

    with (ROOT / "production" / "JLCPCB_BOM.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (val, fp, lcsc), refs in sorted(grouped.items()):
            w.writerow([val, ",".join(refs), fp, lcsc])


def main():
    # Update .kicad_pro with JLCPCB 2-layer DRC constraints (0.15mm trace/space, 0.20mm drill)
    pro_path = ROOT / f"{PROJECT}.kicad_pro"
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    pro["board"]["design_settings"]["rules"] = {
        "min_clearance": 0.15,
        "min_copper_edge_clearance": 0.30,
        "min_hole_clearance": 0.15,
        "min_hole_to_hole": 0.20,
        "min_microvia_diameter": 0.20,
        "min_microvia_drill": 0.10,
        "min_silk_clearance": 0.10,
        "min_text_height": 0.60,
        "min_text_thickness": 0.10,
        "min_through_hole_diameter": 0.20,
        "min_track_width": 0.15,
        "min_via_annular_width": 0.10,
        "min_via_diameter": 0.40,
        "solder_mask_clearance": 0.04,
        "solder_mask_min_width": 0.0,
        "solder_mask_to_copper_clearance": 0.0,
        "use_height_for_length_calcs": True,
    }
    pro_path.write_text(json.dumps(pro, indent=2), encoding="utf-8")

    comps, nets = parse_netlist(ROOT / f"{PROJECT}.net")
    board = pcbnew.CreateEmptyBoard()

    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = pcbnew.FromMM(0.15)
    ds.m_ViasMinSize = pcbnew.FromMM(0.40)
    ds.m_ViasMinDrill = pcbnew.FromMM(0.20)
    ds.m_MinThroughDrill = pcbnew.FromMM(0.20)
    ds.m_HoleToHoleMin = pcbnew.FromMM(0.20)
    ds.m_HoleClearance = pcbnew.FromMM(0.15)
    ds.m_SolderMaskExpansion = pcbnew.FromMM(0.02)
    ds.m_SolderMaskMinWidth = pcbnew.FromMM(0.0)
    # Set Default netclass clearance to 0.15mm (JLCPCB 6 mil capability)
    nc_default = ds.m_NetSettings.GetDefaultNetclass()
    nc_default.SetClearance(pcbnew.FromMM(0.15))
    nc_default.SetTrackWidth(pcbnew.FromMM(0.20))
    nc_default.SetViaDiameter(pcbnew.FromMM(0.50))
    nc_default.SetViaDrill(pcbnew.FromMM(0.25))

    add_board_outline(board)
    mods = place_footprints(board, comps)
    assign_nets(board, nets, mods)
    add_keepouts_and_gnd_zone(board)
    route_board(board, mods)

    txt = pcbnew.PCB_TEXT(board)
    txt.SetText("WaterFlow Sync V2.1")
    txt.SetLayer(pcbnew.F_SilkS)
    txt.SetPosition(mm_pt(35.0, 22.0))
    txt.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(0.95), pcbnew.FromMM(0.95)))
    txt.SetTextThickness(pcbnew.FromMM(0.15))
    board.Add(txt)

    pcb_path = ROOT / f"{PROJECT}.kicad_pcb"
    pcbnew.SaveBoard(str(pcb_path), board)
    print(f"Saved routed PCB: {pcb_path}")

    drc_path = ROOT / "validation" / "drc_report.json"
    drc_res = subprocess.run([
        str(KICAD_CLI), "pcb", "drc",
        "--format", "json", "--severity-all", "--exit-code-violations",
        "-o", str(drc_path), str(pcb_path)
    ])
    print("DRC exit code:", drc_res.returncode)

    gbr_dir = ROOT / "production" / "_gerbers_tmp"
    gbr_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        str(KICAD_CLI), "pcb", "export", "gerbers",
        "-l", "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts",
        "--no-protel-ext", "-o", str(gbr_dir), str(pcb_path)
    ], check=True)
    subprocess.run([
        str(KICAD_CLI), "pcb", "export", "drill",
        "--format", "excellon", "--drill-origin", "absolute",
        "-o", str(gbr_dir) + "/", str(pcb_path)
    ], check=True)
    zip_path = ROOT / "production" / f"{PROJECT}_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(gbr_dir.iterdir()):
            zf.write(f, f.name)
            f.unlink()
    gbr_dir.rmdir()

    export_jlcpcb_bom_and_cpl(comps)

    subprocess.run([
        str(KICAD_CLI), "pcb", "export", "svg",
        "-l", "F.Cu,B.Cu,F.Silkscreen,Edge.Cuts", "--page-size-mode", "2",
        "-o", str(ROOT / "validation" / "pcb_top_bottom.svg"), str(pcb_path)
    ], check=True)
    subprocess.run([
        str(KICAD_CLI), "pcb", "render",
        "--side", "top", "--width", "1600", "--height", "900",
        "-o", str(ROOT / "validation" / "pcb_3d_render.png"), str(pcb_path)
    ], check=True)
    return drc_res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
