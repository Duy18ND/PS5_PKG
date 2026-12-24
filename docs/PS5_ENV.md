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

## 2. PS5 — ✅ (2026-12-08 → 2026-12-09)

| Mục | Kết quả |
| :-- | :-- |
| Firmware | 10.40 |
| Phiên bản etaHEN | (chưa ghi) |
| Kết nối | **Dây LAN thẳng PS5 ↔ PC** (dải riêng, IP tĩnh). PC không chia sẻ internet (ICS tắt, không forward) → PS5 không có đường ra internet ✅ |
| DPI v1 (TCP 9090) | đóng |
| DPI v2 (HTTP 12800) | **mở** — trang web "Elf Arsenal — DPI v2" |
| Cổng khác | 2121 mở (FTP?) — tool không dùng |
| Endpoint gửi lệnh DPI v2 | `POST /api/install`, `Content-Type: application/json`, body `{"url": "<URL>"}`; thành công khi JSON trả `res == "0"` (đọc từ JS của trang, chỉ GET) |
| Firewall PC | rule Inbound chỉ cho PS5 → TCP 8800 trên card Ethernet (`PS5 PKG Hub - pkg server (chi PS5)`); mạng dây PS5 chuyển **Private** + cho phép rule trên Private (Public/Wi-Fi vẫn chặn hết) — xem lần 3 |
| `send_test.py` (ping) | OK |

### Lần cài thử 1 — PS5-Xplorer.pkg (81 MB) — ❌ chưa thành công
- Tool: upload → parsed → gửi `POST /api/install` với URL `http://<PC>:8800/pkg/<token>`.
- DPI v2 **không trả lời trong 10 s**; trang web DPI vẫn trả lời GET bình thường ngay sau đó.
- **PS5 không mở kết nối nào tới cổng 8800 của PC** (log pkg server trống, không có TCP connection).
- Tool xử lý đúng luật an toàn: gói → FAILED, hàng đợi tạm dừng, không tự gửi lại.
- Giả thuyết cần kiểm tra: (a) DPI cần URL kết thúc bằng `.pkg`; (b) firewall vẫn chặn kết nối từ PS5;
  (c) DPI xử lý đồng bộ và đang chờ thứ khác (thông báo/xác nhận trên PS5). Cần xem màn hình PS5.

### Lần cài thử 2 — URL có đuôi `.pkg` — ❌ (2026-12-09 08:12)
- URL: `http://<PC>:8800/pkg/<token>/PS5-Xplorer.pkg`. Kết quả giống lần 1 → đuôi `.pkg` không phải nguyên nhân
  (vẫn giữ đuôi `.pkg` vì giống URL mẫu của trang DPI).
- **Nguyên nhân thật:** Windows Firewall bật *"Block all incoming connections, including those in the list of
  allowed apps"* (`AllowInboundRules = False`) cho cả Public và Private → rule cho phép bị bỏ qua.
- Sửa (hẹp nhất): mạng dây nối PS5 ("Unidentified network", Ethernet) → **Private**; Private:
  `AllowInboundRules = True`. Wi-Fi vẫn **Public** và vẫn chặn hết. Hoàn tác (admin):
  `Set-NetFirewallProfile -Profile Private -AllowInboundRules False` và
  `Set-NetConnectionProfile -InterfaceAlias 'Ethernet 2' -NetworkCategory Public`.
- Ghi chú: FTP của PS5 (ftpsrv.elf v1.6.19, cổng 2121) trả `550 Bad file descriptor` với chế độ active (PORT)
  → không dùng được để thử kết nối PS5 → PC.

### Lần cài thử 3 — ✅ THÀNH CÔNG (2026-12-09 08:16)
| Thời điểm | Sự kiện |
| :-- | :-- |
| 08:16:49.03 | Tool gửi `POST /api/install` |
| 49.14 | PS5 bắt đầu tải: đọc 64 KB đầu (header) ~8 lần, nhiều kết nối |
| 49.55 → 50.72 | Tải song song các đoạn 16 MB bằng HTTP Range tới byte cuối (81 264 640) |
| 51.08 | DPI trả `{"res":"0"}` → gói **SENT** |

Quan sát:
- PS5 thêm query `?product=028A&serverIpAddr=<PC>&r=0000000N` vào URL — server bỏ qua query, OK.
- **DPI v2 chỉ trả lời sau khi tải xong** → với gói lớn sẽ vượt `dpi_timeout` (10 s). **Đã xử lý** (v0.3.0): tool chờ tiếp chừng nào PS5 còn tải gói đó, xem docs/ARCHITECTURE.md.
- ⏳ Chờ người dùng xác nhận trên màn hình PS5: PS5-Xplorer có trong thư viện và mở được.

### Lần cài thử 4 — 7th Sector / Outlast (fPKG game) — ❌ kẹt hàng tải PS5 (2026-12-23)
- Lỗi đầu: "PS5 chưa tải byte nào" = Windows đổi `Ethernet 2` về **Public** → đặt lại Private → PS5 tải được.
- Sau đó: PS5 đọc header 64 KB rồi ngừng, ~90 s sau DPI trả HTTP 500 `{"res":"-1","error":"install failed"}`.
- Chẩn đoán qua **FTP PS5 cổng 2121, chế độ passive** (`curl --ftp-pasv`, chỉ đọc):
  - `/data/logs/arsenal-*.log` (log Elf Arsenal + KLOG): DPI xóa bản cũ → `DbgInstall` OK → BGFT tạo
    tác vụ `state=1,runstate=2` → `[hbinst] queued to BGFT via InstallByPackage(url)` → **BGFT không bao giờ
    bắt đầu tải** → 90 s sau `install_pkg_thread … rc=0xffffffff via=4`. Đồng hồ PS5 nhanh hơn PC ~1h09m.
  - `/system_data/priv/mms/bgft.db` (`tbl_downloads`, `tbl_summary`): tác vụ game ở `status=1000` (chờ,
    0 byte), `download_inprogress=3`; có mục cũ `UP1004-CUSA03041` (20,6 GB, `status=1015`, kẹt từ 2026-10-24,
    game chưa cài). PS5-Xplorer (`status=1036`) là mục đã xong.
  - Dung lượng (KLOG `STORAGE`): m.2 còn ~230 GB → không phải thiếu chỗ. kstuff đang chạy.
- Còn chờ: xem màn hình **Downloads/Uploads** trên PS5, khởi động/hủy mục kẹt. Pkg server vẫn phát gói
  `FAILED` nên PS5 tải tiếp được ngay khi tác vụ chạy.
- ✅ **Giải quyết (2026-12-23 21:38–21:41 giờ PC):** **khởi động lại PS5** (Restart, không phải Rest mode) + chạy lại
  etaHEN → BGFT chạy lại bình thường: 7th Sector 465 MB tải trong ~3 s, Outlast 4,3 GB trong ~2 phút 20 s
  (tải song song các đoạn 16 MB), `bgft.db` `status=1036`, cả 2 có trong `app.db` (`tbl_contentinfo`).
- ⚠ Mỗi lần PS5 khởi động lại, dây LAN mất tín hiệu → Windows nhận là "Unidentified network" mới → đặt về
  **Public** → Firewall chặn cổng 8800 lại. Phải chạy lại `Set-NetConnectionProfile … Private` (Bước 4 Phần A).

### Giữ dây LAN PS5 ở Private vĩnh viễn (2026-12-24)
- Thử chính sách "Unidentified Networks → Private" (registry `HKLM\SOFTWARE\Policies\…\NetworkList\Signatures\010103000F0000F0…`):
  **không có hiệu lực ngay** (tắt/bật card → vẫn Public) và áp dụng cho MỌI mạng không xác định → đã gỡ.
- Dùng cách hẹp: tác vụ **`PS5 PKG Hub - LAN PS5 Private`** (Task Scheduler, SYSTEM; kích hoạt khi khởi động máy và
  sự kiện `Microsoft-Windows-NetworkProfile/Operational` 10000) chạy `C:\ProgramData\PS5PKGHub\ps5-lan-private.ps1`:
  chỉ đổi `Ethernet 2` từ Public → Private. Đã thử: tắt/bật card → 6 s sau tự về Private (sự kiện 20002), cảnh báo trên app hết.
  Gỡ (Admin): `schtasks /Delete /TN "PS5 PKG Hub - LAN PS5 Private" /F` rồi xóa `C:\ProgramData\PS5PKGHub`.
- ⚠ **DPI v2 (Elf Arsenal) chết khi dây LAN rớt mà PS5 không khởi động lại**: log ghi `accept: error_code=0x000000a3`, cổng 12800
  từ chối kết nối, FTP 2121 vẫn chạy. Phải chạy lại payload Elf Arsenal/etaHEN (hoặc khởi động lại PS5 + exploit).
  → Không tắt/bật card mạng hay rút dây khi PS5 đang bật.
