# -*- coding: utf-8 -*-
"""payment_terminal — نظام تكامل أجهزة الدفع الإلكتروني (TPE) الموحدة.

الاستيراد يملأ السجل فقط (بلا قواعد بيانات بلا ملفات بلا واجهة):
    from payment_terminal import TerminalManager, PaymentRequest, PaymentStatus
    mgr = TerminalManager.from_registry("simulator",
                                        allow_non_production=True)

المرحلة1: النواة + النقل + السجل + المحاكي.
المرحلة2: storage + دلالات sent + التسوية (بلا Migration منفَّذ).
المرحلة3A: manual + config (pterm.*) + stubs مستقلة — بلا UI ولا Migration.
"""
from __future__ import annotations

from .base import (
    AdapterNotAvailableError,
    BaseTerminalAdapter,
    Capabilities,
    ConnectionFailedError,
    ConcurrencyError,
    PaymentError,
    PaymentRequest,
    PaymentResult,
    PaymentStatus,
    RetryRequiresQueryError,
    TransportError,
    UnsupportedOperationError,
    FINAL_STATES,
    NON_FINAL_STATES,
    PAYMENT_SOURCES,
)
from .manager import PaymentSession, TerminalManager, new_idempotency_key
from . import registry
from .transports import (
    BaseTransport,
    LoopbackTransport,
    SerialTransport,
    TcpTransport,
    UsbTransport,
)
from .simulator import SimulatorAdapter
from .manual import ManualAdapter
from .config import ConfigError, ConfigStore, DEFAULTS as PTERM_DEFAULTS

# تعبئة السجل بالمدمجات (simulator + stubs الوثائق المطلوبة)
from . import adapters as _adapters  # noqa: F401  (أثر جانبي مقصود: التسجيل)

__all__ = [
    # الأنواع والحالات
    "PaymentStatus", "PaymentRequest", "PaymentResult", "Capabilities",
    "FINAL_STATES", "NON_FINAL_STATES", "PAYMENT_SOURCES",
    # الأخطاء
    "PaymentError", "TransportError", "ConnectionFailedError",
    "ConcurrencyError", "RetryRequiresQueryError",
    "UnsupportedOperationError", "AdapterNotAvailableError",
    # المكونات
    "BaseTerminalAdapter", "TerminalManager", "PaymentSession",
    "new_idempotency_key", "SimulatorAdapter", "ManualAdapter",
    "ConfigStore", "ConfigError", "PTERM_DEFAULTS", "registry",
    # النقل
    "BaseTransport", "TcpTransport", "SerialTransport", "UsbTransport",
    "LoopbackTransport",
]
