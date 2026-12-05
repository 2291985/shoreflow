"""Check v1 scalar calibration and timing against the frozen diagnostics."""

import math

from legacy_adapter import ROOT, read_json
from reference_v1 import calibrate, check_timing, project


CASES = ROOT / "desktop_eval/fixtures/legacy_v0_2_0/cases"


def controls_for(case_id):
    case = read_json(CASES / f"{case_id}.json")
    config = case["request"]["payload"]["calibration"]
    w, h = config["width_m"], config["height_m"]
    inputs = list(zip(config["points"], [(0, h), (w, h), (w, 0), (0, 0)], strict=True))
    return inputs


def main():
    controls = controls_for("right")
    h, reason = calibrate(controls, 320, 240)
    assert reason == "OK"
    assert math.dist(project(h, (160, 108)), (1.28, .99)) < 1e-10
    assert abs(math.dist(project(h, (70, 150)), project(h, (170, 150))) - 1) < 1e-10
    rotated, reason = calibrate(controls[1:] + controls[:1], 320, 240)
    assert reason == "OK"
    assert math.dist(project(rotated, (160, 108)), project(h, (160, 108))) < 1e-10
    assert calibrate(controls_for("thin_calibration"), 320, 240)[1] == "CAL_DEGENERATE"
    gap_cases = {
        "dt_too_short": ["TIME_TOO_SHORT"] * 3,
        "dt_gap": ["OK", "TIME_GAP", "OK"],
    }
    for case_id, expected in gap_cases.items():
        seconds = read_json(CASES / f"{case_id}.json")["request"]["timestamps_s"]
        ns = [round(time * 1e9) for time in seconds]
        reasons = [check_timing(a, b, "test", "test")[1] for a, b in zip(ns, ns[1:])]
        assert reasons == expected
    points = [(0, 0), (40_000_000, .02), (140_000_000, .07), (200_000_000, .1)]
    for (t0, x0), (t1, x1) in zip(points, points[1:]):
        dt, reason = check_timing(t0, t1, "test", "test")
        assert reason == "OK"
        assert abs((x1 - x0) / (dt / 1e9) - .5) < 1e-12
    assert check_timing(7, 7, "test", "test") == (0, "TIME_NON_MONOTONIC")
    assert check_timing(7, 6, "test", "test") == (-1, "TIME_NON_MONOTONIC")
    assert check_timing(0, 0, "test", "other") == (0, "TIME_DOMAIN_MISMATCH")
    print("Reference calibration, independent distances, and VFR cases passed")


if __name__ == "__main__":
    main()
