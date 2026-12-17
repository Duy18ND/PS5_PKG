# Báo cáo kiểm thử tích hợp T9 — PS5 PKG Hub

> **Phiên bản:** `0.3.4` (MIT LICENSE + Windows VersionInfo `.exe` + đồng bộ thư mục portable + tối ưu tốc độ truyền/upload `2026-12-17`)  
> **Môi trường PC:** Windows 11 · Python 3.13.14 · `PS5PKGHub.exe` (PyWebView/WebView2 + PyInstaller) · `426 passed` (`pytest`)  
> **Môi trường PS5:** Firmware `10.40` · `etaHEN` (`Elf Arsenal — DPI v2`, cổng HTTP `12800`, `POST /api/install`)  
> **Mô hình mạng:** Dây LAN nối thẳng PS5 (`192.168.13.2/24`) ↔ PC (`192.168.13.1/24`), không ICS / không chia sẻ internet (xem [docs/PS5_ENV.md](PS5_ENV.md)).

---

## 1. Bảng tổng hợp Checklist T9

| # | Hạng mục kiểm thử (`PS5_AI_TASKS.md §T9` & `T11`) | Trạng thái | Bằng chứng / Ghi chú |
| :-- | :--- | :--- | :--- |
| 1 | Chạy exploit + `etaHEN` → UI báo **PS5 Online** | ✅ **Đạt** | Đã xác minh trên PS5 thật (`2026-12-09`): `send_test.py` ping `192.168.13.2:12800` OK, trang DPI v2 phản hồi bình thường. |
| 2 | Tắt PS5 / chưa chạy exploit / rút dây LAN → UI báo **Offline** rõ ràng, hàng đợi tự tạm dừng | ✅ **Đạt** | Xác minh trực tiếp ngày `2026-12-17`: `GET /api/ps5/status?refresh=true` trả `online: false`, thông điệp rõ và `network_warnings` báo ngay khi PC đang đi qua Wi-Fi (`10.10.1.18`) thay vì dây LAN tới `192.168.13.2`; preflight của `InstallQueue` chặn gửi lệnh và tự tạm dừng. |
| 3 | Cài 1 gói Base nhỏ → hiện trên thanh Downloads PS5 → mở chơi được | 🟡 **Đạt phần cài/tải (`SENT`), chờ xác nhận mở app trên PS5** | Ngày `2026-12-09 08:16:49 → 08:16:51.08`: gửi `PS5-Xplorer.pkg` (`LAPY20011`, `81,264,640` byte), PS5 đọc header 64 KB rồi tải song song các đoạn 16 MB qua HTTP `Range` tới đủ byte cuối, DPI trả `{"res":"0"}`, catalog ghi `SENT`. **Còn chờ xác nhận trên TV: icon `PS5-Xplorer` mở chạy bình thường.** |
| 4 | Cài **Base + Update** cùng game → đúng thứ tự `Base → Update → DLC` | ⏳ **Chờ thử trên PS5 thật** | Logic sắp xếp + chặn Update/DLC đi trước Base (`D20`, `409 missing_base`, Base lỗi → dừng hàng đợi) đã pass E2E giả lập (`tests/test_install_queue.py`, `tests/test_audit_fixes.py`). Chờ 1 bộ file `Base + Update` PS4 thật trong `inbox\`. |
| 5 | Gói lớn (**50 GB+**) & rút dây LAN giữa chừng → cắm lại → tải tiếp (`Range`) hoặc báo lỗi rõ | ⏳ **Chờ thử trên PS5 thật** | Đã xử lý `D18` (`DownloadTracker`): DPI v2 chỉ trả lời sau khi tải xong nên worker chờ tiếp chừng nào PS5 còn tải byte, UI hiện `%`; nếu ngưng 120 s không tải thêm byte nào → `FAILED` kèm `%` đã tải + tạm dừng hàng đợi (`tests/test_big_download.py`). Chờ thử với game lớn & rút dây thật. |
| 6 | Truy cập server từ máy khác ngoài whitelist trong LAN → bị chặn **`403`** | ✅ **Đạt** | UI server chỉ bind `127.0.0.1:8000` và trả `403` với mọi `Host` ngoài loopback (đã test sống `2026-12-17`); Pkg server (`:8800`) dùng middleware ASGI thuần chỉ cho phép `ps5.ip` (`192.168.13.2`) + `127.0.0.1`, mọi IP khác nhận `403` trên mọi đường dẫn (`tests/test_pkg_server.py`). *(Với mô hình dây LAN cắm thẳng PS5 ↔ PC, không máy thứ 3 nào chạm được card LAN đó.)* |
| 7 | F12 tab Network trên UI: **không có request nào ra internet** | ✅ **Đạt** | Toàn bộ giao diện (`index.html`, `style.css`, `app.js`, `/icons/*.png`) phục vụ nội bộ từ `127.0.0.1:8000`; không CDN, không Google Fonts, không telemetry. Test tự động `tests/test_safety_no_internet.py` quét toàn bộ mã nguồn, `tools/`, `run.bat`, `config.example.toml` pass 100%. |
| 8 | Sau buổi test: PS5 vẫn bị chặn internet, không có bản cập nhật hệ thống nào được tải | ⏳ **Kiểm tra cuối buổi trên PS5** | Dây LAN nối thẳng vào PC (PC tắt ICS, không bridge/forward) nên PS5 không có gateway ra internet. Vẫn cần kiểm tra mục **Downloads/Uploads** trên màn hình PS5 sau khi xong mục 3–5. |

---

## 2. Các sự cố thực tế đã phát hiện & xử lý trong quá trình T0 → T9

1. **Windows Firewall chặn ngầm toàn bộ kết nối tới cổng `8800` (T0/T9 Lần 1–2, `2026-12-09`)**:
   - *Hiện tượng:* DPI v2 nhận lệnh nhưng không trả lời trong 10 s, pkg server không thấy kết nối TCP nào, PS5 báo `0x80431068` do Windows đặt mạng dây LAN là `Public` hoặc `AllowInboundRules = False`.
   - *Xử lý:* Đổi card dây LAN nối PS5 sang `Private`, bật `AllowInboundRules = True` riêng cho `Private` và mở rule TCP `8800` chỉ cho `192.168.13.2`; bổ sung `ps5hub/netdiag.py` tự cảnh báo đỏ ngay trên UI nếu Windows tự reset dây LAN về `Public` hoặc mở app lúc chưa cắm dây.
2. **Elf Arsenal DPI v2 chỉ trả HTTP response sau khi PS5 tải xong toàn bộ file (`2026-12-09`)**:
   - *Hiện tượng:* Với gói lớn (> vài GB), thời gian tải vượt xa `dpi_timeout = 10 s`.
   - *Xử lý:* Bổ sung `DownloadTracker` (`ps5hub/server/downloads.py`) để worker tự gia hạn chờ câu trả lời thật của DPI chừng nào PS5 còn đang tải đúng token gói đó, đồng thời hiển thị `%` tiến độ trên UI.
3. **Di chuyển/đổi tên thư mục portable làm lệch đường dẫn tuyệt đối trong SQLite (`2026-12-17`)**:
   - *Hiện tượng:* Khi dời thư mục dự án/app từ `D:\BAITAP\PS5` sang `D:\BAITAP\Tool\PS5`, `data\ps5hub.sqlite3` vẫn giữ đường dẫn cũ khiến lần quét kế tiếp tạo bản ghi mới và đánh dấu gói thật `PS5-Xplorer.pkg` thành `INVALID ("Trùng với gói #1")`; tương tự các file bị xóa lúc tắt app chưa được dọn khi mở lại.
   - *Xử lý:* Bổ sung `Catalog.relocate()` và `Ingestor.reconcile_inbox()` chạy ngay trong `Services.start()` trước khi bật `InstallQueue` và `InboxWatcher`; bỏ qua các bản ghi lịch sử đã mất file trên đĩa khi kiểm tra trùng (`DuplicatePackage`). Đã kiểm chứng trực tiếp trên `data\ps5hub.sqlite3` thật, thêm 4 test hồi quy (`426 passed`) và đóng gói lại `PS5PKGHub.exe`.

---

## 3. Quy trình 10 phút chốt nốt 4 mục phần cứng trên PS5 thật

Khi bạn sẵn sàng bật máy PS5 và có file game `.pkg` cần thử, làm theo đúng thứ tự sau để hoàn tất 100% T9:

1. **Chuẩn bị kết nối:**
   - Cắm dây LAN thẳng **PS5 ↔ PC** trước khi mở app.
   - Bật PS5 → chạy exploit → nạp **etaHEN** (bật **DPI v2** + **kstuff**).
   - Mở `PS5PKGHub.exe` tại `d:\BAITAP\Tool\PS5\PS5PKGHub.exe` → xác nhận góc phải trên hiện **`PS5 Online`** (xanh) và không có khung cảnh báo đỏ về mạng/Firewall.
2. **Xác nhận Mục #3 (`PS5-Xplorer`):**
   - Trên màn hình chính PS5, mở **PS5-Xplorer** đã cài ở lần thử trước (hoặc bấm **Cài lại** trong app nếu đã xóa trên PS5) → xác nhận app mở lên hoạt động bình thường.
3. **Kiểm tra Mục #4 (`Base + Update`):**
   - Thả 1 cặp `.pkg` cùng game (**Base `gd`** + **Update `gp`**) vào `inbox\` (hoặc kéo-thả vào cửa sổ app).
   - Bấm **"Cài tất cả (đúng thứ tự)"** → quan sát tab **Hàng đợi** và **Nhật ký**: gói Base tải `0% → 100%` → `Đã gửi DPI`, nghỉ `5 giây`, rồi gói Update mới bắt đầu gửi và cài đúng phiên bản trên PS5.
4. **Kiểm tra Mục #5 (Gói lớn 50 GB+ & Rút dây LAN giữa chừng):**
   - Bấm cài 1 gói game lớn → quan sát thanh `%` tải trên tab **Hàng đợi** vượt mốc 10 giây mà không bị báo timeout giả.
   - Khi đang tải dở (ví dụ ~10–20%), thử **rút dây LAN 5–10 giây rồi cắm lại** (và thử trường hợp rút hẳn > 2 phút) → ghi nhận xem PS5 tự tải tiếp qua HTTP `Range` hay báo lỗi trên PS5 / app dừng sau 120 s kèm `%` đã tải.
5. **Kiểm tra Mục #8 (An toàn cuối buổi):**
   - Vào **Downloads/Uploads** và **System Software** trên PS5 → xác nhận không có bản cập nhật firmware nào được tải và máy vẫn offline hoàn toàn.

> Sau khi chạy xong 4 mục trên, báo lại kết quả quan sát được để cập nhật trạng thái `✅` cuối cùng vào bảng Mục 1 và đóng hoàn toàn T9 trong [PROGRESS.md](../PROGRESS.md).
