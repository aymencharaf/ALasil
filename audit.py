# -*- coding: utf-8 -*-
"""سجل التدقيق الحرج (المرحلةF · §11).

العقد:
· **لا دوال حذف إطلاقاً** — السجل يبقى حتى لو حُذف مستخدم (شرط4.12: بلا FK)
· **لقطة username** وقت التنفيذ (شرط4.11) — لا ربط بجدول users
· **correlation_id مولَّد لكل عملية** (شرط4.10) — يجمع صفوف الحدث الواحد
· **لا أسرار**: لا كلمات مرور · لا بيانات دفع (PAN/CVV/PIN) — نصوص JSON
  من نُسجها فقط (مفاتيح إعدادات وقيم غير حساسة ومسارات عامة)
· **معاملة المستدعي**: `audit(conn, …)` يكتب داخل نفس الـTx ولا يُعلّن
  نجاحاً قبل الالتزام (§7.3.5) · الفشل يُرفع (صامت محظور)
· **الجدول الغائب** (قاعدة عميل بلا ترحيل0003): no-op بإرجاع False —
  **لا إنشاء خارج المعمارية المعتمدة** · لا0011 · لا تسجيل ترحيل مؤجل

action (متسق مع تعليق DDL 0003 حيث أمكن):
login · sale · invoice.return · invoice.delete · purchase · stock.adjust ·
product.create · product.update · user.create · user.update · settings ·
cash.open · cash.close · cash.expense · backup · restore · license.activate ·
tpe.payment
result: ok | denied | error
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Optional

__all__ = ["new_correlation_id", "audit", "table_ready"]


def new_correlation_id() -> str:
    """معرّف حدث فريد (32 hex) يجمع صفوف العملية الواحدة — شرط4.10."""
    return uuid.uuid4().hex


def table_ready(conn) -> bool:
    """جدول audit_log موجود وشكله يحمل correlation_id (يحمي من جدول تالف)."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_log'"
    ).fetchone()
    if not row:
        return False
    try:
        conn.execute("SELECT correlation_id FROM audit_log LIMIT 0")
        return True
    except Exception:
        return False


def audit(conn, action: str, *, entity: str = "",
          entity_id: Any = None, user_id: Optional[int] = None,
          username: Optional[str] = None, before: Any = None,
          after: Any = None, result: str = "ok",
          correlation_id: Optional[str] = None,
          device: str = "", ip: str = "") -> bool:
    """قيد واحد في audit_log **داخل معاملة المستدعي**.

    يُعيد True عند الكتابة · False عند غياب الجدول (قاعدة بلا ترحيلات).
    يرفع ValueError عند action فارغ · يرفع أخطاء SQLite (لا إخفاء).
    """
    if not action or not isinstance(action, str):
        raise ValueError("audit: action مطلوب ولا يجوز أن يكون فارغاً")
    if not table_ready(conn):
        return False
    if correlation_id is None:
        correlation_id = new_correlation_id()
    if username is None and user_id is not None:
        r = conn.execute("SELECT username FROM users WHERE id=?",
                         (user_id,)).fetchone()
        username = r[0] if r else ""
    conn.execute(
        """INSERT INTO audit_log
             (created_at, user_id, username, action, entity, entity_id,
              before_json, after_json, correlation_id, device, ip, result)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            user_id,
            username or "",
            action,
            str(entity or ""),
            "" if entity_id is None else str(entity_id),
            json.dumps(before, ensure_ascii=False, default=str)
            if before is not None else None,
            json.dumps(after, ensure_ascii=False, default=str)
            if after is not None else None,
            correlation_id,
            device or "",
            ip or "",
            result or "ok",
        ),
    )
    return True
