"""Implementation/interoperability checks for the existing trusted-LAN RPC API."""
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='alasil_rpc_gate_')
import database as db
import net_sync as ns


class NetworkGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        cls.password = secrets.token_urlsafe(24)
        db.set_setting('net_password', cls.password)
        db.set_setting('net_port', '0')

    def setUp(self):
        db.set_current_user(None)
        ns.start_server()
        self.port = ns._server.server_port
        self.addCleanup(ns.stop_server)

    def req(self, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=8)
        try:
            c.request('POST' if body is not None else 'GET', path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def signed(self, fn='tax_rate', **extra):
        nonce = json.loads(self.req('/ping')[1])['nonce']
        obj = dict(fn=fn, args=[], kwargs={}, nonce=nonce, mac=ns._mac(self.password, nonce))
        obj.update(extra)
        return json.dumps(obj).encode()

    def test_replay_concurrent_same_nonce(self):
        raw = self.signed()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda _: self.req('/rpc', raw)[0], range(6)))
        self.assertEqual(statuses.count(200), 1)
        self.assertTrue(all(s in (200, 403) for s in statuses))

    def test_bad_auth_limited_across_parallel_new_connections(self):
        raw = json.dumps(dict(fn='tax_rate', nonce='x'*32, mac='0'*64)).encode()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda _: self.req('/rpc', raw)[0], range(20)))
        self.assertIn(429, statuses)
        self.assertEqual(self.req('/rpc', self.signed())[0], 429)
        self.assertEqual(self.req('/rpc', raw)[0], 429)

    def test_malformed_auth_and_arguments_are_safe_errors(self):
        for nonce, mac in (([], {}), ('x'*32, 'ع'*64), (None, None)):
            raw = json.dumps(dict(fn='tax_rate', nonce=nonce, mac=mac)).encode()
            self.assertEqual(self.req('/rpc', raw)[0], 403)
        for args, kwargs in (({}, {}), ([], []), (None, {}), ([], None)):
            self.assertEqual(self.req('/rpc', self.signed('get_setting', args=args, kwargs=kwargs))[0], 400)
        self.assertEqual(self.req('/ping-not-a-route')[0], 404)
        self.assertEqual(self.req('/rpc', b'', {'Content-Length': str(ns.MAX_BODY+1)})[0], 413)

    def test_allowlist_sensitive_keys_and_error_redaction(self):
        for fn in sorted(ns.BLOCK | {'update_user_pin', 'clear_current_user', 'user_context'}):
            status, raw = self.req('/rpc', self.signed(fn))
            self.assertEqual(status, 403, fn)
            self.assertNotIn(self.password.encode(), raw)
        for key in sorted(ns.SENSITIVE_GET_KEYS):
            self.assertEqual(self.req('/rpc', self.signed('get_setting', args=[key]))[0], 403)
            self.assertEqual(self.req('/rpc', self.signed('get_setting', kwargs={'key': key}))[0], 403)
        with patch.object(db, 'tax_rate', side_effect=RuntimeError(self.password)):
            with self.assertLogs('net_sync', level='ERROR') as logs:
                status, raw = self.req('/rpc', self.signed())
        self.assertEqual(status, 500)
        self.assertNotIn(self.password, raw.decode()+'\n'.join(logs.output))

    def test_worker_bound_returns_503_and_recovers(self):
        slots = ns._server._slots
        for _ in range(32):
            self.assertTrue(slots.acquire(blocking=False))
        try:
            self.assertEqual(self.req('/ping')[0], 503)
        finally:
            for _ in range(32):
                slots.release()
        self.assertEqual(self.req('/ping')[0], 200)


if __name__ == '__main__':
    unittest.main(verbosity=2)
