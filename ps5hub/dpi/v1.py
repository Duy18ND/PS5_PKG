"""etaHEN DPI v1: raw TCP (default port 9090), one JSON command per connection.

    → {"type": "direct", "url": "http://<PC>:8800/pkg/<token>"}
    ← {"res": "0"}            res 0 = accepted, anything else = refused

CẦN XÁC MINH trên PS5 thật (T0/T9): DPI có đóng kết nối sau khi trả lời không, có gửi thêm
dòng xuống dòng không, mã res khác 0 nghĩa là gì. Client chịu được các biến thể này:
đọc tới khi có 1 object JSON hoàn chỉnh, hoặc kết nối đóng, hoặc hết timeout.
"""

from __future__ import annotations

import json
import socket
import time
from typing import ClassVar

from ps5hub.dpi.base import DpiClient, DpiProtocolError, DpiUnavailable, KeepWaiting
from ps5hub.models import SubmitResult

MAX_REPLY = 64 * 1024


class DpiV1Client(DpiClient):
    mode: ClassVar[str] = "v1"

    def ping(self) -> bool:
        """TCP connect only (no command sent). CẦN XÁC MINH: DPI v1 chịu được kết nối rỗng."""
        try:
            with socket.create_connection((self.host, self.port), timeout=min(self.timeout, 3.0)):
                return True
        except OSError:
            return False

    def submit_install(self, url: str, keep_waiting: KeepWaiting | None = None) -> SubmitResult:
        del keep_waiting  # DPI v1 answers as soon as it accepted the job (it does not wait for the download)
        payload = json.dumps({"type": "direct", "url": url}).encode("utf-8")
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise DpiUnavailable(f"Không kết nối được DPI v1 {self.host}:{self.port} ({exc})", sent=False) from exc

        with sock:
            try:
                sock.sendall(payload)
            except OSError as exc:
                raise DpiUnavailable(f"Mất kết nối khi gửi lệnh tới DPI v1 ({exc})", sent=True) from exc
            raw = self._read_reply(sock)

        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            raise DpiProtocolError("DPI v1 đóng kết nối mà không trả lời")
        try:
            reply, _ = json.JSONDecoder().raw_decode(text)
        except json.JSONDecodeError as exc:
            raise DpiProtocolError(f"DPI v1 trả lời không phải JSON: {text[:200]!r}") from exc
        if not isinstance(reply, dict) or "res" not in reply:
            raise DpiProtocolError(f"DPI v1 trả lời thiếu trường 'res': {text[:200]!r}")
        res = str(reply["res"]).strip()
        if res == "0":
            return SubmitResult(accepted=True, message="DPI v1 đã nhận lệnh cài", raw=text)
        return SubmitResult(accepted=False, message=f"DPI v1 từ chối (res={res})", raw=text)

    def _read_reply(self, sock: socket.socket) -> bytes:
        """Read until a complete JSON object arrived, the peer closed, or timeout.

        `self.timeout` is a TOTAL deadline for the whole reply, not per recv(): a peer trickling a few
        bytes at a time must not keep the queue's only worker busy forever.
        """
        buf = b""
        decoder = json.JSONDecoder()
        deadline = time.monotonic() + self.timeout
        while len(buf) < MAX_REPLY:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                sock.settimeout(remaining)
                chunk = sock.recv(4096)
            except TimeoutError as exc:
                if buf:
                    return buf
                raise DpiUnavailable(
                    f"DPI v1 không trả lời sau {self.timeout:g}s (lệnh có thể đã được nhận)", sent=True
                ) from exc
            except OSError as exc:
                if buf:
                    return buf
                raise DpiUnavailable(f"Mất kết nối khi chờ DPI v1 trả lời ({exc})", sent=True) from exc
            if not chunk:
                return buf
            buf += chunk
            try:
                decoder.raw_decode(buf.decode("utf-8", errors="replace").strip())
                return buf
            except json.JSONDecodeError:
                continue
        return buf
