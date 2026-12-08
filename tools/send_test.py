"""Kiểm tra kết nối DPI và (tùy chọn) gửi thử MỘT lệnh cài tới PS5 — dùng ở T0/T9.

Cách dùng:
    .venv\\Scripts\\python tools\\send_test.py                       # chỉ ping DPI theo config.toml
    .venv\\Scripts\\python tools\\send_test.py --url http://192.168.1.10:8000/game.pkg          # in lệnh sẽ gửi, KHÔNG gửi
    .venv\\Scripts\\python tools\\send_test.py --url http://192.168.1.10:8000/game.pkg --yes    # gửi thật

URL phải trỏ tới máy trong LAN (ví dụ `python -m http.server 8000` trong thư mục chứa .pkg, hoặc
URL /pkg/<token> của PS5 PKG Hub). Không gửi URL internet cho PS5.
Mã thoát: 0 = OK, 1 = PS5 không phản hồi / lệnh bị từ chối, 2 = lỗi cấu hình/tham số.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ps5hub.config import ConfigError, load_config  # noqa: E402
from ps5hub.dpi import DpiError, DpiUnavailable, create_dpi_client  # noqa: E402
from ps5hub.dpi.v2 import render_request  # noqa: E402
from ps5hub.netutil import is_lan_address  # noqa: E402


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Ping DPI / gửi thử 1 lệnh cài")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--url", help="URL .pkg trong LAN để PS5 tải")
    parser.add_argument("--yes", action="store_true", help="thật sự gửi lệnh cài")
    args = parser.parse_args()

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Lỗi cấu hình: {exc}", file=sys.stderr)
        return 2
    client = create_dpi_client(config)
    print(f"DPI {client.mode} tại {client.host}:{client.port}")

    online = client.ping()
    print("Ping:", "OK — PS5 đang chạy DPI" if online else "KHÔNG phản hồi (PS5 tắt / chưa chạy exploit/etaHEN?)")
    if not args.url:
        return 0 if online else 1

    host = urlsplit(args.url).hostname or ""
    if urlsplit(args.url).scheme != "http" or not is_lan_address(host):
        print(f"Từ chối: URL phải là http:// tới IP LAN (nhận được host {host!r}).", file=sys.stderr)
        return 2

    if client.mode == "v1":
        print('Lệnh sẽ gửi (TCP):', {"type": "direct", "url": args.url})
    elif client.submit.configured:
        path, body = render_request(client.submit, args.url)
        print(f"Lệnh sẽ gửi (HTTP): {client.submit.method} {path}  body={body!r}")
    else:
        print("DPI v2 chưa cấu hình dpi_v2_submit_path trong config.toml — không gửi được.", file=sys.stderr)
        return 2

    if not args.yes:
        print("Chưa gửi. Thêm --yes để gửi thật.")
        return 0
    if not online:
        print("PS5 không phản hồi — không gửi.", file=sys.stderr)
        return 1
    try:
        result = client.submit_install(args.url)
    except DpiUnavailable as exc:
        note = " (lệnh CÓ THỂ đã tới PS5 — xem thanh Downloads trước khi gửi lại)" if exc.sent else ""
        print(f"Lỗi kết nối: {exc}{note}", file=sys.stderr)
        return 1
    except DpiError as exc:
        print(f"Lỗi DPI: {exc}", file=sys.stderr)
        return 1
    print(("ĐÃ NHẬN: " if result.accepted else "TỪ CHỐI: ") + result.message)
    print("Phản hồi thô:", result.raw[:500])
    return 0 if result.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
