"""Read-only adapter for replaying v0.2.0 experiments."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flowcore


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def batch_parts(payload):
    frames = tuple(
        base64.b64decode(frame["gray_b64"], validate=True)
        for frame in payload["frames"]
    )
    metadata = {key: value for key, value in payload.items() if key != "frames"}
    times = [frame["t"] for frame in payload["frames"]]
    return frames, {"payload": metadata, "timestamps_s": times}


def pack_frames(folder, frames, width, height):
    if any(len(frame) != width * height for frame in frames):
        raise ValueError("Frame dimensions do not match the byte count")
    data = b"".join(frames)
    digest = sha256(data)
    path = folder / f"{digest}.y8.gz"
    if not path.exists():
        path.write_bytes(gzip.compress(data, mtime=0))
    return {
        "format": "gray8_tight",
        "width": width,
        "height": height,
        "count": len(frames),
        "sha256": digest,
        "frame_sha256": [sha256(frame) for frame in frames],
    }


def unpack_frames(folder, entry):
    digest = entry["sha256"]
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError("Invalid frame asset digest")
    size = entry["width"] * entry["height"]
    data = gzip.decompress((folder / f"{digest}.y8.gz").read_bytes())
    if (
        entry["format"] != "gray8_tight"
        or size <= 0
        or entry["count"] <= 0
        or len(data) != size * entry["count"]
        or sha256(data) != digest
    ):
        raise ValueError(f"Invalid frame asset {digest}")
    frames = tuple(data[i:i + size] for i in range(0, len(data), size))
    if [sha256(frame) for frame in frames] != entry["frame_sha256"]:
        raise ValueError(f"Incorrect individual frame hashes for {digest}")
    return frames


def run_legacy(kind, request, frames, backend):
    if backend not in {"python", "opencv"}:
        raise ValueError(f"Unknown legacy backend {backend}")
    if backend == "opencv" and (flowcore._cv2 is None or flowcore._np is None):
        raise RuntimeError("OpenCV replay requires cv2 and NumPy")
    width = request["width"]
    height = request["height"]
    previous = flowcore.BACKEND
    flowcore.BACKEND = backend
    try:
        if kind == "batch":
            payload = dict(request["payload"])
            if (payload["width"], payload["height"]) != (width, height):
                raise ValueError("Declared batch dimensions do not match frame asset")
            payload["frames"] = [
                {"t": time, "gray_b64": base64.b64encode(gray).decode("ascii")}
                for time, gray in zip(request["timestamps_s"], frames, strict=True)
            ]
            return comparable_batch(flowcore.analyze(payload))
        if kind != "window":
            raise ValueError(f"Unknown legacy replay kind {kind}")
        if backend == "opencv":
            frames = tuple(
                flowcore._np.frombuffer(gray, dtype=flowcore._np.uint8).reshape(height, width)
                for gray in frames
            )
        first, second = frames
        match, reason = flowcore.match(
            first, second, width, height, request["x"], request["y"], request["radius"]
        )
        return {"match": match, "reason": reason}
    finally:
        flowcore.BACKEND = previous


def comparable_batch(result):
    return {
        **{key: value for key, value in result.items() if key not in {"session_id", "summary"}},
        "summary": {
            key: value for key, value in result["summary"].items() if key != "elapsed_s"
        },
    }
