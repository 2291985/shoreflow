import csv
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_store
from server import Handler


class LiveStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_root = live_store.ROOT
        live_store.ROOT = Path(self.temp.name)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.access_token = 'test-local'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        live_store.ROOT = self.previous_root
        self.temp.cleanup()

    def request(self, path, body=None):
        return urllib.request.urlopen(urllib.request.Request(
            self.url+path, data=None if body is None else json.dumps(body).encode(),
            headers={'X-Flow-Token': 'test-local', 'Content-Type': 'application/json'}), timeout=5).read()

    def test_record_repeat_export_history(self):
        key = uuid.uuid4().hex
        base = '/api/live-sessions'
        metadata = {'schema_version': 1, 'source': 'synthetic-regression.mp4',
                    'started_at': '2026-11-25T10:00:00Z', 'analysis_width': 480}
        self.assertEqual(json.loads(self.request(base, {'id': key, 'metadata': metadata}))['id'], key)
        batch = {'samples': [
            {'seq': 0, 'status': 'initializing', 't': 0, 'vectors': []},
            {'seq': 1, 'status': 'analyzed', 't': .15, 'coverage': .8, 'vectors': [
                {'x': 30, 'y': 40, 'dx': 3, 'dy': 0, 'pixel_speed': 20, 'image_direction_deg': 0,
                 'dt_s': .15, 'from_t_s': 0, 'method': 'high_resolution', 'temporal_support': 2}]},
        ]}
        endpoint = f'{base}/{key}/samples'
        self.assertEqual(json.loads(self.request(endpoint, batch))['saved'], 2)
        self.assertEqual(json.loads(self.request(endpoint, batch))['saved'], 2)
        with self.assertRaises(urllib.error.HTTPError):
            self.request(endpoint, {'samples': [{'seq': 5, 'status': 'rejected', 'vectors': []}]})
        live_store.NEXT_SEQUENCE.pop(live_store.ROOT / key, None)
        self.request(endpoint, {'samples': [{'seq': 2, 'status': 'finished', 't': .15, 'vectors': []}]})
        dataset = json.loads(self.request(f'{base}/{key}/dataset.json'))
        self.assertEqual(len(dataset['samples']), 3)
        self.assertEqual(dataset['samples'][1]['vectors'][0]['pixel_speed'], 20)
        rows = list(csv.DictReader(io.StringIO(self.request(f'{base}/{key}/vectors.csv').decode('utf-8-sig'))))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]['pixel_speed_px_s'], '20')
        self.assertEqual(rows[1]['speed_m_s'], '')
        self.assertEqual(rows[1]['image_direction_deg'], '0')
        self.assertEqual(rows[1]['point_dt_s'], '0.15')
        self.assertEqual(rows[1]['matching_method'], 'high_resolution')
        self.assertEqual(rows[1]['temporal_support'], '2')
        self.assertEqual(json.loads(self.request(base))['sessions'][0]['saved'], 3)
        self.assertTrue((live_store.ROOT / key / 'session.json').is_file())


if __name__ == '__main__':
    unittest.main()
