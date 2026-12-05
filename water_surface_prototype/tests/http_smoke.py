"""Run while server.py --token flow-research-local is active."""
import json
import time
import urllib.error
import urllib.request

ROOT='http://127.0.0.1:8765'
HEADERS={'X-Flow-Token':'flow-research-local','Content-Type':'application/json'}


def request(path,data=None,authenticated=True):
    req=urllib.request.Request(ROOT+path,data=None if data is None else json.dumps(data).encode(),
                               headers=HEADERS if authenticated else {})
    return urllib.request.urlopen(req,timeout=30)


assert '水面观测台' in request('/lab').read().decode()
assert b'/live.js' in request('/').read()
assert b'v0.9' in request('/').read()
assert json.load(request('/api/health'))['live_version']=='0.9'
assert b'function segmentWater' in request('/water_segment.js').read()
assert b'function adaptiveFlow' in request('/flow_adaptive.js').read()
assert b'function analyzeBatch' in request('/flow_worker.js').read()
assert 'sessions' in json.load(request('/api/live-sessions'))
assert b'requestVideoFrameCallback' in request('/live.js').read()
assert b'presentedFrameAt' in request('/app.js').read()
try:
    request('/api/demo',authenticated=False)
    raise AssertionError('Missing token was accepted')
except urllib.error.HTTPError as exc:
    assert exc.code==401
demo=json.load(request('/api/demo'))
task=json.load(request('/api/jobs',demo))
deadline=time.monotonic()+30
while time.monotonic()<deadline:
    job=json.load(request('/api/jobs/'+task['id']))
    if job['status'] in ('done','failed'):break
    time.sleep(.25)
assert job['status']=='done',job
result=job['result']
assert result['status']=='exploratory',result
assert abs(result['summary']['median_speed_m_s']-.3)<.01,result['summary']
assert 'input_sha256' in json.load(request('/api/jobs/'+task['id']+'/result.json'))
assert 'config_sha256' in result
csv=request('/api/jobs/'+task['id']+'/vectors.csv').read().decode('utf-8-sig')
assert 'vx_m_s' in csv and 'True' in csv
print(json.dumps({'http_smoke':'passed','summary':result['summary'],'session_id':task['id']},ensure_ascii=False,indent=2))
