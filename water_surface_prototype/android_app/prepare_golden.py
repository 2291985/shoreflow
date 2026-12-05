"""Package two Stage 1 reference cases without touching frozen assets."""
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "desktop_eval"))
from compare import FIXTURES, INPUT_SCHEMA, read_json, write_fixture_session
from reference_v1 import analyze_pair


def package(source, name):
    folder = ROOT / "app/src/main/assets/golden" / name
    folder.mkdir(parents=True, exist_ok=True)
    case = read_json(FIXTURES / "cases" / f"{source}.json")
    session, path = write_fixture_session(case, folder)
    if source == "historical_synthetic":
        frames = session["frames"]
        session["session_id"] = name
        session["frames"] = [
            {**frames[index], "timestamp_ns": ns}
            for index, ns in ((0, 0), (1, 60_000_000), (3, 180_000_000), (4, 240_000_000))
        ]
        for entry in frames:
            if all(entry["id"] != item["id"] for item in session["frames"]):
                (folder / entry["y8"]["file"]).unlink()
    INPUT_SCHEMA.validate(session)
    path.write_text(json.dumps(session, indent=2) + "\n", encoding="utf-8")
    shape = (session["geometry"]["height"], session["geometry"]["width"])

    def image(ref):
        return np.frombuffer((folder / ref["file"]).read_bytes(), np.uint8).reshape(shape)

    water = image(session["roi"]["water_mask_y8"])
    static = image(session["roi"]["static_mask_y8"])
    domain = session["timing"]["domain_id"]
    expected = []
    for left, right in zip(session["frames"], session["frames"][1:]):
        expected.append(analyze_pair(
            image(left["y8"]), image(right["y8"]), [{**left, "domain": domain}, {**right, "domain": domain}],
            water, static, session["calibration"], session["algorithm"],
        ))
    (folder / "expected.json").write_text(json.dumps(expected, allow_nan=False) + "\n", encoding="utf-8")
    print(f"{name}: {len(expected)} reference pairs")


if __name__ == "__main__":
    package("right", "right")
    package("historical_synthetic", "known_velocity_vfr")
