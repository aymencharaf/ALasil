"""Quick check: key-not-found message quality + candidates logic (offscreen)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ALASIL ACTIV"))

import license_gen as lg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    (fails.append(f"FAIL {name} {extra}") if not cond else print(f"ok: {name}"))


# candidates: 3 paths, all under app_folder
cands = lg.private_key_candidates()
check("3 candidates", len(cands) == 3, str(cands))
check("first is beside exe/script",
      cands[0] == lg.app_folder() / "license_private.pem")

# private_key_path finds the real key in source mode
p = lg.private_key_path()
check("real key found in source mode", p.name == "license_private.pem" and p.exists(), str(p))

# message content
msg = lg.key_not_found_message()
check("message lists all 3 paths", all(str(x) in msg for x in cands))
check("message mentions exe name", "ALASIL_License_Gen.exe" in msg)
check("message explains GitHub security", "GitHub" in msg and "أمنية" in msg)
check("message gives action", "انسخ" in msg and "أعد التشغيل" in msg)
check("message not empty lines broken", "\n•" in msg)

# not-found branch: simulate missing key (message path still renders)
lg.private_key_path = lambda: cands[0].parent / "__missing__.pem"
check("missing path -> not exists", not lg.private_key_path().exists())
check("message still valid when missing", "license_private.pem" in lg.key_not_found_message())

print("=== KEYMSG RESULT ===")
print("ALL OK" if not fails else "\n".join(fails))
sys.exit(1 if fails else 0)
