# -*- coding: utf-8 -*-
"""طبقات الاتصال — أنابيب بايت فقط، بلا أي بروتوكول تأطير (Framing).

التصميم:
· كل نقل = إرسال/استقبال بايتات خام — تأطير الرسائل مسؤولية كل Adapter
  وبوثيقته الرسمية فقط (لا تخمين بروتوكولات هنا أبداً)
· TcpTransport: مكتبة socket القياسية — يعمل فوراً
· SerialTransport / UsbTransport: تبعيات اختيارية **كسولة** (lazy import) —
  ترفع PaymentError برسالة واضحة إن غابت (لا تُضاف أي تبعية لهذه المرحلة)
· الأخطاء: ConnectionFailedError قبل/عند الفتح · TransportError عند انقطاع
  أثناء الإرسال/الاستقبال · TimeoutError عند انقضاء المهلة
"""
from __future__ import annotations

import socket
from abc import ABC, abstractmethod
from typing import Optional

from .base import ConnectionFailedError, PaymentError, TransportError

__all__ = ["BaseTransport", "TcpTransport", "SerialTransport",
           "UsbTransport", "LoopbackTransport"]


class BaseTransport(ABC):
    """أنبوب بايت موحد — كل النقل ترثه."""

    @abstractmethod
    def open(self) -> None:
        """فتح الاتصال — الفشل = ConnectionFailedError."""

    @abstractmethod
    def close(self) -> None:
        """إغلاق آمن (متكرر بلا أثر)."""

    @abstractmethod
    def is_open(self) -> bool:
        ...

    @abstractmethod
    def send(self, data: bytes) -> None:
        """إرسال بايت — الانقطاع أثناء الإرسال = TransportError."""

    @abstractmethod
    def recv(self, max_bytes: int = 4096, timeout: Optional[float] = None) -> bytes:
        """استقبال — انغلق الاتصال = TransportError · المهلة = TimeoutError."""

    def __enter__(self) -> "BaseTransport":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class TcpTransport(BaseTransport):
    """نقل TCP/IP عبر socket قياسي (Ethernet/الشبكة المحلية)."""

    def __init__(self, host: str, port: int,
                 connect_timeout: float = 5.0, rw_timeout: float = 10.0):
        if not host:
            raise ValueError("host إلزامي")
        if not (0 < int(port) < 65536):
            raise ValueError(f"port غير صالح: {port}")
        self.host = str(host)
        self.port = int(port)
        self.connect_timeout = float(connect_timeout)
        self.rw_timeout = float(rw_timeout)
        self._sock: Optional[socket.socket] = None

    def open(self) -> None:
        if self._sock is not None:
            return
        try:
            self._sock = socket.create_connection(
                (self.host, self.port), timeout=self.connect_timeout)
        except OSError as exc:
            self._sock = None
            raise ConnectionFailedError(
                f"تعذّر فتح اتصال TCP {self.host}:{self.port} — {exc}") from exc

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def is_open(self) -> bool:
        return self._sock is not None

    def _require(self) -> socket.socket:
        if self._sock is None:
            raise ConnectionFailedError("النقل مغلق — لم يُفتح بعد")
        return self._sock

    def send(self, data: bytes) -> None:
        sock = self._require()
        try:
            sock.sendall(data)
        except OSError as exc:
            raise TransportError(f"انقطع الإرسال عبر TCP — {exc}") from exc

    def recv(self, max_bytes: int = 4096, timeout: Optional[float] = None) -> bytes:
        sock = self._require()
        try:
            sock.settimeout(self.rw_timeout if timeout is None else timeout)
            data = sock.recv(max_bytes)
        except socket.timeout as exc:
            raise TimeoutError(f"مهلة استقبال TCP — {exc}") from exc
        except OSError as exc:
            raise TransportError(f"انقطع الاستقبال عبر TCP — {exc}") from exc
        if data == b"":
            raise TransportError("الطرف الآخر أغلق الاتصال")
        return data


class SerialTransport(BaseTransport):
    """نقل منفذ تسلسلي (Serial) — يتطلب pyserial (اختياري، غير مضاف للمرحلة1)."""

    def __init__(self, port: str, baudrate: int = 9600, timeout: float = 1.0):
        if not port:
            raise ValueError("port التسلسلي إلزامي")
        self.port = str(port)
        self.baudrate = int(baudrate)
        self.timeout = float(timeout)
        self._ser = None

    def open(self) -> None:
        if self._ser is not None:
            return
        try:
            import serial  # تبعية اختيارية كسولة — تُضاف عند اعتماد Serial فعلياً
        except ImportError as exc:
            raise PaymentError(
                "SerialTransport يتطلب حزمة pyserial الاختيارية "
                "(لم تُضف في هذه المرحلة — لا تبعيات خارجية)") from exc
        try:
            self._ser = serial.Serial(
                self.port, self.baudrate, timeout=self.timeout)
        except Exception as exc:  # أخطاء المكتبة تُرسَّل مغلَّفة بلا إخفاء
            self._ser = None
            raise ConnectionFailedError(
                f"تعذّر فتح المنفذ التسلسلي {self.port} — {exc}") from exc

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def is_open(self) -> bool:
        return self._ser is not None

    def _require(self):
        if self._ser is None:
            raise ConnectionFailedError("النقل التسلسلي مغلق")
        return self._ser

    def send(self, data: bytes) -> None:
        ser = self._require()
        try:
            ser.write(data)
        except Exception as exc:
            raise TransportError(f"انقطع الإرسال التسلسلي — {exc}") from exc

    def recv(self, max_bytes: int = 4096, timeout: Optional[float] = None) -> bytes:
        ser = self._require()
        try:
            if timeout is not None:
                old = ser.timeout
                ser.timeout = timeout
                try:
                    data = bytes(ser.read(max_bytes))
                finally:
                    ser.timeout = old
            else:
                data = bytes(ser.read(max_bytes))
        except Exception as exc:
            raise TransportError(f"انقطع الاستقبال التسلسلي — {exc}") from exc
        if data == b"":
            raise TimeoutError("مهلة استقبال تسلسلي")
        return data


class UsbTransport(BaseTransport):
    """نقل USB — يتطلب pyusb (اختياري)؛ البنية التفصيلية تختلف بمزوّد ووثيقة."""

    def __init__(self, vendor_id: int, product_id: int, timeout: float = 5.0):
        self.vendor_id = int(vendor_id)
        self.product_id = int(product_id)
        self.timeout = float(timeout)
        self._dev = None

    def open(self) -> None:
        if self._dev is not None:
            return
        try:
            import usb.core  # تبعية اختيارية كسولة
        except ImportError as exc:
            raise PaymentError(
                "UsbTransport يتطلب حزمة pyusb الاختيارية "
                "(لم تُضف في هذه المرحلة — لا تبعيات خارجية)") from exc
        try:
            dev = usb.core.find(idVendor=self.vendor_id,
                                idProduct=self.product_id)
            if dev is None:
                raise ConnectionFailedError(
                    f"جهاز USB غير موجود: {self.vendor_id:04x}:"
                    f"{self.product_id:04x}")
            self._dev = dev
        except PaymentError:
            raise
        except Exception as exc:
            raise ConnectionFailedError(f"تعذّر فتح USB — {exc}") from exc

    def close(self) -> None:
        self._dev = None

    def is_open(self) -> bool:
        return self._dev is not None

    def _require(self):
        if self._dev is None:
            raise ConnectionFailedError("نقل USB مغلق")
        return self._dev

    def send(self, data: bytes) -> None:
        dev = self._require()
        try:
            # رقم الطرف (endpoint) يختلف بالمزوّد — يُحدد من وثيقة الجهاز
            dev.write(0x01, data, timeout=int(self.timeout * 1000))
        except Exception as exc:
            raise TransportError(f"انقطع الإرسال عبر USB — {exc}") from exc

    def recv(self, max_bytes: int = 4096, timeout: Optional[float] = None) -> bytes:
        dev = self._require()
        t = int((self.timeout if timeout is None else timeout) * 1000)
        try:
            data = bytes(dev.read(0x81, max_bytes, timeout=t))
        except Exception as exc:
            raise TimeoutError(f"مهلة/انقطاع استقبال USB — {exc}") from exc
        if data == b"":
            raise TimeoutError("استقبال USB فارغ")
        return data


class LoopbackTransport(BaseTransport):
    """حلقة داخلية للاختبارات: send ← صندوق إرسال · recv ← صندوق استقبال."""

    def __init__(self, echo: bool = False):
        self.echo = bool(echo)
        self._open = False
        self.outbox: list[bytes] = []   # ما أرسله التطبيق
        self.inbox: list[bytes] = []    # ما يُستقبله التطبيق
        self.closed_by_peer = False     # محاكاة انقطاع الطرف الآخر

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open

    def send(self, data: bytes) -> None:
        if not self._open:
            raise ConnectionFailedError("الحلقة مغلقة")
        if self.closed_by_peer:
            raise TransportError("الطرف الآخر أغلق الحلقة")
        self.outbox.append(bytes(data))
        if self.echo:
            self.inbox.append(bytes(data))

    def recv(self, max_bytes: int = 4096, timeout: Optional[float] = None) -> bytes:
        if not self._open:
            raise ConnectionFailedError("الحلقة مغلقة")
        if self.closed_by_peer:
            raise TransportError("الطرف الآخر أغلق الحلقة")
        if not self.inbox:
            raise TimeoutError("صندوق الاستقبال فارغ")
        data = self.inbox.pop(0)
        return data[:max_bytes]
