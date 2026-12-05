"""Digital twin verifier & live USB-CDC serial monitor for frame-v1.

Usage:
  python verify_frame_v1.py --self-test
  python verify_frame_v1.py --port COM5
"""

import argparse
import random
import struct
import sys
import time

SYNC_WORD = 0x55AA
PROTOCOL_VER = 0x01
HEADER_FMT = "<HBBHIIIQH"  # 28 bytes
HEADER_SIZE = struct.calcsize(HEADER_FMT)
assert HEADER_SIZE == 28

MSG_HELLO = 0x01
MSG_SYNC_REQ = 0x02
MSG_SYNC_RESP = 0x03
MSG_IMU_SAMPLE = 0x04
MSG_RANGE_SAMPLE = 0x05
MSG_CONTROL_EVENT = 0x06


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(msg_type: int, device_id: int, boot_id: int, seq: int, tick_us: int, flags: int, payload: bytes) -> bytes:
    hdr = struct.pack(HEADER_FMT, SYNC_WORD, PROTOCOL_VER, msg_type, len(payload), device_id, boot_id, seq, tick_us, flags)
    crc = crc16_ccitt_false(hdr[2:] + payload)
    return hdr + payload + struct.pack("<H", crc)


class FrameParser:
    def __init__(self):
        self.buf = bytearray()
        self.crc_errors = 0
        self.frames_ok = 0

    def feed(self, chunk: bytes):
        self.buf.extend(chunk)
        out = []
        while len(self.buf) >= 2:
            if not (self.buf[0] == 0xAA and self.buf[1] == 0x55):
                del self.buf[0]
                continue
            if len(self.buf) < HEADER_SIZE + 2:
                break
            sync, ver, mtype, plen, dev_id, boot_id, seq, tick_us, flags = struct.unpack_from(HEADER_FMT, self.buf, 0)
            if ver != PROTOCOL_VER or plen > 256:
                del self.buf[0]
                continue
            total = HEADER_SIZE + plen + 2
            if len(self.buf) < total:
                break
            rx_crc = struct.unpack_from("<H", self.buf, total - 2)[0]
            calc_crc = crc16_ccitt_false(bytes(self.buf[2 : total - 2]))
            if rx_crc != calc_crc:
                self.crc_errors += 1
                del self.buf[0]
                continue
            payload = bytes(self.buf[HEADER_SIZE : total - 2])
            del self.buf[:total]
            self.frames_ok += 1
            out.append({
                "type": mtype,
                "device_id": dev_id,
                "boot_id": boot_id,
                "seq": seq,
                "tick_us": tick_us,
                "flags": flags,
                "payload": payload,
            })
        return out


def run_self_test():
    # 1. Standard CRC-16/CCITT-FALSE vector
    vec = crc16_ccitt_false(b"123456789")
    assert vec == 0x29B1, f"CRC mismatch: {hex(vec)}"
    print(f"[PASS] CRC-16/CCITT-FALSE('123456789') == 0x{vec:04X}")

    # 2. All 6 message types round-trip
    f_hello = encode_frame(MSG_HELLO, 0x12345678, 1, 0, 1000, 0x13, struct.pack("<II3BBHH", 0x00020100, 0x07, 0, 1, 2, 0, 500, 0))
    f_req   = encode_frame(MSG_SYNC_REQ, 0, 0, 1, 2000, 0, struct.pack("<I", 42))
    f_resp  = encode_frame(MSG_SYNC_RESP, 0x12345678, 1, 2, 3000, 0x13, struct.pack("<IQQ", 42, 2900, 3000))
    f_imu   = encode_frame(MSG_IMU_SAMPLE, 0x12345678, 1, 3, 10000, 0x11, struct.pack("<iiiiii hh".replace(" ", ""), 100, -200, 50, 0, 58800, 78500, 3690, 20))
    f_rng   = encode_frame(MSG_RANGE_SAMPLE, 0x12345678, 1, 4, 50000, 0x13, struct.pack("<HHh", 3420, 1850, 2450))
    f_evt   = encode_frame(MSG_CONTROL_EVENT, 0x12345678, 1, 5, 60000, 0x11, struct.pack("<BBBBh", 1, 1, 1, 0, 3690))

    stream = b"\x00\xFF\xAA" + f_hello + f_req + f_resp + b"\xAA\x55\x01\x04\x02\x00" + f_imu + f_rng + f_evt
    # Corrupt one frame to verify rejection + recovery
    bad_rng = bytearray(f_rng)
    bad_rng[-1] ^= 0xFF
    stream += bytes(bad_rng) + f_evt

    parser = FrameParser()
    parsed = []
    # Feed in random 1..13 byte chunks (sticky + half-frame stress test)
    rng = random.Random(20261203)
    idx = 0
    while idx < len(stream):
        step = rng.randint(1, 13)
        parsed.extend(parser.feed(stream[idx : idx + step]))
        idx += step

    assert len(parsed) == 7, f"Expected 7 valid frames, got {len(parsed)}"
    assert parser.crc_errors >= 1, "Expected corrupted frame to trigger CRC error counter"
    print(f"[PASS] Chunked sticky/half-frame/bad-CRC recovery: {len(parsed)} valid frames, {parser.crc_errors} rejected")

    # 3. Clock synchronization drift simulation (h = a*m + b, verify P95 < 1/4 of 33.3ms frame interval = 8.33ms)
    true_a = 1.0 + 85e-6  # +85 ppm MCU clock drift
    true_b = 1_500_000_000.0
    xs, ys = [], []
    for k in range(30):
        m_mid = 1_000_000.0 + k * 200_000.0  # us
        rtt_net = rng.uniform(300.0, 1600.0) # us
        asym = rng.uniform(-250.0, 250.0)
        h_mid = true_a * (m_mid * 1000.0) + true_b + asym * 1000.0
        xs.append(m_mid * 1000.0)
        ys.append(h_mid)
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    est_a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    est_b = my - est_a * mx
    errs_ms = sorted(abs((est_a * x + est_b) - (true_a * x + true_b)) / 1e6 for x in xs)
    p95_ms = errs_ms[int(0.95 * len(errs_ms))]
    assert p95_ms < 8.33, f"Clock sync P95 too high: {p95_ms:.3f} ms"
    print(f"[PASS] Clock-sync linear fit (+85ppm drift): P95 residual = {p95_ms:.4f} ms (< 8.33 ms threshold)")


def run_live_port(port: str):
    try:
        import serial
    except ImportError:
        print("Missing pyserial. Install with: pip install pyserial", file=sys.stderr)
        return 1

    parser = FrameParser()
    ser = serial.Serial(port, 115200, timeout=0.05)
    print(f"Connected to {port}. Sending SYNC_REQ every 1s; press Ctrl+C to stop.")
    last_sync = 0.0
    tx_id = 1
    pending = {}
    try:
        while True:
            now = time.monotonic()
            if now - last_sync >= 1.0:
                last_sync = now
                h1 = time.monotonic_ns()
                pending[tx_id] = h1
                ser.write(encode_frame(MSG_SYNC_REQ, 0, 0, tx_id, 0, 0, struct.pack("<I", tx_id)))
                tx_id += 1
            data = ser.read(512)
            if not data:
                continue
            for f in parser.feed(data):
                t = f["type"]
                p = f["payload"]
                if t == MSG_HELLO and len(p) == 16:
                    fw, caps = struct.unpack_from("<II", p, 0)
                    print(f"[HELLO] fw=0x{fw:08X} caps=0x{caps:X} seq={f['seq']}")
                elif t == MSG_SYNC_RESP and len(p) == 20:
                    h4 = time.monotonic_ns()
                    rid, m2, m3 = struct.unpack("<IQQ", p)
                    h1 = pending.pop(rid, h4)
                    rtt_ms = ((h4 - h1) / 1e6) - ((m3 - m2) / 1e3)
                    print(f"[SYNC] tx={rid} net_RTT={rtt_ms:.3f} ms")
                elif t == MSG_IMU_SAMPLE and len(p) == 28 and (f["seq"] % 25 == 0):
                    pitch, roll = struct.unpack_from("<hh", p, 24)
                    print(f"[IMU] pitch={pitch/100.0:.2f} deg, roll={roll/100.0:.2f} deg, steady={bool(f['flags'] & 0x10)}")
                elif t == MSG_RANGE_SAMPLE and len(p) == 6 and (f["seq"] % 10 == 0):
                    dist, strength, temp = struct.unpack("<HHh", p)
                    print(f"[RANGE] dist={dist} mm, strength={strength}, temp={temp/100.0:.1f} C")
                elif t == MSG_CONTROL_EVENT and len(p) == 6:
                    code, src, steady, _, pitch = struct.unpack("<BBBBh", p)
                    print(f"[EVENT] code={code} src={src} steady={steady} pitch={pitch/100.0:.2f} deg")
    except KeyboardInterrupt:
        print(f"\nStopped. Valid frames={parser.frames_ok}, CRC errors={parser.crc_errors}")
    finally:
        ser.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--port", type=str, default="")
    args = ap.parse_args()
    if args.self_test:
        run_self_test()
        return 0
    if args.port:
        return run_live_port(args.port)
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
