"""Freeze and verify legacy measurements with explicit backend selection."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import platform
import tempfile

from legacy_adapter import (
    ROOT, batch_parts, comparable_batch, flowcore, pack_frames, read_json,
    run_legacy, sha256, unpack_frames,
)
from demo import make_demo


DEFAULT = Path(__file__).resolve().parent / "fixtures" / "legacy_v0_2_0"
BACKENDS = ("python", "opencv")
HISTORY = "2d9073911cff4b4299a6b38abccb8e5b"


def source_hashes():
    return {
        name: sha256((ROOT / name).read_bytes())
        for name in ("flowcore.py", "demo.py")
    }


def batch_case(case_id, payload, provenance, truth, defect=None):
    frames, request = batch_parts(payload)
    request.update(width=payload["width"], height=payload["height"])
    return {
        "id": case_id, "kind": "batch", "provenance": provenance,
        "truth": truth, "defect": defect, "request": request,
    }, frames


def demo_case(case_id, **kwargs):
    payload = make_demo(count=4, **kwargs)
    fixed_motion = not (kwargs.get("flat") or kwargs.get("camera_dx") or abs(kwargs.get("dx", 0)) >= 8)
    truth = (
        {"status": "exploratory", **payload["ground_truth"]}
        if fixed_motion else {"status": "rejected"}
    )
    return batch_case(case_id, payload, "demo.make_demo", truth)


def periodic_cases():
    # Keep the exact diagnostic pattern. Replay only consumes the frozen bytes.
    np = flowcore._np
    rng = np.random.default_rng(127)
    horizontal = np.tile(rng.integers(16, 230, (80, 7), dtype=np.uint8), (1, 12))
    for axis, first, x, y, roll_axis in (
        ("horizontal", horizontal, 28, 36, 1),
        ("vertical", horizontal.T.copy(), 36, 28, 0),
    ):
        height, width = first.shape
        yield {
            "id": f"periodic_peak_{axis}", "kind": "window",
            "provenance": "Seed 127, period 7 px, translation 2 px, diagnostic local window",
            "truth": {"dx_px": 2 if roll_axis == 1 else 0, "dy_px": 2 if roll_axis == 0 else 0},
            "defect": {
                "id": "same_axis_competitor_omitted",
                "corrected_expectation": "Reject the local match as AMBIGUOUS_PEAK",
            },
            "request": {"width": width, "height": height, "x": x, "y": y, "radius": 8},
        }, (first.tobytes(), np.roll(first, 2, axis=roll_axis).tobytes())


def cases():
    for case_id, kwargs in (
        ("right", {"dx": 3}), ("left", {"dx": -2}), ("diagonal", {"dx": 2, "dy": 2}),
        ("zero", {"dx": 0}), ("flat", {"flat": True}),
        ("camera_motion", {"camera_dx": 2}), ("search_range", {"dx": 13}),
    ):
        yield demo_case(case_id, **kwargs)

    normal = make_demo(count=4)
    for case_id, timestamps, corrected in (
        ("dt_too_short", [0, 1e-6, 2e-6, 3e-6], "Reject all three pairs as below the configured minimum dt"),
        ("dt_gap", [0, .1, 10.1, 10.2], "Reject the 10 s pair as TIME_GAP and start a new segment"),
    ):
        payload = copy.deepcopy(normal)
        for frame, time in zip(payload["frames"], timestamps, strict=True):
            frame["t"] = time
        payload.pop("ground_truth")
        yield batch_case(case_id, payload, "demo.make_demo with deliberately corrupted timestamps",
                         None, {"id": "unbounded_dt", "corrected_expectation": corrected})

    for case_id, points, corrected in (
        ("thin_calibration", [[32, 48], [32.00001, 48], [287, 207], [32, 207]],
         "Reject the poorly conditioned geometry as CAL_DEGENERATE"),
        ("shifted_corner_ids", normal["calibration"]["points"][1:] + normal["calibration"]["points"][:1],
         "Use explicit world point IDs and check the intended axis against a known direction"),
    ):
        payload = copy.deepcopy(normal)
        payload["calibration"]["points"] = points
        payload.pop("ground_truth")
        yield batch_case(case_id, payload, "demo.make_demo with deliberately changed calibration",
                         None, {"id": case_id, "corrected_expectation": corrected})
    yield from periodic_cases()

    folder = ROOT / "data" / HISTORY
    payload = read_json(folder / "session.json")
    result = read_json(folder / "result.json")
    case, frames = batch_case(
        "historical_synthetic", payload, f"data/{HISTORY}", payload.get("ground_truth")
    )
    case["history"] = {
        "recorded_backend": result["engine_backend"],
        "input_file_sha256": sha256((folder / "session.json").read_bytes()),
        "result_file_sha256": sha256((folder / "result.json").read_bytes()),
    }
    yield case, frames


def first_difference(expected, actual, path="$"):
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(expected.keys() | actual.keys()):
            if key not in expected or key not in actual:
                return f"{path}.{key}: missing key on one side"
            difference = first_difference(expected[key], actual[key], f"{path}.{key}")
            if difference:
                return difference
        return None
    if isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)):
        if len(expected) != len(actual):
            return f"{path}: length {len(expected)} != {len(actual)}"
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            difference = first_difference(left, right, f"{path}[{index}]")
            if difference:
                return difference
        return None
    if type(expected) is not type(actual) or expected != actual:
        return f"{path}: {expected!r} != {actual!r}"
    return None


def require_same(expected, actual, description):
    difference = first_difference(expected, actual)
    if difference:
        raise ValueError(f"{description}: {difference}")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")


def freeze(destination):
    if flowcore.VERSION != "0.2.0" or flowcore.BACKEND != "opencv":
        raise RuntimeError("Freezing requires v0.2.0 with both legacy backends")
    if destination.exists():
        raise FileExistsError(f"Existing fixture directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        folder = Path(scratch) / "freeze"
        folder.mkdir()
        (folder / "frames").mkdir()
        (folder / "cases").mkdir()
        index = {
            "fixture_version": 1, "algorithm_version": flowcore.VERSION,
            "sources": source_hashes(), "python": platform.python_version(),
            "opencv": flowcore._cv2.__version__, "numpy": flowcore._np.__version__,
            "cases": [],
        }
        for case, frames in cases():
            request = case["request"]
            asset = pack_frames(folder / "frames", frames, request["width"], request["height"])
            case["frames"] = asset
            case["expected"] = {
                backend: run_legacy(case["kind"], request, frames, backend)
                for backend in BACKENDS
            }
            if "history" in case:
                backend = case["history"]["recorded_backend"]
                original = read_json(ROOT / case["provenance"] / "result.json")
                require_same(comparable_batch(original), case["expected"][backend], case["id"])
            path = folder / "cases" / f'{case["id"]}.json'
            write_json(path, case)
            index["cases"].append({"id": case["id"], "sha256": sha256(path.read_bytes())})
        write_json(folder / "manifest.json", index)
        folder.rename(destination)


def verify(folder, backends):
    index = read_json(folder / "manifest.json")
    require_same(index["algorithm_version"], flowcore.VERSION, "Algorithm version")
    require_same(index["sources"], source_hashes(), "Legacy source hashes")
    if "opencv" in backends:
        if flowcore._cv2 is None or flowcore._np is None:
            raise RuntimeError("OpenCV verification requires cv2 and NumPy")
        require_same(index["opencv"], flowcore._cv2.__version__, "OpenCV version")
        require_same(index["numpy"], flowcore._np.__version__, "NumPy version")
    for entry in index["cases"]:
        path = folder / "cases" / f'{entry["id"]}.json'
        require_same(entry["sha256"], sha256(path.read_bytes()), f'{entry["id"]} file hash')
        case = read_json(path)
        frames = unpack_frames(folder / "frames", case["frames"])
        for backend in backends:
            expected = case["expected"][backend]
            if case["kind"] == "batch":
                require_same(expected["input_sha256"], case["frames"]["sha256"], "Legacy input hash")
            actual = run_legacy(case["kind"], case["request"], frames, backend)
            require_same(expected, actual, f'{case["id"]} ({backend})')
        print(f'{case["id"]}: {", ".join(backends)} passed', flush=True)
    print(f'{len(index["cases"])} cases, {len(index["cases"]) * len(backends)} replays passed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify"))
    parser.add_argument("--dir", type=Path, default=DEFAULT)
    parser.add_argument("--backend", choices=BACKENDS, help="Verify only this backend")
    args = parser.parse_args()
    try:
        if args.action == "freeze":
            if args.backend:
                parser.error("freeze captures both backends")
            freeze(args.dir.resolve())
        else:
            verify(args.dir.resolve(), (args.backend,) if args.backend else BACKENDS)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
