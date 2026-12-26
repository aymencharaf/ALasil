"""One source/loopback verification case, NOT an Android/USB/camera test."""
from pathlib import Path
import http.client
import json
import os
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
os.environ['APPDATA']=tempfile.mkdtemp(prefix='alasil_rotation_validation_')
import database as db
import scanner_server as scanner


class ScannerRotationValidation(unittest.TestCase):
    def test_SC01_manual_rotation_boundary_and_duplicate_delivery(self):
        with tempfile.TemporaryDirectory(prefix='alasil_rotation_fixture_') as tmp:
            db.set_db_path(Path(tmp)/'isolated.db')
            db.set_current_user(None)
            db.init_db()
            with patch.object(scanner,'PORT',0):
                try:
                    scanner.start()
                    original=scanner.TOKEN
                    port=scanner._server.server_port
                    def post(token,code):
                        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                        try:
                            conn.request('POST','/scan?token='+token,json.dumps({'code':code}),{'Content-Type':'application/json'})
                            result=conn.getresponse()
                            status=result.status
                            result.read()
                            return status
                        finally:
                            conn.close()
                    self.assertEqual(post(original,'ROTATION-01'),200)
                    self.assertEqual(post(original,'ROTATION-01'),200)
                    self.assertEqual(scanner.poll_codes(),['ROTATION-01'])
                    replacement=secrets.token_urlsafe(18)
                    db.set_setting('scan_token',replacement)
                    self.assertTrue(scanner.start().endswith('?t='+original))
                    self.assertEqual(post(replacement,'ROTATION-02'),403)
                    self.assertEqual(post(original,'ROTATION-02'),200)
                    self.assertEqual(scanner.poll_codes(),['ROTATION-02'])
                    scanner.stop()
                    scanner.start()
                    port=scanner._server.server_port
                    self.assertEqual(post(original,'ROTATION-03'),403)
                    self.assertEqual(post(replacement,'ROTATION-03'),200)
                    self.assertEqual(scanner.poll_codes(),['ROTATION-03'])
                finally:
                    scanner.stop()


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ScannerRotationValidation))
    evidence={'scope':'Linux real loopback HTTP on temporary listener, not physical Android',
              'cases_run':result.testsRun,'successful':result.wasSuccessful(),
              'automatic_time_expiry_implemented':False,'token_values_logged':False,
              'verified_checks_if_success':['one queue delivery for two immediate identical scans',
                  'live server credential remains stable after DB setting change',
                  'replacement rejected before listener restart',
                  'previous credential rejected after listener restart',
                  'replacement accepted after listener restart'] if result.wasSuccessful() else []}
    Path(__file__).with_name('scanner_rotation_results.json').write_text(json.dumps(evidence,indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
