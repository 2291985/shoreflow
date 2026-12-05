"""Check the shared replay contract against fixed legacy input and mixed output."""

import copy
import hashlib
import json
from pathlib import Path
import re
import tempfile

from jsonschema import Draft202012Validator

from legacy_adapter import ROOT, read_json, sha256, unpack_frames


CONTRACTS = ROOT / "desktop_eval" / "contracts"
FIXTURES = ROOT / "desktop_eval" / "fixtures" / "legacy_v0_2_0"


def validate_session_assets(session, folder):
    width = session["geometry"]["width"]
    height = session["geometry"]["height"]
    expected_size = width * height
    references = [(frame["y8"], False) for frame in session["frames"]]
    references.extend((reference, True) for reference in session["roi"].values())
    for reference, is_mask in references:
        path = (folder / reference["file"]).resolve()
        if not path.is_relative_to(folder.resolve()):
            raise ValueError("Frame or mask path leaves the session")
        payload = path.read_bytes()
        if len(payload) != expected_size:
            raise ValueError(f"Incorrect image byte count for {reference['file']}")
        if sha256(payload) != reference["sha256"]:
            raise ValueError(f"Incorrect image SHA-256 for {reference['file']}")
        if is_mask and any(value not in (0, 1) for value in payload):
            raise ValueError(f"Incorrect mask value in {reference['file']}")
    frame_ids = [item["id"] for item in session["frames"]]
    if len(frame_ids) != len(set(frame_ids)):
        raise ValueError("Duplicate frame ID")
    algorithm = dict(session["algorithm"])
    digest = algorithm.pop("config_sha256")
    config_data = json.dumps(algorithm, sort_keys=True, separators=(",", ":")).encode()
    if sha256(config_data) != digest:
        raise ValueError("Incorrect algorithm config SHA-256")
    if algorithm["max_dt_ns"] < algorithm["min_dt_ns"] or algorithm["window_px"] % 2:
        raise ValueError("Invalid timing or window configuration")


def check_contracts():
    schemas = {name: read_json(CONTRACTS / f"{name}-v1.json") for name in ("session", "result")}
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
    validators = {name: Draft202012Validator(schema) for name, schema in schemas.items()}
    reason_groups = read_json(CONTRACTS / "reasons-v1.json")["groups"]
    reasons = {name: number for group in reason_groups.values() for name, number in group.items()}
    assert len(set(reasons.values())) == len(reasons)
    header = (ROOT / "core_cpp/include/flow/reason.hpp").read_text(encoding="utf-8")
    cpp = {name: int(number) for name, number in re.findall(r"^\s*([A-Z_]+) = (\d+),", header, re.M)}
    assert reasons == cpp

    case = read_json(FIXTURES / "cases/zero.json")
    frames = unpack_frames(FIXTURES / "frames", case["frames"])
    width = case["frames"]["width"]
    height = case["frames"]["height"]
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)

        def add_blob(name, data):
            (folder / name).write_bytes(data)
            return {"file": name, "sha256": sha256(data)}

        timing = case["request"]["timestamps_s"]
        algorithm = {
            "id": "ncc", "version": "1", "grid_step_px": 24, "window_px": 16,
            "search_radius_px": 8, "min_dt_ns": 18_000_000, "max_dt_ns": 300_000_000,
            "min_texture_std": 6.0, "min_ncc": 0.65, "min_peak_gap": 0.025,
            "max_fb_error_px": 1.5, "max_static_motion_px": 0.75, "min_coverage": 0.4,
        }
        config_data = json.dumps(algorithm, sort_keys=True, separators=(",", ":")).encode()
        algorithm["config_sha256"] = sha256(config_data)
        session = {
            "schema_version": 1, "session_id": "zero", "segment_id": "000",
            "timing": {"source": "synthetic", "domain_id": "demo", "unit": "ns"},
            "geometry": {"width": width, "height": height},
            "frames": [
                {"id": i, "timestamp_ns": round(t * 1_000_000_000), "y8": add_blob(f"{i}.y8", gray)}
                for i, (t, gray) in enumerate(zip(timing, frames, strict=True))
            ],
            "calibration": {
                "id": "fixed-demo", "model": "planar_control_points",
                "control_points": [
                    {"id": name, "image_px": pixel, "world_m": world}
                    for name, pixel, world in zip(
                        ("origin", "x", "xy", "y"),
                        [[32, 207], [287, 207], [287, 48], [32, 48]],
                        [[0, 0], [2.55, 0], [2.55, 1.59], [0, 1.59]], strict=True
                    )
                ],
                "image_transform": {
                    "lens_id": "synthetic", "crop_xywh": [0, 0, width, height],
                    "rotation_deg": 0, "mirror_x": False, "preprocess_version": "synthetic-1",
                },
                "water_plane_confirmed": True, "check_distances": [],
            },
            "roi": {
                "water_mask_y8": add_blob("water.y8", bytes(
                    32 <= x < 288 and 48 <= y < 208 for y in range(height) for x in range(width)
                )),
                "static_mask_y8": add_blob("static.y8", bytes(
                    8 <= x <= 120 and 8 <= y <= 34 for y in range(height) for x in range(width)
                )),
            },
            "algorithm": algorithm,
        }
        validators["session"].validate(session)
        validate_session_assets(session, folder)
        invalid = copy.deepcopy(session)
        invalid["schema_version"] = 9
        assert not validators["session"].is_valid(invalid)
        invalid = copy.deepcopy(session)
        del invalid["timing"]["source"]
        assert not validators["session"].is_valid(invalid)
        invalid = copy.deepcopy(session)
        invalid["geometry"]["width"] += 1
        try:
            validate_session_assets(invalid, folder)
        except ValueError as error:
            assert str(error) == "Incorrect image byte count for 0.y8"
        else:
            raise AssertionError("Dimension mismatch was accepted")

    zero = {
        "row": 0, "column": 0, "position_px": [48, 72], "eligible": True,
        "pixel_valid": True, "metric_valid": True, "displacement_px": [0, 0],
        "position_m": [0.16, 1.35], "velocity_m_s": [0, 0], "direction_deg": None,
        "confidence": 1, "diagnostics": {
            "texture_std": 40, "ncc": 1, "peak_gap": 0.4, "fb_error_px": 0, "temporal_support": 1,
        },
        "reason": reasons["OK"], "flags": [],
    }
    weak = {
        **zero, "column": 1, "position_px": [72, 72], "position_m": [0.40, 1.35],
        "pixel_valid": False, "metric_valid": False, "displacement_px": None,
        "velocity_m_s": None, "confidence": None,
        "diagnostics": {"texture_std": 0, "ncc": None, "peak_gap": None,
                        "fb_error_px": None, "temporal_support": 0},
        "reason": reasons["LOW_TEXTURE"],
    }
    result = {
        "schema_version": 1, "session_id": "zero", "segment_id": "000",
        "input_sha256": hashlib.sha256(frames[0] + frames[1]).hexdigest(),
        "config_sha256": algorithm["config_sha256"], "build_id": "contract-example",
        "coordinate_convention": "plane_x_right_y_up_ccw_from_x",
        "frame_pair": {"from_id": 0, "to_id": 1, "dt_ns": 100_000_000, "reason": 0, "flags": []},
        "cells": [zero, weak],
        "summary": {
            "eligible_cells": 2, "pixel_valid_cells": 1, "metric_valid_cells": 1,
            "pixel_coverage": 0.5, "metric_coverage": 0.5,
            "median_speed_m_s": None, "reason": reasons["INSUFFICIENT_COVERAGE"],
        },
    }
    round_trip = json.loads(json.dumps(result))
    validators["result"].validate(round_trip)
    assert round_trip == result
    invalid = copy.deepcopy(result)
    invalid["cells"][0]["metric_valid"] = False
    assert not validators["result"].is_valid(invalid)
    print("Contract schemas, reason registry, session asset checks and mixed result round trip passed")


if __name__ == "__main__":
    check_contracts()
