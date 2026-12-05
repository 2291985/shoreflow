"""Generate V2.1 KiCad 10 schematic, project, library tables, and netlist for Water Flow Sync V2.1.

Run with KiCad 10 Python (or Python 3 with KiSkill on PYTHONPATH):
  Add KiSkill to PYTHONPATH.
  "python" generate_v2_1_sch.py
"""

from copy import deepcopy
from functools import cache
import json
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

KISKILL_PATH = Path(r"KiSkill")
if str(KISKILL_PATH) not in sys.path:
    sys.path.insert(0, str(KISKILL_PATH))

from kicad_lib import sexp
from kicad_lib.geom import rot_xy
from kicad_lib.verify import Pin, Seg, verify

ROOT = Path(__file__).resolve().parent
STOCK_SYM = Path(r"C:\Program Files\KiCad\10.0\share\kicad\symbols")
PROJECT = "water_flow_sync_v2_1"
TITLE = "Water Flow Sync V2.1 - ESP32-C3-WROOM-02 Mainboard (JLCPCB SMT)"
SUBTITLE = "V2.1 定制生产稿 · 集成 ESP32-C3-WROOM-02 模组 · 保留全部防护与测试接口"


def uid(key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"water-flow-v2-1/{key}"))


def mm(pt):
    return tuple(round(v * 1.27, 3) for v in pt)


def xy(pt):
    return f"{mm(pt)[0]} {mm(pt)[1]}"


def q(v):
    return json.dumps(str(v), ensure_ascii=False)


def children(node, name):
    return [item for item in node if isinstance(item, list) and item[0] == name]


def child(node, name):
    return next(iter(children(node, name)), None)


def font(size=1.27, extra=""):
    return f"(effects (font (size {size} {size})) {extra})"


@cache
def stock_nodes(library: str):
    return {
        str(node[1]): node
        for node in children(sexp.load_file(STOCK_SYM / f"{library}.kicad_sym"), "symbol")
    }


@cache
def stock_symbol(library: str, name: str):
    symbols = stock_nodes(library)
    original = deepcopy(symbols[name])
    parent = child(original, "extends")
    if parent:
        base = stock_symbol(library, str(parent[1]))
        original = [
            "symbol",
            sexp.QStr(name),
            *(deepcopy(el) for el in base[2:] if el[0] != "property"),
            *children(original, "property"),
        ]
        for unit in children(original, "symbol"):
            unit[1] = sexp.QStr(name + str(unit[1])[len(str(parent[1])):])
    return original


class SchematicBuilder:
    def __init__(self):
        self.libraries = {}
        self.items = []
        self.segments = []
        self.junctions = []
        self.pins = {}
        self.bindings = {}
        self.no_connect = []
        self.labels = {}
        self.pwr_idx = 0
        self.seq = 0
        self.bom_rows = []
        self.note(TITLE, (16, 12), 3.6)
        self.note(SUBTITLE, (16, 18), 1.7)

    def new_id(self) -> str:
        self.seq += 1
        return uid(f"item/{self.seq}")

    def add(self, phrase: str):
        self.items.append(sexp.parse(phrase))

    def note(self, text: str, at, size=1.5):
        self.add(f'(text {q(text)} (at {xy(at)} 0) {font(size, "(justify left)")} (uuid {self.new_id()}))')

    def place(self, ref, lib_id, value, at, angle=0, footprint="", lcsc="", dnp=False, fields=None):
        lib, name = lib_id.split(":")
        bare = stock_symbol(lib, name)
        if lib_id not in self.libraries:
            sym_copy = deepcopy(bare)
            sym_copy[1] = sexp.QStr(lib_id)
            self.libraries[lib_id] = sym_copy
        symbol = self.libraries[lib_id]

        pin_numbers = []
        for unit in children(symbol, "symbol"):
            for pin in children(unit, "pin"):
                pnum = str(child(pin, "number")[1])
                u, v, a = (float(k) for k in child(pin, "at")[1:])
                sx, sy = rot_xy(u, v, angle)
                px = at[0] + round(sx / 1.27)
                py = at[1] + round(sy / 1.27)
                directions = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}
                dx, dy = directions[(int(a) + angle) % 360]
                self.pins[(ref, pnum)] = ((px, py), (dx, dy))
                pin_numbers.append(pnum)

        if fields is None:
            fields = ((at[0], at[1] - 6), (at[0], at[1] - 4))
        is_power = ref.startswith("#")
        ref_hide = "(hide yes)" if is_power else ""
        val_hide = "(hide yes)" if ref.startswith("#G") or ref.startswith("#FLG") else ""
        dnp_flag = "yes" if dnp else "no"
        in_bom = "no" if (is_power or dnp) else "yes"
        on_board = "no" if is_power else "yes"

        pins_xml = "".join(f'(pin {q(p)} (uuid {self.new_id()}))' for p in pin_numbers)
        extra_props = ""
        if lcsc:
            extra_props += f'(property "LCSC" {q(lcsc)} (at {xy(at)} 0) {font(extra="(hide yes)")})'

        self.add(
            f'(symbol (lib_id {q(lib_id)}) (at {xy(at)} {angle}) (unit 1)'
            f' (in_bom {in_bom}) (on_board {on_board}) (dnp {dnp_flag}) (uuid {self.new_id()})'
            f' (property "Reference" {q(ref)} (at {xy(fields[0])} 0) {font(1.1, ref_hide)})'
            f' (property "Value" {q(value)} (at {xy(fields[1])} 0) {font(1.1, val_hide)})'
            f' (property "Footprint" {q(footprint)} (at {xy(at)} 0) {font(extra="(hide yes)")})'
            f' (property "Datasheet" "" (at {xy(at)} 0) {font(extra="(hide yes)")})'
            f' {extra_props} {pins_xml}'
            f' (instances (project {q(PROJECT)} (path "/{uid("root")}" (reference {q(ref)}) (unit 1)))))'
        )

        if not is_power and not ref.startswith("H"):
            self.bom_rows.append({
                "ref": ref,
                "value": value,
                "footprint": footprint,
                "lcsc": lcsc,
                "dnp": dnp,
            })

    def wire(self, pts, net=""):
        for a, b in zip(pts, pts[1:]):
            if a != b:
                self.segments.append((net, mm(a), mm(b)))
                self.add(f'(wire (pts (xy {xy(a)}) (xy {xy(b)})) (stroke (width 0) (type default)) (uuid {self.new_id()}))')

    def junction(self, pt):
        self.junctions.append(mm(pt))
        self.add(f'(junction (at {xy(pt)}) (diameter 0) (color 0 0 0 0) (uuid {self.new_id()}))')

    def nc(self, ref, pin):
        pt, _ = self.pins[(ref, str(pin))]
        self.no_connect.append(pt)
        self.add(f'(no_connect (at {xy(pt)}) (uuid {self.new_id()}))')

    def power(self, net, pt, angle=0):
        self.pwr_idx += 1
        ref = f"#GND{self.pwr_idx}" if net == "GND" else f"#PWR{self.pwr_idx}"
        sym = "power:GND" if net == "GND" else f"power:{net}"
        # power:+3V3 -> value "+3V3"
        val = net
        self.place(ref, sym, val, pt, angle=angle)
        p_pt, _ = self.pins[(ref, "1")]
        self.bindings[(ref, "1")] = net
        return p_pt

    def pwr_flag(self, pt):
        self.pwr_idx += 1
        ref = f"#FLG{self.pwr_idx}"
        self.place(ref, "power:PWR_FLAG", "PWR_FLAG", pt, angle=0)
        p_pt, _ = self.pins[(ref, "1")]
        return p_pt

    def stub(self, ref, pin, net, length=3, label_angle=None):
        pt, direction = self.pins[(ref, str(pin))]
        end = (pt[0] + direction[0] * length, pt[1] + direction[1] * length)
        self.wire([pt, end])
        if label_angle is None:
            label_angle = {(1, 0): 180, (-1, 0): 0, (0, 1): 90, (0, -1): 270}[direction]
        self.add(f'(global_label {q(net)} (shape passive) (at {xy(end)} {label_angle}) {font(1.1)} (uuid {self.new_id()}))')
        self.bindings[(ref, str(pin))] = net
        self.labels.setdefault(net, []).append(end)
        return end

    def tie_gnd(self, ref, pin, drop=2):
        pt, direction = self.pins[(ref, str(pin))]
        # Place GND directly along direction or drop down
        if direction == (0, 1):
            g_pt = (pt[0], pt[1] + drop)
            self.wire([pt, g_pt])
            self.power("GND", g_pt, angle=0)
        elif direction == (0, -1):
            g_pt = (pt[0], pt[1] - drop)
            self.wire([pt, g_pt])
            self.power("GND", g_pt, angle=180)
        else:
            mid = (pt[0] + direction[0] * 2, pt[1])
            g_pt = (mid[0], mid[1] + drop)
            self.wire([pt, mid, g_pt])
            self.power("GND", g_pt, angle=0)
        self.bindings[(ref, str(pin))] = "GND"

    def tie_pwr(self, ref, pin, net, rise=2):
        pt, direction = self.pins[(ref, str(pin))]
        if direction == (0, -1):
            p_pt = (pt[0], pt[1] - rise)
            self.wire([pt, p_pt])
            self.power(net, p_pt, angle=0)
        else:
            mid = (pt[0] + direction[0] * 2, pt[1])
            p_pt = (mid[0], mid[1] - rise)
            self.wire([pt, mid, p_pt])
            self.power(net, p_pt, angle=0)
        self.bindings[(ref, str(pin))] = net

    def build_and_save(self):
        # Title block & sheet
        lib_syms = "\n".join(sexp.dumps(node) for node in self.libraries.values())
        items_txt = "\n".join(sexp.dumps(node) for node in self.items)
        sch_txt = (
            f'(kicad_sch (version 20250114) (generator "v2_1_gen") (generator_version "10.0")\n'
            f'  (uuid {uid("root")})\n'
            f'  (paper "A3")\n'
            f'  (title_block\n'
            f'    (title {q(TITLE)})\n'
            f'    (date "2026-12-03")\n'
            f'    (rev "V2.1")\n'
            f'    (company "重庆交通大学 · 便携式水面测速与流态观测装置")\n'
            f'  )\n'
            f'  (lib_symbols\n{lib_syms}\n  )\n'
            f'{items_txt}\n'
            f'  (sheet_instances (path "/" (page "1")))\n'
            f')\n'
        )
        (ROOT / f"{PROJECT}.kicad_sch").write_text(sch_txt, encoding="utf-8")

        pro = {
            "meta": {"filename": f"{PROJECT}.kicad_pro", "version": 1},
            "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
            "board": {"design_settings": {"rules": {}}},
        }
        (ROOT / f"{PROJECT}.kicad_pro").write_text(json.dumps(pro, indent=2), encoding="utf-8")
        (ROOT / "sym-lib-table").write_text('(sym_lib_table (version 7))\n', encoding="utf-8")
        fp_dir = r"C:/Users/hjc/AppData/Local/Programs/KiCad/10.0/share/kicad/footprints"
        fp_libs = [
            "RF_Module", "Connector_USB", "Connector_JST", "Connector_Audio",
            "Connector_PinHeader_2.54mm", "Connector_PinSocket_2.54mm",
            "Package_TO_SOT_SMD", "Diode_SMD", "LED_SMD", "Fuse",
            "Resistor_SMD", "Capacitor_SMD", "Button_Switch_SMD", "MountingHole"
        ]
        fp_entries = "\n".join(
            f'  (lib (name "{lib}") (type "KiCad") (uri "{fp_dir}/{lib}.pretty") (options "") (descr ""))'
            for lib in fp_libs
        )
        (ROOT / "fp-lib-table").write_text(f'(fp_lib_table (version 7)\n{fp_entries}\n)\n', encoding="utf-8")
        print("Saved schematic and project tables.")


def build_v2_1_schematic():
    b = SchematicBuilder()

    # =========================================================================
    # ZONE 1: USB-C OTG, ESD, POWER OR-ING, LDO (Top-Left: X 25..155, Y 28..95)
    # =========================================================================
    b.note("ZONE 1: USB-C OTG + ESD + OR-ING + 3.3V LDO", (18, 25), 2.0)

    # J1: USB-C 16P
    b.place("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "TYPE-C-31-M-12", (32, 50),
            footprint="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", lcsc="C165948",
            fields=((25, 29), (25, 31)))
    # J1 GND pins: A1, A12, B1, B12, SH
    for p in ("A1", "A12", "B1", "B12"):
        b.bindings[("J1", p)] = "GND"
    g_j1 = b.pins[("J1", "A1")][0]
    b.wire([g_j1, (g_j1[0], g_j1[1] + 2)])
    b.power("GND", (g_j1[0], g_j1[1] + 2))
    b.pwr_flag((g_j1[0], g_j1[1] + 2))
    sh_pt = b.pins[("J1", "SH")][0]
    b.wire([sh_pt, (sh_pt[0], g_j1[1] + 2), (g_j1[0], g_j1[1] + 2)])
    b.junction((g_j1[0], g_j1[1] + 2))
    b.bindings[("J1", "SH")] = "GND"

    # SBU1/SBU2 NC
    b.nc("J1", "A8")
    b.nc("J1", "B8")

    # VBUS (A4/A9/B4/B9 share pin location in symbol)
    for p in ("A4", "A9", "B4", "B9"):
        b.bindings[("J1", p)] = "VBUS"
    vb_pt = b.pins[("J1", "A4")][0]
    b.wire([vb_pt, (vb_pt[0] + 6, vb_pt[1])])
    b.power("VBUS", (vb_pt[0] + 6, vb_pt[1]))
    b.pwr_flag((vb_pt[0] + 6, vb_pt[1]))

    # C4: 100nF on VBUS near J1
    b.place("C4", "Device:C", "100nF", (54, 42), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
            fields=((57, 41), (57, 43)))
    b.tie_pwr("C4", 1, "VBUS", 2)
    b.tie_gnd("C4", 2, 2)

    # CC1 -> R1 5.1k -> GND, CC2 -> R2 5.1k -> GND
    b.place("R1", "Device:R", "5.1k 1%", (56, 52), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25802",
            fields=((59, 51), (59, 53)))
    b.place("R2", "Device:R", "5.1k 1%", (66, 58), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25802",
            fields=((69, 57), (69, 59)))
    cc1_pt = b.pins[("J1", "A5")][0]
    r1_1 = b.pins[("R1", "1")][0]
    b.wire([cc1_pt, (r1_1[0], cc1_pt[1]), r1_1])
    b.tie_gnd("R1", 2, 2)
    cc2_pt = b.pins[("J1", "B5")][0]
    r2_1 = b.pins[("R2", "1")][0]
    b.wire([cc2_pt, (r2_1[0], cc2_pt[1]), r2_1])
    b.tie_gnd("R2", 2, 2)

    # D+ (A6, B6) & D- (A7, B7) -> USBLC6-2SC6 -> USB_DP / USB_DN
    b.place("U1", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", (66, 76),
            footprint="Package_TO_SOT_SMD:SOT-23-6", lcsc="C7519",
            fields=((62, 65), (62, 67)))
    dp_a6 = b.pins[("J1", "A6")][0]
    dp_b6 = b.pins[("J1", "B6")][0]
    dn_a7 = b.pins[("J1", "A7")][0]
    dn_b7 = b.pins[("J1", "B7")][0]
    # Merge A7/B7 to U1 pin 1, A6/B6 to U1 pin 3
    u1_p1 = b.pins[("U1", "1")][0]
    u1_p3 = b.pins[("U1", "3")][0]
    b.wire([dn_a7, (50, dn_a7[1]), (50, u1_p1[1]), u1_p1])
    b.wire([dn_b7, (50, dn_b7[1])])
    b.junction((50, dn_b7[1]))
    b.wire([dp_a6, (47, dp_a6[1]), (47, u1_p3[1]), u1_p3])
    b.wire([dp_b6, (47, dp_b6[1])])
    b.junction((47, dp_b6[1]))
    b.tie_gnd("U1", 2, 2)
    b.tie_pwr("U1", 5, "VBUS", 2)
    b.stub("U1", 6, "USB_DN", 4)
    b.stub("U1", 4, "USB_DP", 4)

    # Power OR-ing: VBUS -> D1 (SS34) -> 5V_OR <- D2 (SS34) <- J2 (EXT_5V)
    b.place("J2", "Connector:Conn_01x02_Pin", "XH2.54-2P EXT_5V", (94, 42),
            footprint="Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical", lcsc="C42391660",
            fields=((88, 36), (88, 38)))
    b.tie_gnd("J2", 2, 3)
    b.place("D2", "Diode:SS34", "SS34", (112, 42), angle=180,
            footprint="Diode_SMD:D_SMA", lcsc="C8678", fields=((110, 36), (110, 38)))
    b.wire([b.pins[("J2", "1")][0], b.pins[("D2", "2")][0]])

    b.place("D1", "Diode:SS34", "SS34", (112, 54), angle=180,
            footprint="Diode_SMD:D_SMA", lcsc="C8678", fields=((110, 48), (110, 50)))
    d1_a = b.pins[("D1", "2")][0]
    b.wire([d1_a, (d1_a[0] - 4, d1_a[1])])
    b.power("VBUS", (d1_a[0] - 4, d1_a[1]))

    # Tie D1.K and D2.K -> F1 (PPTC 0.5A) -> +5V
    d1_k = b.pins[("D1", "1")][0]
    d2_k = b.pins[("D2", "1")][0]
    b.wire([d2_k, (d2_k[0] + 4, d2_k[1]), (d2_k[0] + 4, d1_k[1]), d1_k])
    b.junction((d2_k[0] + 4, d1_k[1]))

    b.place("F1", "Device:Polyfuse", "1206L050 0.5A", (130, 54), angle=90,
            footprint="Fuse:Fuse_1206_3216Metric", lcsc="C7542947", fields=((128, 47), (128, 49)))
    b.wire([(d2_k[0] + 4, d1_k[1]), b.pins[("F1", "1")][0]])
    f1_out = b.pins[("F1", "2")][0]
    b.wire([f1_out, (f1_out[0] + 4, f1_out[1])])
    b.power("+5V", (f1_out[0] + 4, f1_out[1]))
    b.pwr_flag((f1_out[0] + 4, f1_out[1]))

    # U3: ME6211C33M5G-N (symbol AP2112K-3.3 has identical SOT-23-5 pinout 1:VIN 2:GND 3:EN 4:NC 5:VOUT)
    b.place("U3", "Regulator_Linear:AP2112K-3.3", "ME6211C33M5G-N", (118, 76),
            footprint="Package_TO_SOT_SMD:SOT-23-5", lcsc="C82942", fields=((114, 66), (114, 68)))
    u3_vin = b.pins[("U3", "1")][0]
    u3_en = b.pins[("U3", "3")][0]
    b.wire([u3_en, (u3_vin[0] - 2, u3_en[1]), (u3_vin[0] - 2, u3_vin[1]), u3_vin])
    b.junction((u3_vin[0] - 2, u3_vin[1]))
    b.wire([(u3_vin[0] - 2, u3_vin[1]), (u3_vin[0] - 4, u3_vin[1]), (u3_vin[0] - 4, u3_vin[1] - 3)])
    b.power("+5V", (u3_vin[0] - 4, u3_vin[1] - 3))
    b.tie_gnd("U3", 2, 3)
    b.nc("U3", 4)
    u3_vout = b.pins[("U3", "5")][0]
    b.wire([u3_vout, (u3_vout[0] + 6, u3_vout[1]), (u3_vout[0] + 6, u3_vout[1] - 3)])
    b.power("+3V3", (u3_vout[0] + 6, u3_vout[1] - 3))

    # C1 (1uF on +5V), C2 (1uF on +3V3), C3 (470uF DNP bulk)
    b.place("C1", "Device:C", "1uF", (102, 76), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C15849",
            fields=((95, 75), (95, 77)))
    b.tie_pwr("C1", 1, "+5V", 2)
    b.tie_gnd("C1", 2, 2)

    b.place("C2", "Device:C", "1uF", (138, 76), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C15849",
            fields=((141, 75), (141, 77)))
    b.tie_pwr("C2", 1, "+3V3", 2)
    b.tie_gnd("C2", 2, 2)

    # Power LED D5 + R14 (680R) on +3V3
    b.place("R14", "Device:R", "680R", (152, 54), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C23224",
            fields=((155, 53), (155, 55)))
    b.tie_pwr("R14", 1, "+3V3", 2)
    b.place("D5", "Device:LED", "LED_PWR_GREEN", (152, 66), angle=270,
            footprint="LED_SMD:LED_0603_1608Metric", lcsc="C72043", fields=((155, 65), (155, 67)))
    b.wire([b.pins[("R14", "2")][0], b.pins[("D5", "2")][0]])
    b.tie_gnd("D5", 1, 2)

    # =========================================================================
    # ZONE 2: ESP32-C3-WROOM-02-N4 MCU CORE (Top-Right: X 170..295, Y 25..120)
    # =========================================================================
    b.note("ZONE 2: ESP32-C3-WROOM-02-N4 CORE & STRAPPING", (175, 25), 2.0)
    b.place("U2", "RF_Module:ESP32-C3-WROOM-02", "ESP32-C3-WROOM-02-N4", (222, 66),
            footprint="RF_Module:ESP32-C3-WROOM-02", lcsc="C2934560",
            fields=((222, 42), (222, 44)))

    # Pin 1: 3V3 + local decoupling C_MCU1 (10uF), C_MCU2 (100nF)
    b.tie_pwr("U2", 1, "+3V3", 3)
    b.place("C_MCU1", "Device:C", "10uF", (184, 46), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C19702",
            fields=((176, 45), (176, 47)))
    b.tie_pwr("C_MCU1", 1, "+3V3", 2)
    b.tie_gnd("C_MCU1", 2, 2)
    b.place("C_MCU2", "Device:C", "100nF", (192, 46), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
            fields=((195, 45), (195, 47)))
    b.tie_pwr("C_MCU2", 1, "+3V3", 2)
    b.tie_gnd("C_MCU2", 2, 2)

    # Pin 9 & 19: GND (both at bottom of U2 symbol)
    b.tie_gnd("U2", 9, 3)
    b.bindings[("U2", "19")] = "GND"

    # Pin 2: EN reset RC + SW_RST (B3U-1000P)
    b.place("R_EN", "Device:R", "10k", (198, 50), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
            fields=((191, 49), (191, 51)))
    b.tie_pwr("R_EN", 1, "+3V3", 2)
    b.place("C_EN", "Device:C", "1uF", (198, 58), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C15849",
            fields=((191, 57), (191, 59)))
    b.tie_gnd("C_EN", 2, 2)
    b.place("SW_RST", "Switch:SW_Push", "SW_RST", (182, 56), footprint="Button_Switch_SMD:SW_SPST_B3U-1000P", lcsc="C231330",
            fields=((175, 55), (175, 57)))
    b.tie_gnd("SW_RST", 1, 3)
    en_pin = b.pins[("U2", "2")][0]
    ren_2 = b.pins[("R_EN", "2")][0]
    cen_1 = b.pins[("C_EN", "1")][0]
    swr_2 = b.pins[("SW_RST", "2")][0]
    b.wire([en_pin, (ren_2[0], en_pin[1]), ren_2])
    b.wire([cen_1, (ren_2[0], en_pin[1])])
    b.junction((ren_2[0], en_pin[1]))
    b.wire([swr_2, (swr_2[0], en_pin[1]), (ren_2[0], en_pin[1])])

    # IO0, IO1, IO3, IO4, IO5, IO6, IO7, IO10, IO18, IO19, IO20, IO21
    b.stub("U2", 18, "BTN_MODE", 6)
    b.stub("U2", 17, "BTN_LASER", 6)
    b.stub("U2", 15, "BTN_SHUTTER", 6)
    b.stub("U2", 3, "LASER_EN", 6)
    b.stub("U2", 4, "IMU_INT", 6)
    b.stub("U2", 5, "I2C_SDA", 6)
    b.stub("U2", 6, "I2C_SCL", 6)
    b.stub("U2", 10, "STATUS_RGB", 6)
    b.stub("U2", 13, "USB_DN", 6)
    b.stub("U2", 14, "USB_DP", 6)
    b.stub("U2", 11, "UART_RX", 5)
    b.stub("U2", 12, "UART_TX", 5)

    # Strapping pins: IO2 (pin 16), IO8 (pin 7), IO9 (pin 8) -> 10k pull-ups to 3V3 + SW_BOOT on IO9
    b.place("R_IO2", "Device:R", "10k", (256, 52), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
            fields=((260, 51), (260, 53)))
    b.tie_pwr("R_IO2", 1, "+3V3", 2)
    b.stub("U2", 16, "STRAP_IO2", 3)
    io2_e = b.labels["STRAP_IO2"][-1]
    b.place("R_IO8", "Device:R", "10k", (268, 52), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
            fields=((272, 51), (272, 53)))
    b.tie_pwr("R_IO8", 1, "+3V3", 2)
    b.stub("U2", 7, "STRAP_IO8", 3)
    b.place("R_IO9", "Device:R", "10k", (280, 52), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
            fields=((284, 51), (284, 53)))
    b.tie_pwr("R_IO9", 1, "+3V3", 2)
    b.stub("U2", 8, "STRAP_IO9", 3)
    # Connect R_IO2/8/9 pin 2 via matching global labels so wires don't cross U2
    b.stub("R_IO2", 2, "STRAP_IO2", 2)
    b.stub("R_IO8", 2, "STRAP_IO8", 2)
    b.stub("R_IO9", 2, "STRAP_IO9", 2)

    b.place("SW_BOOT", "Switch:SW_Push", "SW_BOOT", (280, 70), footprint="Button_Switch_SMD:SW_SPST_B3U-1000P", lcsc="C231330",
            fields=((280, 65), (280, 75)))
    b.tie_gnd("SW_BOOT", 1, 2)
    b.stub("SW_BOOT", 2, "STRAP_IO9", 2)

    # UART1 1k protection resistors
    b.place("R3", "Device:R", "1k", (262, 86), angle=90, footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C21190",
            fields=((262, 82), (262, 84)))
    b.stub("R3", 1, "TF_TX", 3)
    b.stub("R3", 2, "UART_RX", 3)
    b.place("R4", "Device:R", "1k", (262, 94), angle=90, footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C21190",
            fields=((262, 90), (262, 92)))
    b.stub("R4", 1, "UART_TX", 3)
    b.stub("R4", 2, "TF_RX", 3)

    # =========================================================================
    # ZONE 3: SENSORS, I2C, CPL EXP, TOP MODULE PH2.0-6P (Bottom-Left: X 18..155, Y 110..195)
    # =========================================================================
    b.note("ZONE 3: GY-521 IMU + 0.96 OLED + CPL EXP + TOP PH2.0-6P", (18, 110), 2.0)

    # GY-521 header (1x8 socket) with 5V / 3V3 jumper (R_IMU_5V populated, R_IMU_3V3 DNP)
    b.place("J_IMU", "Connector:Conn_01x08_Socket", "GY-521 MPU6050", (42, 136),
            footprint="Connector_PinSocket_2.54mm:PinSocket_1x08_P2.54mm_Vertical", lcsc="THT_MANUAL",
            fields=((38, 121), (38, 123)))
    b.stub("J_IMU", 1, "IMU_VCC", 3)
    b.tie_gnd("J_IMU", 2, 2)
    b.stub("J_IMU", 3, "I2C_SCL", 3)
    b.stub("J_IMU", 4, "I2C_SDA", 3)
    b.nc("J_IMU", 5)
    b.nc("J_IMU", 6)
    b.tie_gnd("J_IMU", 7, 2)
    b.stub("J_IMU", 8, "IMU_INT", 3)

    b.place("R_IMU_5V", "Device:R", "0R (5V->GY521)", (66, 124), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C21189",
            fields=((70, 123), (70, 125)))
    b.tie_pwr("R_IMU_5V", 1, "+5V", 2)
    b.stub("R_IMU_5V", 2, "IMU_VCC", 2)
    b.place("R_IMU_3V3", "Device:R", "0R DNP", (78, 124), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C21189", dnp=True,
            fields=((82, 123), (82, 125)))
    b.tie_pwr("R_IMU_3V3", 1, "+3V3", 2)
    b.stub("R_IMU_3V3", 2, "IMU_VCC", 2)

    # OLED header (1x4 socket: 1=GND, 2=VCC(+3V3), 3=SCL, 4=SDA)
    b.place("J_OLED", "Connector:Conn_01x04_Socket", "0.96 OLED I2C", (42, 174),
            footprint="Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical", lcsc="THT_MANUAL",
            fields=((38, 163), (38, 165)))
    oled_p1 = b.pins[("J_OLED", "1")][0]
    b.wire([oled_p1, (oled_p1[0] - 2, oled_p1[1]), (oled_p1[0] - 2, oled_p1[1] - 3)])
    b.power("GND", (oled_p1[0] - 2, oled_p1[1] - 3), angle=180)
    b.bindings[("J_OLED", "1")] = "GND"
    oled_p2 = b.pins[("J_OLED", "2")][0]
    b.wire([oled_p2, (oled_p2[0] - 6, oled_p2[1]), (oled_p2[0] - 6, oled_p2[1] - 4)])
    b.power("+3V3", (oled_p2[0] - 6, oled_p2[1] - 4), angle=0)
    b.bindings[("J_OLED", "2")] = "+3V3"
    b.stub("J_OLED", 3, "I2C_SCL", 3)
    b.stub("J_OLED", 4, "I2C_SDA", 3)

    # Optional I2C pull-ups R5/R6 (DNP)
    b.place("R5", "Device:R", "4.7k DNP", (74, 148), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C23162", dnp=True,
            fields=((77, 147), (77, 149)))
    b.tie_pwr("R5", 1, "+3V3", 2)
    b.stub("R5", 2, "I2C_SDA", 2)
    b.place("R6", "Device:R", "4.7k DNP", (86, 148), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C23162", dnp=True,
            fields=((89, 147), (89, 149)))
    b.tie_pwr("R6", 1, "+3V3", 2)
    b.stub("R6", 2, "I2C_SCL", 2)

    # J4: CPL expansion SH1.0-4P
    b.place("J4", "Connector:Conn_01x04_Pin", "J_CPL_EXP SH1.0-4P", (76, 174),
            footprint="Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", lcsc="C3029343",
            fields=((72, 163), (72, 165)))
    b.tie_pwr("J4", 1, "+5V", 2)
    b.tie_gnd("J4", 2, 2)
    b.stub("J4", 3, "I2C_SDA", 3)
    b.stub("J4", 4, "I2C_SCL", 3)

    # J5: Top Module PH2.0-6P + C10 (100nF) + C11 (10uF POPULATED for TF-Luna pulse)
    b.place("J5", "Connector:Conn_01x06_Pin", "J_TOP_BASE PH2.0-6P", (118, 152),
            footprint="Connector_JST:JST_PH_S6B-PH-K_1x06_P2.00mm_Horizontal", lcsc="C52204946",
            fields=((112, 138), (112, 140)))
    b.tie_pwr("J5", 1, "+5V", 2)
    b.tie_gnd("J5", 2, 2)
    b.stub("J5", 3, "TF_TX", 4)
    b.stub("J5", 4, "TF_RX", 4)
    b.stub("J5", 5, "LASER_K_SW", 4)
    b.tie_gnd("J5", 6, 2)

    b.place("C10", "Device:C", "100nF", (146, 148), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
            fields=((149, 147), (149, 149)))
    b.tie_pwr("C10", 1, "+5V", 2)
    b.tie_gnd("C10", 2, 2)
    b.place("C11", "Device:C", "10uF", (146, 164), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C19702",
            fields=((149, 163), (149, 165)))
    b.tie_pwr("C11", 1, "+5V", 2)
    b.tie_gnd("C11", 2, 2)

    # =========================================================================
    # ZONE 4: PANEL BUTTONS, 3.5mm TRS, WS2812B RGB, OPTIONAL LASER DNP (Bottom-Right: X 170..305, Y 110..195)
    # =========================================================================
    b.note("ZONE 4: PANEL BUTTONS + 3.5mm TRS + WS2812B + LASER (DNP)", (175, 110), 2.0)

    # J_BTN (1x6 pin header: 1-2 Shutter, 3-4 Mode, 5-6 Laser)
    b.place("J_BTN", "Connector:Conn_01x06_Pin", "PANEL_BTNS 1x6", (184, 134),
            footprint="Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical", lcsc="THT_MANUAL",
            fields=((178, 121), (178, 123)))
    b.stub("J_BTN", 1, "RAW_SHUTTER", 3)
    b.tie_gnd("J_BTN", 2, 2)
    b.stub("J_BTN", 3, "RAW_MODE", 3)
    b.tie_gnd("J_BTN", 4, 2)
    b.stub("J_BTN", 5, "RAW_LASER", 3)
    b.tie_gnd("J_BTN", 6, 2)

    # 3 RC debounce circuits: (RAW -> 10k PU to +3V3, 1k -> BTN -> 100nF to GND)
    rc_defs = [
        ("R7", "R8", "C5", "RAW_SHUTTER", "BTN_SHUTTER", 124),
        ("R9", "R10", "C6", "RAW_MODE", "BTN_MODE", 140),
        ("R11", "R12", "C7", "RAW_LASER", "BTN_LASER", 156),
    ]
    for rpu, rser, cap, raw_net, out_net, ypos in rc_defs:
        b.place(rpu, "Device:R", "10k", (212, ypos), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804",
                fields=((206, ypos - 1), (206, ypos + 1)))
        b.tie_pwr(rpu, 1, "+3V3", 2)
        b.place(rser, "Device:R", "1k", (222, ypos + 4), angle=90, footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C21190",
                fields=((222, ypos), (222, ypos + 2)))
        b.wire([b.pins[(rpu, "2")][0], b.pins[(rser, "1")][0]])
        b.stub(rpu, 2, raw_net, 3)
        b.place(cap, "Device:C", "100nF", (232, ypos + 8), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
                fields=((235, ypos + 7), (235, ypos + 9)))
        b.tie_gnd(cap, 2, 2)
        b.wire([b.pins[(rser, "2")][0], b.pins[(cap, "1")][0]])
        b.stub(cap, 1, out_net, 3)

    # J3: 3.5mm TRS Jack (PJ320D) + D3 PESD5V0S1UL
    b.place("J3", "Connector_Audio:AudioJack4", "J_REMOTE PJ-320D", (184, 174),
            footprint="Connector_Audio:Jack_3.5mm_PJ320D_Horizontal", lcsc="C49284721",
            fields=((178, 161), (178, 163)))
    b.tie_gnd("J3", "S", 2)
    b.stub("J3", "T", "RAW_SHUTTER", 3)
    b.stub("J3", "R1", "RAW_SHUTTER", 3)
    b.stub("J3", "R2", "RAW_SHUTTER", 3)

    b.place("D3", "Diode:PESD5V0S1UL", "PESD5V0S1UL", (206, 174), angle=90,
            footprint="Diode_SMD:D_SOD-323", lcsc="C2827694", fields=((209, 173), (209, 175)))
    b.tie_gnd("D3", 2, 2)
    b.stub("D3", 1, "RAW_SHUTTER", 2)

    # WS2812B level translator U6 (SN74LV1T34DBVR) + R13 (330R) + D4 (WS2812B) + C8, C9
    b.place("U6", "Logic_LevelTranslator:SN74LV1T34DBV", "SN74LV1T34DBVR", (260, 134),
            footprint="Package_TO_SOT_SMD:SOT-23-5", lcsc="C100024", fields=((256, 123), (256, 125)))
    b.nc("U6", 1)
    b.stub("U6", 2, "STATUS_RGB", 3)
    b.tie_gnd("U6", 3, 2)
    b.tie_pwr("U6", 5, "+5V", 2)
    b.place("C8", "Device:C", "100nF", (246, 134), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
            fields=((241, 133), (241, 135)))
    b.tie_pwr("C8", 1, "+5V", 2)
    b.tie_gnd("C8", 2, 2)

    b.place("R13", "Device:R", "330R", (272, 134), angle=90, footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C23162",
            fields=((272, 129), (272, 131)))
    b.wire([b.pins[("U6", "4")][0], b.pins[("R13", "1")][0]])

    b.place("D4", "LED:WS2812B", "WS2812B", (286, 134),
            footprint="LED_SMD:LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm", lcsc="C2761795", fields=((286, 122), (286, 124)))
    b.wire([b.pins[("R13", "2")][0], b.pins[("D4", "4")][0]])
    b.tie_pwr("D4", 1, "+5V", 2)
    b.tie_gnd("D4", 3, 2)
    b.nc("D4", 2)

    b.place("C9", "Device:C", "100nF", (300, 134), footprint="Capacitor_SMD:C_0603_1608Metric", lcsc="C14663",
            fields=((303, 133), (303, 135)))
    b.tie_pwr("C9", 1, "+5V", 2)
    b.tie_gnd("C9", 2, 2)

    # Optional Laser Drive Pads (ALL DNP per Standard Safety Edition)
    b.place("Q1", "Transistor_FET:AO3400A", "AO3400A DNP", (272, 168),
            footprint="Package_TO_SOT_SMD:SOT-23", lcsc="C20917", dnp=True, fields=((275, 166), (275, 168)))
    q1_g = b.pins[("Q1", "1")][0]
    b.place("R15", "Device:R", "100R DNP", (254, q1_g[1]), angle=90, footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C22775", dnp=True,
            fields=((254, q1_g[1] - 5), (254, q1_g[1] - 3)))
    b.stub("R15", 1, "LASER_EN", 3)
    b.place("R16", "Device:R", "10k DNP", (262, q1_g[1] + 6), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C25804", dnp=True,
            fields=((255, q1_g[1] + 5), (255, q1_g[1] + 7)))
    b.tie_gnd("R16", 2, 2)
    b.wire([b.pins[("R15", "2")][0], q1_g])
    r16_1 = b.pins[("R16", "1")][0]
    b.wire([r16_1, (r16_1[0], q1_g[1])])
    b.junction((r16_1[0], q1_g[1]))
    b.tie_gnd("Q1", 2, 2)

    b.place("J_SW_SAFE", "Connector:Conn_01x02_Pin", "SW_LASER_SAFE DNP", (286, 160),
            footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", lcsc="DNP", dnp=True,
            fields=((284, 154), (284, 156)))
    b.wire([b.pins[("Q1", "3")][0], (b.pins[("Q1", "3")][0][0], b.pins[("J_SW_SAFE", "1")][0][1]), b.pins[("J_SW_SAFE", "1")][0]])
    b.stub("J_SW_SAFE", 2, "LASER_K_SW", 3)

    b.place("R17", "Device:R", "470R DNP", (302, 172), footprint="Resistor_SMD:R_0603_1608Metric", lcsc="C23179", dnp=True,
            fields=((305, 171), (305, 173)))
    b.tie_pwr("R17", 1, "+5V", 2)
    b.place("D6", "Device:LED", "LED_LASER DNP", (302, 182), angle=270,
            footprint="LED_SMD:LED_0603_1608Metric", lcsc="C2286", dnp=True, fields=((305, 181), (305, 183)))
    b.wire([b.pins[("R17", "2")][0], b.pins[("D6", "2")][0]])
    b.stub("D6", 1, "LASER_K_SW", 2)

    # 4x M3 Mounting Holes (Mechanical, no pins)
    for i, xpos in enumerate((25, 38, 51, 64), 1):
        b.place(f"H{i}", "Mechanical:MountingHole", "M3_Hole", (xpos, 188),
                footprint="MountingHole:MountingHole_3.2mm_M3", fields=((xpos, 184), (xpos, 192)))

    b.build_and_save()
    return b


if __name__ == "__main__":
    builder = build_v2_1_schematic()
    # Save declared BOM metadata for PCB & JLCPCB export
    (ROOT / "v2_1_bom_meta.json").write_text(
        json.dumps(builder.bom_rows, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Generated {PROJECT}.kicad_sch with {len(builder.bom_rows)} schematic components.")
