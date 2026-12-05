"""Small local image-velocimetry baseline. Not a certified instrument.

The correlation core runs on OpenCV when NumPy and OpenCV are importable and
falls back to the original dependency-free pure-Python implementation
otherwise. Both backends share the same thresholds, rejection reasons and
result schema; results record which backend produced them.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import statistics
import time
from collections import Counter

try:  # Optional acceleration; the stdlib path stays usable without them.
    import cv2 as _cv2
    import numpy as _np
except ImportError:  # pragma: no cover - depends on the machine
    _cv2 = None
    _np = None

BACKEND = 'opencv' if (_np is not None and _cv2 is not None) else 'python'
VERSION = '0.2.0'
THRESHOLDS = {'min_std': 6.0, 'min_ncc': 0.65, 'min_peak_gap': 0.025,
              'max_fb_error_px': 1.5, 'max_static_motion_px': 0.75,
              'min_pair_fraction': 0.5, 'min_coverage': 0.4}


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def solve(a, b):
    rows = [list(map(float, r)) + [float(v)] for r, v in zip(a, b)]
    n = len(b)
    for col in range(n):
        pivot = max(range(col, n), key=lambda j: abs(rows[j][col]))
        if abs(rows[pivot][col]) < 1e-10:
            raise ValueError('标定点退化，无法建立平面变换。')
        rows[col], rows[pivot] = rows[pivot], rows[col]
        scale = rows[col][col]
        rows[col] = [v / scale for v in rows[col]]
        for row in range(n):
            if row == col:
                continue
            factor = rows[row][col]
            rows[row] = [u - factor * v for u, v in zip(rows[row], rows[col])]
    return [r[-1] for r in rows]


def polygon_area(points):
    return abs(sum(points[i][0] * points[(i+1) % 4][1] -
                   points[(i+1) % 4][0] * points[i][1] for i in range(4))) / 2


def inside(x, y, points):
    signs = []
    for a, b in zip(points, points[1:] + points[:1]):
        signs.append((b[0]-a[0])*(y-a[1]) - (b[1]-a[1])*(x-a[0]))
    return min(signs) >= -1e-6 or max(signs) <= 1e-6


def polygons_overlap(a, b):
    # Separating-axis test for two convex polygons, including edge intersections.
    for poly in (a,b):
        for p,q in zip(poly,poly[1:]+poly[:1]):
            nx,ny=-(q[1]-p[1]),q[0]-p[0]
            va=[x*nx+y*ny for x,y in a]
            vb=[x*nx+y*ny for x,y in b]
            if max(va)<min(vb) or max(vb)<min(va):
                return False
    return True


def homography(points, width_m, height_m):
    cross = []
    for i in range(4):
        a, b, c = points[i], points[(i+1) % 4], points[(i+2) % 4]
        cross.append((b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0]))
    if min(cross) <= 1e-8 or polygon_area(points) < 256:
        raise ValueError('四点须依次为左上、右上、右下、左下，并形成足够大的凸四边形。')
    target = [(0, height_m), (width_m, height_m), (width_m, 0), (0, 0)]
    a, b = [], []
    for (x, y), (u, v) in zip(points, target):
        a.extend([[x, y, 1, 0, 0, 0, -u*x, -u*y], [0, 0, 0, x, y, 1, -v*x, -v*y]])
        b.extend([u, v])
    h = solve(a, b) + [1.0]
    return h


def project(h, x, y):
    d = h[6]*x+h[7]*y+h[8]
    if abs(d) < 1e-10:
        raise ValueError('变换存在奇点，请重新标定。')
    return ((h[0]*x+h[1]*y+h[2])/d, (h[3]*x+h[4]*y+h[5])/d)


def patch(frame, width, x, y, half=8, step=2):
    return [frame[row*width+col] for row in range(y-half, y+half, step)
            for col in range(x-half, x+half, step)]


def centered(values):
    avg = sum(values) / len(values)
    out = [v-avg for v in values]
    ss = sum(v*v for v in out)
    return out, ss, math.sqrt(ss / len(values))


def correlate(template, ss, other):
    mean = sum(other) / len(other)
    denom = sum(v*v for v in other)-len(other)*mean*mean
    if denom < 1e-8 or ss < 1e-8:
        return -1.0
    return sum(a*b for a, b in zip(template, other)) / math.sqrt(ss*denom)


def match(a, b, width, height, x, y, radius=8):
    """Return the local displacement at (x, y) from frame a to frame b.

    Frames are byte buffers for the pure-Python backend and uint8 arrays for
    the OpenCV backend; analyze() converts them once per job.
    """
    if BACKEND == 'opencv' and isinstance(a, _np.ndarray):
        return _match_cv(a, b, x, y, radius)
    return _match_python(a, b, width, height, x, y, radius)


def _match_cv(a, b, x, y, radius):
    """Normalized cross-correlation over the full search window via OpenCV.

    This evaluates every integer shift in [-radius, radius] using the same
    NCC definition as _match_python, so thresholds and reason labels carry
    over unchanged. It is exact where the pure-Python coarse pass samples the
    template every second pixel and refines only around three peaks.
    """
    half = 8
    h, w = a.shape
    if min(x-half-radius, y-half-radius, w-x-half-radius, h-y-half-radius) < 0:
        return None, 'edge'
    template = _np.ascontiguousarray(a[y-half:y+half, x-half:x+half])
    sd = float(template.std())
    if sd < THRESHOLDS['min_std']:
        return None, 'low_texture'
    window = b[y-half-radius:y+half+radius, x-half-radius:x+half+radius]
    scores = _cv2.matchTemplate(window, template, _cv2.TM_CCOEFF_NORMED)
    scores = _np.nan_to_num(scores, nan=-1.0, posinf=1.0, neginf=-1.0)
    win_h, win_w = scores.shape
    iy, ix = _np.unravel_index(int(_np.argmax(scores)), scores.shape)
    score = float(scores[iy, ix])
    cols = _np.abs(_np.arange(win_w) - ix) > 1
    rows = _np.abs(_np.arange(win_h) - iy) > 1
    competitors = scores[_np.ix_(rows, cols)]
    second = float(competitors.max()) if competitors.size else -1.0
    gap = score - second
    if score < THRESHOLDS['min_ncc']:
        return None, 'poor_match'
    if gap < THRESHOLDS['min_peak_gap']:
        return None, 'ambiguous_peak'
    dx, dy = int(ix) - radius, int(iy) - radius
    if abs(dx) >= radius or abs(dy) >= radius:
        return None, 'search_limit'
    # Same three-point parabolic peak fit as the pure-Python backend.
    def subpixel_x():
        left, right = float(scores[iy, ix-1]), float(scores[iy, ix+1])
        curvature = left - 2*score + right
        if curvature >= -1e-8:
            return 0.0
        return max(-0.5, min(0.5, 0.5*(left-right)/curvature))
    def subpixel_y():
        left, right = float(scores[iy-1, ix]), float(scores[iy+1, ix])
        curvature = left - 2*score + right
        if curvature >= -1e-8:
            return 0.0
        return max(-0.5, min(0.5, 0.5*(left-right)/curvature))
    return {'dx': dx+subpixel_x(), 'dy': dy+subpixel_y(), 'ncc': score,
            'gap': gap, 'texture_std': sd}, None


def _match_python(a, b, width, height, x, y, radius=8):
    half = 8
    if min(x-half-radius, y-half-radius, width-x-half-radius, height-y-half-radius) < 0:
        return None, 'edge'
    template, ss, sd = centered(patch(a, width, x, y, step=2))
    if sd < THRESHOLDS['min_std']:
        return None, 'low_texture'
    coarse = []
    for dy in range(-radius, radius+1):
        for dx in range(-radius, radius+1):
            ncc = correlate(template, ss, patch(b, width, x+dx, y+dy, step=2))
            coarse.append((ncc, dx, dy))
    coarse.sort(reverse=True)
    # Refine three coarse candidates to avoid selecting a decimation alias.
    candidates = set()
    for _, cx, cy in coarse[:3]:
        for dx in range(max(-radius, cx-1), min(radius, cx+1)+1):
            for dy in range(max(-radius, cy-1), min(radius, cy+1)+1):
                candidates.add((dx, dy))
    full, full_ss, _ = centered(patch(a, width, x, y, step=1))
    scores = [(correlate(full, full_ss, patch(b, width, x+dx, y+dy, step=1)), dx, dy)
              for dx, dy in candidates]
    scores.sort(reverse=True)
    score, dx, dy = scores[0]
    competitors = [s for s, u, v in scores[1:] if abs(u-dx) > 1 or abs(v-dy) > 1]
    second = max(competitors) if competitors else -1
    gap = score-second
    if score < THRESHOLDS['min_ncc']:
        return None, 'poor_match'
    if gap < THRESHOLDS['min_peak_gap']:
        return None, 'ambiguous_peak'
    if abs(dx) >= radius or abs(dy) >= radius:
        return None, 'search_limit'
    # A three-point parabolic peak fit gives a subpixel estimate, not a precision guarantee.
    def subpixel(axis):
        offsets = [(-1,0),(1,0)] if axis == 'x' else [(0,-1),(0,1)]
        left, right = [correlate(full, full_ss, patch(b, width, x+dx+u, y+dy+v, step=1))
                       for u, v in offsets]
        curvature = left-2*score+right
        if curvature >= -1e-8:
            return 0.0
        return max(-0.5, min(0.5, 0.5*(left-right)/curvature))
    return {'dx': dx+subpixel('x'), 'dy': dy+subpixel('y'), 'ncc': score,
            'gap': gap, 'texture_std': sd}, None


def validate(payload):
    if payload.get('schema_version') != 1:
        raise ValueError('不支持的数据格式版本。')
    w, h = payload.get('width'), payload.get('height')
    if not isinstance(w, int) or not isinstance(h, int) or not (96 <= w <= 960 and 96 <= h <= 720):
        raise ValueError('分析帧须为96–960像素宽、96–720像素高。')
    entries = payload.get('frames', [])
    if not isinstance(entries, list) or not 4 <= len(entries) <= 32:
        raise ValueError('请提供4至32帧。')
    timestamps, frames = [], []
    for item in entries:
        t = item.get('t')
        if not finite(t) or (timestamps and t <= timestamps[-1]):
            raise ValueError('时间戳必须有限且严格递增。')
        raw = base64.b64decode(item.get('gray_b64', ''), validate=True)
        if len(raw) != w*h:
            raise ValueError('灰度帧长度与图像尺寸不符。')
        timestamps.append(t)
        frames.append(raw)
    if timestamps[-1] - timestamps[0] > 60:
        raise ValueError('首版分析片段最长60秒。')
    c = payload.get('calibration', {})
    points, wm, hm = c.get('points', []), c.get('width_m'), c.get('height_m')
    if len(points) != 4 or any(not isinstance(p, list) or len(p) != 2 or
        not all(finite(v) for v in p) or not (0 <= p[0] < w and 0 <= p[1] < h) for p in points):
        raise ValueError('请在分析图像内选择四个标定点。')
    if not finite(wm) or not finite(hm) or not (0.05 <= wm <= 50 and 0.05 <= hm <= 50):
        raise ValueError('真实矩形边长须为0.05–50米；这只是输入限制，不是设备量程。')
    if c.get('water_plane_confirmed') is not True:
        raise ValueError('须确认四点对应已知矩形且位于同一水面高程；岸上高点不能直接代用。')
    if payload.get('fixed_camera_confirmed') is not True:
        raise ValueError('首版只处理固定机位视频，请先确认。')
    if payload.get('timing_source') not in ('video_presentation_timestamps', 'synthetic_ground_truth', 'imported_timestamps'):
        raise ValueError('需要逐帧呈现时间戳；不接受未经核验的标称帧率直接换算。')
    source = payload.get('source_kind')
    if source not in ('synthetic', 'real_video', 'imported_sequence'):
        raise ValueError('须注明数据来源类型。')
    if source != 'synthetic' and payload.get('timing_source') == 'synthetic_ground_truth':
        raise ValueError('真实视频不能使用合成真值时间标签。')
    region = payload.get('static_region')
    if not isinstance(region, list) or len(region) != 4 or not all(finite(v) for v in region):
        raise ValueError('请在岸边或固定背景选择静止参照矩形。')
    x0, y0, x1, y1 = region
    if not (0 <= x0 < x1 < w and 0 <= y0 < y1 < h and x1-x0 >= 24 and y1-y0 >= 24):
        raise ValueError('静止参照区域须在图像内，宽高至少24分析像素。')
    if polygons_overlap([(x0,y0),(x1,y0),(x1,y1),(x0,y1)],points):
        raise ValueError('静止参照区域不能与测量水面重叠。')
    return w, h, timestamps, frames, points, homography(points, wm, hm), region


def analyze(payload, progress=None):
    started = time.perf_counter()
    w, h, timestamps, frames, points, transform, region = validate(payload)
    # Hash the raw byte frames before any backend-specific conversion.
    input_sha256 = hashlib.sha256(b''.join(frames)).hexdigest()
    if BACKEND == 'opencv':
        frames = [_np.frombuffer(f, dtype=_np.uint8).reshape(h, w) for f in frames]
    grid = [(x, y) for y in range(24, h-23, 24) for x in range(24, w-23, 24)
            if all(inside(x+dx, y+dy, points) for dx, dy in [(-16,-16),(16,-16),(16,16),(-16,16)])]
    if len(grid) < 4:
        raise ValueError('标定区域过小，至少需要四个完整分析窗口；请扩大所选区域。')
    samples = {p: [] for p in grid}
    reasons = Counter()
    pair_records = []
    sx = int((region[0]+region[2])/2)
    sy = int((region[1]+region[3])/2)
    for i, (a, b) in enumerate(zip(frames, frames[1:])):
        dt = timestamps[i+1]-timestamps[i]
        static, fail = match(a, b, w, h, sx, sy, radius=4)
        motion = None if static is None else math.hypot(static['dx'], static['dy'])
        if static is None or motion > THRESHOLDS['max_static_motion_px']:
            why = 'static_reference_unreliable' if static is None else 'camera_motion'
            reasons[why] += len(grid)
            pair_records.append({'index': i, 'dt_s': dt, 'accepted': False, 'reason': why,
                                 'static_motion_px': motion})
            if progress: progress((i+1)/(len(frames)-1))
            continue
        count = 0
        for x, y in grid:
            found, why = match(a, b, w, h, x, y)
            if found is None:
                reasons[why] += 1
                continue
            dx, dy = found['dx'], found['dy']
            back, why = match(b, a, w, h, x+round(dx), y+round(dy))
            if back is None or math.hypot(dx+back['dx'], dy+back['dy']) > THRESHOLDS['max_fb_error_px']:
                reasons['forward_backward'] += 1
                continue
            u0, v0 = project(transform, x, y)
            u1, v1 = project(transform, x+dx, y+dy)
            samples[(x,y)].append({'vx': (u1-u0)/dt, 'vy': (v1-v0)/dt,
                                   'dx': dx, 'dy': dy, 'ncc': found['ncc']})
            count += 1
        pair_records.append({'index': i, 'dt_s': dt, 'accepted': True,
                             'static_motion_px': motion, 'valid_cells': count})
        if progress: progress((i+1)/(len(frames)-1))
    vectors = []
    minimum = max(2, math.ceil((len(frames)-1)*THRESHOLDS['min_pair_fraction']))
    for (x,y), values in samples.items():
        valid = len(values) >= minimum
        v = {'x_px': x, 'y_px': y, 'valid': valid, 'valid_pairs': len(values),
             'x_m': project(transform,x,y)[0], 'y_m': project(transform,x,y)[1]}
        if valid:
            vx, vy = statistics.median(q['vx'] for q in values), statistics.median(q['vy'] for q in values)
            v.update({'vx_m_s': vx, 'vy_m_s': vy, 'speed_m_s': math.hypot(vx,vy),
                      'direction_deg': math.degrees(math.atan2(vy,vx)) % 360 if math.hypot(vx,vy) >= 0.05 else None,
                      'dx_px': statistics.median(q['dx'] for q in values),
                      'dy_px': statistics.median(q['dy'] for q in values),
                      'median_ncc': statistics.median(q['ncc'] for q in values)})
        vectors.append(v)
    valid = [v for v in vectors if v['valid']]
    coverage = len(valid)/len(grid)
    passed = len(valid) >= 4 and coverage >= THRESHOLDS['min_coverage']
    status = 'exploratory' if passed else 'rejected'
    speeds = [v['speed_m_s'] for v in valid]
    result = {'schema_version': 1, 'algorithm_version': VERSION,
              'engine': 'ncc_matchtemplate_piv' if BACKEND == 'opencv' else 'coarse_to_fine_ncc_piv',
              'engine_backend': BACKEND,
              'status': status, 'source_kind': payload['source_kind'],
              'source_metadata': {key:payload[key] for key in ('source_name','source_width','source_height',
                  'sampling_requested_interval_s','browser_decoder','resize_method','label') if key in payload},
              'timing_source': payload['timing_source'], 'thresholds': THRESHOLDS.copy(),
              'calibration': payload['calibration'], 'homography_image_to_m': transform,
              'static_region': region, 'width': w, 'height': h,
              'frames': len(frames), 'timestamps_s': timestamps, 'vectors': vectors,
              'summary': {'eligible_grid_cells': len(grid), 'valid_cells': len(valid),
                          'valid_grid_coverage': coverage,
                          'median_speed_m_s': statistics.median(speeds) if passed else None,
                          'median_vx_m_s': statistics.median(v['vx_m_s'] for v in valid) if passed else None,
                          'median_vy_m_s': statistics.median(v['vy_m_s'] for v in valid) if passed else None,
                          'elapsed_s': time.perf_counter()-started},
              'pair_records': pair_records, 'rejection_counts': dict(reasons),
              'input_sha256': input_sha256,
              'config_sha256': hashlib.sha256(json.dumps({
                  'algorithm_version': VERSION, 'engine_backend': BACKEND, 'thresholds': THRESHOLDS,
                  'calibration': payload['calibration'], 'timestamps_s': timestamps,
                  'width':w, 'height':h, 'static_region':region,
                  'window_px':16, 'search_radius_px':8, 'grid_step_px':24
              },sort_keys=True,allow_nan=False).encode()).hexdigest(),
              'warnings': ['这是未经实水验证的探索性测量，不代表仪器精度。',
                           '覆盖率指可分析网格点覆盖率，不等于完整水面面积覆盖率。',
                           '四点拟合不能独立验证标定精度；另需检查点及参考测量。',
                           '未进行镜头畸变校正、相机运动补偿或波速与水流速度分离。',
                           '静止参照只检查一个局部窗口，不能排除全部转动、视差或电子防抖影响。'],
              'coordinate_convention': 'x向矩形右侧、y向上；方向从+x逆时针计，不是地理方位角。'}
    if payload['source_kind'] == 'synthetic':
        result['warnings'].insert(0, '合成纹理平移数据，仅验证算法链路，不是河流实测。')
    if not passed:
        result['warnings'].insert(0, '有效网格不足，拒绝给出整体速度；请查看拒测原因后重采。')
    return result
