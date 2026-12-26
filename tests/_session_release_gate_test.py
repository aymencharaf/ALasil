"""Session isolation, trusted tooling contract, signed-out denial, WAL restore."""
import concurrent.futures
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='alasil_session_gate_')
import database as db

ADMIN = {'id': 1, 'username': 'owner', 'display_name': 'Owner', 'permissions': 'all', 'role': 'admin', 'active': 1}
EMPLOYEE = {'id': 999, 'username': 'worker', 'role': 'cashier', 'active': 1}


class SessionGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()

    def setUp(self):
        db.set_current_user(None)
        self.addCleanup(db.set_current_user, None)

    def test_trusted_none_employee_admin_self_and_logout(self):
        db._require_admin('trusted tooling')
        db.set_current_user(EMPLOYEE)
        with self.assertRaises(PermissionError):
            db.set_setting('scan_token', 'x'*24)
        for call in (lambda: db.upsert_user({}), lambda: db.deactivate_user(1),
                     lambda: db.set_user_password(1, 'not-allowed'),
                     lambda: db.update_user_pin(1, '1234'),
                     lambda: db.restore_db('/nonexistent'),
                     lambda: db.clear_demo_data(1),
                     lambda: db.apply_business_type('invalid', 1)):
            with self.assertRaises(PermissionError):
                call()
        db._require_admin_or_self(999, 'self')
        with self.assertRaises(PermissionError):
            db._require_admin_or_self(1, 'other')
        db.set_current_user(ADMIN)
        old = db.scan_token()
        db.set_setting('scan_token', old)
        db.clear_current_user()
        self.assertIsNone(db.current_user())
        for call in (lambda: db.set_setting('scan_token', old),
                     lambda: db.set_user_password(999, 'not-allowed'),
                     lambda: db._require_admin('after logout')):
            with self.assertRaises(PermissionError):
                call()
        # Authenticated first-login password reset can bind only its own scope.
        with db.user_context(EMPLOYEE):
            db._require_admin_or_self(999, 'first login')
        with self.assertRaises(PermissionError):
            db._require_admin('context restored to signed out')

    def test_two_simultaneous_identities_do_not_bleed(self):
        barrier = threading.Barrier(2)
        def operation(user):
            db.set_current_user(user)
            barrier.wait(timeout=5)
            observed = db.current_user()['id']
            try:
                db._require_admin('parallel')
                allowed = True
            except PermissionError:
                allowed = False
            db.clear_current_user()
            return observed, allowed
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(operation, ADMIN)
            b = pool.submit(operation, EMPLOYEE)
            self.assertEqual(a.result(timeout=10), (1, True))
            self.assertEqual(b.result(timeout=10), (999, False))
        self.assertIsNone(db.current_user())
        db._require_admin('main thread remains trusted')

    def test_current_user_copy_and_inactive_admin(self):
        db.set_current_user(ADMIN)
        value = db.current_user()
        value['role'] = 'cashier'
        self.assertEqual(db.current_user()['role'], 'admin')
        db.set_current_user(dict(ADMIN, active=0))
        with self.assertRaises(PermissionError):
            db._require_admin('inactive')

    def test_scan_token_generated_once_and_invalid_configuration_rejected(self):
        token = db.scan_token()
        self.assertGreaterEqual(len(token), 24)
        self.assertEqual(db.scan_token(), token)
        db.set_setting('scan_token', token+'\n')
        try:
            with self.assertRaises(ValueError):
                db.scan_token()
        finally:
            db.set_setting('scan_token', token)

    def test_live_wal_restore_and_before_restore_snapshot(self):
        original_path = db.DB_PATH
        tmp = Path(tempfile.mkdtemp(prefix='alasil_wal_restore_'))
        dest = tmp/'destination.db'
        db.set_db_path(dest)
        source = tmp/'snapshot.db'
        try:
            db.init_db()
            live = db.get_conn()  # keep WAL connection open throughout restore
            live.execute('PRAGMA wal_autocheckpoint=0')
            db.set_setting('gate.restore', 'snapshot')
            db.backup_db(source)
            db.set_setting('gate.restore', 'current-in-wal')
            self.assertTrue(Path(str(dest)+'-wal').exists())
            db.restore_db(source)
            self.assertEqual(db.get_setting('gate.restore'), 'snapshot')
            bak = sqlite3.connect(str(dest.with_suffix('.before_restore.db')))
            try:
                self.assertEqual(bak.execute("SELECT value FROM settings WHERE key='gate.restore'").fetchone()[0], 'current-in-wal')
            finally:
                bak.close()
            self.assertEqual(live.execute("SELECT value FROM settings WHERE key='gate.restore'").fetchone()[0], 'snapshot')
            live.close()
            unrelated = tmp/'unrelated.db'
            sqlite3.connect(str(unrelated)).close()
            with self.assertRaises(RuntimeError):
                db.restore_db(unrelated)
            self.assertEqual(db.get_setting('gate.restore'), 'snapshot')
            corrupt = tmp/'corrupt.db'
            corrupt.write_bytes(b'not a SQLite database')
            with self.assertRaises(RuntimeError):
                db.restore_db(corrupt)
            self.assertEqual(db.get_setting('gate.restore'), 'snapshot')
        finally:
            db.set_db_path(original_path)

    def test_frozen_catalogs_use_appdata_without_overwriting_on_upgrade(self):
        import json
        with tempfile.TemporaryDirectory(prefix='alasil_frozen_paths_') as tmp:
            root = Path(tmp)/'read-only-install'
            root.mkdir()
            appdata = Path(tmp)/'appdata'
            (root/'specializations.json').write_text('{"version":1,"specializations":[]}')
            (root/'top data').mkdir()
            (root/'top data'/'seed.json').write_text('{"name":"seed"}')
            with patch.object(db, 'ROOT', root), patch.object(db, 'APP_DIR', appdata), patch.object(sys, 'frozen', True, create=True):
                specs = db._specs_path()
                self.assertEqual(specs.parent, appdata)
                self.assertTrue(specs.is_file())
                specs.write_text('customer-customization')
                self.assertEqual(db._specs_path().read_text(), 'customer-customization')
                catalog = db._top_data_dir()
                self.assertEqual(catalog.parent, appdata)
                (catalog/'seed.json').write_text('customer-data')
                self.assertEqual((db._top_data_dir()/'seed.json').read_text(), 'customer-data')
                self.assertIn('version', (root/'specializations.json').read_text())
                self.assertIn('seed', (root/'top data'/'seed.json').read_text())

    def test_ui_scanner_failure_is_reported_and_session_cleared(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from main import MainWindow, QMessageBox
        import scanner_server as sc
        app = QApplication.instance() or QApplication([])
        with patch.object(sc, 'start', side_effect=sc.ScannerStartError('Scanner unavailable')), patch.object(QMessageBox, 'warning') as warn:
            win = MainWindow(dict(ADMIN))
            win.show()
            app.processEvents()
            self.assertEqual(win.scan_url, '')
            warn.assert_called()
            win.open_phone_scanner()
            self.assertGreaterEqual(warn.call_count, 2)
            win.close()
            app.processEvents()
        self.assertIsNone(db.current_user())
        with self.assertRaises(PermissionError):
            db._require_admin('after actual window close')


if __name__ == '__main__':
    unittest.main(verbosity=2)
