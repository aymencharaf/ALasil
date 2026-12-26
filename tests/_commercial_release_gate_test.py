"""Source/packaging safety + isolated Ed25519 functional checks, not release approval."""
import ast
from datetime import date, timedelta
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'ALASIL ACTIV')]
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='alasil_commercial_gate_')
import license as lic
import license_gen as vendor
from tools.release_guard import assert_client_entries, check_directory


class CommercialGate(unittest.TestCase):
    def test_startup_dpi_policy_precedes_application_and_trial_copy_is_dynamic(self):
        source = (ROOT/'main.py').read_text()
        tree = ast.parse(source)
        entry = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        calls = [n for n in ast.walk(entry) if isinstance(n, ast.Call)]
        dpi = next(n.lineno for n in calls if ast.unparse(n.func) == 'QApplication.setHighDpiScaleFactorRoundingPolicy')
        app = next(n.lineno for n in calls if ast.unparse(n.func) == 'QApplication')
        self.assertLess(dpi, app)
        self.assertNotIn('انتهت الفترة التجريبية (3 أيام)', source)
        self.assertIn('{license_mod.TRIAL_DAYS} يوماً', source)

    def test_client_spec_enforces_analysis_guard_and_no_vendor_modules(self):
        src = (ROOT/'ALASIL POS.spec').read_text()
        ast.parse(src)
        self.assertIn('assert_client_entries(list(a.scripts)', src)
        self.assertIn('"license_gen"', src)
        self.assertIn('"tests"', src)
        # Match the script's explicit data inputs, not a broad repository copy.
        self.assertNotIn('(".", ".")', src)
        self.assertNotIn('ALASIL ACTIV', src)

    def test_client_guard_rejects_vendor_data_and_actual_key_bytes(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        with tempfile.TemporaryDirectory(prefix='alasil_bundle_check_') as tmp:
            root = Path(tmp)
            (root/'styles.qss').write_text('/* safe */')
            self.assertEqual(check_directory(root), 1)
            for name in ('license_gen.py', 'ALASIL ACTIV/tool.py', 'ed25519_private.pem', 'alasil.db', 'license.json', '.env', 'tests/fixture.py'):
                with self.assertRaises(RuntimeError, msg=name):
                    assert_client_entries([(name, str(root/'styles.qss'), 'DATA')])
            key = Ed25519PrivateKey.generate()
            blob = root/'disguised.dat'
            blob.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            with self.assertRaises(RuntimeError):
                check_directory(root)

    def test_vendor_corrupt_key_is_never_overwritten_and_creation_is_private(self):
        with tempfile.TemporaryDirectory(prefix='alasil_vendor_safety_') as tmp:
            target = Path(tmp)/'vendor.pem'
            original = secrets.token_bytes(64)
            target.write_bytes(original)
            with self.assertRaises(RuntimeError):
                vendor.ensure_vendor_key(target)
            self.assertEqual(target.read_bytes(), original)
            target.unlink()
            key, path = vendor.ensure_vendor_key(target)
            self.assertEqual(path, target)
            self.assertIsNotNone(key)
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(vendor.public_key_b64(vendor.ensure_vendor_key(target)[0]), vendor.public_key_b64(key))

    def test_isolated_signed_plans_binding_expiry_and_corrupt_state(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        original = dict(lic.PUBLIC_KEYS)
        key = Ed25519PrivateKey.generate()
        with patch.dict(lic.PUBLIC_KEYS, {'GATE-TEST-ONLY': vendor.public_key_b64(key)}):
            for plan in lic.PLANS:
                token, error = vendor.issue_token(lic.machine_id(), plan, years=3, key=key, today=date(2026, 1, 1))
                self.assertIsNone(error)
                self.assertTrue(token.startswith('AL2.'))
                payload, status, _ = lic.verify_token(token, today=date(2026, 1, 1))
                self.assertEqual(status, 'valid')
                self.assertEqual(payload['plan'], plan)
                self.assertEqual(lic.verify_token(token, device='OTHER', today=date(2026, 1, 1))[1], 'device_mismatch')
                if payload['expires']:
                    expiry = date.fromisoformat(payload['expires'])
                    self.assertEqual(lic.verify_token(token, today=expiry)[1], 'valid')
                    self.assertEqual(lic.verify_token(token, today=expiry+timedelta(days=1))[1], 'expired')
                else:
                    self.assertEqual(plan, 'lifetime')
            lic.APP_DIR.mkdir(parents=True, exist_ok=True)
            lic.LICENSE_FILE.write_text(json.dumps({'first_run': date.today().isoformat(), 'token': ['not-a-token'], 'activated': True}))
            self.assertFalse(lic.is_activated())
            self.assertFalse(lic.activate(123)[0])
            self.assertEqual(lic.verify_token('x'*16385)[1], 'invalid')
        self.assertEqual(lic.PUBLIC_KEYS, original)
        self.assertNotIn('GATE-TEST-ONLY', (ROOT/'license.py').read_text())

    def test_expired_license_does_not_modify_customer_database(self):
        import hashlib
        import sqlite3
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key = Ed25519PrivateKey.generate()
        lic.APP_DIR.mkdir(parents=True, exist_ok=True)
        database_path = lic.APP_DIR/'license_gate_fixture.db'
        connection = sqlite3.connect(database_path)
        connection.execute('CREATE TABLE customer_fixture(value TEXT)')
        connection.execute('INSERT INTO customer_fixture VALUES (?)', ('must survive',))
        connection.commit()
        connection.close()
        before = hashlib.sha256(database_path.read_bytes()).hexdigest()
        with patch.dict(lic.PUBLIC_KEYS, {'GATE-EXPIRY-ONLY': vendor.public_key_b64(key)}):
            issued = date.today()-timedelta(days=400)
            token, error = vendor.issue_token(lic.machine_id(), 'annual', key=key, today=issued)
            self.assertIsNone(error)
            lic.LICENSE_FILE.write_text(json.dumps({'first_run': issued.isoformat(), 'token': token, 'activated': True}))
            self.assertFalse(lic.is_activated())
            self.assertTrue(lic.activation_required())
            self.assertEqual(lic.activation_status()['token_status'], 'expired')
            self.assertFalse(lic.activate(token)[0])
        self.assertEqual(hashlib.sha256(database_path.read_bytes()).hexdigest(), before)
        database_path.unlink()

    def test_tpe_exception_text_not_persisted_and_unknown_never_resent(self):
        from payment_terminal.base import PaymentRequest, TransportError, PaymentStatus, RetryRequiresQueryError
        from payment_terminal.simulator import SimulatorAdapter
        from payment_terminal.manager import TerminalManager
        from payment_terminal.checkout import payments_store
        marker = secrets.token_urlsafe(24)
        class FailureAdapter(SimulatorAdapter):
            calls = 0
            def purchase(self, request):
                self.calls += 1
                raise TransportError(marker)
        with tempfile.TemporaryDirectory(prefix='alasil_tpe_privacy_') as tmp:
            store = payments_store(tmp)
            adapter = FailureAdapter()
            manager = TerminalManager(adapter, allow_non_production=True, store=store)
            request = PaymentRequest(100, 'privacy-check')
            session = manager.purchase(request)
            self.assertEqual(session.status, PaymentStatus.UNKNOWN)
            self.assertNotIn(marker, session.message)
            self.assertNotIn(marker, store.get('privacy-check')['message'])
            with self.assertRaises(RetryRequiresQueryError):
                manager.purchase(request)
            self.assertEqual(adapter.calls, 1)
            reopened = TerminalManager(adapter, allow_non_production=True, store=store)
            with self.assertRaises(RetryRequiresQueryError):
                reopened.purchase(request)
            self.assertEqual(adapter.calls, 1)

    def test_thermal_qr_has_deterministic_accessible_label(self):
        import receipt
        sale, items = receipt.sample_sale()
        # This Base64 contains no incidental "qr" substring. The previous
        # thermal template made an existing acceptance assertion random.
        with patch.object(receipt, '_qr', return_value='data:image/png;base64,AAAA'):
            html = receipt.thermal_receipt_html(sale, items)
        self.assertIn("alt='QR'", html)
        self.assertIn('<img', html)

    def test_receipts_escape_stored_text_and_confine_export_paths(self):
        import receipt
        sale, items = receipt.sample_sale()
        marker = '<script>alert(1)</script>'
        for field in ('invoice_no', 'created_at', 'status', 'payment_method'):
            sale[field] = marker
        items[0]['name'] = marker
        with patch.object(receipt, '_store', return_value={'name': marker, 'city': marker, 'phone': marker}), patch.object(receipt, '_qr', return_value=''):
            for template in receipt.TEMPLATES:
                html = receipt.receipt_html(sale, items, marker, template=template['id'])
                self.assertNotIn('<script>', html)
                self.assertIn('&lt;script&gt;', html)
            html = receipt.thermal_receipt_html(sale, items, marker)
            self.assertNotIn('<script>', html)
            self.assertIn('&lt;script&gt;', html)
        for name in ('../../outside', '..\\outside', 'C:\\outside', 'CON', 'NUL.txt', marker):
            path = receipt._invoice_path(name, '.html')
            self.assertEqual(path.parent, receipt.ASSETS)
            self.assertNotIn('\\', path.name)
        self.assertEqual(receipt._invoice_path('INV-123', '.html').name, 'INV-123.html')


if __name__ == '__main__':
    unittest.main(verbosity=2)
