"""Verification ONLY: synthetic SQLite fixtures; never modifies runtime code.

Run from repository root using .venv/bin/python. Results contain only booleans,
counts, digests, exception class names and timings. Databases live in temp dirs.
A narrowly scoped injected backup callback verifies SQLite's partial-write
rollback; this is NOT an OS crash/power-failure/Windows test.
"""
from pathlib import Path
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='alasil_validation_appdata_')
import database as db

EVIDENCE = Path(__file__).resolve().parent
OBSERVATIONS = {}
REAL_CONNECT = sqlite3.connect


def snapshot(path):
    con = REAL_CONNECT(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
    try:
        tables = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        content = {}
        for table in tables:
            quoted = '"'+table.replace('"', '""')+'"'
            rows = con.execute('SELECT * FROM '+quoted).fetchall()
            content[table] = sorted(json.dumps(row, ensure_ascii=False, default=str) for row in rows)
        schema = con.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        raw = json.dumps([schema,content],sort_keys=True,ensure_ascii=False).encode()
        return {
            'logical_sha256': hashlib.sha256(raw).hexdigest(),
            'counts': {t:len(content.get(t,[])) for t in ('products','customers','users','sales','sale_items','purchases','suppliers','expenses')},
            'integrity': con.execute('PRAGMA integrity_check').fetchone()[0],
            'foreign_key_violations': len(con.execute('PRAGMA foreign_key_check').fetchall()),
        }
    finally:
        con.close()


def clone(source, target):
    src = REAL_CONNECT(str(source))
    dst = REAL_CONNECT(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


class BackupRestoreValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='alasil_backup_validation_')
        cls.root = Path(cls.work.name)
        cls.template = cls.root/'synthetic-template.db'
        db.set_db_path(cls.template)
        db.set_current_user(None)
        db.init_db()
        conn = db.get_conn()
        try:
            category = conn.execute('SELECT id FROM categories ORDER BY id LIMIT 1').fetchone()[0]
            user = conn.execute('SELECT id FROM users ORDER BY id LIMIT 1').fetchone()[0]
        finally:
            conn.close()
        db.upsert_product({'sku':'VALIDATION-01','barcode':'9900000000001',
                           'name_ar':'منتج اختبار اصطناعي','name_fr':'Synthetic validation product',
                           'category_id':category,'price':25.0,'cost':10.0,
                           'stock':40,'unit':'قطعة','emoji':'','price_locked':0})
        product = db.find_by_barcode('9900000000001')
        db.upsert_customer({'name':'Synthetic customer','phone':'','national_id':'','address':'','city':'','credit_limit':1000,'notes':'validation only'})
        supplier = db.upsert_supplier({'name':'Synthetic supplier','phone':'','address':'','notes':'validation only'})
        db.save_purchase(supplier,[{'id':product['id'],'name':product['name_ar'],'qty':5,'cost':10}],paid=50)
        db.save_sale(user,[{'id':product['id'],'name':product['name_ar'],'qty':2,'price':25}],
                     subtotal=50,discount=0,tax=0,total=50,paid=50,change=0,method='cash')
        db.add_expense('Validation expense',1,'synthetic only')
        db.set_setting('store_name','SYNTHETIC VALIDATION STORE')
        cls.template_state = snapshot(cls.template)
        if cls.template_state['integrity'] != 'ok' or cls.template_state['foreign_key_violations']:
            raise RuntimeError('Invalid synthetic fixture')

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setUp(self):
        self.folder = self.root/self._testMethodName
        self.folder.mkdir()
        self.current = self.folder/'current.db'
        self.backup = self.folder/'snapshot.db'
        clone(self.template,self.current)
        db.set_db_path(self.current)
        db.set_current_user(None)  # explicit trusted verification fixture

    def observe(self, **values):
        OBSERVATIONS[self._testMethodName] = values

    def assert_state(self,path,expected):
        observed = snapshot(path)
        self.assertEqual(observed,expected)
        self.assertEqual(observed['integrity'],'ok')
        self.assertEqual(observed['foreign_key_violations'],0)
        return observed

    def test_BR01_create_backup(self):
        expected = snapshot(self.current)
        returned = db.backup_db(self.backup)
        self.assertEqual(returned,self.backup)
        self.assertTrue(self.backup.is_file())
        self.assertGreater(self.backup.stat().st_size,0)
        self.assert_state(self.backup,expected)
        self.observe(backup_created=True,verified_state=expected)

    def test_BR02_integrity_and_schema_counts(self):
        db.backup_db(self.backup)
        state = snapshot(self.backup)
        self.assertEqual(state['integrity'],'ok')
        self.assertEqual(state['foreign_key_violations'],0)
        for key in ('products','customers','users','sales','sale_items','suppliers','purchases','expenses'):
            self.assertGreater(state['counts'][key],0)
        self.observe(verified_state=state)

    def test_BR03_restore_exact_logical_content(self):
        expected = snapshot(self.current)
        db.backup_db(self.backup)
        db.set_setting('validation.marker','changed after backup')
        changed = snapshot(self.current)
        self.assertNotEqual(changed['logical_sha256'],expected['logical_sha256'])
        db.restore_db(self.backup)
        restored = self.assert_state(self.current,expected)
        self.assert_state(self.current.with_suffix('.before_restore.db'),changed)
        self.observe(before_mutation=expected,before_restore=changed,after_restore=restored,
                     original_before_restore_preserved=True)

    def test_BR04_backup_captures_uncheckpointed_source_wal(self):
        live = db.get_conn()
        try:
            live.execute('PRAGMA wal_autocheckpoint=0')
            live.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('validation.wal','committed in WAL')")
            live.commit()
            wal = Path(str(self.current)+'-wal')
            self.assertTrue(wal.exists() and wal.stat().st_size>0)
            expected = snapshot(self.current)
            db.backup_db(self.backup)
            self.assert_state(self.backup,expected)
            self.observe(nonempty_live_wal=True,backup_matches_committed_data=True,verified_state=expected)
        finally:
            live.close()

    def test_BR05_restore_into_live_wal_destination(self):
        expected = snapshot(self.current)
        db.backup_db(self.backup)
        live = db.get_conn()
        try:
            live.execute('PRAGMA wal_autocheckpoint=0')
            live.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('validation.wal','destination changed in WAL')")
            live.commit()
            self.assertGreater(Path(str(self.current)+'-wal').stat().st_size,0)
            before = snapshot(self.current)
            db.restore_db(self.backup)
            self.assert_state(self.current,expected)
            self.assert_state(self.current.with_suffix('.before_restore.db'),before)
            self.assertIsNone(live.execute("SELECT value FROM settings WHERE key='validation.wal'").fetchone())
            self.observe(live_connection_observes_restored_data=True,original_wal_state_preserved=True,
                         verified_state=expected)
        finally:
            live.close()

    def test_BR06_restore_in_separate_process_after_connections_closed(self):
        expected = snapshot(self.current)
        db.backup_db(self.backup)
        db.set_setting('validation.marker','before closed-process restore')
        # All db helper connections have closed. The child opens/restores anew.
        run = subprocess.run([sys.executable,str(Path(__file__).resolve()),'--restore-child',
                              str(self.current),str(self.backup)],cwd=ROOT,capture_output=True,text=True,timeout=35)
        self.assertEqual(run.returncode,0,'separate-process restore failed')
        self.assert_state(self.current,expected)
        self.observe(separate_python_process_exit=run.returncode,connections_closed_before_restore=True,
                     verified_state=expected,windows_installed_app_test=False)

    def test_BR07_corrupt_and_missing_sources_preserve_original(self):
        before = snapshot(self.current)
        corrupt = self.folder/'corrupt.db'
        corrupt.write_bytes(b'not a SQLite database')
        for source in (corrupt,self.folder/'does-not-exist.db'):
            with self.assertRaises(Exception):
                db.restore_db(source)
            self.assert_state(self.current,before)
        self.observe(corrupt_rejected=True,missing_rejected=True,original_preserved=True,verified_state=before)

    def test_BR08_busy_destination_failure_preserves_original(self):
        db.backup_db(self.backup)
        db.set_setting('validation.marker','busy destination original')
        before = snapshot(self.current)
        blocker = db.get_conn()
        started = time.monotonic()
        try:
            blocker.execute('BEGIN IMMEDIATE')  # actual independent SQLite writer lock
            with self.assertRaises(Exception) as error:
                db.restore_db(self.backup)
        finally:
            blocker.rollback()
            blocker.close()
        self.assert_state(self.current,before)
        self.assert_state(self.current.with_suffix('.before_restore.db'),before)
        self.observe(actual_sqlite_write_lock=True,exception_type=type(error.exception).__name__,
                     elapsed_seconds=round(time.monotonic()-started,2),original_preserved=True,
                     recovery_copy_preserved=True,verified_state=before)

    def test_BR09_unwritable_recovery_target_preserves_original(self):
        db.backup_db(self.backup)
        db.set_setting('validation.marker','original before filesystem failure')
        before = snapshot(self.current)
        # A directory at the recovery-file path creates a real filesystem error,
        # independent of root/non-root permission semantics in this Linux sandbox.
        self.current.with_suffix('.before_restore.db').mkdir()
        with self.assertRaises(Exception) as error:
            db.restore_db(self.backup)
        self.assert_state(self.current,before)
        self.observe(actual_filesystem_error=True,exception_type=type(error.exception).__name__,
                     original_preserved=True,verified_state=before)

    def test_BR10_injected_midwrite_failure_rolls_back_destination(self):
        db.backup_db(self.backup)
        db.set_setting('validation.marker','original before partial backup')
        before = snapshot(self.current)
        callbacks = []
        class InjectedRestoreFailure(RuntimeError):
            pass
        class FaultConnection(sqlite3.Connection):
            def backup(connection,target,**kwargs):
                if '.restore.tmp?mode=ro' in connection.verification_path and target.verification_path == str(self.current):
                    def abort_after_first_page(status,remaining,total):
                        callbacks.append({'remaining_pages':remaining,'total_pages':total})
                        if remaining>0:
                            raise InjectedRestoreFailure('controlled verification fault')
                    return super(FaultConnection,connection).backup(target,pages=1,progress=abort_after_first_page)
                return super(FaultConnection,connection).backup(target,**kwargs)
        def connect(path,*args,**kwargs):
            kwargs['factory'] = FaultConnection
            con = REAL_CONNECT(path,*args,**kwargs)
            con.verification_path = str(path)
            return con
        with patch.object(sqlite3,'connect',connect):
            with self.assertRaises(InjectedRestoreFailure):
                db.restore_db(self.backup)
        self.assertTrue(callbacks and callbacks[0]['remaining_pages']>0)
        self.assert_state(self.current,before)
        self.assert_state(self.current.with_suffix('.before_restore.db'),before)
        self.observe(controlled_callback_fault=True,partial_copy_observed=callbacks[0],
                     original_preserved=True,recovery_copy_preserved=True,verified_state=before,
                     physical_power_failure_test=False)


class EvidenceResult(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.events=[]
    def addSuccess(self,test):
        super().addSuccess(test)
        self.events.append({'case':test._testMethodName,'status':'PASS'})
    def addFailure(self,test,err):
        super().addFailure(test,err)
        self.events.append({'case':test._testMethodName,'status':'FAIL','exception_type':err[0].__name__})
    def addError(self,test,err):
        super().addError(test,err)
        self.events.append({'case':getattr(test,'_testMethodName',str(test)),'status':'ERROR','exception_type':err[0].__name__})


if __name__=='__main__':
    if '--restore-child' in sys.argv:
        try:
            db.set_db_path(Path(sys.argv[-2]))
            db.set_current_user(None)
            db.restore_db(Path(sys.argv[-1]))
            raise SystemExit(0)
        except Exception:
            raise SystemExit(1)  # no exception text or data in child output
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(BackupRestoreValidation)
    result=unittest.TextTestRunner(verbosity=2,resultclass=EvidenceResult).run(suite)
    (EVIDENCE/'backup_restore_results.json').write_text(json.dumps({
        'scope':'Linux synthetic SQLite validation, not Windows installation/disaster recovery',
        'cases_run':result.testsRun,'successful':result.wasSuccessful(),'events':result.events,
        'observations':OBSERVATIONS},ensure_ascii=False,indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
