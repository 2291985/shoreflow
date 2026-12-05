"""Check the exact OCCT solids and fit, then read the exported STEP back."""

from itertools import combinations
from pathlib import Path
import json
import math
import os
import sys

import build123d as bd

OUT = Path(__file__).resolve().parent
MECHANICAL = OUT.parent / "mechanical"
sys.path.insert(0, str(MECHANICAL))
import assembly_v2 as model


# The volume threshold avoids numerical residue on nominal mating faces.
VOLUME_EPS_MM3 = 1e-5


def bounds(shape):
    return shape.bounding_box()


def candidate(a, b):
    x, y = bounds(a), bounds(b)
    return all(
        min(xmax, ymax) - max(xmin, ymin) > 1e-6
        for xmin, xmax, ymin, ymax in zip(x.min, x.max, y.min, y.max)
    )


def length_in_material(shape, start, end):
    edge = bd.Edge.make_line(start, end)
    intersection = shape.intersect(edge)
    if intersection is None:
        return 0.0
    return sum(e.length for e in intersection.edges())


def ndigits(value):
    return round(value, 6)


def step_roundtrip(name, expected):
    cwd = Path.cwd()
    try:
        os.chdir(MECHANICAL)
        shape = bd.import_step(name)
    finally:
        os.chdir(cwd)
    return {
        "solid_count": len(shape.solids()),
        "expected_solid_count": expected,
        "all_solids_valid": all(s.is_valid for s in shape.solids()),
        "bounds_mm": [ndigits(v) for v in bounds(shape).size],
    }


def main():
    parts, lengths = model.make_parts()
    active = [p for p in parts if p.group != "tripod"]
    masses = {}
    invalid = []
    bounds_by_part = {}
    shape_by_name = {p.name:p.shape for p in parts}
    for p in parts:
        size = [ndigits(v) for v in bounds(p.shape).size]
        bounds_by_part[p.name] = size
        if not p.shape.is_valid or not p.shape.solids() or p.shape.volume < VOLUME_EPS_MM3:
            invalid.append(p.name)
        density = model.FINISH[p.material][1]
        if p.group != "tripod" and density is not None:
            masses[p.name] = ndigits(p.shape.volume * density / 1000.0)
    pairs = [pair for pair in combinations(active, 2) if candidate(pair[0].shape, pair[1].shape)]
    overlap = []
    for a, b in pairs:
        intersection = a.shape.intersect(b.shape)
        if intersection is not None:
            volume = sum(solid.volume for solid in intersection.solids())
            if volume > VOLUME_EPS_MM3:
                overlap.append({"a":a.name,"b":b.name,"volume_mm3":ndigits(volume)})

    cage = shape_by_name["10_PETG_cage"]
    gauges = {
        "front_retention_lip": ((1.4,37,-3), (1.4,37,.0)),
        "button_window_rear_remainder": ((35,-4,5.7), (35,-4,10)),
        "button_window_front_remainder": ((35,-4,-3), (35,-4,2)),
        "usb_window_rear_remainder": ((164,model.CY,6.4), (164,model.CY,10)),
        "usb_window_front_remainder": ((164,model.CY,-3), (164,model.CY,1.1)),
        "top_rail_at_silicone_recess": ((36,model.H+.7,4), (36,model.H+8,4)),
        "ph_channel_lower_wall": ((model.CORD_X,25,2.9),(model.CORD_X,25,7.0)),
        "ph_channel_outer_wall": ((-23.6,25,model.CORD_Z),(-19.9,25,model.CORD_Z)),
        "usb_clip_lower_wall": ((172,model.CY,-2.4),(172,model.CY,1.2)),
    }
    thickness = {name: ndigits(length_in_material(cage, *segment)) for name, segment in gauges.items()}
    cap1, cap2 = [bounds(shape_by_name[f"45_optional_optical_blank_{i}"]).center() for i in (1,2)]
    laser_baseline = ndigits((cap1-cap2).length)
    wheel_bb = bounds(shape_by_name["16_CPL52_rotation_ring"])
    camera_glass = bounds(shape_by_name["06_camera_cover"]).max.Z
    cpl_gap = ndigits(wheel_bb.min.Z-camera_glass)
    # Conservative centre and pupil budget. 60 degrees is the design half
    # angle, while 1.5 mm is an assumed entrance-pupil axial setback.
    furthest_optic = max(math.dist((model.X0,model.CY), axis) for axis in model.OPTICS)
    stop_plane = bounds(shape_by_name["17_CPL52_optical_glass"]).max.Z
    unvignetted_half_angle_deg = 60
    pupil_radius = 2.0
    pupil_setback = 1.5
    worst_radius = furthest_optic + pupil_radius + (stop_plane-camera_glass+pupil_setback)*math.tan(math.radians(unvignetted_half_angle_deg))
    margin_glass = model.CPL_CLEAR-.035-worst_radius
    far_bore_radius = furthest_optic + pupil_radius + (wheel_bb.max.Z-camera_glass+pupil_setback)*math.tan(math.radians(unvignetted_half_angle_deg))
    margin_front = model.CPL_FRONT_CLEAR-far_bore_radius
    axis_delta = math.hypot(wheel_bb.center().X-model.X0, wheel_bb.center().Y-model.CY)
    optical = {
        "ring_to_camera_island_offset_mm":ndigits(axis_delta),
        "nominal_gap_mm":cpl_gap,
        "concept_pupil_radius_mm":pupil_radius,
        "concept_pupil_setback_mm":pupil_setback,
        "concept_ray_half_angle_deg":unvignetted_half_angle_deg,
        "furthest_lens_centre_offset_mm":ndigits(furthest_optic),
        "radial_margin_at_glass_mm":ndigits(margin_glass),
        "radial_margin_at_front_bore_mm":ndigits(margin_front),
        "limitation":"Optical-axis identity, back-focus, true field angles and white-wall vignetting require the actual phone and CPL.",
    }
    roundtrip = {
        "normal": step_roundtrip("assembly_v2_concept.step", sum(len(p.shape.solids()) for p in active)),
        "exploded": step_roundtrip("assembly_v2_exploded.step", sum(len(p.shape.solids()) for p in active if p.group in model.EXPLOSION)),
        "multibody": step_roundtrip("assembly_v2_multibody.step", sum(len(p.shape.solids()) for p in active)),
    }
    estimate = {
        "modelled_mass_g": round(sum(masses.values()),2), "vivo_black_public_g": 205.0,
        "modelled_plus_phone_g":round(sum(masses.values())+205,2),
        "component_mass_g":masses,
        "boundary":"PETG is treated as solid. PCB and unmodelled hardware mass are excluded.",
    }
    data = {
        "concept": model.STAMP,
        "valid_part_count": len(parts) - len(invalid), "parts_total":len(parts),
        "invalid_parts": invalid, "bounding_boxes_mm":bounds_by_part,
        "assembly_bounds_mm":[ndigits(v) for v in bounds(model.compound(active)).size],
        "mass_estimate":estimate, "active_parts":len(active),
        "pair_checks":{"total": math.comb(len(active),2),"candidate_pairs":len(pairs),
                       "threshold_mm3": VOLUME_EPS_MM3,"interferences":overlap},
        "load_bearing_wall_sections_mm":thickness,
        "minimum_wall_sections_mm":min(thickness.values()),
        "optical_experiment_baseline_mm":laser_baseline,
        "optical_clearance":optical, "cables":lengths,
        "step_roundtrip":roundtrip,
    }
    data["passed"] = bool(
        not invalid and not overlap and min(thickness.values()) >= 2.8
        and abs(laser_baseline-50) < 1e-5 and 0 <= cpl_gap <= 3
        and axis_delta < .01 and margin_glass >= 0 and margin_front >= 0
        and all(v["all_solids_valid"] and v["solid_count"] == v["expected_solid_count"] for v in roundtrip.values())
    )
    (OUT/"mechanical_checks.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"valid {data['valid_part_count']}/{len(parts)}; candidates {len(pairs)}; overlaps {len(overlap)}")
    print("wall mm:",thickness)
    print("laser baseline, optics:",laser_baseline,optical)
    print("STEP:",roundtrip)
    for row in overlap:
        print(row)
    if invalid:
        print("Invalid:",invalid)
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
