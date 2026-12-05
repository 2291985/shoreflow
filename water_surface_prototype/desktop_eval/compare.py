"""Replay identical Y8 frames with Python and the C++ desktop CLI."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from jsonschema import Draft202012Validator

from check_contracts import CONTRACTS, FIXTURES, validate_session_assets
from legacy_adapter import read_json, sha256, unpack_frames
from reference_v1 import analyze_pair, inside_polygon, match_ncc


REASONS = {name: code for group in read_json(CONTRACTS / "reasons-v1.json")["groups"].values()
           for name, code in group.items()}
INPUT_SCHEMA = Draft202012Validator(read_json(CONTRACTS / "session-v1.json"))
RESULT_SCHEMA = Draft202012Validator(read_json(CONTRACTS / "result-v1.json"))
CONFIG = {
    "id": "ncc", "version": "1", "grid_step_px": 24, "window_px": 16,
    "search_radius_px": 8, "min_dt_ns": 18_000_000, "max_dt_ns": 300_000_000,
    "min_texture_std": 6.0, "min_ncc": 0.65, "min_peak_gap": 0.025,
    "max_fb_error_px": 1.5, "max_static_motion_px": 0.75, "min_coverage": 0.4,
}
FLOAT_TOLERANCE = {
    "displacement_px": 1e-3, "ncc": 1e-5, "peak_gap": 1e-5, "velocity_m_s": 1e-4,
    "median_speed_m_s": 1e-4, "position_m": 1e-8, "texture_std": 1e-8, "fb_error_px": 1e-3,
    "confidence": 1e-5, "direction_deg": .05,
}


def write_blob(folder, name, data):
    (folder / name).write_bytes(data)
    return {"file": name, "sha256": sha256(data)}


def write_fixture_session(case, folder):
    width, height = case["frames"]["width"], case["frames"]["height"]
    raw = unpack_frames(FIXTURES / "frames", case["frames"])
    request = case["request"]
    timestamps = request.get("timestamps_s", [0, 0.1])
    session = {
        "schema_version": 1, "session_id": case["id"], "segment_id": "001",
        "timing": {"source": "synthetic", "domain_id": "demo", "unit": "ns"},
        "geometry": {"width": width, "height": height},
        "frames": [
            {"id": i, "timestamp_ns": round(t * 1e9), "y8": write_blob(folder, f"{i}.y8", frame)}
            for i, (t, frame) in enumerate(zip(timestamps, raw, strict=True))
        ],
        "algorithm": {**CONFIG, "config_sha256": sha256(
            json.dumps(CONFIG, sort_keys=True, separators=(",", ":")).encode()
        )},
    }
    if case["kind"] == "window":
        session["diagnostic_window"] = {key: request[key] for key in ("x", "y", "radius")}
    else:
        payload = request["payload"]
        old_cal = payload["calibration"]
        img = old_cal["points"]
        wm, hm = old_cal["width_m"], old_cal["height_m"]
        x0, y0, x1, y1 = payload["static_region"]
        session["calibration"] = {
            "id": case["id"], "model": "planar_control_points",
            "control_points": [
                {"id": label, "image_px": pixel, "world_m": world}
                for label, pixel, world in zip(
                    ("origin", "x", "xy", "y"), img[::-1],
                    [[0, 0], [wm, 0], [wm, hm], [0, hm]], strict=True
                )
            ],
            "image_transform": {
                "lens_id": "synthetic", "crop_xywh": [0, 0, width, height],
                "rotation_deg": 0, "mirror_x": False, "preprocess_version": "legacy-gray8-v1",
            },
            "water_plane_confirmed": old_cal["water_plane_confirmed"], "check_distances": [],
        }
        # These defects change the calibration but not the intended water area.
        if case["id"] in {"thin_calibration", "shifted_corner_ids"}:
            img = read_json(FIXTURES / "cases/right.json")["request"]["payload"]["calibration"]["points"]
        session["roi"] = {
            "water_mask_y8": write_blob(folder, "water.y8", bytes(
                inside_polygon((x, y), img) for y in range(height) for x in range(width)
            )),
            "static_mask_y8": write_blob(folder, "static.y8", bytes(
                x0 <= x <= x1 and y0 <= y <= y1 for y in range(height) for x in range(width)
            )),
        }
    path = folder / "session.json"
    path.write_text(json.dumps(session), encoding="utf-8")
    return session, path


def compare_tree(expected, actual, path="$", field=""):
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or expected.keys() != actual.keys():
            raise ValueError(f"{path}: fields differ")
        for key, value in expected.items():
            compare_tree(value, actual[key], f"{path}.{key}", key)
    elif isinstance(expected, (list, tuple)):
        if not isinstance(actual, list) or len(expected) != len(actual):
            raise ValueError(f"{path}: array length differs")
        for i, (left, right) in enumerate(zip(expected, actual, strict=True)):
            compare_tree(left, right, f"{path}[{i}]", field)
    else:
        if field in {"reason", "flags"} and isinstance(expected, str):
            expected = REASONS[expected]
        if expected is not None and actual is not None and field in FLOAT_TOLERANCE:
            error = abs(expected - actual)
            if field == "direction_deg":
                error = min(error, 360 - error)
            if math.isfinite(error) and error <= FLOAT_TOLERANCE[field]:
                return
        elif isinstance(expected, bool) and type(actual) is not bool:
            raise ValueError(f"{path}: expected a boolean, got {actual!r}")
        elif expected == actual:
            return
        raise ValueError(f"{path}: expected {expected!r}, observed {actual!r}")


def native_output(exe, path, window=False):
    args = [str(exe), path.name] + (["--window"] if window else [])
    result = subprocess.run(args, cwd=path.parent, check=True, capture_output=True, text=True,
                            encoding="utf-8", timeout=120)
    return [json.loads(line) for line in result.stdout.splitlines()]


def replay_pair_session(exe, session, path):
    INPUT_SCHEMA.validate(session)
    validate_session_assets(session, path.parent)
    shape = (session["geometry"]["height"], session["geometry"]["width"])

    def image(ref):
        data = (path.parent / ref["file"]).read_bytes()
        return np.frombuffer(data, np.uint8).reshape(shape)

    entries = session["frames"]
    water = image(session["roi"]["water_mask_y8"])
    static = image(session["roi"]["static_mask_y8"])
    native = native_output(exe, path)
    if len(native) != len(entries) - 1:
        raise ValueError("C++ returned an unexpected number of pair results")
    first = image(entries[0]["y8"])
    pairs = []
    for left, right, actual in zip(entries[:-1], entries[1:], native, strict=True):
        second = image(right["y8"])
        domain = session["timing"]["domain_id"]
        expected = analyze_pair(first, second, [{**left, "domain": domain}, {**right, "domain": domain}],
                                water, static, session["calibration"], session["algorithm"])
        build_id = actual.pop("build_id")
        compare_tree(expected, actual, f"pair[{left['id']}->{right['id']}]")
        result = {
            **actual, "build_id": build_id, "schema_version": 1, "session_id": session["session_id"],
            "segment_id": session["segment_id"], "input_sha256": sha256(first.tobytes() + second.tobytes()),
            "config_sha256": session["algorithm"]["config_sha256"],
            "coordinate_convention": "plane_x_right_y_up_ccw_from_x",
        }
        RESULT_SCHEMA.validate(result)
        pairs.append(result)
        first = second
    return pairs


def assert_fixture_truth(case, pairs):
    case_id = case["id"]
    if case_id == "dt_too_short":
        assert all(p["frame_pair"]["reason"] == REASONS["TIME_TOO_SHORT"] for p in pairs)
    elif case_id == "dt_gap":
        assert [p["frame_pair"]["reason"] for p in pairs] == [0, REASONS["TIME_GAP"], 0]
    elif case_id == "thin_calibration":
        assert all(REASONS["CAL_DEGENERATE"] in p["frame_pair"]["flags"] for p in pairs)
        assert all(p["summary"]["metric_valid_cells"] == 0 for p in pairs)
    elif case["truth"] and case["truth"].get("status") == "rejected":
        assert all(p["summary"]["median_speed_m_s"] is None for p in pairs)
    elif case["truth"]:
        truth = [case["truth"]["vx_m_s"], case["truth"]["vy_m_s"]]
        for pair in pairs:
            cells = pair["cells"]
            assert pair["summary"]["metric_coverage"] >= .80
            assert all(math.dist(c["velocity_m_s"], truth) < .01 for c in cells if c["metric_valid"])
            if case_id == "zero":
                assert all(c["direction_deg"] is None for c in cells)


def verify_fixtures(exe):
    examined = 0
    index = read_json(FIXTURES / "manifest.json")
    for entry in index["cases"]:
        case_path = FIXTURES / "cases" / f'{entry["id"]}.json'
        if sha256(case_path.read_bytes()) != entry["sha256"]:
            raise ValueError(f"Unexpected case digest in {case_path.name}")
        case = read_json(case_path)
        with tempfile.TemporaryDirectory() as temporary:
            session, path = write_fixture_session(case, Path(temporary))
            if case["kind"] == "window":
                shape = (session["geometry"]["height"], session["geometry"]["width"])
                a, b = (np.frombuffer((path.parent / item["y8"]["file"]).read_bytes(), np.uint8).reshape(shape)
                        for item in session["frames"])
                request = case["request"]
                shift, reason, diagnostics = match_ncc(a, b, request["x"], request["y"], request["radius"], CONFIG)
                assert reason == "AMBIGUOUS_PEAK"
                result, = native_output(exe, path, window=True)
                compare_tree({"displacement_px": shift, "reason": reason, "diagnostics": diagnostics}, result)
                examined += 1
            else:
                pairs = replay_pair_session(exe, session, path)
                assert_fixture_truth(case, pairs)
                examined += len(pairs)
        print(f'{case["id"]}: passed', flush=True)
    examined += verify_vfr(exe)
    examined += verify_subpixel_thresholds(exe)
    print(f"{len(index['cases']) + 2} cases, {examined} pair/window comparisons passed")


def verify_vfr(exe):
    # The historical sequence translates 3 px/frame. Retain real input bytes
    # at indices 0, 1, 3, 4 and assign intervals proportional to the displacements.
    case = read_json(FIXTURES / "cases/historical_synthetic.json")
    with tempfile.TemporaryDirectory() as temporary:
        session, path = write_fixture_session(case, Path(temporary))
        frames = session["frames"]
        session["session_id"] = "known_velocity_vfr"
        session["frames"] = [
            {**frames[index], "timestamp_ns": ns}
            for index, ns in ((0, 0), (1, 60_000_000), (3, 180_000_000), (4, 240_000_000))
        ]
        path.write_text(json.dumps(session), encoding="utf-8")
        pairs = replay_pair_session(exe, session, path)
    assert [pair["frame_pair"]["dt_ns"] for pair in pairs] == [60_000_000, 120_000_000, 60_000_000]
    assert_fixture_truth({"id": "known_velocity_vfr", "truth": {"vx_m_s": .5, "vy_m_s": 0}}, pairs)
    print("known_velocity_vfr: passed", flush=True)
    return len(pairs)


def verify_subpixel_thresholds(exe):
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        rng = np.random.default_rng(14)
        a = rng.integers(16, 220, (72, 84), dtype=np.uint8)
        b = ((3 * a.astype(np.int16) + np.roll(a, 1, axis=1).astype(np.int16)) // 4).astype(np.uint8)
        x, y, radius = 40, 36, 8
        base, base_reason, diagnostics = match_ncc(a, b, x, y, radius, CONFIG)
        assert base_reason == "OK" and .05 < base[0] < .4 and abs(base[1]) < .1
        session = {
            "schema_version": 1, "geometry": {"width": 84, "height": 72},
            "frames": [{"y8": write_blob(folder, f"{i}.y8", img.tobytes())} for i, img in enumerate((a, b))],
            "diagnostic_window": {"x": x, "y": y, "radius": radius},
        }
        path = folder / "local.json"
        variants = (
            ({}, "OK"),
            ({"min_ncc": diagnostics["ncc"] - 1e-7}, "OK"),
            ({"min_ncc": diagnostics["ncc"] + 1e-7}, "POOR_MATCH"),
            ({"min_peak_gap": diagnostics["peak_gap"] - 1e-7}, "OK"),
            ({"min_peak_gap": diagnostics["peak_gap"] + 1e-7}, "AMBIGUOUS_PEAK"),
        )
        for settings, expected_reason in variants:
            config = {**CONFIG, **settings}
            session["algorithm"] = config
            path.write_text(json.dumps(session), encoding="utf-8")
            shift, reason, details = match_ncc(a, b, x, y, radius, config)
            assert reason == expected_reason
            actual, = native_output(exe, path, window=True)
            compare_tree({"displacement_px": shift, "reason": reason, "diagnostics": details}, actual)
    print("subpixel_thresholds: passed", flush=True)
    return len(variants)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--session", type=Path, help="Read a v1 session instead of the frozen suite")
    parser.add_argument("--output", type=Path, help="Write compared result objects as JSON Lines")
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    if not args.session:
        if args.output:
            parser.error("--output requires --session")
        verify_fixtures(exe)
        return
    session_path = args.session.resolve(strict=True)
    results = replay_pair_session(exe, read_json(session_path), session_path)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            for value in results:
                print(json.dumps(value, ensure_ascii=False, allow_nan=False), file=out)
    print(f"{len(results)} compared pairs passed")


if __name__ == "__main__":
    main()
