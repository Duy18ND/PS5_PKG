"""etaHEN DPI v2: HTTP (default port 12800) with a web UI.

The submit request (method, path, body) is NOT hard-coded: it is taken from config
(`ps5.dpi_v2_submit_*`), copied by the user from the real request their etaHEN version sends
(T0, browser DevTools). Until configured, `submit_install` raises DpiNotConfigured — the tool
never guesses an endpoint on the PS5.

Accepted = HTTP 2xx and, when the reply is JSON with "res", res == "0" (verified on "Elf Arsenal DPI v2",
2026-12-08: POST /api/install, body {"url": ...}, reply {"res": "0"} on success).
"""

from __future__ import annotations

import http.client
import json
import select
import socket
import time
from typing import ClassVar
from urllib.parse import quote

from ps5hub.config import DpiV2Submit
from ps5hub.dpi.base import DpiClient, DpiNotConfigured, DpiProtocolError, DpiUnavailable, KeepWaiting
from ps5hub.models import SubmitResult

MAX_REPLY = 64 * 1024
WAIT_STEP = 1.0  # seconds between keep_waiting() checks while DPI is silent


def render_request(submit: DpiV2Submit, url: str) -> tuple[str, bytes | None]:
    """Fill `{url}` into path (URL-encoded) and body (escaped for JSON, or form-encoded)."""
    path = submit.path.replace("{url}", quote(url, safe=""))
    if submit.method == "GET":
        return path, None
    if "json" in submit.content_type.lower():
        escaped = json.dumps(url)[1:-1]
    elif "x-www-form-urlencoded" in submit.content_type.lower():
        escaped = quote(url, safe="")
    else:
        escaped = url
    return path, submit.body.replace("{url}", escaped).encode("utf-8")


class DpiV2Client(DpiClient):
    mode: ClassVar[str] = "v2"

    def __init__(self, host: str, port: int, timeout: float, submit: DpiV2Submit) -> None:
        super().__init__(host, port, timeout)
        self.submit = submit

    def ping(self) -> bool:
        """TCP connect to the DPI v2 port. No HTTP path is assumed (CẦN XÁC MINH: /ping)."""
        try:
            with socket.create_connection((self.host, self.port), timeout=min(self.timeout, 3.0)):
                return True
        except OSError:
            return False

    def _wait_for_reply(self, conn: http.client.HTTPConnection, keep_waiting: KeepWaiting | None) -> float:
        """Block until DPI starts answering; returns the seconds waited.

        "Elf Arsenal DPI v2" answers only after the PS5 has downloaded the whole package (verified
        2026-12-09), so for a big game the reply comes minutes later. Up to `timeout` we simply wait;
        after that only while keep_waiting() says the PS5 is still busy with this command.
        """
        sock = conn.sock
        start = time.monotonic()
        while True:
            readable, _, _ = select.select([sock], [], [], WAIT_STEP)
            waited = time.monotonic() - start
            if readable:
                return waited
            if waited < self.timeout:
                continue
            if keep_waiting is None or not keep_waiting():
                raise _GaveUp(f"DPI v2 không trả lời sau {_duration(waited)} (lệnh có thể đã được nhận)")

    def submit_install(self, url: str, keep_waiting: KeepWaiting | None = None) -> SubmitResult:
        if not self.submit.configured:
            raise DpiNotConfigured(
                "Chưa cấu hình cách gửi lệnh cài cho DPI v2 (ps5.dpi_v2_submit_path trong config.toml) — "
                "làm T0: bắt request thật từ web UI DPI bằng DevTools"
            )
        path, body = render_request(self.submit, url)
        headers = {"Connection": "close"}
        if body is not None:
            headers["Content-Type"] = self.submit.content_type
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            try:
                conn.connect()
            except OSError as exc:
                raise DpiUnavailable(f"Không kết nối được DPI v2 {self.host}:{self.port} ({exc})", sent=False) from exc
            try:
                conn.request(self.submit.method, path, body=body, headers=headers)
                waited = self._wait_for_reply(conn, keep_waiting)
                resp = conn.getresponse()
                raw = resp.read(MAX_REPLY)
            except TimeoutError as exc:
                raise DpiUnavailable(
                    f"DPI v2 không trả lời sau {self.timeout:g}s (lệnh có thể đã được nhận)", sent=True
                ) from exc
            except _GaveUp as exc:
                raise DpiUnavailable(str(exc), sent=True) from exc
            except (OSError, http.client.HTTPException) as exc:
                raise DpiUnavailable(f"Mất kết nối với DPI v2 khi gửi lệnh ({exc})", sent=True) from exc
        finally:
            conn.close()

        text = raw.decode("utf-8", errors="replace").strip()
        if 200 <= resp.status < 300:
            # Verified 2026-12-08 ("Elf Arsenal DPI v2" web UI): POST /api/install answers JSON
            # {"res": "0"} on success; any other res is a refusal even though HTTP is 200.
            res = _json_res(text)
            if res is not None and res != "0":
                return SubmitResult(accepted=False, message=f"DPI v2 từ chối (res={res})", raw=text)
            after = f" sau {_duration(waited)} PS5 tải file" if waited > self.timeout else ""
            return SubmitResult(
                accepted=True, message=f"DPI v2 đã nhận lệnh cài (HTTP {resp.status}){after}", raw=text
            )
        if 400 <= resp.status < 600:
            return SubmitResult(accepted=False, message=f"DPI v2 từ chối (HTTP {resp.status}): {text[:200]}", raw=text)
        raise DpiProtocolError(f"DPI v2 trả HTTP {resp.status} không mong đợi")


class _GaveUp(Exception):
    """Stopped waiting for DPI's reply: timeout with nothing happening, the PS5 stopped downloading, or
    the app is closing. The command may have been received → never retried automatically."""


def _duration(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60} phút {seconds % 60} giây" if seconds >= 60 else f"{seconds} giây"


def _json_res(text: str) -> str | None:
    """The "res" field of a JSON object reply, as a string; None if the reply has no such field."""
    try:
        reply = json.loads(text)
    except ValueError:
        return None
    if isinstance(reply, dict) and "res" in reply:
        return str(reply["res"]).strip()
    return None
