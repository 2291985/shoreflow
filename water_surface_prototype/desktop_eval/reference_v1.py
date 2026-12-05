"""Independent Python reference for the v1 frame-pair measurement."""

import math


def check_timing(first_ns, second_ns, first_domain, second_domain,
                 min_dt_ns=18_000_000, max_dt_ns=300_000_000):
    if min_dt_ns < 1 or max_dt_ns < min_dt_ns:
        raise ValueError("Invalid pair timing range")
    if not first_domain or first_domain != second_domain:
        return 0, "TIME_DOMAIN_MISMATCH"
    if not all(0 <= timestamp < 2**63 for timestamp in (first_ns, second_ns)):
        return 0, "TIME_NON_MONOTONIC"
    dt_ns = second_ns - first_ns
    if dt_ns <= 0:
        return dt_ns, "TIME_NON_MONOTONIC"
    if dt_ns < min_dt_ns:
        return dt_ns, "TIME_TOO_SHORT"
    if dt_ns > max_dt_ns:
        return dt_ns, "TIME_GAP"
    return dt_ns, "OK"


def normalize(points):
    cx = sum(x / 4 for x, _ in points)
    cy = sum(y / 4 for _, y in points)
    scale = max(math.hypot(x - cx, y - cy) for x, y in points)
    if not math.isfinite(scale) or scale <= 0:
        return None
    return cx, cy, scale, [((x - cx) / scale, (y - cy) / scale) for x, y in points]


def well_shaped(points):
    orientation = set()
    for i, (x, y) in enumerate(points):
        u, v = points[(i + 1) % 4]
        s, t = points[(i + 2) % 4]
        ax, ay, bx, by = u - x, v - y, s - u, t - v
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if min(la, lb) < 0.01:
            return False
        sine = (ax * by - ay * bx) / (la * lb)
        if abs(sine) < 0.02:
            return False
        orientation.add(sine > 0)
    return len(orientation) == 1


def solve_normalized(image, world):
    rows = []
    for (x, y), (u, v) in zip(image, world, strict=True):
        rows.extend(([x, y, 1, 0, 0, 0, -u * x, -u * y, u],
                     [0, 0, 0, x, y, 1, -v * x, -v * y, v]))
    for column in range(8):
        pivot = max(range(column, 8), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) < 1e-5:
            return None
        rows[column], rows[pivot] = rows[pivot], rows[column]
        divisor = rows[column][column]
        rows[column] = [value / divisor for value in rows[column]]
        for i, row in enumerate(rows):
            if i != column:
                factor = row[column]
                rows[i] = [value - factor * v for value, v in zip(row, rows[column], strict=True)]
    return [row[-1] for row in rows] + [1.0]


def project(h, point):
    x, y = point
    denominator = h[6] * x + h[7] * y + h[8]
    if not math.isfinite(denominator) or denominator < 1e-3:
        return None
    u = (h[0] * x + h[1] * y + h[2]) / denominator
    v = (h[3] * x + h[4] * y + h[5]) / denominator
    return (u, v) if math.isfinite(u) and math.isfinite(v) else None


def stable_projection(h, domain):
    min_scale, max_scale = math.inf, 0
    for x, y in domain:
        transformed = project(h, (x, y))
        if transformed is None:
            return False
        u, v = transformed
        denominator = h[6] * x + h[7] * y + 1
        a, b = (h[0] - u * h[6]) / denominator, (h[1] - u * h[7]) / denominator
        c, d = (h[3] - v * h[6]) / denominator, (h[4] - v * h[7]) / denominator
        major = (math.hypot(a + d, c - b) + math.hypot(a - d, c + b)) / 2
        minor = abs(a * d - b * c) / major if major else 0
        min_scale = min(min_scale, minor)
        max_scale = max(max_scale, major)
    return min_scale > 0 and math.isfinite(max_scale) and max_scale / min_scale <= 25


def multiply(a, b):
    result = [0.0] * 9
    for i in range(3):
        for j in range(3):
            for k in range(3):
                result[3 * i + j] += a[3 * i + k] * b[3 * k + j]
    return result


def calibrate(controls, width, height, water_plane_confirmed=True):
    if not water_plane_confirmed:
        return None, "CAL_UNVERIFIED"
    if len(controls) != 4:
        return None, "CAL_DEGENERATE"
    image, world = zip(*controls, strict=True)
    if any(not (0 <= x < width and 0 <= y < height) for x, y in image):
        return None, "CAL_OUTSIDE_DOMAIN"
    if not all(math.isfinite(value) for point in world for value in point):
        return None, "CAL_DEGENERATE"
    a, b = normalize(image), normalize(world)
    if a is None or a[2] < 8 or b is None or not well_shaped(a[3]) or not well_shaped(b[3]):
        return None, "CAL_DEGENERATE"
    h = solve_normalized(a[3], b[3])
    if h is None or not stable_projection(h, a[3]):
        return None, "CAL_DEGENERATE"
    ax, ay, image_scale, _ = a
    bx, by, world_scale, _ = b
    scale = 1 / image_scale
    pre = [scale, 0, -ax * scale, 0, scale, -ay * scale, 0, 0, 1]
    post = [world_scale, 0, bx, 0, world_scale, by, 0, 0, 1]
    transform = multiply(post, multiply(h, pre))
    for pixel, target in controls:
        world_point = project(transform, pixel)
        if world_point is None or math.dist(world_point, target) > max(1, world_scale) * 1e-8:
            return None, "CAL_DEGENERATE"
    return transform, "OK"


def inside_polygon(point, polygon):
    x, y = point
    edges = zip(polygon, polygon[1:] + polygon[:1], strict=True)
    signs = [(b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) for a, b in edges]
    return min(signs) >= -1e-8 or max(signs) <= 1e-8


def contains_window(image, x, y, margin):
    height, width = image.shape
    return margin <= x <= width - margin and margin <= y <= height - margin


def mask_window(mask, x, y, margin):
    return contains_window(mask, x, y, margin) and mask[y-margin:y+margin, x-margin:x+margin].all()


def match_ncc(a, b, x, y, radius, config):
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view

    diagnostics = dict(texture_std=None, ncc=None, peak_gap=None, fb_error_px=None, temporal_support=0)
    half = config["window_px"] // 2
    margin = half + radius
    if not contains_window(a, x, y, half) or not contains_window(b, x, y, margin):
        return None, "OUTSIDE_ROI", diagnostics
    sample = a[y-half:y+half, x-half:x+half].astype(np.float64)
    sd = float(sample.std())
    diagnostics["texture_std"] = sd
    if sd == 0 or sd < config["min_texture_std"]:
        return None, "LOW_TEXTURE", diagnostics
    candidates = sliding_window_view(b[y-margin:y+margin, x-margin:x+margin], sample.shape)
    b_sum = candidates.sum(axis=(-2, -1), dtype=np.float64)
    b_square = np.einsum("xyij,xyij->xy", candidates, candidates, dtype=np.float64)
    prod = np.einsum("ij,xyij->xy", sample, candidates, dtype=np.float64)
    n = sample.size
    norm = np.sqrt(sd * sd * n * np.maximum(0, b_square - b_sum * b_sum / n))
    scores = np.divide(prod - sample.sum() * b_sum / n, norm, out=np.full(norm.shape, -1.0), where=norm > 0)
    scores = np.clip(scores, -1, 1)
    side = 2 * radius + 1
    wy, wx = divmod(int(scores.argmax()), side)
    score = float(scores[wy, wx])
    competitors = scores.copy()
    competitors[max(0, wy-1):wy+2, max(0, wx-1):wx+2] = -1
    gap = score - float(competitors.max())
    diagnostics.update(ncc=score, peak_gap=gap)
    if score < config["min_ncc"]:
        return None, "POOR_MATCH", diagnostics
    if gap < config["min_peak_gap"]:
        return None, "AMBIGUOUS_PEAK", diagnostics
    if wx in (0, side-1) or wy in (0, side-1):
        return None, "SEARCH_LIMIT", diagnostics
    if score >= .999999:
        return (wx-radius, wy-radius), "OK", diagnostics

    def subpixel(left, right):
        curvature = left - 2 * score + right
        return 0.0 if curvature >= -1e-8 else max(-.5, min(.5, .5 * (left-right) / curvature))

    return [
        wx - radius + float(subpixel(scores[wy, wx-1], scores[wy, wx+1])),
        wy - radius + float(subpixel(scores[wy-1, wx], scores[wy+1, wx])),
    ], "OK", diagnostics


def quality_for_pair(a, b, static_mask, config):
    ys, xs = static_mask.nonzero()
    if not len(xs):
        return "STATIC_REFERENCE_UNRELIABLE"
    x, y = int((xs.min() + xs.max()) // 2), int((ys.min() + ys.max()) // 2)
    if not mask_window(static_mask, x, y, config["window_px"] // 2 + 4):
        return "STATIC_REFERENCE_UNRELIABLE"
    shift, reason, _ = match_ncc(a, b, x, y, 4, config)
    if reason != "OK":
        return "STATIC_REFERENCE_UNRELIABLE"
    return "CAMERA_MOVED" if math.hypot(*shift) > config["max_static_motion_px"] else "OK"


def measure_cell(cell, a, b, water, config, transform, polygon, cal_reason, dt_ns):
    x, y = cell["position_px"]
    radius = config["search_radius_px"]
    shift, reason, diagnostics = match_ncc(a, b, x, y, radius, config)
    cell.update(reason=reason, diagnostics=diagnostics)
    if reason != "OK":
        return
    dx, dy = shift
    end = x + dx, y + dy
    bx, by = (math.floor(value + .5) for value in end)
    if not mask_window(water, bx, by, config["window_px"] // 2):
        cell["reason"] = "OUTSIDE_ROI"
        return
    back, reason, _ = match_ncc(b, a, bx, by, radius, config)
    if reason != "OK":
        cell.update(reason="FB_FAIL", flags=[reason])
        return
    error = math.hypot(dx + back[0], dy + back[1])
    diagnostics["fb_error_px"] = error
    if error > config["max_fb_error_px"]:
        cell["reason"] = "FB_FAIL"
        return
    cell.update(displacement_px=list(shift), pixel_valid=True, confidence=max(0, min(1, diagnostics["ncc"])))
    diagnostics["temporal_support"] = 1
    if transform is None:
        cell["reason"] = cal_reason
        return
    if not inside_polygon((x, y), polygon) or not inside_polygon(end, polygon):
        cell["reason"] = "PROJECTION_INVALID"
        return
    p0, p1 = project(transform, (x, y)), project(transform, end)
    cell["position_m"] = p0
    if p0 is None or p1 is None:
        cell["reason"] = "PROJECTION_INVALID"
        return
    dt = dt_ns / 1e9
    vx, vy = (p1[0] - p0[0]) / dt, (p1[1] - p0[1]) / dt
    direction = math.degrees(math.atan2(vy, vx)) % 360 if math.hypot(vx, vy) >= .05 else None
    cell.update(velocity_m_s=[vx, vy], metric_valid=True, direction_deg=0 if direction == 360 else direction)


def analyze_pair(a, b, frame_pair, water, static, calibration, config):
    from statistics import median

    h, w = a.shape
    first, second = frame_pair
    dt, reason = check_timing(first["timestamp_ns"], second["timestamp_ns"], first["domain"], second["domain"],
                              config["min_dt_ns"], config["max_dt_ns"])
    if reason == "OK":
        reason = quality_for_pair(a, b, static, config)
    controls = [(point["image_px"], point["world_m"]) for point in calibration["control_points"]] if calibration else []
    transform, cal_reason = calibrate(controls, w, h, bool(calibration and calibration["water_plane_confirmed"]))
    polygon = [pixel for pixel, _ in controls]
    cells = []
    step = config["grid_step_px"]
    margin = config["window_px"] // 2 + config["search_radius_px"]
    for row, y in enumerate(range(step, h - step + 1, step)):
        for column, x in enumerate(range(step, w - step + 1, step)):
            eligible = bool(mask_window(water, x, y, margin))
            cell = dict(row=row, column=column, position_px=[x, y], eligible=eligible,
                        pixel_valid=False, metric_valid=False, displacement_px=None, position_m=None,
                        velocity_m_s=None, direction_deg=None, confidence=None, flags=[],
                        reason=reason if eligible else "OUTSIDE_ROI",
                        diagnostics=dict(texture_std=None, ncc=None, peak_gap=None,
                                         fb_error_px=None, temporal_support=0))
            if eligible and reason == "OK":
                measure_cell(cell, a, b, water, config, transform, polygon, cal_reason, dt)
            cells.append(cell)
    speeds = [math.hypot(*cell["velocity_m_s"]) for cell in cells if cell["metric_valid"]]
    eligible = sum(cell["eligible"] for cell in cells)
    pixel_valid = sum(cell["pixel_valid"] for cell in cells)
    pixel_cov, metric_cov = (pixel_valid / eligible, len(speeds) / eligible) if eligible else (0, 0)
    can_summarize = len(speeds) >= 4 and metric_cov >= config["min_coverage"]
    return {
        "frame_pair": dict(from_id=first["id"], to_id=second["id"], dt_ns=dt, reason=reason,
                           flags=[] if transform is not None else [cal_reason]),
        "cells": cells,
        "summary": dict(eligible_cells=eligible, pixel_valid_cells=pixel_valid, metric_valid_cells=len(speeds),
                        pixel_coverage=pixel_cov, metric_coverage=metric_cov,
                        median_speed_m_s=median(speeds) if can_summarize else None,
                        reason="OK" if can_summarize else "INSUFFICIENT_COVERAGE"),
    }
