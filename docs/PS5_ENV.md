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

## 2. PS5 — ⏳ chưa làm

| Mục | Kết quả |
| :-- | :-- |
| Firmware | 10.40 |
| Phiên bản etaHEN | |
| IP PS5 / IP PC | PC dùng Wi-Fi; PS5 phải cùng dải mạng (không ghi IP cụ thể vào repo) |
| Kết nối PS5 | dây LAN / Wi-Fi? |
| DPI v1 (TCP 9090) | |
| DPI v2 (HTTP 12800) | |
| Endpoint gửi lệnh DPI v2 | |
| Kiểm tra an toàn (auto-update OFF, Rest Mode OFF, chặn internet, không PSN) | |

### Lần dò 2026-12-08
- Card Ethernet của PC đang ngắt → PS5 không nối dây trực tiếp với PC.
- Thử kết nối TCP tới cổng 9090/12800 trên toàn dải Wi-Fi của PC: **không máy nào mở** → lúc đó etaHEN/DPI chưa chạy
  (PS5 tắt, chưa chạy exploit, hoặc PS5 ở mạng khác).
