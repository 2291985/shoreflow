"""Persistent, append-only analysis sessions for the live interface."""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'data' / 'live'
LOCK = threading.Lock()
ID_PATTERN = re.compile(r'^[a-f0-9]{32}$')
NEXT_SEQUENCE = {}


def _folder(key):
    if not isinstance(key, str) or not ID_PATTERN.fullmatch(key):
        raise ValueError('Invalid live session ID')
    return ROOT / key


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _write(path, value):
    # Rename within the same directory so an interrupted write cannot leave
    # a partially committed sample batch.
    temp = path.with_suffix('.tmp')
    temp.write_text(_json(value), encoding='utf-8')
    temp.replace(path)


def create_session(payload):
    key = payload['id']
    folder = _folder(key)
    metadata = payload['metadata']
    if not isinstance(metadata, dict) or metadata.get('schema_version') != 1:
        raise ValueError('Invalid live session metadata')
    with LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'batches').mkdir(exist_ok=True)
        path = folder / 'session.json'
        if path.exists():
            if json.loads(path.read_text(encoding='utf-8')) != metadata:
                raise ValueError('Session ID already exists with different metadata')
        else:
            _write(path, metadata)
            NEXT_SEQUENCE[folder] = 0
    return {'id': key}


def _batch_paths(folder):
    if not (folder / 'session.json').exists():
        raise FileNotFoundError('Live session does not exist')
    return sorted((folder / 'batches').glob('*.json'))


def append_samples(key, payload):
    folder = _folder(key)
    samples = payload['samples']
    if not isinstance(samples, list) or not 1 <= len(samples) <= 60:
        raise ValueError('Invalid sample batch size')
    start = samples[0].get('seq')
    if type(start) is not int or start < 0:
        raise ValueError('Invalid sequence number')
    for i, sample in enumerate(samples):
        if not isinstance(sample, dict) or sample.get('seq') != start+i:
            raise ValueError('Sample sequence must be contiguous')
        if sample.get('status') not in ('initializing', 'analyzed', 'rejected', 'finished'):
            raise ValueError('Invalid sample status')
        if not isinstance(sample.get('vectors'), list):
            raise ValueError('Sample vectors must be a list')
    end = start+len(samples)
    name = f'{start:012d}-{end:012d}.json'
    with LOCK:
        if not (folder / 'session.json').exists():
            raise FileNotFoundError('Live session does not exist')
        target = folder / 'batches' / name
        if target.exists():
            if json.loads(target.read_text(encoding='utf-8')) != samples:
                raise ValueError('Conflicting retry of a committed batch')
            return {'saved': end}
        if folder not in NEXT_SEQUENCE:
            paths = _batch_paths(folder)
            NEXT_SEQUENCE[folder] = int(paths[-1].stem.split('-')[1]) if paths else 0
        next_seq = NEXT_SEQUENCE[folder]
        if start != next_seq:
            raise ValueError(f'Expected sample {next_seq}, got {start}')
        _write(target, samples)
        NEXT_SEQUENCE[folder] = end
    return {'saved': end}


def read_session(key):
    folder = _folder(key)
    with LOCK:
        paths = _batch_paths(folder)
        metadata = json.loads((folder / 'session.json').read_text(encoding='utf-8'))
    # Committed batches are immutable; reading outside the lock is safe.
    samples = [s for p in paths for s in json.loads(p.read_text(encoding='utf-8'))]
    return {'session_id': key, 'metadata': metadata, 'samples': samples}


def list_sessions():
    entries = []
    with LOCK:
        if not ROOT.exists():
            return entries
        for folder in ROOT.iterdir():
            if not folder.is_dir() or not ID_PATTERN.fullmatch(folder.name):
                continue
            try:
                metadata = json.loads((folder / 'session.json').read_text(encoding='utf-8'))
                if folder not in NEXT_SEQUENCE:
                    paths = _batch_paths(folder)
                    NEXT_SEQUENCE[folder] = int(paths[-1].stem.split('-')[1]) if paths else 0
                entries.append({'id': folder.name, 'source': metadata.get('source', ''),
                                'started_at': metadata.get('started_at', ''),
                                'saved': NEXT_SEQUENCE[folder]})
            except (OSError, ValueError):
                continue
    return sorted(entries, key=lambda item: item['started_at'], reverse=True)


def vector_csv(dataset):
    fields = ['session_id', 'source', 'seq', 'recorded_at', 't_s', 'from_t_s', 'dt_s', 'status', 'reason', 'mask_source', 'calibrated',
              'reference_source', 'eligible', 'coverage', 'motion_mode', 'motion_rms_px', 'motion_inliers', 'motion_reference_count',
              'median_compensated_px_s', 'median_speed_m_s', 'dominant_direction_deg', 'direction_reference',
              'x_px', 'y_px', 'from_x_px', 'from_y_px', 'raw_dx_px', 'raw_dy_px',
              'dx_px', 'dy_px', 'pixel_speed_px_s', 'image_direction_deg',
              'vx_m_s', 'vy_m_s', 'speed_m_s', 'metric_direction_deg', 'score', 'point_from_t_s', 'point_dt_s',
              'matching_method', 'window_px', 'temporal_support', 'measurement_width', 'measurement_height', 'processing_ms', 'dropped_frames']
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for sample in dataset['samples']:
        motion = sample.get('motion') or {}
        common = {'session_id': dataset['session_id'], 'source': dataset['metadata'].get('source'),
                  'seq': sample['seq'], 'recorded_at': sample.get('recorded_at'), 't_s': sample.get('t'), 'from_t_s': sample.get('from_t'),
                  'dt_s': sample.get('dt'), 'status': sample['status'], 'reason': sample.get('reason'),
                  'mask_source': sample.get('mask_source'), 'calibrated': sample.get('calibrated'), 'eligible': sample.get('eligible'),
                  'coverage': sample.get('coverage'), 'motion_mode': motion.get('mode'),
                  'reference_source': dataset['metadata'].get('reference_source', 'automatic'),
                  'motion_rms_px': motion.get('rms'), 'motion_inliers': motion.get('inliers'), 'motion_reference_count': motion.get('total'),
                  'median_compensated_px_s': sample.get('median_compensated_px_s'),
                  'median_speed_m_s': sample.get('speed_m_s'), 'dominant_direction_deg': sample.get('dominant_direction_deg'),
                  'direction_reference': sample.get('direction_reference'), 'measurement_width': sample.get('measurement_width'),
                  'measurement_height': sample.get('measurement_height'), 'processing_ms': sample.get('processing_ms'), 'dropped_frames': sample.get('dropped_frames')}
        for v in sample['vectors'] or [{}]:
            writer.writerow({**common, 'x_px': v.get('x'), 'y_px': v.get('y'),
                             'from_x_px': v.get('from_x'), 'from_y_px': v.get('from_y'),
                             'raw_dx_px': v.get('raw_dx'), 'raw_dy_px': v.get('raw_dy'),
                             'dx_px': v.get('dx'), 'dy_px': v.get('dy'),
                             'pixel_speed_px_s': v.get('pixel_speed'), 'image_direction_deg': v.get('image_direction_deg'),
                             'vx_m_s': v.get('vx'), 'vy_m_s': v.get('vy'), 'speed_m_s': v.get('speed'),
                             'metric_direction_deg': v.get('metric_direction_deg'), 'score': v.get('score'),
                             'point_from_t_s': v.get('from_t_s', sample.get('from_t')), 'point_dt_s': v.get('dt_s', sample.get('dt')),
                             'matching_method': v.get('method'), 'window_px': v.get('window_px'), 'temporal_support': v.get('temporal_support')})
    return ('\ufeff'+output.getvalue()).encode('utf-8')
