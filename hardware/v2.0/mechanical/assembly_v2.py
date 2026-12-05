"""Concept assembly in millimetres. The phone's screen is at Z=0.

Looking at the back of the landscape phone, X increases toward the USB-C end,
Y increases toward the cold shoe, and Z increases toward the river.
"""

from dataclasses import dataclass
from math import cos, pi, sin, sqrt
import os
from pathlib import Path
import json

import build123d as bd
import trimesh


ROOT = Path(__file__).resolve().parent
STAMP = "V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工"

L, H, T = 160.01, 74.29, 7.99
X0, CY = 32.8, H / 2
CAM_R, CAM_H = 27.25, 3.30
CAM_GLASS = T + CAM_H
CPL_Z, CPL_OUTER, CPL_CLEAR = CAM_GLASS + 1.2, 28.0, 24.5
CPL_FRONT_CLEAR = 26.8
OPTICS = ((X0-14.8, CY), (X0, CY-14.8), (X0, CY+14.8))
WINDOWS = (X0 - 14.8, X0 + 14.8)
FOOT_X = L / 2
CAGE_X0, CAGE_X1 = -8.0, L + 8.0
CAGE_Y0, CAGE_Y1 = -7.5, H + 7.5
CASE_X0, CASE_X1, CASE_Y0 = 23.0, 137.0, -51.0
CASE_Z0, CASE_Z1, SEAM = -19.0, 22.0, -14.0
HEAD_X0, HEAD_X1, HEAD_Y0, HEAD_Y1 = 39.0, 121.0, 88.0, 116.0
HEAD_Z0, HEAD_Z1, HEAD_Y = -7.0, 24.0, 101.0
LASER_X = (FOOT_X-25, FOOT_X+25)
CORD_X, CORD_R, CORD_Z = -18.0, 15.0, 8.5
OLED_X, OLED_Y, OLED_Z = 109.0, -26.0, -18.4
OLED_W, OLED_H = 21.74, 10.86
USB_Y, USB_Z, USB_R = -36.0, 3.55, 15.0
GUIDE_Y0, GUIDE_Y1 = 6.0, 77.0

FINISH = {
    "petg": ("#303840", 1.27),
    "petg_dark": ("#252b32", 1.27),
    "aluminum": ("#404952", 2.70),
    "machined": ("#747d86", 2.70),
    "phone": ("#35393d", None),
    "phone_screen": ("#0c1115", None),
    "hud": ("#242a2d", None),
    "lens": ("#1b303b", None),
    "cpl": ("#8bb7ad", 2.45),
    "rubber": ("#22282b", 1.10),
    "brass": ("#c08c42", 8.5),
    "blue": ("#2c7fb7", 1.15),
    "orange": ("#e08339", 1.15),
    "gray": ("#78818b", 1.15),
    "red": ("#b63e3b", 1.15),
    "led_blue": ("#4bb1f1", 1.19),
    "led_green": ("#4ad69b", 1.19),
    "led_off": ("#351d24", 1.19),
    "board": ("#226357", None),
    "chip": ("#1b2026", None),
    "gold": ("#c39f50", None),
    "oled": ("#121c22", None),
}

MIN = (bd.Align.MIN,) * 3
CENTER_MIN = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


@dataclass
class Component:
    name: str
    shape: bd.Shape
    material: str
    group: str
    printable: bool = False

    def __post_init__(self):
        self.shape.label = self.name
        self.shape.color = bd.Color(FINISH[self.material][0])


def box(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(x1-x0, y1-y0, z1-z0, align=MIN)


def rounded(x0, x1, y0, y1, z0, z1, radius):
    profile = bd.RectangleRounded(x1-x0, y1-y0, radius)
    return bd.Pos((x0+x1)/2, (y0+y1)/2, z0) * bd.extrude(profile, z1-z0)


def cylinder(radius, start, end):
    origin = bd.Vector(start)
    direction = bd.Vector(end) - origin
    return bd.Plane(origin=origin, z_dir=direction) * bd.Cylinder(
        radius, direction.length, align=CENTER_MIN
    )


def disk(x, y, z0, z1, radius):
    return cylinder(radius, (x, y, z0), (x, y, z1))


def ring(x, y, z0, z1, outer, inner):
    return disk(x, y, z0, z1, outer) - disk(x, y, z0-.1, z1+.1, inner)


def rounded_plug(axis_x, y, z, inner_x, outer_x, width=10.0, height=5.5):
    x0, x1 = sorted([inner_x, outer_x])
    return (bd.Plane(origin=(x0, y, z), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
            * bd.extrude(bd.RectangleRounded(width, height, min(width, height)*.36), x1-x0))


def phone_components():
    body = rounded(0, L, 0, H, 0, T, 9)
    display_open = rounded(1.45, L-1.45, 1.45, H-1.45, -.2, .49, 7.7)
    body -= display_open
    body -= rounded_plug(1, CY, USB_Z, L-2.3, L+.1, 8.9, 3.55)
    # Vivo's portrait camera ring lies on the short-axis centreline.
    carrier = disk(X0, CY, T, CAM_GLASS-.45, CAM_R)
    glass_plane = disk(X0, CY, CAM_GLASS-.45, CAM_GLASS, CAM_R-.88)
    optical_glass = []
    for cx, cy in OPTICS:
        glass_plane -= disk(cx, cy, CAM_GLASS-.55, CAM_GLASS+.1, 5.3)
        optical_glass.append(disk(cx, cy, CAM_GLASS-.45, CAM_GLASS-.02, 5.22))
    auxiliary = (X0+14.8, CY)
    glass_plane -= disk(*auxiliary, CAM_GLASS-.55, CAM_GLASS+.1, 4.1)
    optical_glass.append(disk(*auxiliary, CAM_GLASS-.45, CAM_GLASS-.03, 4.04))
    bezel = ring(X0, CY, CAM_GLASS-.45, CAM_GLASS+.08, CAM_R, CAM_R-.88)
    screen = rounded(1.45, L-1.45, 1.45, H-1.45, .005, .47, 7.7)
    screen -= rounded(2.12, L-2.12, 2.12, H-2.12, -.005, .125, 7.15)
    hud = rounded(2.12, L-2.12, 2.12, H-2.12, .015, .11, 7.15)
    items = [
        Component("01_vivo_V2458A", body, "phone", "phone"),
        Component("02_display_bezel", screen, "phone_screen", "phone"),
        Component("03_display_HUD", hud, "hud", "phone"),
        Component("04_camera_carrier", carrier, "phone", "phone"),
        Component("05_camera_ring", bezel, "machined", "phone"),
        Component("06_camera_cover", glass_plane, "phone_screen", "phone"),
    ]
    items.extend(Component(f"07_camera_aperture_{i}", part, "lens" if i<=3 else "phone_screen", "phone")
                 for i, part in enumerate(optical_glass, 1))
    for ref, a, b in [("volume", 28, 47), ("power", 56, 66)]:
        items.append(Component(f"08_phone_{ref}", rounded(a,b,-.92,0,2.4,5.35,.41), "gray", "phone"))
    return items


def cage_components():
    frame = rounded(CAGE_X0, CAGE_X1, CAGE_Y0, CAGE_Y1, -2.8, 9.7, 13)
    frame -= rounded(-.75, L+.75, -.75, H+.75, .0, 10.3, 9.75)
    frame -= rounded(2.01, L-2.01, 2.01, H-2.01, -3, .01, 8)
    # Side control and plug windows are cut through the exterior wall.
    frame -= box(24, 69, CAGE_Y0-.1, .12, 1.8, 6.1)
    frame -= box(L-.03,L+8.2,CY-6.4,CY+6.4,.9,6.6)
    # Anti-slip recesses are exactly one millimetre deep.
    for x in (25, 101):
        frame -= box(x, x+28, H+.75, H+1.75, 1.0, 7.0)
    frame -= box(80-14,80+14,CAGE_Y0-.05,CAGE_Y0+2.8, -.05, .75)
    frame -= cylinder(3.3, (FOOT_X,CAGE_Y0-.1,4), (FOOT_X,.1,4))
    # Half-covered PH channel on the left, with a service slot on the +Z side.
    guide = box(-23.3,-7.85,GUIDE_Y0,GUIDE_Y1,3.2,13.8)
    guide -= cylinder(2.45,(CORD_X,GUIDE_Y0-.1,CORD_Z),(CORD_X,GUIDE_Y1+.1,CORD_Z))
    guide -= box(CORD_X-1.4,CORD_X+1.4,GUIDE_Y0-.1,GUIDE_Y1+.1,CORD_Z,13.9)
    frame += guide
    for y in (11,71):
        # Tie slot alternate location outside the cable bore.
        frame -= box(-15.1,-12.5,y-2,y+2,4.4,12.6)
    clip = box(CAGE_X1-.12, CAGE_X1+8, CY-5.7, CY+5.7, -2.15, 9.5)
    clip -= cylinder(2.80,(CAGE_X1-.25,CY,USB_Z),(CAGE_X1+8.1,CY,USB_Z))
    clip -= box(CAGE_X1-.25,CAGE_X1+8.1,CY-1.65,CY+1.65,USB_Z,9.6)
    frame += clip
    # Female cold-shoe base, anchored on the cage top.
    shoe = box(FOOT_X-14,FOOT_X+14,CAGE_Y1,CAGE_Y1+4.4,-5,13)
    shoe -= box(FOOT_X-9.3,FOOT_X+9.3,CAGE_Y1+1.3,CAGE_Y1+3.0,-5.2,13.2)
    shoe -= box(FOOT_X-7.35,FOOT_X+7.35,CAGE_Y1+2.98,CAGE_Y1+4.6,-5.2,13.2)
    items = [
        Component("10_PETG_cage", frame, "petg","cage", True),
        Component("11_coldshoe_receiver", shoe, "aluminum","cage"),
    ]
    for i, x in enumerate((25,101), 1):
        pad = box(x+.15,x+27.85,H+.12,H+1.73,1.1,6.9)
        items.append(Component(f"12_silicone_pad_{i}", pad, "rubber", "cage"))
    for x in (116, 133):
        lock = cylinder(3.5,(x,H+3.95,9.7),(x,H+3.95,12.2))
        items.append(Component(f"13_cage_clamp_{x}", lock, "machined","cage"))
    items.append(Component("14_cage_bridge_screw", cylinder(2.95, (FOOT_X,CAGE_Y0-4.7,4), (FOOT_X,CAGE_Y0+2.1,4)), "machined","cage"))
    return items


def cpl_components():
    seat = ring(X0,CY,CAM_GLASS+.12,CPL_Z+.02,30.9,27.62)
    seat += ring(X0,CY,CPL_Z-.55,CPL_Z+.02,28.2,CPL_CLEAR)
    arm_top = box(X0-6,X0+6,CY+29.8,H+.35,8.55,CPL_Z+.02)
    arm_bottom = box(X0-6,X0+6,.60,CY-29.8,8.55,CPL_Z+.02)
    # Small interlock tongues over the phone pocket, with clearance to the bare phone.
    arm_top += box(X0-6,X0+6,H+.3,H+2.0,9.7,CPL_Z+.02)
    arm_bottom += box(X0-6,X0+6,-2.0,.65,9.7,CPL_Z+.02)
    ear_x = X0 + 35.0
    ear = rounded(X0+29,ear_x+4,CY-6.5,CY+6.5,CAM_GLASS+.25,CPL_Z+.02,2)
    for y in (CY-3.1,CY+3.1):
        ear -= disk(ear_x,y,10.5,CPL_Z+.2,1.1)
    seat += arm_top
    seat += arm_bottom
    seat += ear
    wheel = disk(X0,CY,CPL_Z+.02,CPL_Z+2.42,CPL_OUTER)
    relief = bd.Pos(X0,CY,CPL_Z+.01) * bd.Cone(CPL_CLEAR,CPL_FRONT_CLEAR,2.42,align=CENTER_MIN)
    wheel -= relief
    for i in range(100):
        a = 2*pi*i/100
        if i % 4 == 0:
            wheel -= disk(X0+(CPL_OUTER+.30)*cos(a),CY+(CPL_OUTER+.30)*sin(a),
                          CPL_Z+.22,CPL_Z+2.5,.63)
    pane = disk(X0,CY,CPL_Z+.18,CPL_Z+.99,CPL_CLEAR-.035)
    return [
        Component("15_CPL52_PETG_seat", seat, "petg_dark", "optic", True),
        Component("16_CPL52_rotation_ring", wheel, "machined","optic"),
        Component("17_CPL52_optical_glass", pane, "cpl","optic"),
    ]


def panel_holes():
    holes = [
        rounded(OLED_X-12,OLED_X+12,OLED_Y-6.4,OLED_Y+6.4,CASE_Z0-1, SEAM+3,1.7),
        rounded(34.5,48.5,-38,-30,CASE_Z0-1,SEAM+3,1.9),
    ]
    for x,y,r in ((61,-21,5.6),(44,-20,4.0),(63,-36,4.65),
                  (98,-42,1.95),(109,-42,1.95),(120,-42,1.95)):
        holes.append(disk(x,y,CASE_Z0-1,SEAM+3,r))
    return holes


def shell_opening(start, end, x_axis, a, b, width, height, r):
    origin, direction = ((start,a,b), (1,0,0)) if x_axis else ((a,start,b),(0,1,0))
    xdir = (0,1,0) if x_axis else (1,0,0)
    return bd.Plane(origin=origin, x_dir=xdir, z_dir=direction) * bd.extrude(
        bd.RectangleRounded(width,height,r), end-start
    )


def sync_components():
    shell = rounded(CASE_X0, CASE_X1, CASE_Y0, CAGE_Y0, SEAM, CASE_Z1, 5)
    shell -= rounded(CASE_X0+3.2, CASE_X1-3.2, CASE_Y0+3.2, CAGE_Y0-3.2,
                     SEAM-.1, CASE_Z1-3.2, 3.1)
    # Heat-set sockets and localized PETG load paths at both ends.
    for sign, y in ((1,CASE_Y0),(-1,CAGE_Y0)):
        end = y+sign*10.5
        floor = y+sign*6.7
        shell += cylinder(8.5,(FOOT_X,y,4),(FOOT_X,end,4))
        shell -= cylinder(4.78,(FOOT_X,y-sign*.2,4),(FOOT_X,floor,4))
        shell -= cylinder(3.24,(FOOT_X,floor,4),(FOOT_X,end+sign*.2,4))
    shell -= shell_opening(CASE_X0-.3, CASE_X0+3.55, True,-15,CORD_Z,12.9,7.5,1.25)
    shell -= cylinder(3.35,(CASE_X0-.3,-33,-1),(CASE_X0+3.55,-33,-1))
    shell -= shell_opening(CASE_X1-3.55,CASE_X1+.3,True,USB_Y,USB_Z,12.2,7.7,1.6)
    shell -= shell_opening(CASE_X1-3.55,CASE_X1+.3,True,-19,-3,7.8,4.25,1)
    shell -= rounded(43.3,48.7,-32,-28,18.5,22.2,1.0)
    # Brackets connect module support pads to the rear wall.
    for x,y in ((43,-23),(59,-37),(89,-25),(97,-33)):
        shell += disk(x,y,8.7,19,2.2)
    panel = rounded(CASE_X0,CASE_X1,CASE_Y0,CAGE_Y0,CASE_Z0,SEAM,5)
    skirt = rounded(CASE_X0+3.5,CASE_X1-3.5,CASE_Y0+3.5,CAGE_Y0-3.5,SEAM,SEAM+2,3.1)
    skirt -= rounded(CASE_X0+5.3,CASE_X1-5.3,CASE_Y0+5.3,CAGE_Y0-5.3,SEAM-.1,SEAM+2.1,2.4)
    panel += skirt
    for hole in panel_holes():
        panel -= hole
    # Clearance for the 27 mm OLED board at the internal seam.
    panel -= box(OLED_X-13.7, OLED_X+13.7, OLED_Y-13.7, OLED_Y+13.7, SEAM, SEAM+2.2)
    items = [
        Component("20_sync_PETG_rear_shell", shell, "petg","sync_rear",True),
        Component("21_sync_PETG_operator_panel", panel, "petg_dark","sync_face",True),
    ]
    for name,y,sense in (("upper",CAGE_Y0,-1),("lower",CASE_Y0,1)):
        p0,p1 = (FOOT_X,y,4),(FOOT_X,y+6.5*sense,4)
        ins = cylinder(4.73,p0,p1) - cylinder(3.11,(FOOT_X,y-.15*sense,4),(FOOT_X,y+6.65*sense,4))
        items.append(Component(f"22_brass_1-4_20_{name}", ins, "brass","sync_rear"))
    for name,x,y,r,style in [
        ("shutter",61,-21,5.36,"blue"),("mode",44,-20,3.80,"gray"),
        ("optical_trigger",63,-36,4.45,"orange"),("power",120,-42,1.8,"led_green"),
        ("status",109,-42,1.8,"led_blue"),("optional",98,-42,1.8,"led_off"),
    ]:
        p = disk(x,y,-20.55,-14.35,r)
        items.append(Component(f"23_panel_{name}",p,style,"sync_face"))
    slide = rounded(34.65,48.35,-37.85,-30.15,-19.65,-14.5,1.8)
    slider = rounded(41.0,47.8,-36.7,-31.3,-21.3,-19.65,1.1)
    items.extend([
        Component("24_safety_switch_frame",slide,"rubber","sync_face"),
        Component("25_safety_switch_off",slider,"red","sync_face"),
    ])
    oled_frame = rounded(OLED_X-11.84,OLED_X+11.84,OLED_Y-6.19,OLED_Y+6.19,-19.18,-16.25,1.57)
    oled_frame -= rounded(OLED_X-OLED_W/2,OLED_X+OLED_W/2,OLED_Y-OLED_H/2,OLED_Y+OLED_H/2,
                          -19.3, -17.8, .6)
    oled_surface = rounded(OLED_X-OLED_W/2,OLED_X+OLED_W/2,OLED_Y-OLED_H/2,OLED_Y+OLED_H/2,
                           OLED_Z,-17.8,.6)
    items.extend([
        Component("26_oled_bezel",oled_frame,"phone_screen","sync_face"),
        Component("27_oled_screen",oled_surface,"oled","sync_face"),
        Component("28_oled_driver_PCB",rounded(OLED_X-13.5,OLED_X+13.5,OLED_Y-13.5,OLED_Y+13.5,-14,-12.4,1.3),"board","sync_boards"),
    ])
    for i,x in enumerate((OLED_X-9, OLED_X+9),1):
        items.append(Component(f"28_oled_spacer_{i}",disk(x,OLED_Y+5.75,-16.25,-14,.45),"rubber","sync_boards"))
    for name,x,y,w,h in [("ESP32_C3_SuperMini",51,-30,22.5,18), ("GY521_MPU6050",93,-29,20,16)]:
        pcb = rounded(x-w/2,x+w/2,y-h/2,y+h/2,7.1,8.7,1.2)
        chip = rounded(x-3,x+3,y-2.75,y+2.75,5.7,7.1,.3)
        header = box(x-w/2+1.3,x+w/2-1.3,y-h/2+1.1,y-h/2+2.7,5.2,7.1)
        items.extend([
            Component(f"29_{name}_PCB",pcb,"board","sync_boards"),
            Component(f"30_{name}_chip",chip,"chip","sync_boards"),
            Component(f"31_{name}_header",header,"gold","sync_boards"),
        ])
    annulus = cylinder(3.18,(CASE_X0-1.35,-33,-1),(CASE_X0+3.3,-33,-1))
    annulus -= cylinder(1.75,(CASE_X0-1.45,-33,-1),(CASE_X0+3.4,-33,-1))
    items.append(Component("32_TRS_jack",annulus,"machined","sync_face"))
    return items


def head_components():
    shell = rounded(HEAD_X0,HEAD_X1,HEAD_Y0,HEAD_Y1,HEAD_Z0+3.2,HEAD_Z1,4.1)
    shell -= rounded(HEAD_X0+3,HEAD_X1-3,HEAD_Y0+3,HEAD_Y1-3,HEAD_Z0+3.1,HEAD_Z1-3.0,2.1)
    shell -= rounded(FOOT_X-17.9,FOOT_X+17.9,HEAD_Y-5.6,HEAD_Y+5.6,20.9,24.2,2)
    for x in LASER_X:
        shell -= disk(x,HEAD_Y,HEAD_Z1-2.8,HEAD_Z1+.2,3.1)
    shell -= shell_opening(HEAD_X0-.2,HEAD_X0+3.3,True,HEAD_Y,CORD_Z,12.9,7.5,1.25)
    lid = rounded(HEAD_X0,HEAD_X1,HEAD_Y0,HEAD_Y1,HEAD_Z0,HEAD_Z0+3.2,4.1)
    foot = box(FOOT_X-9.15,FOOT_X+9.15,CAGE_Y1+1.45,CAGE_Y1+2.9,-4,11)
    foot += box(FOOT_X-7.2,FOOT_X+7.2,CAGE_Y1+2.88,HEAD_Y0,-4,11)
    sensor = rounded(FOOT_X-17.5,FOOT_X+17.5,HEAD_Y-6.25,HEAD_Y+6.25,-.60,20.65,1.0)
    glass = rounded(FOOT_X-17.6,FOOT_X+17.6,HEAD_Y-5.5,HEAD_Y+5.5,20.65,21.6,1.9)
    lens_cut = []
    for x in (FOOT_X-8.0, FOOT_X+8.0):
        glass -= disk(x,HEAD_Y,20.5,21.75,3.6)
        lens_cut.append(Component(f"43_TOF_window_{len(lens_cut)+1}",
                                  disk(x,HEAD_Y,20.65,21.57,3.57), "lens","head"))
    items = [
        Component("40_top_PETG_measurement_box",shell,"petg","head",True),
        Component("41_top_PETG_access_lid",lid,"petg_dark","head",True),
        Component("42_coldshoe_slide",foot,"aluminum","head"),
        Component("43_TF_Luna_A05",sensor,"chip","head"),
        Component("44_TF_Luna_face",glass,"phone_screen","head"),
        *lens_cut,
    ]
    for i,x in enumerate(LASER_X,1):
        items.append(Component(f"45_optional_optical_blank_{i}",disk(x,HEAD_Y,21.2,23.95,3.05),"machined","head"))
    return items


def cable(start, xbend, end, turn, radius, z, wire_radius):
    """Two exact tangent arcs and three straight segments, from high to low Y."""
    xa, ya = start
    xb, yb = end
    d = radius / sqrt(2.0)
    def point(x,y):
        return (x,y,z)
    sx = xbend - turn * radius
    q0,q1,q2 = point(xa,ya),point(sx,ya),point(xbend,ya-radius)
    q3,q4,q5 = point(xbend,yb+radius),point(sx,yb),point(xb,yb)
    path = bd.Wire([
        bd.Edge.make_line(q0,q1),
        bd.Edge.make_three_point_arc(q1,point(sx+turn*d,ya-radius+d),q2),
        bd.Edge.make_line(q2,q3),
        bd.Edge.make_three_point_arc(q3,point(sx+turn*d,yb+radius-d),q4),
        bd.Edge.make_line(q4,q5),
    ])
    profile = bd.Plane(origin=q0,z_dir=(turn,0,0)) * bd.Circle(wire_radius)
    return bd.sweep(profile,path), path.length


def cable_components():
    ph_route, ph_length = cable((HEAD_X0-5,HEAD_Y), CORD_X,
                                (CASE_X0-6,-15), -1, CORD_R,CORD_Z,2.0)
    usb_route, usb_length = cable((L+3,CY), 198, (CASE_X1+5,USB_Y), 1,
                                  USB_R, USB_Z, 2.55)
    items = [
        Component("50_PH6_supported_harness",ph_route,"rubber","harness"),
        Component("51_USB_C_short_cable",usb_route,"rubber","harness"),
        Component("52_USB_C_phone_90deg",rounded_plug(1,CY,USB_Z,L-.8,L+3,8.7,3.45),"rubber","harness"),
        Component("53_USB_C_box_plug",rounded_plug(-1,USB_Y,USB_Z,CASE_X1-.8,CASE_X1+5,11.7,7.25),"rubber","harness"),
        Component("54_PH6_top_plug",rounded_plug(1,HEAD_Y,CORD_Z,HEAD_X0-5,HEAD_X0+.6,12.3,6.85),"rubber","harness"),
        Component("55_PH6_base_plug",rounded_plug(1,-15,CORD_Z,CASE_X0-6,CASE_X0+.7,12.3,6.85),"rubber","harness"),
    ]
    return items, {"PH_centreline_mm": ph_length, "USB_centreline_mm": usb_length}


def tripod_components():
    ball = bd.Pos(FOOT_X, -66, 4) * bd.Sphere(8)
    platform = cylinder(13, (FOOT_X,-55,4),(FOOT_X,CASE_Y0,4))
    bolt = cylinder(2.95,(FOOT_X,CASE_Y0,4),(FOOT_X,CASE_Y0+4.8,4))
    pivot_stem = cylinder(3.5,(FOOT_X,-58,4),(FOOT_X,-55,4))
    plate = cylinder(13.5,(FOOT_X,-88,4),(FOOT_X,-76,4))
    collar = cylinder(7,(FOOT_X,-76,4),(FOOT_X,-74,4))
    parts = [
        Component("60_tripod_ball",ball,"machined","tripod"),
        Component("61_tripod_platform",platform,"aluminum","tripod"),
        Component("62_tripod_screw",bolt,"machined","tripod"),
        Component("63_tripod_stem",pivot_stem,"aluminum","tripod"),
        Component("64_tripod_leg_hub",plate,"aluminum","tripod"),
        Component("65_tripod_collar",collar,"petg_dark","tripod"),
    ]
    for i in range(3):
        a=2*pi*i/3+pi/6
        rx,rz=cos(a),sin(a)
        def p(dist,y):
            return (FOOT_X+dist*rx,y,4+dist*rz)
        upper = cylinder(4.8,p(10.0,-87),p(57,-142)) - plate
        lower = cylinder(3.1,p(57,-142),p(80,-169))
        foot = cylinder(4.3,p(80,-169),p(87,-177))
        parts.extend((Component(f"66_tripod_leg_{i+1}_upper",upper,"aluminum","tripod"),
                      Component(f"67_tripod_leg_{i+1}_lower",lower,"machined","tripod"),
                      Component(f"68_tripod_leg_{i+1}_tip",foot,"rubber","tripod")))
    return parts


EXPLOSION = {
    "head": (0,39,3), "cage": (0,0,0), "phone": (12,6,-51),
    "optic": (-12,6,55), "sync_rear": (0,-27,0), "sync_face": (0,-27,-29),
    "sync_boards": (0,-27,-14), "tripod": (0,-44,0),
}

SECTION_X = FOOT_X


def make_parts():
    cords, lengths = cable_components()
    parts = (phone_components()+cage_components()+cpl_components()+sync_components()
             +head_components()+cords+tripod_components())
    return parts, lengths


def select(parts, *groups):
    return [p for p in parts if p.group in groups]


def compound(parts):
    return bd.Compound(children=[p.shape for p in parts], label="Water Flow V2.0 Concept")


def move_parts(parts, offsets):
    return [
        Component(p.name,p.shape.moved(bd.Location(offsets[p.group])),p.material,p.group,p.printable)
        for p in parts if p.group in offsets
    ]


def cutaway(parts):
    selected = select(parts,"sync_rear","sync_face","sync_boards")
    for p in selected:
        if p.name.startswith("20_"):
            p.shape -= box(CASE_X0-.1,CASE_X0+4.5,-28,-13,SEAM-1,13)
        if p.name.startswith("21_"):
            window = box(48,96,-38,-13,CASE_Z0-.1,SEAM+2.3)
            window -= box(54.5,67.5,-27,-12,CASE_Z0-.2,SEAM+2.4)
            window -= box(56.5,69.5,-39,-30,CASE_Z0-.2,SEAM+2.4)
            p.shape -= window
        p.shape.label = p.name
    return selected


def repair_stl_poles(path):
    """Remove collapsed pole triangles from OCCT's STL tessellation."""
    mesh = trimesh.load(path, force="mesh")
    good = mesh.nondegenerate_faces()
    if not good.all():
        mesh.update_faces(good)
        mesh.remove_unreferenced_vertices()
        path.write_bytes(trimesh.exchange.stl.export_stl(mesh))
    if not mesh.is_watertight or not mesh.is_winding_consistent:
        raise RuntimeError(f"STL topology check failed: {path}")


def exports(parts, lengths):
    mesh_dir = ROOT / "meshes"
    source_dir = ROOT / "parts"
    mesh_dir.mkdir(exist_ok=True)
    source_dir.mkdir(exist_ok=True)
    manifest = {"units": "mm", "concept": STAMP, "parts": [], "cable_lengths": lengths,
                "exploded_offsets_mm": EXPLOSION, "section_x_mm": SECTION_X}
    def write_shape(writer, shape, target, **options):
        # OCCT's Windows writers take narrow filenames. Open a relative ASCII
        # name from the destination directory so Unicode parent paths work.
        origin = Path.cwd()
        try:
            os.chdir(target.parent)
            status = writer(shape, target.name, **options)
            if not status or not target.is_file() or not target.stat().st_size:
                raise RuntimeError(f"CAD export failed: {target}")
        finally:
            os.chdir(origin)

    for p in parts:
        mesh_path = mesh_dir / f"{p.name}.stl"
        write_shape(bd.export_stl, p.shape, mesh_path, tolerance=.032, angular_tolerance=.13)
        repair_stl_poles(mesh_path)
        write_shape(bd.export_step, p.shape, source_dir / f"{p.name}.step")
        manifest["parts"].append({"name":p.name,"group":p.group,"material":p.material,
                                  "printable":p.printable,"color":FINISH[p.material][0],
                                  "step":f"parts/{p.name}.step","stl":mesh_path.relative_to(ROOT).as_posix()})
    active=[p for p in parts if p.group!="tripod"]
    exp=move_parts(parts,EXPLOSION)
    write_shape(bd.export_step, compound(active), ROOT/"assembly_v2_concept.step")
    write_shape(bd.export_step, compound([p for p in exp if p.group!="tripod"]), ROOT/"assembly_v2_exploded.step")
    # Single STEP product with the same solid bodies. Use this to avoid one
    # default-template prompt per component in a legacy SOLIDWORKS import.
    multibody = bd.Compound([p.shape for p in active], label="Water Flow V2.0 multi-body")
    write_shape(bd.export_step, multibody, ROOT/"assembly_v2_multibody.step")
    # The same CAD cutaway serves the drawing and the render.
    for p in cutaway([Component(a.name,a.shape,a.material,a.group,a.printable) for a in parts]):
        if p.name.startswith(("20_","21_")):
            write_shape(bd.export_stl, p.shape, mesh_dir/f"{p.name}_section.stl", tolerance=.032, angular_tolerance=.13)
            write_shape(bd.export_step, p.shape, source_dir/f"{p.name}_section.step")
    (ROOT/"assembly_manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


if __name__ == "__main__":
    pts, cable_lengths = make_parts()
    exports(pts, cable_lengths)
    print(f"{len(pts)} components exported. Centreline lengths {cable_lengths}")
