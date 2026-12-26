"""Release gate: real loopback HTTP, isolated DB, no Android hardware claims."""
import concurrent.futures
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='alasil_scanner_gate_')
import database as db
import scanner_server as sc


class ScannerGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()

    def setUp(self):
        sc.stop()
        self.port_patch = patch.object(sc, 'PORT', 0)
        self.port_patch.start()
        self.addCleanup(self.port_patch.stop)
        self.addCleanup(sc.stop)
        db.set_current_user(None)

    def start(self):
        sc.start()
        self.port = sc._server.server_port
        self.token = sc.TOKEN

    def req(self, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=6)
        try:
            c.request('POST' if body is not None else 'GET', path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read(), dict(r.getheaders())
        finally:
            c.close()

    def post(self, code, token=None):
        token = self.token if token is None else token
        return self.req('/scan?token=' + quote(token, safe=''), json.dumps({'code': code}))

    def test_start_failure_no_listener_no_fallback_no_secret(self):
        marker = secrets.token_urlsafe(24)
        with patch.object(db, 'scan_token', side_effect=RuntimeError(marker)), patch.object(sc, 'BoundedHTTPServer') as server:
            with self.assertLogs('scanner_server', level='ERROR') as logs:
                with self.assertRaises(sc.ScannerStartError) as err:
                    sc.start()
            server.assert_not_called()
        self.assertNotIn(marker, str(err.exception) + '\n'.join(logs.output))
        self.assertIsNone(sc._server)
        self.assertIsNone(sc._thread)
        self.assertEqual(sc.TOKEN, '')
        self.assertNotIn('TOKEN or "local"', Path(sc.__file__).read_text())

    def test_invalid_source_credentials_never_bind(self):
        for token in ('', None, 'local', 'alasil', 'short', 'x'*24+'\r', 'x'*23+'\x7f', 'ع'*24):
            with self.subTest(kind=type(token).__name__), patch.object(db, 'scan_token', return_value=token), patch.object(sc, 'BoundedHTTPServer') as server:
                with self.assertRaises(sc.ScannerStartError):
                    sc.start()
                server.assert_not_called()

    def test_stable_start_concurrency_and_stop_cleanup(self):
        self.start()
        original_server = sc._server
        with patch.object(db, 'scan_token', side_effect=RuntimeError('must not re-read')):
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                urls = list(pool.map(lambda _: sc.start(), range(16)))
        self.assertTrue(all(url.endswith('?t=' + self.token) for url in urls))
        self.assertIs(sc._server, original_server)
        self.assertEqual(original_server.server_address[0], '0.0.0.0')
        self.post('cleanup')
        sc.stop()
        self.assertEqual(sc.poll_codes(), [])
        self.assertEqual(sc.TOKEN, '')
        with self.assertRaises(sc.ScannerStartError):
            sc.scan_url()
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(('127.0.0.1', self.port)), 0)
        self.start()  # same persisted credential, new live listener
        self.assertEqual(self.post('cleanup')[0], 200)
        self.assertEqual(sc.poll_codes(), ['cleanup'])

    def test_android_api_and_authenticated_invoice(self):
        self.start()
        for path in ('/', '/scan.html', '/?t=wrong', '/?t=' + quote(self.token+'\n')):
            status, raw, _ = self.req(path)
            self.assertNotIn(self.token.encode(), raw)
        for token in ('', 'wrong', self.token+'\x00', self.token+'\x7f'):
            self.assertEqual(self.post('bad', token)[0], 403)
        for path in ('/?t='+self.token, '/scan.html?t='+self.token):
            status, raw, headers = self.req(path)
            self.assertEqual(status, 200)
            self.assertIn(b'BarcodeDetector', raw)
            self.assertIn(self.token.encode(), raw)
            self.assertEqual(headers.get('Cache-Control'), 'no-store')
            self.assertEqual(headers.get('Referrer-Policy'), 'no-referrer')
            self.assertNotIn('Access-Control-Allow-Origin', headers)
        self.assertEqual(json.loads(self.req('/ping')[1]), {'ok': True})
        self.assertEqual(self.req('/i/INV-1')[0], 403)
        sale = {'user_id': None}
        with patch.object(db, 'get_sale_by_invoice', return_value=(sale, [])), patch('receipt.receipt_html', return_value='<h1>Invoice</h1>'):
            status, body, headers = self.req('/i/INV-1?t='+self.token)
            self.assertEqual((status, body), (200, b'<h1>Invoice</h1>'))
            self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.post('613000000001')[0], 200)
        self.assertEqual(sc.poll_codes(), ['613000000001'])
        self.assertEqual(self.req('/scan?token='+self.token, '{"barcode":"9780201"}')[0], 200)
        self.assertEqual(sc.poll_codes(), ['9780201'])

    def test_request_validation_and_error_redaction(self):
        self.start()
        for payload in ('[]', '{', '{"code":123}', '{"code":"\\nfoo"}', '{"code":"foo\\u007f"}', '{"code":"'+('X'*65)+'"}'):
            self.assertEqual(self.req('/scan?token='+self.token, payload)[0], 400)
        self.assertEqual(self.req('/scan?token='+self.token, 'X'*(sc.MAX_BODY+1))[0], 413)
        self.assertEqual(self.req('/scan?token='+self.token, '{}', {'Content-Length': '-1'})[0], 413)
        self.assertEqual(self.req('/scan?token='+self.token+'&token='+self.token, '{}')[0], 403)
        with patch.object(db, 'get_sale_by_invoice', side_effect=RuntimeError(self.token)):
            with self.assertLogs('scanner_server', level='ERROR') as logs:
                status, raw, _ = self.req('/i/INV?t='+self.token)
        self.assertEqual(status, 500)
        self.assertNotIn(self.token, raw.decode() + '\n'.join(logs.output))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.post('bad', 'wrong')
        self.assertNotIn(self.token, stderr.getvalue())

    def test_dedupe_and_atomic_queue_cap(self):
        self.start()
        self.assertEqual(self.post('A')[0], 200)
        self.assertEqual(self.post('B')[0], 200)
        self.assertIn(b'"dup":true', self.post('A')[1])
        self.assertEqual(sc.poll_codes(), ['A', 'B'])
        # Test the same admission primitive concurrently without IP rate gating.
        sc.stop()
        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
            result = list(pool.map(lambda n: sc._enqueue(str(n)), range(sc.QUEUE_CAP+100)))
        self.assertEqual(result.count('accepted'), sc.QUEUE_CAP)
        self.assertEqual(sc.SCAN_QUEUE.qsize(), sc.QUEUE_CAP)
        self.assertEqual(sc._enqueue('retry-after-full'), 'full')
        sc.poll_codes()
        # Expire the bounded dedupe window using monotonic time.
        with patch.object(sc.time, 'monotonic', return_value=sc.time.monotonic()+2):
            self.assertEqual(sc._enqueue('retry-after-full'), 'accepted')
        self.assertEqual(sc.poll_codes(), ['retry-after-full'])

    def test_rate_limit_wrong_tokens_reconnect_and_parallel(self):
        self.start()
        with patch.object(sc, 'RATE_LIMIT', 8):
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                statuses = list(pool.map(lambda n: self.post(str(n), 'wrong')[0], range(14)))
            self.assertIn(429, statuses)
            self.assertEqual(self.post('authorized')[0], 429)
            self.assertEqual(self.req('/ping')[0], 429)

    def test_bind_failure_does_not_publish_credentials(self):
        with patch.object(sc, 'BoundedHTTPServer', side_effect=OSError('private diagnostic')):
            with self.assertRaises(sc.ScannerStartError) as failure:
                sc.start()
        self.assertNotIn('private diagnostic', str(failure.exception))
        self.assertEqual(sc.TOKEN, '')
        self.assertIsNone(sc._server)

    def test_inflight_request_cannot_enqueue_after_stop(self):
        self.start()
        server = sc._server
        body = b'{"code":"after-stop"}'
        ready = threading.Event()
        original_check = sc.Handler._token_ok
        def check(handler, key="t"):
            result = original_check(handler, key)
            ready.set()
            return result
        with patch.object(sc.Handler, '_token_ok', check), socket.create_connection(('127.0.0.1', self.port), timeout=5) as sock:
            sock.sendall((f'POST /scan?token={self.token} HTTP/1.0\r\n'
                          f'Content-Length: {len(body)}\r\n\r\n').encode())
            self.assertTrue(ready.wait(3), 'request reached authenticated body-read stage')
            sc.stop()
            sock.sendall(body)
            response = sock.recv(1024)
        self.assertIn(b'503', response.split(b'\r\n')[0])
        self.assertEqual(sc.poll_codes(), [])
        self.assertFalse(server.accepting)

    def test_adb_reverse_command_mock_only(self):
        self.start()
        with patch.object(sc, 'adb_available', return_value=True), patch.object(sc, 'adb_devices', return_value=['device']), patch('subprocess.check_output', return_value='') as call:
            ok, url = sc.adb_reverse()
        self.assertTrue(ok)
        self.assertIn('127.0.0.1', url)
        self.assertTrue(url.endswith('?t='+self.token))
        self.assertEqual(call.call_args.args[0], ['adb', 'reverse', f'tcp:{self.port}', f'tcp:{self.port}'])
        # Production PORT remains 8765 (patch is test-only).


if __name__ == '__main__':
    unittest.main(verbosity=2)
