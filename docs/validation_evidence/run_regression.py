"""Read-only-to-source validation runner; capture in memory and redact before logs.

Does not change tests, suppress failures, create vendor keys, or build/release.
Requires the existing Linux Qt/offscreen test environment. Windows acceptance
must be done separately on native Windows without these test stubs.
"""
from pathlib import Path
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(__file__).resolve().parent


def redact(text):
    private = bool(re.search(r'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',text))
    text = re.sub(r'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',
                  '[PRIVATE MATERIAL REDACTED]',text,flags=re.S)
    text,n = re.subn(r'([?&](?:t|token)=)[^\s\"\'<>]*',r'\1[REDACTED]',text)
    text = re.sub(r'\bAL2\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+','[AL2 TOKEN REDACTED]',text)
    text = text.replace(str(Path.home()/'.alasil_vendor'),'<VENDOR_DIR>')
    return text,{'url_credentials_redacted':n,'private_material_detected':private}


def main():
    out = EVIDENCE/'regression_logs'
    out.mkdir(exist_ok=True)
    vendor_present = (Path.home()/'.alasil_vendor'/'ed25519_private.pem').is_file()
    results=[]
    for test in sorted((ROOT/'tests').glob('_*.py')):
        env=os.environ.copy()
        env['APPDATA']=tempfile.mkdtemp(prefix='alasil_validation_regression_')
        env['QT_QPA_PLATFORM']='offscreen'
        env['QT_QPA_FONTDIR']='/usr/share/fonts/truetype/dejavu'
        env['PYTHONDONTWRITEBYTECODE']='1'
        env['LD_LIBRARY_PATH']=str(ROOT/'_stubs')
        env.pop('PYTHONOPTIMIZE',None)  # assertions must remain enabled
        start=time.monotonic()
        try:
            run=subprocess.run([sys.executable,'-u',str(test)],cwd=ROOT,env=env,
                               stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
            raw=run.stdout.decode('utf-8','replace')
            rc=run.returncode
        except subprocess.TimeoutExpired as failure:
            raw=(failure.stdout or b'').decode('utf-8','replace')
            rc=124
        text,redactions=redact(raw)
        # Only sanitized text goes to disk. No raw subprocess log is persisted.
        (out/(test.stem+'.log')).write_text(text)
        status='PASS' if rc==0 else 'FAIL'
        reason=None
        if (rc!=0 and not vendor_present and
            ((test.name=='_license_test.py' and 'FAIL: seller tool issues an AL2 token' in text)
             or (test.name=='_license_key_rotation_test.py' and 'STOP:' in text and 'FAIL:' in text))):
            status='BLOCKED'
            reason='Registered vendor signing key not provided; raw nonzero exit retained, no production-license logic verdict.'
        executed=re.search(r'Ran (\d+) tests? in ',text)
        results.append({'file':test.name,'sha256':hashlib.sha256(test.read_bytes()).hexdigest(),
                        'exit_code':rc,'classification':status,'reason':reason,
                        'elapsed_seconds':round(time.monotonic()-start,2),
                        'named_unittest_cases_run':int(executed.group(1)) if executed else None,
                        'log':str((out/(test.stem+'.log')).relative_to(ROOT)),
                        'redaction':redactions})
        print(test.name,rc,status,flush=True)
    summary={'files_run':len(results),'pass_files':sum(r['classification']=='PASS' for r in results),
             'blocked_files':sum(r['classification']=='BLOCKED' for r in results),
             'failed_files':sum(r['classification']=='FAIL' for r in results),
             'nonzero_process_exits':sum(r['exit_code']!=0 for r in results),
             'named_unittest_cases_run':sum(r['named_unittest_cases_run'] or 0 for r in results),
             'legacy_script_files':sum(r['named_unittest_cases_run'] is None for r in results),
             'all_regression_passed':all(r['exit_code']==0 for r in results),
             'scope':'Linux source/offscreen with native stubs; not installed Windows or physical hardware',
             'results':results}
    (EVIDENCE/'regression_results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print({k:v for k,v in summary.items() if k!='results'})
    return 0 if summary['all_regression_passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
