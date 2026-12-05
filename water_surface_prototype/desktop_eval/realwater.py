"""Opt-in fixed-camera replay of a session-v1 using the shared C++ NCC core."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

import numpy as np

from check_contracts import CONTRACTS, validate_session_assets
from jsonschema import Draft202012Validator
from legacy_adapter import read_json
from reference_v1 import mask_window, quality_for_pair


PREPROCESS_IDS = ("raw_y8_v1", "temporal_median_v1", "temporal_median_dog_v1")
POSE_IDS = ("single_window_v1", "bank_similarity_v1", "bank_stabilized_v1")
PROFILE = "v1_realwater_candidate"
BASELINE = dict(id="ncc", version="1", grid_step_px=24, window_px=16, search_radius_px=8,
                min_dt_ns=18_000_000, max_dt_ns=300_000_000, min_texture_std=6.,
                min_ncc=.65, min_peak_gap=.025, max_fb_error_px=1.5,
                max_static_motion_px=.75, min_coverage=.4)
CANDIDATE = {**BASELINE, "version": PROFILE, "window_px": 24, "search_radius_px": 16}
PROFILES = {
    PROFILE: CANDIDATE,
    "v1_realwater_ablation_ncc055": {**CANDIDATE, "min_ncc": .55},
    "ncc_robust_v2": {**CANDIDATE, "version": "ncc_robust_v2"},
}
REASONS = {v: k for group in read_json(CONTRACTS / "reasons-v1.json")["groups"].values()
           for k, v in group.items()}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def coverage_grade(count, total):
    coverage = count / total if total else 0
    if count >= 4 and coverage >= .40:
        return "sufficient"
    if count >= 12 and coverage >= .15:
        return "partial"
    return "insufficient"


def legal_priors(times, end, config):
    """Never bridge a timestamp rollback, repeated PTS or a capture gap."""
    indices = []
    for start in range(end - 1, max(-1, end - 4), -1):
        dt = times[end] - times[start]
        if times[start + 1] <= times[start] or dt > config["max_dt_ns"]:
            break
        if dt >= config["min_dt_ns"]:
            indices.append(start)
    return indices


def preprocess_frames(frames, times, config, allowed, preprocess_id):
    """Use one background per contiguous, pose-valid segment for offline replay."""
    if preprocess_id == PREPROCESS_IDS[0]:
        return frames
    import cv2

    filtered = [None] * len(frames)
    segment = []
    for i in range(len(frames)+1):
        good = i < len(frames) and allowed[i]
        if segment and (not good or not 0 < times[i]-times[i-1] <= config["max_dt_ns"]):
            if len(segment) >= 5:
                # Tile the stack to limit peak memory for long sessions.
                background = np.empty(frames[0].shape, dtype=np.float32)
                for y in range(0, background.shape[0], 16):
                    background[y:y+16] = np.median([frames[j][y:y+16] for j in segment], axis=0)
                for j in segment:
                    residual = frames[j].astype(np.float32) - background
                    if preprocess_id == "temporal_median_dog_v1":
                        residual = cv2.GaussianBlur(residual,(0,0),.8) - cv2.GaussianBlur(residual,(0,0),3.)
                    filtered[j] = np.clip(np.rint(128 + 2*residual),0,255).astype(np.uint8)
            segment.clear()
        if good:
            segment.append(i)
    return filtered


def run_clip(frames, ids, times, water, static, calibration, anchor, exe, *,
             preferred_lag=1, config=None, pose_id="single_window_v1", preprocess_id="raw_y8_v1"):
    """Analyze Y8 frames in one analysis coordinate system. config overrides are for ablation."""
    config = dict(CANDIDATE if config is None else config)
    if len(frames) < 2 or len(frames) != len(ids) or len(times) != len(ids):
        raise ValueError("Need corresponding frames, IDs and nanosecond timestamps")
    if preferred_lag not in (1, 2, 3):
        raise ValueError("Preferred lag must be 1, 2 or 3")
    if pose_id not in POSE_IDS or preprocess_id not in PREPROCESS_IDS:
        raise ValueError("Unknown pose or preprocessing version")
    if pose_id == POSE_IDS[0] and preprocess_id != PREPROCESS_IDS[0]:
        raise ValueError("Temporal preprocessing requires distributed dry-bank pose checks")
    h, w = water.shape
    if (static.shape != (h, w) or anchor.shape != (h, w) or anchor.dtype != np.uint8
            or any(f.shape != (h, w) or f.dtype != np.uint8 for f in frames)):
        raise ValueError("Frames, reference image and masks must share Y8 analysis geometry")
    if np.any(water & static):
        raise ValueError("Water and dry reference masks must be disjoint")
    started = time.perf_counter()
    # Keep the legacy spatial denominator across windows/radii; the larger rim is a rejection.
    step = config["grid_step_px"]
    grid = {(x, y) for y in range(step, h-step+1, step) for x in range(step, w-step+1, step)
            if mask_window(water, x, y, 16)}
    reference_checks = {}
    poses = {}
    matrices = {}
    if pose_id != POSE_IDS[0]:
        import cv2
        from realwater_motion import BankMotion
        motion = BankMotion(anchor, static, water)
        for i, frame in enumerate(frames):
            poses[i], matrices[i] = motion.estimate(frame, pose_id, config["max_static_motion_px"])
            reference_checks[i] = poses[i]["reason"]
        if pose_id == "bank_stabilized_v1":
            frames = [cv2.warpAffine(f, matrices[i], (w,h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
                      if reference_checks[i] == "OK" else f for i,f in enumerate(frames)]
        frames = preprocess_frames(frames, times, config,
                                   [reference_checks[i] == "OK" for i in range(len(frames))], preprocess_id)

    def pose(index):
        if index not in reference_checks:
            reference_checks[index] = quality_for_pair(anchor, frames[index], static, BASELINE)
        return reference_checks[index]

    records, samples, totals = [], defaultdict(list), Counter()
    build = None
    armed = pose(0) == "OK"
    lag = preferred_lag
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, mask in (("water", water), ("static", static)):
            mask.astype(np.uint8).tofile(folder / name)
        job = dict(schema_version=1, geometry=dict(width=w, height=h), algorithm=config,
                   timing=dict(domain_id="clip"), calibration=calibration,
                   roi={k+"_mask_y8": {"file": k} for k in ("water", "static")})
        def measure(start, end):
            entries = []
            for name, index in (("a", start), ("b", end)):
                frames[index].tofile(folder / name)
                entries.append(dict(id=ids[index], timestamp_ns=times[index], y8={"file": name}))
            job["frames"] = entries
            (folder / "pair.json").write_text(json.dumps(job), encoding="utf-8")
            cmd = [str(exe), "pair.json"]
            if pose_id != POSE_IDS[0]:
                cmd.append("--pose-checked")
            raw = subprocess.run(cmd, cwd=folder, check=True, capture_output=True, timeout=120)
            result = json.loads(raw.stdout)
            cells = [c for c in result["cells"] if c["eligible"]]
            counts = Counter(REASONS[c["reason"]] for c in cells if not c["metric_valid"])
            # Missing edge cells still count when calibration/geometry or a pair fails.
            counts["WINDOW_MARGIN"] += len(grid) - len(cells)
            return result, cells, counts

        for end in range(1, len(frames)):
            choices = legal_priors(times, end, config)
            start = next((i for i in choices if end-i == lag), choices[0] if choices else end-1)
            rec = dict(to_id=ids[end], attempts=[])
            reason = "OK"
            if not armed:
                reason = "CAL_ANCHOR_START_FAILED"
            elif not choices:
                dt = times[end] - times[end-1]
                reason = "TIME_NON_MONOTONIC" if dt <= 0 else (
                    "TIME_TOO_SHORT" if dt < config["min_dt_ns"] else "TIME_GAP")
            elif any(pose(i) != "OK" for i in range(start, end+1)):
                reason = "CAL_ANCHOR_MISMATCH"
            elif frames[start] is None or frames[end] is None:
                reason = "PREPROCESS_INSUFFICIENT_SUPPORT"
            counts = Counter()
            valid = []
            if reason == "OK":
                for attempt in dict.fromkeys([start, choices[0]]):
                    start = attempt
                    if pose_id == "bank_similarity_v1":
                        delta = matrices[end] - matrices[start]
                        displacement = motion.water @ delta[:,:2].T + delta[:,2]
                        if np.linalg.norm(displacement,axis=1).max() > config["max_static_motion_px"]:
                            reason = "CAMERA_MOVED"
                            counts[reason] = len(grid)
                            break
                    result, cells, counts = measure(start, end)
                    build = result["build_id"]
                    reason = REASONS[result["frame_pair"]["reason"]]
                    rec["attempts"].append(dict(from_id=ids[start], reason=reason,
                                                rejections=dict(+counts)))
                    if (reason == "OK" and start != choices[0] and cells
                            and counts["POOR_MATCH"] + counts["SEARCH_LIMIT"] >= len(cells)*.5):
                        lag = 1
                        continue
                    valid = [c for c in cells if c["metric_valid"]]
                    break
            else:
                counts[reason] = len(grid)
            for cell in valid:
                samples[tuple(cell["position_px"])].append(cell)
            totals.update(+counts)
            records.append(dict(**rec, from_id=ids[start], dt_ns=times[end]-times[start],
                                reason=reason, valid_cells=len(valid), rejections=dict(+counts)))
    required = max(2, math.ceil(len(records)/2))
    vectors = []
    for (x, y), group in sorted(samples.items(), key=lambda item: item[0][::-1]):
        if len(group) < required:
            continue
        vx, vy = [median(c["velocity_m_s"][i] for c in group) for i in (0, 1)]
        xm, ym = group[0]["position_m"]
        vectors.append(dict(x_px=x, y_px=y, x_m=xm, y_m=ym, valid_pairs=len(group),
                            vx_m_s=vx, vy_m_s=vy, speed_m_s=math.hypot(vx, vy),
                            median_ncc=median(c["diagnostics"]["ncc"] for c in group)))
    grade = coverage_grade(len(vectors), len(grid))
    local = median(v["speed_m_s"] for v in vectors) if vectors else None
    profile = next((name for name, settings in PROFILES.items() if settings == config), "comparison_control")
    warning = {
        "partial": "覆盖不足，仅可查看有效格局部速度，整体代表值已撤下。",
        "insufficient": "有效格不足，整体代表值已撤下。",
        "sufficient": None,
    }[grade]
    config_hash = digest(json.dumps(config, sort_keys=True, separators=(",", ":")).encode())
    policy = dict(pose_id=pose_id, preprocess_id=preprocess_id, preferred_lag=preferred_lag)
    return dict(profile=profile, clip_policy="fixed_camera_realwater_1" if pose_id == POSE_IDS[0] else "fixed_camera_realwater_2",
                pose_id=pose_id, preprocess_id=preprocess_id, pose_diagnostics={ids[i]: v for i,v in poses.items()},
                replay_settings_sha256=digest(json.dumps(dict(config=config,**policy),sort_keys=True).encode()), config=config,
                config_sha256=config_hash, preferred_lag=preferred_lag, coverage_warning=warning,
                replay_build=build, anchor_sha256=digest(anchor.tobytes()),
                first_anchor_reason=reference_checks[0], anchor_reasons={ids[i]: v for i,v in reference_checks.items()},
                eligible_cells=len(grid), valid_cells=len(vectors), min_temporal_support=required,
                coverage=len(vectors)/len(grid) if grid else 0, coverage_grade=grade,
                summary_reason=0 if grade == "sufficient" else 400,
                median_speed_m_s=local if grade == "sufficient" else None,
                local_valid_median_m_s=local if grade in ("partial", "sufficient") else None,
                rejections=dict(totals), vectors=vectors, pairs=records,
                elapsed_s=time.perf_counter()-started)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("session", type=Path)
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--calibration-frame", type=Path, required=True, help="Raw Y8 in the GCP reference pose")
    p.add_argument("--preferred-lag", type=int, choices=(1,2,3), default=1)
    p.add_argument("--profile", choices=PROFILES, default=PROFILE)
    p.add_argument("--pose", choices=POSE_IDS, default="bank_similarity_v1")
    p.add_argument("--preprocess", choices=PREPROCESS_IDS, default=PREPROCESS_IDS[0])
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    doc = read_json(args.session)
    Draft202012Validator(read_json(CONTRACTS / "session-v1.json")).validate(doc)
    validate_session_assets(doc, args.session.parent)
    shape = (doc["geometry"]["height"], doc["geometry"]["width"])
    def read(ref):
        return np.fromfile(args.session.parent / ref["file"], dtype=np.uint8).reshape(shape)
    entries = doc["frames"]
    result = run_clip([read(e["y8"]) for e in entries], [e["id"] for e in entries],
                      [e["timestamp_ns"] for e in entries], read(doc["roi"]["water_mask_y8"]),
                      read(doc["roi"]["static_mask_y8"]), doc["calibration"],
                      np.fromfile(args.calibration_frame, dtype=np.uint8).reshape(shape),
                      args.exe.resolve(strict=True), preferred_lag=args.preferred_lag,
                      config=PROFILES[args.profile], pose_id=args.pose, preprocess_id=args.preprocess)
    result.update(session_sha256=digest(args.session.read_bytes()), session_id=doc["session_id"],
                  segment_id=doc["segment_id"])
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, allow_nan=False, indent=2)
    print(result["coverage_grade"], result["valid_cells"], "/", result["eligible_cells"])


if __name__ == "__main__":
    main()
