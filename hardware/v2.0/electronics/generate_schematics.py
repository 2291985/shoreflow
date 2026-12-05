"""Generate the four KiCad 10 sheets and their declared ref/pin membership.

Run with KiSkill on PYTHONPATH (see README). The native sheets are editable.
Coordinates in the design functions use the KiCad 50 mil grid.
"""

from collections import defaultdict
from copy import deepcopy
from functools import cache
import json
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

from kicad_lib import sexp
from kicad_lib.geom import rot_xy
from kicad_lib.verify import Pin, Seg, verify


ROOT = Path(__file__).resolve().parent
PROJECT = "water_flow_sync_v2"
LIBRARY = "WaterFlow_Modules"
STAMP = "V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工"
STOCK = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "AppData/Local/Programs/KiCad/10.0/share/kicad/symbols"
FILES = (
    (PROJECT, "E-01 整机供电与 USB-C OTG"),
    ("E-02_control_i2c", "E-02 主控与 I²C"),
    ("E-03_operator_panel", "E-03 操控面板与线控"),
    ("E-04_top_module", "E-04 顶盒测距与可选光学模块"),
)


def uid(key):
    return str(uuid5(NAMESPACE_URL, f"water-flow-v2-concept/{key}"))


def mm(point):
    return tuple(round(value * 1.27, 3) for value in point)


def children(node, name):
    return [item for item in node if isinstance(item, list) and item[0] == name]


def child(node, name):
    return next(iter(children(node, name)), None)


def xy(point):
    return " ".join(str(v) for v in mm(point))


def q(value):
    return json.dumps(str(value), ensure_ascii=False)


def font(size=1.27, extra=""):
    return f"(effects (font (size {size} {size})) {extra})"


@cache
def stock_nodes(library):
    return {str(node[1]): node for node in children(sexp.load_file(STOCK / f"{library}.kicad_sym"), "symbol")}


@cache
def stock_symbol(library, name):
    symbols = stock_nodes(library)
    original = deepcopy(symbols[name])
    parent = child(original, "extends")
    if parent:
        base = stock_symbol(library, str(parent[1]))
        original = [
            "symbol", sexp.QStr(name),
            *(deepcopy(el) for el in base[2:] if el[0] != "property"),
            *children(original, "property"),
        ]
        for unit in children(original, "symbol"):
            unit[1] = sexp.QStr(name + str(unit[1])[len(str(parent[1])):])
    return original


def block(name, ref, pins, width=14, datasheet=""):
    """Explicit module pinout. A pin is (number, label, type, edge)."""
    groups = {side: [p for p in pins if p[-1] == side] for side in ("L", "R")}
    height = max(len(group) for group in groups.values()) + 1
    out = [
        f'(symbol {q(name)} (pin_names (offset 0.8)) (in_bom yes) (on_board yes)',
        f'(property "Reference" {q(ref)} (at 0 {height*1.27+3} 0) {font()})',
        f'(property "Value" {q(name)} (at 0 {height*1.27+1} 0) {font()})',
        f'(property "Datasheet" {q(datasheet)} (at 0 0 0) {font(extra="(hide yes)")})',
        f'(symbol "{name}_0_1" (rectangle (start {-width*1.27} {height*1.27})'
        f' (end {width*1.27} {-height*1.27}) (stroke (width 0.254) (type default)) (fill (type background))))',
        f'(symbol "{name}_1_1"',
    ]
    for side, group in groups.items():
        for row, (num, label, kind, _) in enumerate(group):
            xpos = (width + 3) * (-1 if side == "L" else 1)
            ypos = len(group) - 1 - 2 * row
            angle = 0 if side == "L" else 180
            out.append(f'(pin {kind} line (at {xy((xpos, ypos))} {angle}) (length 3.81)'
                       f' (name {q(label)} {font(1.0)}) (number {q(num)} {font(1.0)}))')
    return sexp.parse(" ".join(out) + "))")


def side(side, rows):
    return [(*row, side) for row in rows]


CUSTOM = {
    "C3_SuperMini": block(
        "C3_SuperMini", "U",
        side("L", [
            ("5V", "5V HEADER", "passive"), ("3V3", "3V3 HEADER", "power_in"),
            ("G", "GND", "power_in"), ("D-", "GPIO18 USB DN PAD", "bidirectional"),
            ("D+", "GPIO19 USB DP PAD", "bidirectional"), ("4", "GPIO4", "output"),
            ("5", "GPIO5", "input"), ("20", "GPIO20", "input"),
            ("21", "GPIO21", "output"), ("10", "GPIO10", "output"),
        ]) + side("R", [
            ("0", "GPIO0", "input"), ("1", "GPIO1", "input"),
            ("2", "GPIO2 STRAP", "bidirectional"), ("3", "GPIO3", "input"),
            ("6", "GPIO6", "bidirectional"), ("7", "GPIO7", "bidirectional"),
            ("8", "GPIO8 STRAP", "bidirectional"), ("9", "GPIO9 STRAP", "bidirectional"),
        ]), width=19, datasheet="https://documentation.espressif.com/esp32-c3_datasheet_en.pdf"),
    "GY521": block("GY521", "U", side("L", [
        ("1", "VCC", "power_in"), ("2", "GND", "power_in"),
        ("3", "SCL", "input"), ("4", "SDA", "bidirectional"),
    ]) + side("R", [
        ("5", "XDA", "bidirectional"), ("6", "XCL", "output"),
        ("7", "AD0", "input"), ("8", "INT", "output"),
    ]), width=10),
    "OLED_096_I2C": block("OLED_096_I2C", "U", side("L", [
        ("1", "GND", "power_in"), ("2", "VCC", "power_in"),
        ("3", "SCL", "input"), ("4", "SDA", "bidirectional"),
    ]), width=11),
    "TF_Luna": block("TF_Luna", "U", side("L", [
        ("1", "5V", "power_in"), ("2", "TXD", "output"), ("3", "RXD", "input"),
        ("4", "GND", "power_in"), ("5", "MODE", "input"), ("6", "IO", "output"),
    ]), width=13, datasheet="https://ai.benewake.com/en/resources/technical-documents/tf-luna-datasheet/"),
}


class Sheet:
    def __init__(self, index):
        self.index = index
        self.filename, self.title = FILES[index]
        self.id = uid(self.filename)
        self.path = f"/{uid(PROJECT)}" + (f"/{uid('sheet/' + self.filename)}" if index else "")
        self.libraries = {}
        self.items = []
        self.segments = []
        self.pins = {}
        self.bindings = {}
        self.no_connect = []
        self.power_number = 1 + 100 * index
        self.protected_wires = []
        self.labels = {}
        self.number = 0
        self.note(self.title, (17, 13), 4)
        self.note(STAMP, (17, 19), 2)

    def new_id(self):
        self.number += 1
        return uid(f"{self.filename}/{self.number}")

    def add(self, phrase):
        self.items.append(sexp.parse(phrase))

    def note(self, value, at, size=1.7):
        self.add(f'(text {q(value)} (at {xy(at)} 0) {font(size, "(justify left)")} (uuid {self.new_id()}))')

    def place(self, ref, lib_id, value, at, angle=0, dnp=False, fields=None, footprint=None):
        lib, name = lib_id.split(":")
        bare = CUSTOM[name] if lib == LIBRARY else stock_symbol(lib, name)
        if lib_id not in self.libraries:
            self.libraries[lib_id] = deepcopy(bare)
            self.libraries[lib_id][1] = sexp.QStr(lib_id)
        symbol = self.libraries[lib_id]
        props = {str(prop[1]): str(prop[2]) for prop in children(symbol, "property")}
        names = []
        for unit in children(symbol, "symbol"):
            for pin in children(unit, "pin"):
                number = str(child(pin, "number")[1])
                u, v, a = (float(k) for k in child(pin, "at")[1:])
                sx, sy = rot_xy(u, v, angle)
                x, y = at[0] + round(sx / 1.27), at[1] + round(sy / 1.27)
                directions = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}
                dx, dy = directions[(int(a) + angle) % 360]
                self.pins[ref, number] = ((x, y), (dx, dy))
                names.append(number)
        if fields is None:
            fields = ((at[0], at[1]-7), (at[0], at[1]-4))
        on = "no" if ref.startswith("#") else "yes"
        field_angle = angle % 180
        ref_effect = "(hide yes)" if on == "no" else ""
        value_effect = "(hide yes)" if ref.startswith("#G") else ""
        footprint = props.get("Footprint", "") if footprint is None else footprint
        pins = "".join(f'(pin {q(pin)} (uuid {self.new_id()}))' for pin in names)
        self.add(
            f'(symbol (lib_id {q(lib_id)}) (at {xy(at)} {angle}) (unit 1)'
            f' (in_bom {on}) (on_board {on}) (dnp {"yes" if dnp else "no"})'
            f' (uuid {self.new_id()})'
            f' (property "Reference" {q(ref)} (at {xy(fields[0])} {field_angle}) {font(1.08, ref_effect)})'
            f' (property "Value" {q(value)} (at {xy(fields[1])} {field_angle}) {font(1.18, value_effect)})'
            f' (property "Footprint" {q(footprint)} (at {xy(at)} 0) {font(extra="(hide yes)")})'
            f' (property "Datasheet" {q(props.get("Datasheet", ""))} (at {xy(at)} 0) {font(extra="(hide yes)")})'
            f' {pins} (instances (project {q(PROJECT)} (path {q(self.path)} (reference {q(ref)}) (unit 1)))))'
        )
        return ref

    def part(self, ref, name, value, x, y, angle=0, dnp=False, fields=None, footprint=None):
        return self.place(ref, name, value, (x, y), angle, dnp, fields, footprint)

    def bind(self, point, net):
        if isinstance(point[0], str):
            if point in self.bindings and self.bindings[point] != net:
                raise ValueError(f"{point} bound to both {net} and {self.bindings[point]}")
            self.bindings[point] = net
            return self.pins[point][0]
        return point

    def wire(self, net, *points):
        points = [self.bind(p, net) for p in points]
        for a, b in zip(points, points[1:]):
            if a == b:
                continue
            self.segments.append(Seg(net, mm(a), mm(b)))
            self.add(f'(wire (pts (xy {xy(a)}) (xy {xy(b)})) (stroke (width 0) (type default))'
                     f' (uuid {self.new_id()}))')

    def label(self, net, at, angle=0):
        if (net, at) in self.labels:
            return
        justify = "left" if angle == 0 else "right"
        self.labels[net, at] = angle
        self.add(f'(global_label {q(net)} (shape passive) (at {xy(at)} {angle})'
                 f' {font(1.05, f"(justify {justify})")} (uuid {self.new_id()}))')

    def ground(self, start, end):
        n = self.power_number
        self.power_number += 1
        ref = self.place(f"#PWR{n:03d}", "power:GND", "GND", end,
                         fields=((end[0], end[1]+6), (end[0], end[1]+4)))
        self.wire("GND", start, (ref, "1"))

    def flag(self, net, at, end):
        n = self.power_number
        self.power_number += 1
        ref = self.place(f"#FLG{n:03d}", "power:PWR_FLAG", "PWR_FLAG", at,
                         fields=((at[0], at[1]-8), (at[0], at[1]-5)))
        self.wire(net, (ref, "1"), end)

    def nc(self, *pins):
        for refpin in pins:
            point = self.bind(refpin, None)
            self.no_connect.append((refpin, mm(point)))
            self.add(f'(no_connect (at {xy(point)}) (uuid {self.new_id()}))')

    def stub(self, ref, pin, net, distance=7, offset=0):
        refpin = ref, str(pin)
        (x, y), (dx, dy) = self.pins[refpin]
        end = (x+dx*distance, y+dy*distance)
        bend = (end[0]+dy*offset, end[1]+dx*offset)
        self.wire(net, refpin, end, bend)
        if net == "GND" and dy == 1 and not offset:
            self.ground(bend, (bend[0], bend[1]+2))
        else:
            self.label(net, bend, 180 if dx < 0 else 0)

    def stubs(self, ref, mapping, distance=7):
        for pin, net in mapping.items():
            if net is None:
                self.nc((ref, str(pin)))
            else:
                self.stub(ref, pin, net, distance)

    def subsheet(self, index, at):
        name, title = FILES[index]
        size = (77, 14)
        self.add(
            f'(sheet (at {xy(at)}) (size {xy(size)})'
            f' (stroke (width 0.254) (type default)) (fill (color 0 0 0 0.0000))'
            f' (uuid {uid("sheet/" + name)}) (property "Sheetname" {q(title)}'
            f' (at {xy((at[0], at[1]-2))} 0) {font(1.4, "(justify left bottom)")})'
            f' (property "Sheetfile" {q(name + ".kicad_sch")}'
            f' (at {xy((at[0], at[1]+16))} 0) {font(1.2, "(justify left top)")})'
            f' (instances (project {q(PROJECT)} (path {q(self.path)} (page "{index+1}")))))'
        )

    def save(self):
        missing = self.pins.keys() - self.bindings.keys()
        if missing:
            raise ValueError(f"{self.filename}: unassigned pins {missing}")
        pins = [
            Pin(net, mm(self.pins[refpin][0]), ".".join(refpin))
            for refpin, net in self.bindings.items() if net is not None
        ]
        touched = verify(self.segments, pins, [], merge_power=False)
        joints = []
        for point in {s.a for s in self.segments} | {s.b for s in self.segments} | {p.p for p in pins}:
            if f"missing junction at {point}" in touched:
                joints.append(point)
        errors = verify(self.segments, pins, joints, merge_power=False)
        if errors:
            raise ValueError(f"{self.filename} geometry:\n" + "\n".join(errors))
        for (refpin, point) in self.no_connect:
            x, y = point
            for wire in self.segments:
                if min(wire.a[0], wire.b[0]) <= x <= max(wire.a[0], wire.b[0]) and min(wire.a[1], wire.b[1]) <= y <= max(wire.a[1], wire.b[1]):
                    raise ValueError(f"{self.filename} no-connect {refpin} touches {wire.net}")
        for x, y in sorted(joints):
            self.add(f'(junction (at {x} {y}) (diameter 0) (color 0 0 0 0) (uuid {self.new_id()}))')
        for net, at in self.labels:
            if not any(s.net == net and mm(at) in (s.a, s.b) for s in self.segments):
                raise ValueError(f"Unwired label {net} {at}")
        root = sexp.parse(
            f'(kicad_sch (version 20260306) (generator "eeschema") (generator_version "10.0")'
            f' (uuid {self.id}) (paper "A3") (title_block (title {q(self.title)})'
            f' (date "2026-12-02") (rev "V2.0") (company "重庆交通大学 · 便携式水面测速与流态观测装置")'
            f' (comment 1 {q(STAMP)})))'
        )
        root.append(["lib_symbols", *self.libraries.values()])
        root.extend(self.items)
        if self.index == 0:
            root.append(sexp.parse('(sheet_instances (path "/" (page "1")))'))
        root.append(["embedded_fonts", "no"])
        sexp.save_file(ROOT / (self.filename + ".kicad_sch"), root)
        print(f"{self.title}: {len(self.pins)} pins, {len(self.segments)} segments, {len(joints)} junctions, geometry PASS")


def resistor(s, ref, value, x, y, horizontal=False, dnp=False):
    fields = ((x, y-6), (x, y-3)) if horizontal else ((x+8, y-2), (x+8, y+1))
    s.part(ref, "Device:R", value, x, y, 90 if horizontal else 0,
           dnp, fields, "Resistor_SMD:R_0603_1608Metric")


def cap(s, ref, value, x, y, dnp=False, polarized=False):
    s.part(ref, "Device:C_Polarized" if polarized else "Device:C", value, x, y, dnp=dnp,
           fields=((x+8, y-2), (x+8, y+1)),
           footprint="" if polarized else "Capacitor_SMD:C_0603_1608Metric")


def rail(s, ref, net, x, y, upper_y, lower_y):
    s.wire(net, (ref, "1"), (x, upper_y))
    s.label(net, (x, upper_y))
    s.ground((ref, "2"), (x, lower_y))


def power_usb():
    s = Sheet(0)
    s.note("01 / 面板 USB-C 从设备与 ESD", (18, 26), 2.35)
    s.part("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "USB-C 16P / 唯一数据口", 32, 52,
           fields=((32, 33), (32, 36)), footprint="")
    s.part("U1", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", 110, 64,
           fields=((110, 47), (110, 50)))
    for r, pin, y, x in [("R1", "A5", 44, 91), ("R2", "B5", 46, 72)]:
        resistor(s, r, "5.1k 1%", x, y, horizontal=True)
        s.wire(f"USB_CC{1 if r == 'R1' else 2}", ("J1", pin), (r, "1"))
        gx = x+6
        s.wire("GND", (r, "2"), (gx, y))
        s.ground((gx, y), (gx, y+3))
    for net, section, upper, lower, i, o in [
        ("USB_DN", 68, "A7", "B7", "1", "6"),
        ("USB_DP", 54, "A6", "B6", "3", "4"),
    ]:
        y1, y2 = [s.pins["J1", p][0][1] for p in (upper, lower)]
        target = s.pins["U1", i][0][1]
        s.wire(net, ("J1", upper), (section, y1), (section, y2))
        s.wire(net, ("J1", lower), (section, y2), (section, target), (78, target), ("U1", i))
        tag = (78, target-4 if net == "USB_DN" else target+5)
        s.wire(net, (78, target), tag)
        s.label(net, tag)
        s.stub("U1", o, net, 8)
    vbus = (60, 40)
    s.wire("VBUS", ("J1", "A4"), vbus)
    for p in ("A9", "B4", "B9"):
        s.bind(("J1", p), "VBUS")
    s.label("VBUS", vbus)
    s.flag("VBUS", (123,35), (123,40))
    s.label("VBUS", (123,40))
    s.stub("U1", 5, "VBUS", 6)
    s.stub("U1", 2, "GND", 4)
    for p in ("A12", "B1", "B12"):
        s.bind(("J1", p), "GND")
    s.ground(("J1", "A1"), (32, 75))
    s.ground(("J1", "SH"), (26, 75))
    s.nc(("J1", "A8"), ("J1", "B8"))
    s.note("板载 USB-C 移除。D± 接原焊盘，整机只开放 J1。", (18, 83))
    s.note("板载 LDO 输出隔离后，由 3V3_SYS 供电。5V 针留空。", (18, 87))
    s.note("J1 附近布置保护，USB D± 短直走线并维持地参考。", (18, 91))

    s.note("02 / 单输入或台架供电切换", (146, 26), 2.35)
    s.part("J2", "Connector_Generic:Conn_01x02", "J_EXT_5V / XH2.54", 151, 38, 180,
           fields=((151, 31), (151, 34)))
    for ref, y, net in [("D1", 53, "VBUS"), ("D2", 38, "EXT_5V")]:
        s.part(ref, "Device:D_Schottky", "SS34", 189, y, 180,
               fields=((189, y-7), (189, y-4)), footprint="Diode_SMD:D_SMC")
        if ref == "D1":
            s.stub(ref, 2, net, 12)
        else:
            s.wire(net, ("J2", "1"), (ref, "2"))
        s.wire("5V_OR", (ref, "1"), (204, y))
    s.stub("J2", 2, "GND", 8, 1)
    s.part("F1", "Device:Polyfuse", "1206L050/15 · 0.50 A", 219, 53, 90,
           footprint="Fuse:Fuse_1206_3216Metric")
    s.wire("5V_OR", (204, 38), (204, 53), ("F1", "1"))
    s.wire("5V_SYS", ("F1", "2"), (236, 53))
    s.label("5V_SYS", (236, 53))
    s.flag("5V_SYS", (236, 45), (236, 53))
    s.flag("GND", (255, 45), (255, 53))
    s.ground((255, 53), (255, 58))
    s.note("PPTC 额定为 25 °C 条件。确认端口限流和顶盒浪涌。", (146, 68))

    s.note("03 / 3.3 V 低压差稳压及退耦", (146, 81), 2.35)
    s.part("U3", "Regulator_Linear:ME6211C33M5", "ME6211C33M5G-N", 225, 103,
           fields=((225,91),(225,94)))
    s.wire("5V_SYS", ("U3", "1"), (209, 101), (209, 103), ("U3", "3"))
    s.wire("5V_SYS", (209, 101), (199, 101))
    s.label("5V_SYS", (199, 101), 180)
    s.nc(("U3", "4"))
    s.ground(("U3", "2"), (225, 116))
    s.wire("3V3_SYS", ("U3", "5"), (250, 101), (264, 101))
    s.label("3V3_SYS", (264, 101))
    cap(s, "C1", "1 µF", 199, 111)
    cap(s, "C2", "1 µF", 250, 111)
    cap(s, "C3", "470 µF / DNP", 171, 111, dnp=True, polarized=True)
    cap(s, "C4", "100 nF", 146, 111)
    s.wire("5V_SYS", (199, 101), ("C1", "1"))
    s.wire("3V3_SYS", (250, 101), ("C2", "1"))
    s.ground(("C1", "2"), (199, 120))
    s.ground(("C2", "2"), (250, 120))
    rail(s, "C3", "5V_SYS", 171, 111, 100, 120)
    rail(s, "C4", "VBUS", 146, 111, 100, 120)
    s.note("470 µF 预留台架评估。先验证输入等效电容与插入瞬态。", (146, 128))

    s.note("子图纸", (18, 119), 2.35)
    for idx, x in enumerate((18, 108, 198), start=1):
        s.subsheet(idx, (x, 133))
    s.note("同名全局网络跨页延续。总成线束与方向见 E-05。", (18, 160))
    return s


def control():
    s = Sheet(1)
    s.note("01 / SuperMini 接口与预留引脚", (20, 30), 2.35)
    s.part("U2", f"{LIBRARY}:C3_SuperMini", "ESP32-C3 SuperMini", 82, 55,
           fields=((82, 39), (82, 42)))
    s.stubs("U2", {"5V": None, "3V3": "3V3_SYS", "G": "GND", "D-": "USB_DN",
                   "D+": "USB_DP", "4": "LASER_EN", "5": "IMU_INT",
                   "20": "UART_RX", "21": "UART_TX", "10": "STATUS_RGB",
                   "0": "BTN_MODE", "1": "BTN_LASER", "2": None, "3": "BTN_SHUTTER",
                   "6": "I2C_SDA", "7": "I2C_SCL", "8": None, "9": None}, 7)
    s.note("D± 是原 USB-C 焊盘。针排 GPIO2/8/9 外部留空。", (20, 80))
    s.note("GPIO20/21 分配 UART1，检查启动日志输出。", (20, 84))
    for ref, y, one, two in [("R3", 101, "TF_TX", "UART_RX"), ("R4", 115, "UART_TX", "TF_RX")]:
        resistor(s, ref, "1k", 64, y, horizontal=True)
        s.stub(ref, 1, one, 9)
        s.stub(ref, 2, two, 9)
    s.note("02 / I²C 模块与 CPL 扩展", (158, 30), 2.35)
    s.part("U4", f"{LIBRARY}:GY521", "GY-521 / MPU6050", 208, 57,
           fields=((208, 46), (208, 49)))
    s.stubs("U4", {1:"3V3_SYS", 2:"GND", 3:"I2C_SCL", 4:"I2C_SDA",
                   5:None, 6:None, 7:"GND", 8:"IMU_INT"})
    s.part("U5", f"{LIBRARY}:OLED_096_I2C", "SSD1306 / I2C 0.96″", 208, 82,
           fields=((208, 70), (208, 73)))
    s.stubs("U5", {1:"GND", 2:"3V3_SYS", 3:"I2C_SCL", 4:"I2C_SDA"})
    s.part("J4", "Connector_Generic:Conn_01x04", "J_CPL_EXP / SH1.0-4P", 238, 111,
           fields=((238, 102), (238, 105)))
    s.stubs("J4", {1:"5V_SYS", 2:"GND", 3:"I2C_SDA", 4:"I2C_SCL"})
    for ref, x, net in [("R5", 171, "I2C_SDA"), ("R6", 194, "I2C_SCL")]:
        resistor(s, ref, "4.7k DNP", x, 112, dnp=True)
        s.stub(ref, 1, "3V3_SYS", 4)
        s.stub(ref, 2, net, 4)
    s.note("模块上拉确认前，底板上拉默认 DNP。CPL 电源 5 V，信号 3.3 V。", (158, 132))
    s.note("首次 100 kHz，波形核查后验证 400 kHz。模块针序按到货件核对。", (158, 136))
    return s


def operator():
    s = Sheet(2)
    s.note("01 / 三路低有效触点与输入 RC", (20, 28), 2.35)
    for index, key, y, ref in [
        (0, "SHUTTER", 65, "SW1"), (1, "MODE", 106, "SW2"), (2, "LASER", 147, "SW3"),
    ]:
        node = "RAW_" + key
        filtered = "BTN_" + key
        label = {"SHUTTER": "SW_SHUTTER", "MODE": "SW_MODE", "LASER": "SW_LASER_TRIG"}[key]
        s.part(ref, "Switch:SW_Push", label, 62, y,
               fields=((62, y-8), (62, y-5)))
        resistor(s, f"R{7+index*2}", "10k", 79, y-13)
        resistor(s, f"R{8+index*2}", "1k", 96, y, horizontal=True)
        cap(s, f"C{5+index}", "100 nF", 115, y+10)
        s.wire("GND", (ref, "1"), (50, y))
        s.ground((50, y), (50, y+5))
        s.wire(node, (ref, "2"), (79, y), (f"R{8+index*2}", "1"))
        s.wire(node, (f"R{7+index*2}", "2"), (79, y))
        s.stub(f"R{7+index*2}", 1, "3V3_SYS", 3)
        s.wire(filtered, (f"R{8+index*2}", "2"), (115, y), (128, y))
        s.label(filtered, (128, y))
        s.wire(filtered, (115, y), (f"C{5+index}", "1"))
        s.ground((f"C{5+index}", "2"), (115, y+17))
    s.part("J3", "Connector_Audio:AudioJack3", "J_REMOTE / TRS 3.5 mm", 173, 49,
           fields=((173, 37), (173, 40)), footprint="")
    s.part("D3", "Device:D_TVS", "PESD5V0S1BA", 213, 58, 90,
           fields=((224, 58), (224, 61)), footprint="Diode_SMD:D_SOD-323")
    s.wire("RAW_SHUTTER", ("J3", "R"), (203,49), (203,51))
    s.wire("RAW_SHUTTER", ("J3", "T"), (203,51), (213,51), ("D3", "2"))
    s.label("RAW_SHUTTER", (213,51))
    s.stub("J3", "S", "GND", 9)
    s.ground(("D3","1"), (213,66))
    s.wire("RAW_SHUTTER", (79,65), (79,71))
    s.label("RAW_SHUTTER", (79,71), 180)
    s.note("TRS 仅接干接点。Tip / Ring 同节点，Sleeve 为 GND。", (159, 75))

    s.note("02 / 状态像素与电源指示", (159, 91), 2.35)
    s.part("U6", "Logic_LevelTranslator:SN74LV1T34DBV", "SN74LV1T34DBVR", 193, 117,
           fields=((193, 101), (193, 104)))
    s.part("D4", "LED:WS2812B", "WS2812B", 250, 117,
           fields=((250, 102), (250, 105)))
    resistor(s, "R13", "330R", 220, 117, horizontal=True)
    s.stub("U6", "2", "STATUS_RGB")
    s.stub("U6", "3", "GND", 3)
    s.stub("U6", "5", "5V_SYS", 3)
    s.nc(("U6", "1"))
    s.wire("RGB_SHIFT", ("U6", "4"), ("R13","1"))
    s.wire("RGB_DIN", ("R13", "2"), ("D4","4"))
    s.stub("D4", 1, "5V_SYS", 3)
    s.stub("D4", 3, "GND", 3)
    s.nc(("D4", "2"))
    for ref, x in [("C8", 178), ("C9", 271)]:
        cap(s, ref, "100 nF", x, 143)
        rail(s, ref, "5V_SYS", x, 143, 135, 153)
    s.part("D5", "Device:LED", "LED_PWR / GREEN", 234, 155, 180,
           fields=((234, 148), (234, 151)))
    resistor(s, "R14", "680R", 209, 155, horizontal=True)
    s.stub("R14", "1", "3V3_SYS", 9)
    s.wire("LED_PWR_A", ("R14", "2"), ("D5","2"))
    s.wire("GND", ("D5","1"), (244,155))
    s.ground((244,155), (244,161))
    s.note("缓冲与灯珠同轨。上电后核对 DIN 波形和高态余量。", (159, 172))
    return s


def top():
    s = Sheet(3)
    s.note("01 / 双端 PH2.0-6P 与顶部 GH1.25-6P", (20, 28), 2.35)
    s.part("J5", "Connector_Generic:Conn_01x06", "J_TOP_BASE / PH2.0", 65, 55,
           fields=((65, 44), (65, 47)))
    s.part("J6", "Connector_Generic:Conn_01x06", "J_TOP_HEAD / PH2.0", 129, 55, 180,
           fields=((129, 65), (129, 68)))
    s.part("U7", f"{LIBRARY}:TF_Luna", "TF-Luna A05 / GH1.25", 222, 55,
           fields=((222, 43), (222, 46)))
    bus = {1:"5V_SYS", 2:"GND", 3:"TF_TX", 4:"TF_RX", 5:"LASER_K_SW", 6:"GND"}
    s.stubs("J5", bus, 8)
    s.stubs("J6", bus, 8)
    s.stubs("U7", {1:"5V_SYS", 2:"TF_TX", 3:"TF_RX", 4:"GND", 5:None, 6:None}, 8)
    s.note("Pin 5 悬空选 UART，Pin 6 悬空。PH 两端方案见 E-05。", (183, 70))
    s.note("PH Pin 1 为 5V_TOP，连接 5V_SYS。Pin 2/6 同参考地。", (20, 74))
    cap(s, "C10", "100 nF", 256, 63)
    cap(s, "C11", "47 µF / DNP", 280, 63, dnp=True, polarized=True)
    rail(s, "C10", "5V_SYS", 256, 63, 55, 74)
    rail(s, "C11", "5V_SYS", 280, 63, 55, 74)
    s.note("02 / 可选红光低侧控制与硬断开", (20, 91), 2.35)
    s.note("未完成人眼安全验证。主原型不依赖主动光学定标。", (20, 96))
    resistor(s, "R15", "100R", 42, 125, horizontal=True, dnp=True)
    resistor(s, "R16", "10k", 61, 135, dnp=True)
    s.stub("R15", "1", "LASER_EN", 8)
    s.part("Q1", "Transistor_FET:AO3400A", "AO3400A", 88, 125, dnp=True,
           fields=((101, 125), (101, 128)))
    s.wire("LASER_GATE", ("R15", "2"), (61, 125), ("Q1", "1"))
    s.wire("LASER_GATE", (61, 125), ("R16", "1"))
    s.ground(("R16", "2"), (61, 143))
    s.ground(("Q1", "2"), (90, 140))
    s.part("SW4", "Switch:SW_SPST", "SW_LASER_SAFE / OFF–ARMED", 115, 112, dnp=True)
    s.wire("LASER_DRAIN", ("Q1", "3"), (90, 112), ("SW4", "1"))
    s.stub("SW4", "2", "LASER_K_SW", 10)
    s.part("D6", "Device:LED", "LED_LASER_HW", 142, 139, 180, dnp=True,
           fields=((142, 132), (142, 135)))
    resistor(s, "R17", "470R", 116, 139, horizontal=True, dnp=True)
    s.stub("R17", "1", "5V_SYS", 8)
    s.wire("LASER_LED_A", ("R17", "2"), ("D6", "2"))
    s.stub("D6", "1", "LASER_K_SW", 6)
    for ref, x in [("J7", 211), ("J8", 260)]:
        s.part(ref, "Connector_Generic:Conn_01x02", "红光实验位 / DNP", x, 127, dnp=True)
        s.stubs(ref, {1:"5V_SYS", 2:"LASER_K_SW"})
    s.note("硬开关和器件均预留。软件 15 s 限制属于功能目标。", (20, 156))
    s.note("LED 仅指示回路通电。主原型保留盲封孔位。", (20, 160))
    return s


def main():
    sheets = [power_usb(), control(), operator(), top()]
    declared = defaultdict(list)
    refs = set()
    for sheet in sheets:
        sheet.save()
        for (ref, pin_id), net in sheet.bindings.items():
            if net and not ref.startswith("#"):
                declared[net].append([ref, pin_id])
        physical = {ref for ref, _ in sheet.pins if not ref.startswith("#")}
        if refs.intersection(physical):
            raise ValueError(f"Cross-sheet duplicate refs: {refs.intersection(physical)}")
        refs.update(physical)

    symbols = ["kicad_symbol_lib", ["version", "20241209"], ["generator", "kicad_symbol_editor"],
               *CUSTOM.values()]
    sexp.save_file(ROOT / f"{LIBRARY}.kicad_sym", symbols)
    used_stock = sorted({lib.split(":")[0] for sheet in sheets for lib in sheet.libraries} - {LIBRARY})
    entries = [
        f'(lib (name "{name}") (type "KiCad") (uri "${{KICAD10_SYMBOL_DIR}}/{name}.kicad_sym") (options "") (descr ""))'
        for name in used_stock
    ]
    entries.append(f'(lib (name "{LIBRARY}") (type "KiCad") (uri "${{KIPRJMOD}}/{LIBRARY}.kicad_sym") (options "") (descr ""))')
    (ROOT / "sym-lib-table").write_text("(sym_lib_table (version 7)\n" + "\n".join(entries) + "\n)\n", encoding="utf-8")
    (ROOT / f"{PROJECT}.kicad_pro").write_text(
        json.dumps({"meta": {"filename": f"{PROJECT}.kicad_pro", "version": 1}}, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT.parent / "validation" / "electrical_declared_nets.json").write_text(
        json.dumps({key: sorted(items) for key, items in sorted(declared.items())}, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
