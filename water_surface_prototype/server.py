"""Local/LAN prototype server. Python 3.10+, standard library only."""
from __future__ import annotations

import argparse
import ssl
import csv
import io
import json
import mimetypes
import secrets
import socket
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from demo import make_demo
from flowcore import VERSION, analyze, validate
from live_store import create_session, append_samples, read_session, vector_csv, list_sessions

BASE = Path(__file__).resolve().parent
STATIC = BASE / 'web'
JOBS = {}
LOCK = threading.Lock()
POOL = ThreadPoolExecutor(max_workers=1)
MAX_BODY = 32 * 1024 * 1024


def run_job(job_id, payload):
    folder = BASE / 'data' / job_id
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'session.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        with LOCK:
            JOBS[job_id].update(status='running')
        def progress(value):
            with LOCK:
                JOBS[job_id]['progress'] = value
        result = analyze(payload, progress=progress)
        result['session_id'] = job_id
        (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2), encoding='utf-8')
        with LOCK:
            JOBS[job_id].update(status='done', progress=1, result=result)
    except Exception as exc:
        with LOCK:
            JOBS[job_id].update(status='failed', error=str(exc))


class Handler(BaseHTTPRequestHandler):
    server_version = 'SurfaceFlowPrototype/' + VERSION

    def log_message(self, fmt, *args):
        # URLs may carry a local access token; do not log query strings.
        print(self.command, urlparse(self.path).path, flush=True)

    def send_bytes(self, code, body, mime='application/json; charset=utf-8', download=None):
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if download:
            self.send_header('Content-Disposition', f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        self.send_bytes(code, json.dumps(obj, ensure_ascii=False, allow_nan=False).encode('utf-8'))

    def authenticated(self):
        supplied = self.headers.get('X-Flow-Token', '')
        if not secrets.compare_digest(supplied, self.server.access_token):
            self.send_json(401, {'error': '访问口令缺失，请使用启动时显示的完整链接。'})
            return False
        return True

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith('/api/'):
            if not self.authenticated():
                return
            if path == '/api/health':
                return self.send_json(200, {'status': 'ok', 'version': VERSION, 'live_version': '0.9', 'compute_location': 'browser_worker'})
            if path == '/api/live-sessions':
                return self.send_json(200, {'sessions': list_sessions()})
            if path == '/api/demo':
                kind = parse_qs(urlparse(self.path).query).get('kind', ['translation'])[0]
                return self.send_json(200, make_demo(flat=kind=='flat', camera_dx=2 if kind=='shake' else 0))
            if path == '/api/jobs':
                with LOCK:
                    entries = [{k:v for k,v in item.items() if k!='result'} for item in JOBS.values()]
                return self.send_json(200, {'jobs': entries})
            parts = path.strip('/').split('/')
            if len(parts) == 4 and parts[:2] == ['api', 'live-sessions']:
                try:
                    dataset = read_session(parts[2])
                    if parts[3] == 'dataset.json':
                        return self.send_bytes(200, json.dumps(dataset, ensure_ascii=False, allow_nan=False).encode('utf-8'),
                                               download=f'flow-{parts[2]}.json')
                    if parts[3] == 'vectors.csv':
                        return self.send_bytes(200, vector_csv(dataset), 'text/csv; charset=utf-8',
                                               download=f'flow-{parts[2]}.csv')
                except (FileNotFoundError, ValueError) as exc:
                    return self.send_json(404, {'error': str(exc)})
            if len(parts) in (3, 4) and parts[:2] == ['api', 'jobs']:
                key = parts[2]
                with LOCK:
                    job = JOBS.get(key)
                    if job:
                        job = dict(job)
                if not job:
                    return self.send_json(404, {'error': '任务不存在；服务重启后可从data目录读取历史记录。'})
                if len(parts) == 3:
                    return self.send_json(200, job)
                result = job.get('result')
                if result is None:
                    return self.send_json(409, {'error': '任务尚未完成。'})
                if parts[3] == 'result.json':
                    return self.send_bytes(200, json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8'),
                                           download='surface_flow_result.json')
                if parts[3] == 'vectors.csv':
                    stream = io.StringIO(newline='')
                    fields = ['x_px','y_px','x_m','y_m','valid','valid_pairs','vx_m_s','vy_m_s',
                              'speed_m_s','direction_deg','dx_px','dy_px','median_ncc']
                    writer = csv.DictWriter(stream, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(result['vectors'])
                    return self.send_bytes(200, ('\ufeff'+stream.getvalue()).encode('utf-8'),
                                           'text/csv; charset=utf-8', 'surface_flow_vectors.csv')
            return self.send_json(404, {'error': '接口不存在。'})
        allowed = {'/': 'live.html', '/live.js': 'live.js', '/live.css': 'live.css', '/water_segment.js': 'water_segment.js',
                   '/flow_math.js': 'flow_math.js', '/flow_regime.js': 'flow_regime.js', '/flow_adaptive.js': 'flow_adaptive.js', '/flow_worker.js': 'flow_worker.js',
                   '/lab': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}
        name = allowed.get(path)
        if not name:
            return self.send_json(404, {'error': '页面不存在。'})
        file = STATIC / name
        mime = {'html':'text/html','js':'text/javascript','css':'text/css'}[file.suffix[1:]]
        return self.send_bytes(200, file.read_bytes(), mime+'; charset=utf-8')

    def do_POST(self):
        if not self.authenticated():
            return
        path = urlparse(self.path).path
        parts = path.strip('/').split('/')
        if path == '/api/live-sessions' or (len(parts) == 4 and parts[:2] == ['api', 'live-sessions'] and parts[3] == 'samples'):
            try:
                if not self.headers.get('Content-Type', '').startswith('application/json'):
                    return self.send_json(415, {'error': 'JSON required'})
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    return self.send_json(413, {'error': 'Invalid data size'})
                payload = json.loads(self.rfile.read(length))
                result = create_session(payload) if path == '/api/live-sessions' else append_samples(parts[2], payload)
                return self.send_json(200, result)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return self.send_json(400, {'error': str(exc)})
            except FileNotFoundError as exc:
                return self.send_json(404, {'error': str(exc)})
        if urlparse(self.path).path != '/api/jobs':
            return self.send_json(404, {'error': '接口不存在。'})
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self.send_json(415, {'error': '接口只接受JSON。'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0 or length > MAX_BODY:
                return self.send_json(413, {'error': '数据包为空或超过32MB；请减少分析帧数或分辨率。'})
            payload = json.loads(self.rfile.read(length))
            validate(payload)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            return self.send_json(400, {'error': str(exc)})
        with LOCK:
            if sum(q['status'] in ('queued','running') for q in JOBS.values()) >= 3:
                return self.send_json(429, {'error': '本地计算队列已满，请等待当前任务完成。'})
            key = uuid.uuid4().hex
            JOBS[key] = {'id': key, 'status': 'queued', 'progress': 0, 'source_kind': payload['source_kind']}
        POOL.submit(run_job, key, payload)
        return self.send_json(202, {'id': key, 'status': 'queued'})


def main():
    parser = argparse.ArgumentParser(description='手机操作、电脑计算的水面测速探索原型')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--token', default=None)
    parser.add_argument('--ssl-cert', help='HTTPS certificate in PEM format')
    parser.add_argument('--ssl-key', help='HTTPS private key in PEM format')
    args = parser.parse_args()
    if bool(args.ssl_cert) != bool(args.ssl_key):
        parser.error('--ssl-cert and --ssl-key must be supplied together')
    context = None
    if args.ssl_cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(args.ssl_cert, args.ssl_key)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    scheme = 'https' if context else 'http'
    server.access_token = args.token or secrets.token_urlsafe(18)
    print(f'电脑访问: {scheme}://127.0.0.1:{args.port}/?token={server.access_token}', flush=True)
    if args.host == '0.0.0.0':
        # Hostname lookup is informational; Wi-Fi address may differ on multi-adapter systems.
        addresses = sorted({r[4][0] for r in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
        for ip in addresses:
            if not ip.startswith('127.'):
                print(f'同一局域网手机候选地址: {scheme}://{ip}:{args.port}/?token={server.access_token}', flush=True)
        print('手机与电脑须在同一网络；网络隔离或防火墙可能阻止访问。', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
