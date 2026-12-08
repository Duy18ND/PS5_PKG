# Môi trường PS5 (T0)

Ghi kết quả kiểm tra thực tế. Không ghi thông tin tài khoản PSN hay số serial máy.

## 1. Kiểm tra file pkg PS4 thật (không cần PS5) — ✅ 2026-12-08

Lệnh: `.venv\Scripts\python tools\inspect_pkg.py <file.pkg> --raw`

| Mục | Kết quả |
| :-- | :-- |
| File | `PS5-Xplorer.pkg` (homebrew fPKG, 81 264 640 byte) |
| Magic | `7F 43 4E 54` (`\x7fCNT`, PS4) |
| `package_size` @0x430 | 81 264 640 = kích thước file ✅ |
| Content ID / Title ID | `ED1234-LAPY20011_00-PS4XPLORER200000` / `LAPY20011` |
| CATEGORY / APP_VER / SYSTEM_VER | `gd` (Base) / `01.05` / `0x08008000` |
| PARAM.SFO (0x1000), ICON0 (0x1200) | không mã hóa ✅ — icon PNG 512×512 đọc được |
| Số entry | 23 |

Ghi chú:
- File thứ hai tìm thấy (`FC27Unlock.pkg`) là định dạng **PS5** (`\x7fFIH`) → tool từ chối, đúng thiết kế.
- `PS5-Xplorer.pkg` nhỏ (78 MB) → ứng viên tốt cho lần **cài thử đầu tiên** ở T9.
- Chưa có pkg game lớn (50 GB+) để thử.

## 2. PS5 — ⏳ đang làm (2026-12-08)

| Mục | Kết quả |
| :-- | :-- |
| Firmware | 10.40 |
| Phiên bản etaHEN | (chưa ghi) |
| Kết nối | **Dây LAN thẳng PS5 ↔ PC** (dải riêng, IP tĩnh). PC không chia sẻ internet (ICS tắt, không forward) → PS5 không có đường ra internet ✅ |
| DPI v1 (TCP 9090) | đóng |
| DPI v2 (HTTP 12800) | **mở** — trang web "Elf Arsenal — DPI v2" |
| Cổng khác | 2121 mở (FTP?) — tool không dùng |
| Endpoint gửi lệnh DPI v2 | `POST /api/install`, `Content-Type: application/json`, body `{"url": "<URL>"}`; thành công khi JSON trả `res == "0"` (đọc từ JS của trang, chỉ GET) |
| Firewall PC | thêm rule Inbound chỉ cho PS5 → TCP 8800 trên card Ethernet (`PS5 PKG Hub - pkg server (chi PS5)`) |
| `send_test.py` (ping) | OK |

### Lần cài thử 1 — PS5-Xplorer.pkg (81 MB) — ❌ chưa thành công
- Tool: upload → parsed → gửi `POST /api/install` với URL `http://<PC>:8800/pkg/<token>`.
- DPI v2 **không trả lời trong 10 s**; trang web DPI vẫn trả lời GET bình thường ngay sau đó.
- **PS5 không mở kết nối nào tới cổng 8800 của PC** (log pkg server trống, không có TCP connection).
- Tool xử lý đúng luật an toàn: gói → FAILED, hàng đợi tạm dừng, không tự gửi lại.
- Giả thuyết cần kiểm tra: (a) DPI cần URL kết thúc bằng `.pkg`; (b) firewall vẫn chặn kết nối từ PS5;
  (c) DPI xử lý đồng bộ và đang chờ thứ khác (thông báo/xác nhận trên PS5). Cần xem màn hình PS5.
