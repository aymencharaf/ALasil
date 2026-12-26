# -*- coding: utf-8 -*-
"""ALASIL POS — Design System tokens (المرجع الوحيد للألوان والقياسات).

كل قيمة مأخوذة من الهوية البصرية الرسمية:
  Background #F3F6FC · Surface #FFFFFF · Primary #1769E8 · Dark Navy #142B4A
  Secondary Text #718096 · Success #16A36A · Warning #E9A23B · Danger #DC4545
  Border #E3EAF4

يُستدعى من الكود (Python) لضمان عدم تسرّب ألوان عشوائية؛ ورقتا الأنماط
styles.qss / styles_dark.qss تعتمدان نفس الرموز.
"""

# ===== الألوان الرسمية =====
COLORS = {
    "background": "#F3F6FC",   # الخلفية العامة
    "surface": "#FFFFFF",      # البطاقات والأسطح
    "primary": "#1769E8",      # الأزرق الأساسي (أزرار، عناصر نشطة)
    "primary_hover": "#1257C4",
    "primary_pressed": "#0E4BB0",
    "primary_soft": "#E9F1FE",  # خلفيات زرقاء فاتحة (تحديد، توهّج)
    "navy": "#142B4A",          # الكحلي الداكن (القائمة الجانبية، العناوين)
    "navy_deep": "#0F2038",     # تدرّج داكن للفوتر/التدرّجات
    "navy_soft": "#24406B",     # حدود على الكحلي
    "text_secondary": "#718096",
    "text_on_navy": "#DCE5F3",
    "text_muted_navy": "#8FA3C2",
    "success": "#16A36A",
    "success_hover": "#12855A",
    "success_soft": "#E7F7F0",
    "warning": "#E9A23B",
    "warning_hover": "#D08A22",
    "warning_soft": "#FEF4E6",
    "danger": "#DC4545",
    "danger_hover": "#C23636",
    "danger_soft": "#FDECEC",
    "border": "#E3EAF4",
    "border_strong": "#CFD9EA",
    "table_alt": "#F7FAFD",
    "table_header": "#F3F6FC",
    "table_header_text": "#4A5B78",
    "selection": "#E9F1FE",
    "disabled_bg": "#CBD9EE",
    "disabled_text": "#8B99AE",
    "white": "#FFFFFF",
}

# ===== المسافات (4px grid) =====
SPACING = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24, "xxl": 32}

# ===== أنصاف الأقطار =====
RADIUS = {"sm": 6, "md": 10, "lg": 14, "pill": 999}

# ===== درجات الخطوط (مرتبطة بحجم خط المستخدم في apply_theme) =====
# base = حجم المستخدم · sm < base < md < lg < xl < xxl < xxxl
FONT_FAMILY = '"Noto Naskh Arabic UI", "Segoe UI", "Tahoma", sans-serif'

# ===== الظلال (QGraphicsDropShadowEffect) =====
SHADOW = {
    "card": {"y": 6, "blur": 18, "alpha": 28},   # بطاقات
    "dialog": {"y": 12, "blur": 32, "alpha": 48},  # نوافذ
    "floating": {"y": 4, "blur": 12, "alpha": 22},  # عناصر عائمة
}


def apply_shadow(widget, kind="card"):
    """ظل ناعم موحّد للبطاقات/النوافذ (خفيف على الأداء)."""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect
    from PySide6.QtGui import QColor
    p = SHADOW.get(kind, SHADOW["card"])
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(p["blur"])
    eff.setXOffset(0)
    eff.setYOffset(p["y"])
    eff.setColor(QColor(20, 43, 74, p["alpha"]))
    widget.setGraphicsEffect(eff)
    return eff


def role_colors(role):
    """أزواج (خلفية، لون نص) لبطاقة إحصاء حسب الدور — من النظام فقط."""
    return {
        "blue": (COLORS["primary_soft"], COLORS["primary"]),
        "green": (COLORS["success_soft"], COLORS["success"]),
        "orange": (COLORS["warning_soft"], COLORS["warning"]),
        "red": (COLORS["danger_soft"], COLORS["danger"]),
        "navy": ("#EDF1F8", COLORS["navy"]),
    }.get(role, (COLORS["surface"], COLORS["navy"]))
