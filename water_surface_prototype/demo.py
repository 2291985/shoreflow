"""Deterministic synthetic translation, explicitly not real river footage."""
import base64
import random


def make_demo(dx=3, dy=0, flat=False, count=12, camera_dx=0):
    w, h = 320, 240
    rng = random.Random(20261125)
    background = bytes(rng.randrange(20,180) for _ in range(w*h))
    texture = bytes(rng.randrange(25,225) for _ in range(w*h))
    frames = []
    for k in range(count):
        frame = bytearray(background)
        for y in range(48,208):
            for x in range(32,288):
                value = 110 if flat else texture[((y-k*dy) % h)*w+(x-k*dx) % w]
                frame[y*w+x] = value
        if camera_dx:
            frame = bytearray(frame[y*w+(x-k*camera_dx) % w] for y in range(h) for x in range(w))
        frames.append({'t': round(k*0.1,6), 'gray_b64': base64.b64encode(frame).decode('ascii')})
    return {'schema_version': 1, 'source_kind': 'synthetic', 'timing_source': 'synthetic_ground_truth',
            'fixed_camera_confirmed': True, 'width': w, 'height': h, 'frames': frames,
            'calibration': {'points': [[32,48],[287,48],[287,207],[32,207]],
                            'width_m': 2.55, 'height_m': 1.59, 'water_plane_confirmed': True},
            'static_region': [8,8,120,34],
            'label': '合成纹理平移 · 非河流实测',
            'ground_truth': {'vx_m_s': dx*0.1, 'vy_m_s': -dy*0.1}}
