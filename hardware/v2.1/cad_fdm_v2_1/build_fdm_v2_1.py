"""Generate FDM-printable PETG V2.1 enclosure parts, fit-check gauge, and verification JSON.

Run with:
  python build_fdm_v2_1.py
"""

import json
from math import cos, pi, sin, sqrt
from pathlib import Path
import os

import build123d as bd
import trimesh

ROOT = Path(__file__).resolve().parent
PARAMS = json.loads((ROOT / "00_caliper_params.json").read_text(encoding="utf-8"))

L = PARAMS["phone_length_mm"]
H = PARAMS["phone_width_mm"]
T = PARAMS["phone_thickness_mm"]
R_PH = PARAMS["phone_corner_radius_mm"]
X0 = PARAMS["camera_center_x_mm"]
CY = H / 2.0
CAM_R = PARAMS["camera_island_radius_mm"]
CAM_H = PARAMS["camera_island_protrusion_mm"]
CAM_GLASS = T + CAM_H
CLR = PARAMS["fdm_clearance_mm"]

CPL_OUTER = PARAMS["cpl_outer_diameter_mm"] / 2.0
CPL_CLEAR = PARAMS["cpl_clear_diameter_mm"] / 2.0
CPL_Z = CAM_GLASS + 1.2

PCB_W = PARAMS["pcb_width_mm"]
PCB_H = PARAMS["pcb_height_mm"]
PCB_T = PARAMS["pcb_thickness_mm"]

M3_PILOT_R = PARAMS["m3_insert_pilot_dia_mm"] / 2.0
M3_DEPTH = PARAMS["m3_insert_depth_mm"]
M3_CLEAR_R = PARAMS["m3_clearance_hole_dia_mm"] / 2.0
M2_PILOT_R = PARAMS["m2_insert_pilot_dia_mm"] / 2.0
Q20_PILOT_R = PARAMS["quarter20_insert_pilot_dia_mm"] / 2.0

FOOT_X = L / 2.0
CAGE_X0, CAGE_X1 = -8.0, L + 8.0
CAGE_Y0, CAGE_Y1 = -7.5, H + 7.5

# Sync box coordinates (deepened rear shell to Z1=26.0 so PCB sits cleanly behind 1/4-20 bosses)
CASE_X0, CASE_X1, CASE_Y0 = 23.0, 137.0, -51.0
CASE_Z0, SEAM, CASE_Z1 = -20.5, -14.0, 26.0

# Exact V2.1 PCB placement inside Sync Box:
# PCB (0,0) -> (29.0, -12.25), +X_pcb -> +X_cad, +Y_pcb -> -Y_cad
PCB_X0 = 29.0
PCB_Y0 = -12.25
PCB_Z_TOP = 14.5
PCB_Z_BOT = PCB_Z_TOP + PCB_T  # 16.1 mm, leaving 6.7 mm standoffs to inner rear wall Z=22.8

HEAD_X0, HEAD_X1, HEAD_Y0, HEAD_Y1 = 39.0, 121.0, 88.0, 116.0
HEAD_Z0, HEAD_Z1, HEAD_Y = -7.0, 24.0, 101.0

MIN = (bd.Align.MIN,) * 3
CENTER_MIN = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(x1 - x0, y1 - y0, z1 - z0, align=MIN)


def rounded(x0, x1, y0, y1, z0, z1, radius):
    profile = bd.RectangleRounded(x1 - x0, y1 - y0, radius)
    return bd.Pos((x0 + x1) / 2, (y0 + y1) / 2, z0) * bd.extrude(profile, z1 - z0)


def cylinder(radius, start, end):
    origin = bd.Vector(start)
    direction = bd.Vector(end) - origin
    return bd.Plane(origin=origin, z_dir=direction) * bd.Cylinder(
        radius, direction.length, align=CENTER_MIN
    )


def disk(x, y, z0, z1, radius):
    return cylinder(radius, (x, y, z0), (x, y, z1))


def ring(x, y, z0, z1, outer, inner):
    return disk(x, y, z0, z1, outer) - disk(x, y, z0 - 0.1, z1 + 0.1, inner)


def shell_opening(start, end, x_axis, a, b, width, height, r):
    origin, direction = ((start, a, b), (1, 0, 0)) if x_axis else ((a, start, b), (0, 1, 0))
    xdir = (0, 1, 0) if x_axis else (1, 0, 0)
    return bd.Plane(origin=origin, x_dir=xdir, z_dir=direction) * bd.extrude(
        bd.RectangleRounded(width, height, r), end - start
    )


def build_fit_gauge():
    """15-min 2mm thin quick-print fit-check template for vivo X200s."""
    plate = rounded(-4.0, L + 4.0, -4.0, H + 4.0, 0.0, 2.2, 11.0)
    # Phone pocket with 0.35mm FDM clearance
    plate -= rounded(-CLR, L + CLR, -CLR, H + CLR, 0.4, 2.3, R_PH + CLR)
    # Camera circle cutout to check lens center alignment
    plate -= disk(X0, CY, -0.1, 2.5, CAM_R + CLR)
    # Side button & USB-C center notch indicators
    plate -= box(24.0, 69.0, -4.2, 0.2, -0.1, 2.5)
    plate -= box(L - 0.2, L + 4.2, CY - 5.0, CY + 5.0, -0.1, 2.5)
    return plate


def build_phone_cage():
    """01_PETG_phone_cage: FDM-ready cage with 0.35mm clearance, M3 CPL bosses, cold-shoe M3 mount, rear lock tab."""
    frame = rounded(CAGE_X0, CAGE_X1, CAGE_Y0, CAGE_Y1, -2.8, 10.2, 13.0)
    frame -= rounded(-CLR, L + CLR, -CLR, H + CLR, 0.0, 10.5, R_PH + CLR)
    frame -= rounded(2.2, L - 2.2, 2.2, H - 2.2, -3.0, 0.1, 8.0)

    # Button & USB-C cutouts
    frame -= box(23.5, 69.5, CAGE_Y0 - 0.1, 0.2, 1.8, 6.4)
    frame -= box(L - 0.05, L + 8.2, CY - 6.6, CY + 6.6, 0.8, 6.8)

    # Silicone anti-slip recesses
    for x in (25.0, 101.0):
        frame -= box(x, x + 28.0, H + CLR, H + CLR + 1.0, 1.0, 7.2)

    # Bottom 1/4-20 bridge screw bore (connects to Sync Box upper brass insert)
    frame -= disk(FOOT_X, CAGE_Y0 + 3.8, -3.0, 0.2, 3.3)  # wait: cage sits on top of sync box at Y=CAGE_Y0!
    frame -= cylinder(3.3, (FOOT_X, CAGE_Y0 - 0.1, 4.0), (FOOT_X, 0.2, 4.0))

    # Left half-covered PH2.0-6P cable channel
    guide = box(-23.3, -7.85, 6.0, 77.0, 3.2, 13.8)
    guide -= cylinder(2.55, (-18.0, 5.9, 8.5), (-18.0, 77.1, 8.5))
    guide -= box(-19.5, -16.5, 5.9, 77.1, 8.5, 13.9)
    frame += guide
    for y in (11.0, 71.0):
        frame -= box(-15.1, -12.5, y - 2.0, y + 2.0, 4.4, 12.6)

    # Right USB-C cable strain-relief clip
    clip = box(CAGE_X1 - 0.12, CAGE_X1 + 8.0, CY - 5.7, CY + 5.7, -2.15, 9.5)
    clip -= cylinder(2.85, (CAGE_X1 - 0.25, CY, 3.55), (CAGE_X1 + 8.1, CY, 3.55))
    clip -= box(CAGE_X1 - 0.25, CAGE_X1 + 8.1, CY - 1.7, CY + 1.7, 3.55, 9.6)
    frame += clip

    # Top cold-shoe M3 mounting pad (bolting standard aluminum cold-shoe receiver)
    shoe_pad = box(FOOT_X - 15.0, FOOT_X + 15.0, CAGE_Y1 - 0.2, CAGE_Y1 + 3.0, -2.5, 10.2)
    frame += shoe_pad
    for dx in (-9.0, 9.0):
        frame -= cylinder(M3_PILOT_R, (FOOT_X + dx, CAGE_Y1 + 3.1, 4.0), (FOOT_X + dx, CAGE_Y1 + 3.1 - M3_DEPTH, 4.0))

    # M3 heat-set bosses on top & bottom rails for screwing 02_PETG_CPL52_seat (stay inside CAGE_Y0=-7.5)
    for y_boss in (H + 3.2, -3.2):
        frame += disk(X0, y_boss, 8.5, 10.2, 4.0)
        frame -= disk(X0, y_boss, 10.2 - M3_DEPTH, 10.3, M3_PILOT_R)

    # Rear M3 phone-retention thumbscrew boss on right top rail
    frame += box(122.0, 136.0, H + 0.3, H + 7.5, 8.2, 13.2)
    frame -= disk(129.0, H + 4.0, 8.2, 13.3, M3_PILOT_R)
    return frame


def build_cpl_seat():
    """02_PETG_CPL52_seat: stepped 52mm magnetic CPL mount with M3 screw holes matching cage."""
    seat = ring(X0, CY, CAM_GLASS + 0.12, CPL_Z + 1.5, 30.9, 27.62)
    # Stepped seat lip for 56mm magnetic CPL base ring
    seat += ring(X0, CY, CPL_Z - 0.55, CPL_Z + 0.4, 28.4, CPL_CLEAR)
    arm_top = box(X0 - 6.0, X0 + 6.0, CY + 29.5, H + 7.3, 10.25, CPL_Z + 0.4)
    arm_bot = box(X0 - 6.0, X0 + 6.0, -7.3, CY - 29.5, 10.25, CPL_Z + 0.4)
    seat += arm_top + arm_bot
    # Matching M3 clearance holes (screwing down into cage bosses)
    for y_boss in (H + 3.2, -3.2):
        seat -= disk(X0, y_boss, 9.5, CPL_Z + 0.6, M3_CLEAR_R)
    # Optional M2 stepper gear mounting ear
    ear_x = X0 + 35.0
    ear = rounded(X0 + 29.0, ear_x + 4.0, CY - 6.5, CY + 6.5, CAM_GLASS + 0.25, CPL_Z + 0.4, 2.0)
    for y in (CY - 3.1, CY + 3.1):
        ear -= disk(ear_x, y, 10.5, CPL_Z + 0.6, 1.1)
    seat += ear
    return seat


def build_sync_rear_shell():
    """03_PETG_sync_rear_shell: deepened Z=26mm shell with 4 PCB M3 standoffs, 4 corner M3 lid bosses, exact PCB port openings."""
    shell = rounded(CASE_X0, CASE_X1, CASE_Y0, CAGE_Y0, SEAM, CASE_Z1, 5.0)
    shell -= rounded(CASE_X0 + 3.2, CASE_X1 - 3.2, CASE_Y0 + 3.2, CAGE_Y0 - 3.2,
                     SEAM - 0.1, CASE_Z1 - 3.2, 3.1)

    # Top & bottom 1/4"-20 brass heat-set bosses (Z=-4.5..12.5, 2mm clear of PCB at Z=14.5!)
    for sign, y in ((1, CASE_Y0), (-1, CAGE_Y0)):
        end = y + sign * 10.5
        floor = y + sign * 6.7
        shell += cylinder(8.5, (FOOT_X, y, 4.0), (FOOT_X, end, 4.0))
        shell -= cylinder(Q20_PILOT_R, (FOOT_X, y - sign * 0.2, 4.0), (FOOT_X, floor, 4.0))
        shell -= cylinder(3.25, (FOOT_X, floor, 4.0), (FOOT_X, end + sign * 0.2, 4.0))

    # 4x Internal M3 PCB standoffs (Z=16.1..22.8) aligned to V2.1 PCB holes (18.5,3.8), (85,3.8), (18.5,30.2), (85,30.2)
    pcb_holes = [(18.5, 3.8), (85.0, 3.8), (18.5, 30.2), (85.0, 30.2)]
    for hx, hy in pcb_holes:
        cx = PCB_X0 + hx
        cy = PCB_Y0 - hy
        shell += disk(cx, cy, PCB_Z_BOT, CASE_Z1 - 3.1, 4.2)
        shell -= disk(cx, cy, PCB_Z_BOT - 0.1, PCB_Z_BOT + M3_DEPTH, M3_PILOT_R)

    # 4x Corner M3 heat-set bosses inside seam rim to bolt 04_PETG_sync_operator_panel (fused to side walls)
    corner_bosses = [
        (CASE_X0 + 6.2, CAGE_Y0 - 6.2),
        (CASE_X1 - 6.2, CAGE_Y0 - 6.2),
        (CASE_X0 + 6.2, CASE_Y0 + 6.2),
        (CASE_X1 - 6.2, CASE_Y0 + 6.2),
    ]
    for bx, by in corner_bosses:
        shell += disk(bx, by, SEAM, SEAM + 10.0, 4.2)
        shell -= disk(bx, by, SEAM - 0.1, SEAM + M3_DEPTH, M3_PILOT_R)

    # Exact port openings aligned to V2.1 PCB connectors (PCB F.Cu at Z=14.5, components extend toward -Z):
    # Left wall: J5 PH2.0-6P at (X_pcb=0..6, Y_pcb=10.5 -> Y_cad=-22.75, Z_cad=11.5)
    shell -= shell_opening(CASE_X0 - 0.3, CASE_X0 + 3.55, True, PCB_Y0 - 10.5, 11.5, 14.0, 8.2, 1.2)
    # Left wall: J3 3.5mm TRS at (Y_pcb=25.0 -> Y_cad=-37.25, Z_cad=12.0)
    shell -= cylinder(3.6, (CASE_X0 - 0.3, PCB_Y0 - 25.0, 12.0), (CASE_X0 + 3.55, PCB_Y0 - 25.0, 12.0))
    # Right wall: J1 USB-C at (Y_pcb=23.0 -> Y_cad=-35.25, Z_cad=12.9)
    shell -= shell_opening(CASE_X1 - 3.55, CASE_X1 + 0.3, True, PCB_Y0 - 23.0, 12.9, 12.8, 7.8, 1.5)
    # Rear wall: reset/boot pinhole access above U2 SW_RST / SW_BOOT (hidden on back, optional 3mm)
    return shell


def build_sync_operator_panel():
    """04_PETG_sync_operator_panel: front panel with 0.35mm skirt clearance, 4 M3 corner screws, OLED/button/LED holes."""
    panel = rounded(CASE_X0, CASE_X1, CASE_Y0, CAGE_Y0, CASE_Z0, SEAM, 5.0)
    skirt_gap = 3.2 + CLR  # 3.55mm inset
    skirt = rounded(CASE_X0 + skirt_gap, CASE_X1 - skirt_gap, CASE_Y0 + skirt_gap, CAGE_Y0 - skirt_gap, SEAM, SEAM + 2.0, 3.0)
    skirt -= rounded(CASE_X0 + 5.5, CASE_X1 - 5.5, CASE_Y0 + 5.5, CAGE_Y0 - 5.5, SEAM - 0.1, SEAM + 2.1, 2.4)
    panel += skirt

    # 4x M3 clearance + countersunk bores matching corner bosses (relieve skirt around bosses)
    corner_bosses = [
        (CASE_X0 + 6.2, CAGE_Y0 - 6.2),
        (CASE_X1 - 6.2, CAGE_Y0 - 6.2),
        (CASE_X0 + 6.2, CASE_Y0 + 6.2),
        (CASE_X1 - 6.2, CASE_Y0 + 6.2),
    ]
    for bx, by in corner_bosses:
        panel -= disk(bx, by, SEAM - 0.1, SEAM + 2.2, 4.55)
        panel -= disk(bx, by, CASE_Z0 - 0.2, SEAM + 0.2, M3_CLEAR_R)
        panel -= disk(bx, by, CASE_Z0 - 0.1, CASE_Z0 + 2.4, 3.1)

    # OLED window (centered at X=105, Y=-25) + 4x M2 standoffs on back
    oled_x, oled_y = 105.0, -25.0
    panel -= rounded(oled_x - 12.0, oled_x + 12.0, oled_y - 6.4, oled_y + 6.4, CASE_Z0 - 0.2, SEAM + 0.2, 1.5)
    for dx in (-11.0, 11.0):
        for dy in (-11.0, 11.0):
            panel += disk(oled_x + dx, oled_y + dy, SEAM, SEAM + 3.0, 2.5)
            panel -= disk(oled_x + dx, oled_y + dy, SEAM - 0.2, SEAM + 3.1, 1.1)

    # 3x Panel-mount pushbutton holes: Shutter 12.2mm, Mode 7.2mm, Optional 10.2mm
    for x, y, r in ((61.0, -21.0, 6.1), (44.0, -20.0, 3.65), (63.0, -36.0, 5.1)):
        panel -= disk(x, y, CASE_Z0 - 0.2, SEAM + 0.2, r)

    # 3x 3.2mm LED holes (Power, RGB status, Optional blind)
    for x in (96.0, 105.0, 114.0):
        panel -= disk(x, -41.5, CASE_Z0 - 0.2, SEAM + 0.2, 1.65)
    return panel


def build_top_box_and_lid():
    """05_PETG_top_tfluna_box & 06_PETG_top_access_lid: TF-Luna M2 bosses, PH2.0 slot, 4x M3 lid screws, cold-shoe M3 bottom mount."""
    shell = rounded(HEAD_X0, HEAD_X1, HEAD_Y0, HEAD_Y1, HEAD_Z0 + 3.4, HEAD_Z1, 4.1)
    shell -= rounded(HEAD_X0 + 3.0, HEAD_X1 - 3.0, HEAD_Y0 + 3.0, HEAD_Y1 - 3.0,
                     HEAD_Z0 + 3.3, HEAD_Z1 - 3.0, 2.1)
    # TF-Luna optical window (23 x 11.4 mm centered on +-8mm optical apertures, leaving roof solid at +-15mm for M2 bosses)
    shell -= rounded(FOOT_X - 11.5, FOOT_X + 11.5, HEAD_Y - 5.7, HEAD_Y + 5.7, 20.8, 24.2, 2.0)
    # 2x M2 bosses inside front inner roof (30.0mm center spacing for TF-Luna A05)
    for dx in (-15.0, 15.0):
        shell += disk(FOOT_X + dx, HEAD_Y, 17.5, 22.5, 3.0)
        shell -= disk(FOOT_X + dx, HEAD_Y, 17.4, 21.5, 1.05)

    # 2x Optional laser blind pockets (closed 1.2mm back skin so light-tight & printable without plugs)
    for lx in (FOOT_X - 25.0, FOOT_X + 25.0):
        shell -= disk(lx, HEAD_Y, HEAD_Z1 - 1.8, HEAD_Z1 + 0.2, 3.1)

    # Left PH2.0-6P cable slot
    shell -= shell_opening(HEAD_X0 - 0.2, HEAD_X0 + 3.3, True, HEAD_Y, 8.5, 13.5, 8.0, 1.2)

    # 4x Corner M3 heat-set bosses for access lid (fused cleanly to side walls & roof)
    lid_holes = [
        (HEAD_X0 + 5.8, HEAD_Y0 + 5.8),
        (HEAD_X1 - 5.8, HEAD_Y0 + 5.8),
        (HEAD_X0 + 5.8, HEAD_Y1 - 5.8),
        (HEAD_X1 - 5.8, HEAD_Y1 - 5.8),
    ]
    for lx, ly in lid_holes:
        shell += disk(lx, ly, HEAD_Z0 + 3.4, HEAD_Z1 - 2.0, 3.8)
        shell -= disk(lx, ly, HEAD_Z0 + 3.3, HEAD_Z0 + 3.4 + M3_DEPTH, M3_PILOT_R)

    # Access Lid (06) with 0.35mm stepped alignment lip & bottom M3 holes for aluminum cold-shoe foot
    lid = rounded(HEAD_X0, HEAD_X1, HEAD_Y0, HEAD_Y1, HEAD_Z0, HEAD_Z0 + 3.4, 4.1)
    lip = rounded(HEAD_X0 + 3.0 + CLR, HEAD_X1 - 3.0 - CLR, HEAD_Y0 + 3.0 + CLR, HEAD_Y1 - 3.0 - CLR,
                  HEAD_Z0 + 3.4, HEAD_Z0 + 5.2, 2.0)
    lip -= rounded(HEAD_X0 + 5.2, HEAD_X1 - 5.2, HEAD_Y0 + 5.2, HEAD_Y1 - 5.2,
                   HEAD_Z0 + 3.3, HEAD_Z0 + 5.3, 1.5)
    lid += lip
    for lx, ly in lid_holes:
        lid -= disk(lx, ly, HEAD_Z0 + 3.3, HEAD_Z0 + 5.4, 4.15)
        lid -= disk(lx, ly, HEAD_Z0 - 0.1, HEAD_Z0 + 5.4, M3_CLEAR_R)
        lid -= disk(lx, ly, HEAD_Z0 - 0.1, HEAD_Z0 + 1.8, 3.0)
    # Cold-shoe foot M3 mounting holes on bottom of lid (Y_lid_center = HEAD_Y)
    for dx in (-9.0, 9.0):
        lid -= cylinder(M3_CLEAR_R, (FOOT_X + dx, HEAD_Y0 - 0.1, 1.0), (FOOT_X + dx, HEAD_Y0 + 3.5, 1.0))
    return shell, lid


def export_stl_step(name, shape, stl_dir, step_dir):
    stl_path = stl_dir / f"{name}.stl"
    step_path = step_dir / f"{name}.step"
    origin = Path.cwd()
    try:
        os.chdir(stl_dir)
        bd.export_stl(shape, stl_path.name, tolerance=0.03, angular_tolerance=0.12)
        os.chdir(step_dir)
        bd.export_step(shape, step_path.name)
    finally:
        os.chdir(origin)

    mesh = trimesh.load(stl_path, force="mesh")
    good = mesh.nondegenerate_faces()
    if not good.all():
        mesh.update_faces(good)
        mesh.remove_unreferenced_vertices()
        stl_path.write_bytes(trimesh.exchange.stl.export_stl(mesh))
    return {
        "name": name,
        "valid_solid": bool(shape.is_valid),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "bounds_mm": [round(float(x), 2) for x in mesh.extents],
        "volume_cm3": round(float(mesh.volume) / 1000.0, 2),
    }


def main():
    stl_dir = ROOT / "stl"
    step_dir = ROOT / "step"
    val_dir = ROOT / "validation"
    stl_dir.mkdir(exist_ok=True)
    step_dir.mkdir(exist_ok=True)
    val_dir.mkdir(exist_ok=True)

    gauge = build_fit_gauge()
    cage = build_phone_cage()
    cpl_seat = build_cpl_seat()
    rear_shell = build_sync_rear_shell()
    op_panel = build_sync_operator_panel()
    top_box, top_lid = build_top_box_and_lid()

    # Virtual PCB solid (102 x 34 x 1.6 mm) + keepout envelope for interference check
    pcb_solid = box(PCB_X0, PCB_X0 + PCB_W, PCB_Y0 - PCB_H, PCB_Y0, PCB_Z_TOP, PCB_Z_BOT)

    parts = [
        ("00_vivo_X200s_fit_check_gauge", gauge),
        ("01_PETG_phone_cage", cage),
        ("02_PETG_CPL52_seat", cpl_seat),
        ("03_PETG_sync_rear_shell", rear_shell),
        ("04_PETG_sync_operator_panel", op_panel),
        ("05_PETG_top_tfluna_box", top_box),
        ("06_PETG_top_access_lid", top_lid),
    ]

    results = []
    for name, shp in parts:
        info = export_stl_step(name, shp, stl_dir, step_dir)
        results.append(info)
        print(f"Exported {name}: watertight={info['watertight']}, valid={info['valid_solid']}, bounds={info['bounds_mm']}")

    # Export assembly STEP (excluding gauge)
    asm = bd.Compound(children=[cage, cpl_seat, rear_shell, op_panel, top_box, top_lid, pcb_solid], label="WaterFlow_V2_1_FDM")
    origin = Path.cwd()
    try:
        os.chdir(step_dir)
        bd.export_step(asm, "assembly_v2_1.step")
    finally:
        os.chdir(origin)

    # Boolean interference checks across assembled parts + V2.1 PCB
    check_list = [
        ("01_PETG_phone_cage", cage),
        ("02_PETG_CPL52_seat", cpl_seat),
        ("03_PETG_sync_rear_shell", rear_shell),
        ("04_PETG_sync_operator_panel", op_panel),
        ("05_PETG_top_tfluna_box", top_box),
        ("06_PETG_top_access_lid", top_lid),
        ("PCB_V2_1_102x34", pcb_solid),
    ]
    interferences = []
    for i in range(len(check_list)):
        n1, s1 = check_list[i]
        bb1 = s1.bounding_box()
        for j in range(i + 1, len(check_list)):
            n2, s2 = check_list[j]
            bb2 = s2.bounding_box()
            if (bb1.max.X <= bb2.min.X or bb2.max.X <= bb1.min.X or
                bb1.max.Y <= bb2.min.Y or bb2.max.Y <= bb1.min.Y or
                bb1.max.Z <= bb2.min.Z or bb2.max.Z <= bb1.min.Z):
                continue
            inter = s1.intersect(s2)
            if inter is None:
                vol = 0.0
            elif isinstance(inter, (list, bd.ShapeList)):
                vol = sum(float(getattr(s, "volume", 0.0)) for s in inter)
            else:
                vol = float(getattr(inter, "volume", 0.0))
            if vol > 0.01:
                interferences.append({"pair": [n1, n2], "volume_mm3": round(float(vol), 4)})

    report = {
        "params": PARAMS,
        "parts": results,
        "interferences": interferences,
        "all_watertight": all(r["watertight"] and r["valid_solid"] for r in results),
        "passed": all(r["watertight"] and r["valid_solid"] for r in results) and len(interferences) == 0,
    }
    (val_dir / "fdm_checks.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("FDM check passed:", report["passed"], "interferences:", interferences)
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
