# -*- coding: utf-8 -*-
"""إعدادات جهاز الدفع — مفاتيح pterm.* (ملف JSON · بلا قواعد بيانات · بلا تبعيات).

التصميم (المرحلة3A):
· كل مفتاح يبدأ بـ"pterm." وله قيمة افتراضية ودالة تحقق — مفتاح غير
  معروف مرفوض (لا مفاتيح صامتة في الملف)
· التحقق يحدث عند الكتابة **وعند القراءة** — ملف معدَّل يدوياً بقيمة
  خاطئة يُرفض بـConfigError ولا يمر صامتاً
· الحفظ ذرّي (ملف مؤقت + os.replace) — لا ملف ناقص عند الانقطاع
· batch (set_many) ذرّي: قيمة خاطئة واحدة = لا تغيير إطلاقاً
· لا استيراد من database.py ولا Qt — ملف عادي بمسار يحدده المستدعي
  (الاختيارية: لا ملف حتى يُستدعى set() — الاستيراد بلا آثار جانبية)

المفاتيح (مع المزامنة مع adapters.register_builtins عند الإضافة):
  pterm.enabled         bool   تفعيل نظام الدفع            (True)
  pterm.adapter         str    معرّف الجهاز المفضّل         ("manual")
  pterm.transport       str    وسيلة الاتصال: tcp | serial   ("tcp")
  pterm.host            str    بوابة TCP (فارغ = غير محدد)  ("")
  pterm.port            int   0 = غير محدد · 1..65535       (0)
  pterm.serial_port     str    منفذ Serial (فارغ = غير)     ("")
  pterm.baudrate        int    1..10_000_000                (9600)
  pterm.timeout_s       float  >0 و ≤300 ثانية             (60.0)
  pterm.currency        str    عملة ISO-4217 (3 أحرف)      ("DZD")
  pterm.terminal_id     str    معرّف الجهاز (1..64 أو فارغ) ("")
  pterm.production_mode bool   وضع الإنتاج (يحجب المحاكي)  (True)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, Tuple

__all__ = ["ConfigError", "ConfigStore", "DEFAULTS", "KNOWN_ADAPTERS",
           "KEYS"]

_PREFIX = "pterm."

#: يجب أن تبقى متطابقة مع adapters.register_builtins
KNOWN_ADAPTERS = ("manual", "simulator", "ingenico", "verifone", "pax")


class ConfigError(Exception):
    """قيمة أو مفتاح إعدادات غير صالح — الرسالة تحدد المفتاح والقاعدة."""


def _is_bool(v: Any) -> bool:
    return isinstance(v, bool)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _v_bool(key: str) -> Callable[[Any], bool]:
    def _check(v: Any) -> bool:
        if not _is_bool(v):
            raise ConfigError(
                f"{key}: يتطلب قيمة منطقية (True/False) / "
                f"booléen requis: {v!r}")
        return v
    return _check


def _v_adapter(v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ConfigError(f"pterm.adapter: معرّف غير فارغ مطلوب / identifiant requis: {v!r}")
    if v not in KNOWN_ADAPTERS:
        raise ConfigError(
            f"pterm.adapter: معرّف غير معروف {v!r} — المسموح: "
            f"{', '.join(KNOWN_ADAPTERS)} / identifiant inconnu")
    return v


def _v_host(v: Any) -> str:
    if not isinstance(v, str):
        raise ConfigError(f"pterm.host: نص مطلوب / chaîne requise: {v!r}")
    if not v:
        return v
    if len(v) > 253 or not re.fullmatch(r"[A-Za-z0-9._\-]+", v):
        raise ConfigError(
            f"pterm.host: اسم مضيف غير صالح (حروف/أرقام/.-_ فقط) / "
            f"hôte invalide: {v!r}")
    return v


def _v_port(v: Any) -> int:
    if not _is_int(v):
        raise ConfigError(f"pterm.port: عدد صحيح مطلوب / entier requis: {v!r}")
    if v != 0 and not (1 <= v <= 65535):
        raise ConfigError(
            f"pterm.port: 0 (غير محدد) أو 1..65535 فقط / "
            f"0 ou 1..65535: {v}")
    return v


def _v_serial(v: Any) -> str:
    if not isinstance(v, str):
        raise ConfigError(f"pterm.serial_port: نص مطلوب / chaîne requise: {v!r}")
    if not v:
        return v
    if len(v) > 64 or any(ch.isspace() for ch in v) or not v.isprintable():
        raise ConfigError(
            f"pterm.serial_port: مسار غير صالح (بلا مسافات · ≤64) / "
            f"chemin invalide: {v!r}")
    return v


def _v_baudrate(v: Any) -> int:
    if not _is_int(v):
        raise ConfigError(f"pterm.baudrate: عدد صحيح مطلوب / entier requis: {v!r}")
    if not (1 <= v <= 10_000_000):
        raise ConfigError(f"pterm.baudrate: 1..10_000_000 / plage 1..10000000: {v}")
    return v


def _v_transport(v: Any) -> str:
    if v not in ("tcp", "serial"):
        raise ConfigError(
            f"pterm.transport: 'tcp' أو 'serial' فقط / tcp ou serial: {v!r}")
    return v


def _v_timeout(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ConfigError(f"pterm.timeout_s: رقم مطلوب / nombre requis: {v!r}")
    f = float(v)
    if not (0 < f <= 300):
        raise ConfigError(f"pterm.timeout_s: >0 و ≤300 ثانية / >0 et ≤300 s: {v!r}")
    return f


def _v_currency(v: Any) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"[A-Z]{3}", v):
        raise ConfigError(
            f"pterm.currency: عملة ISO-4217 بثلاثة أحرف كبار / "
            f"devise ISO-4217 (3 majuscules): {v!r}")
    return v


def _v_terminal_id(v: Any) -> str:
    if not isinstance(v, str):
        raise ConfigError(f"pterm.terminal_id: نص مطلوب / chaîne requise: {v!r}")
    if not v:
        return v
    if v != v.strip() or not (1 <= len(v) <= 64):
        raise ConfigError(
            f"pterm.terminal_id: 1..64 حرف بلا حواف فارغة / "
            f"1..64 sans espaces de bord: {v!r}")
    return v


#: المفتاح → (الافتراضي، المُتحقِّق)
SCHEMA: Dict[str, Tuple[Any, Callable[[Any], Any]]] = {
    "pterm.enabled": (True, _v_bool("pterm.enabled")),
    "pterm.adapter": ("manual", _v_adapter),
    "pterm.transport": ("tcp", _v_transport),
    "pterm.host": ("", _v_host),
    "pterm.port": (0, _v_port),
    "pterm.serial_port": ("", _v_serial),
    "pterm.baudrate": (9600, _v_baudrate),
    "pterm.timeout_s": (60.0, _v_timeout),
    "pterm.currency": ("DZD", _v_currency),
    "pterm.terminal_id": ("", _v_terminal_id),
    "pterm.production_mode": (True, _v_bool("pterm.production_mode")),
}

KEYS = tuple(SCHEMA.keys())
DEFAULTS: Dict[str, Any] = {k: dflt for k, (dflt, _v) in SCHEMA.items()}


def _validate_key(key: Any) -> str:
    if not isinstance(key, str) or key not in SCHEMA:
        raise ConfigError(
            f"مفتاح إعدادات غير معروف: {key!r} — الصيغة pterm.* "
            f"ومفاتيح معتمدة: {', '.join(KEYS)} / clé inconnue")
    return key


class ConfigStore:
    """تخزين إعدادات pterm.* في ملف JSON بمسار ممرَّر (بلا قواعد بيانات)."""

    def __init__(self, path: Any):
        if not path or not str(path).strip():
            raise ConfigError("مسار ملف الإعدادات إلزامي / chemin requis")
        self.path = str(path)

    # —— قراءة/كتابة ——
    def _load(self) -> Dict[str, Any]:
        p = Path(self.path)
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(
                f"ملف إعدادات تالف / fichier corrompu "
                f"({self.path}): {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(
                f"ملف إعدادات يجب أن يكون كائناً (مفاتيح→قيم) / "
                f"fichier doit être un objet clé→valeur: {self.path}")
        for k, v in data.items():          # تحقق القراءة أيضاً
            _validate_key(k)
            try:
                SCHEMA[k][1](v)
            except ConfigError as exc:
                raise ConfigError(
                    f"قيمة غير صالحة في الملف / valeur invalide: {exc}") from exc
        return data

    def _save(self, data: Dict[str, Any]) -> None:
        p = Path(self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8")
        os.replace(tmp, p)                 # ذرّي: لا ملف ناقص

    # —— الواجهة ——
    def get(self, key: str) -> Any:
        _validate_key(key)
        return self._load().get(key, SCHEMA[key][0])

    def as_dict(self) -> Dict[str, Any]:
        merged = dict(DEFAULTS)
        merged.update(self._load())
        return merged

    def set(self, key: str, value: Any) -> None:
        self.set_many({key: value})

    def set_many(self, mapping: Dict[str, Any]) -> None:
        if not isinstance(mapping, dict) or not mapping:
            raise ConfigError("set_many يتطلب كائناً غير فارغاً / objet non vide")
        validated: Dict[str, Any] = {}
        for k, v in mapping.items():       # تحقق الكل أولاً — ذرّي
            _validate_key(k)
            validated[k] = SCHEMA[k][1](v)
        data = self._load()
        data.update(validated)
        self._save(data)

    def reset(self, key: str) -> None:
        """إرجاع مفتاح لقيمته الافتراضية (حذفه من الملف)."""
        _validate_key(key)
        data = self._load()
        if key in data:
            del data[key]
            self._save(data)
