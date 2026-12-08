# Báo cáo Review chéo toàn bộ dự án — PS5 PKG Hub (T8)

> **Người review:** Gemini (khác model viết T1–T5 & T7)  
> **Ngày:** 2026-12-08 · **Commit được review:** `4e0b6d4`  
> **Phạm vi:** Toàn bộ `ps5hub/`, `ps5hub/web/static/`, `tools/`, `run.bat`, `config.example.toml`, `tests/test_safety_no_internet.py`.  
> **Nguyên tắc:** Không sửa code trong phiên review này. Dán file này cho Claude Sonnet 5.5 ở phiên tiếp theo để xử lý từng mục theo mức độ ưu tiên.

---

## 1. Đánh giá tổng quan theo 4 trục ưu tiên

| Trục kiểm toán | Kết quả tổng quát | Điểm tốt nổi bật | Vấn đề cần sửa |
| :--- | :--- | :--- | :--- |
| **1. Luật An toàn PS5** | **Tốt — không có vi phạm nghiêm trọng ra internet** | Tách 2 server (UI loopback / pkg LAN); không có URL ra internet, không domain Sony, không ghi/xóa trên PS5; worker đơn đảm bảo tối đa 1 lệnh `SENDING`. | 4 vấn đề (3 trung bình, 1 nhỏ): `min_gap_seconds` bị trừ mất thời gian chờ DPI; ping TCP rỗng liên tục mỗi 5 s; `_read_reply` thiếu tổng deadline; chuẩn hóa IPv6 & phạm vi quét `test_safety_no_internet.py`. |
| **2. Bảo mật** | **Có 2 lỗi cần ưu tiên sửa ở `tools/` và `api/upload`** | Token `secrets.token_urlsafe(24)` (192-bit), không lộ trong API; UI dùng thuần `textContent` (không `innerHTML`, đã kiểm chứng XSS); `Catalog` lưu icon theo `id`. | **1 nghiêm trọng** (Path Traversal ở `tools/inspect_pkg.py --icon-out`), 2 trung bình (thiếu giới hạn ổ đĩa khi upload chunked/song song; CSRF chưa check `Sec-Fetch-Site`), 1 nhỏ (log injection `\r\n` từ `PARAM.SFO`). |
| **3. Đúng đắn** | **Nền tảng chắc chắn, có vài race condition & edge case** | `parse_range` chuẩn RFC 9110, **không off-by-one**; SQLite dùng `BEGIN IMMEDIATE`; `CreateFileW(share=0)` chống đọc file đang copy. | 5 trung bình (`send_to_ps5.py` xóa `.part` đang upload & so sánh trùng bằng `st_size`; race `enqueue`/`cancel` & `cancel` reset `FAILED`; `PkgIncompleteError` kẹt mãi ở `NEW`; `InboxWatcher` phân biệt hoa/thường trên Windows; `serve_pkg` gọi SQLite đồng bộ trên event loop), 4 nhỏ. |
| **4. Chịu file lớn (50 GB+)** | **Đạt về RAM — không đọc cả file vào RAM ở bất kỳ đâu** | `parse_pkg` seek theo offset; `pkg_server` stream 1 MB; `/api/upload` stream 4 MB; `send_to_ps5.py` hard-link cùng ổ / `copyfile` 1 MB. | 1 trung bình (`send_to_ps5.py` không kiểm tra dung lượng trống trước khi copy 50 GB+ khác ổ & không báo tiến trình) + 1 nhỏ (UI bắn nhiều XHR 50 GB+ song song gây tranh chấp I/O). |

---

## 2. Danh sách vấn đề chi tiết

### Mức độ: NGHIÊM TRỌNG

#### [SEC-01] Path Traversal (ghi file ra ngoài thư mục đích) khi dùng `tools/inspect_pkg.py --icon-out`
- **Vị trí:** `tools/inspect_pkg.py:52-56` (kết hợp `ps5hub/pkg/parser.py:174, 258-259`)
- **Mức độ:** **Nghiêm trọng**
- **Phân tích & tình huống tái hiện:**
  - `Catalog` đã cẩn thận tránh dùng `content_id` làm tên file (quyết định D9 trong `ARCHITECTURE.md`), nhưng `tools/inspect_pkg.py:54` lại viết:
    ```python
    icon_path = icon_out / f"{info.content_id or info.title_id}.png"
    icon_path.write_bytes(info.icon_png)
    ```
  - `content_id` đọc thẳng từ 36 byte ASCII ở offset `0x40` của header `.pkg` (hoặc `PARAM.SFO`) mà không lọc ký tự phân tách đường dẫn (`/`, `\`, `..`, `:`).
  - Một file `.pkg` tự tạo hoặc độc hại chỉ cần đặt `content_id` là `../../../../Users/Public/test` (hoặc `..\..\evil`) kèm 1 PNG hợp lệ ở entry `0x1200`. Khi người dùng chạy `python tools\inspect_pkg.py suspect.pkg --icon-out icons`, script sẽ ghi file `.png` ra ngoài thư mục `icons/` (và ghi đè nếu trùng tên).
- **Gợi ý sửa:**
  - Chỉ giữ ký tự `[A-Za-z0-9._-]` khi tạo tên file từ `content_id`/`title_id`, hoặc đặt tên theo `path.stem` đã sanitize, đồng thời kiểm tra `icon_path.resolve().is_relative_to(icon_out.resolve())` trước khi ghi.

---

### Mức độ: TRUNG BÌNH

#### [SAFE-01] `min_gap_seconds` bị đo từ TRƯỚC khi gọi DPI → có thể bắn 2 lệnh cài liền nhau 0 giây nghỉ
- **Vị trí:** `ps5hub/install_queue/core.py:254-272` (cụ thể dòng `256-258`)
- **Mức độ:** **Trung bình** (ảnh hưởng Luật An toàn #3 — tránh dồn lệnh lên PS5)
- **Phân tích & tình huống tái hiện:**
  - `self._last_submit = self._clock()` được gán **trước** `self.dpi.submit_install(url)`.
  - Nếu lệnh cài gói 1 mất ≥ 5 giây (bằng `min_gap_seconds = 5.0`) để PS5 xử lý và trả phản hồi, thì ngay khi nhận xong phản hồi, `_gap_remaining_locked()` trả về `0.0` và worker gửi tiếp lệnh gói 2 **ngay lập tức** (khoảng nghỉ thực tế = 0 giây).
- **Gợi ý sửa:**
  - Cập nhật `self._last_submit = self._clock()` **sau** khi `submit_install(url)` kết thúc (trong nhánh `finally:` của mỗi lần gọi `submit_install`), để PS5 luôn có ít nhất `min_gap_seconds` nghỉ giữa thời điểm kết thúc lệnh trước và bắt đầu lệnh sau.

#### [SAFE-02] `DpiV1Client._read_reply` không có tổng deadline → worker hàng đợi có thể bị treo lâu
- **Vị trí:** `ps5hub/dpi/v1.py:62-87`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - `sock.recv(4096)` dùng `self.timeout` cho **mỗi lần gọi `recv`**, không giảm dần theo thời gian đã trôi qua.
  - Nếu dịch vụ DPI v1 trên PS5 bị lỗi/treo và rỉ từng vài byte rác mỗi `(timeout - 1)` giây mà không đóng socket, vòng `while len(buf) < MAX_REPLY` có thể giữ worker duy nhất của `InstallQueue` bị khóa rất lâu, khiến nút tắt app (`InstallQueue.stop()` chờ `join(timeout=dpi.timeout + 5)` ở `core.py:105`) hết thời gian chờ và không dừng sạch.
- **Gợi ý sửa:**
  - Tính `deadline = time.monotonic() + self.timeout` ở đầu `_read_reply` và cập nhật `sock.settimeout(remaining)` trước mỗi lần `sock.recv`; khi `remaining <= 0` thì ném `DpiUnavailable(..., sent=True)` (hoặc trả `buf` nếu đã có dữ liệu).

#### [SAFE-03] Ping TCP rỗng mỗi 5 giây tới cổng DPI của PS5 — rủi ro gây nhiễu / spam socket trên PS5
- **Vị trí:** `ps5hub/dpi/v1.py:26-32`, `ps5hub/dpi/v2.py:47-53`, `ps5hub/services.py:26, 56-70`, `ps5hub/web/static/app.js:12, 886-894`
- **Mức độ:** **Trung bình** (ảnh hưởng độ ổn định PS5 / Luật An toàn #3)
- **Phân tích & tình huống tái hiện:**
  - UI gọi `GET /api/ps5/status` mỗi 5 giây, trong khi cache phía server là 3 giây → liên tục mở 1 kết nối TCP mới tới cổng `9090` (DPI v1) hoặc `12800` (DPI v2) trên PS5 rồi đóng ngay không gửi dữ liệu (12 kết nối/phút khi mở trình duyệt, kể cả khi không cài gì).
  - Một số server C đơn luồng trên homebrew PS5 xử lý kết nối rỗng (`recv == 0`) kém hoặc in log liên tục vào `klog`, thậm chí có thể làm kẹt khi PS5 đang tải gói lớn.
  - Thêm nữa, trong `services.py:60`, `self._ping_lock` bị giữ trong suốt thời gian `ping()` (tối đa 3 s khi PS5 offline).
- **Gợi ý sửa:**
  - Tăng chu kỳ poll `/api/ps5/status` trên UI lên ~15–30 s khi rảnh (và thêm nút "Kiểm tra PS5 ngay"), nâng `PING_CACHE_SECONDS` lên ~10 s; tránh gọi ping nền trong khi queue đang ở trạng thái `SENDING`. Đảm bảo kiểm chứng hành vi kết nối rỗng ở T9.

#### [SAFE-04] Chuẩn hóa IP whitelist & URL IPv6 chưa nhất quán
- **Vị trí:** `ps5hub/config.py:68-74, 182` và `ps5hub/server/pkg_server.py:252`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - `config.py` cho phép IPv6 ULA (`fd00::...`) qua `is_lan_address`. Tuy nhiên:
    1. `config.py:182` lưu chuỗi IP chưa chuẩn hóa (`fd00::0001`), còn `pkg_server.py:90-99` chuẩn hóa `client_ip` thành `fd00::1` → `client_ip in self.allowed_ips` bị sai và trả `403`.
    2. `pkg_server.py:252` ghép `f"http://{host}:{port}/pkg/{token}"` không bọc dấu ngoặc vuông `[...]` khi `host` chứa `:` → sinh URL sai cú pháp `http://fd00::1:8800/pkg/...`.
- **Gợi ý sửa:**
  - Chuẩn hóa mọi IP bằng `str(ipaddress.ip_address(ip))` ngay trong `parse_config`.
  - Trong `build_download_url`: nếu `":" in host` thì bọc `f"[{host}]"`.

#### [SEC-02] `POST /api/upload` bỏ qua kiểm tra dung lượng ổ đĩa khi thiếu `Content-Length` và có race khi upload song song
- **Vị trí:** `ps5hub/api/routes.py:336-363`
- **Mức độ:** **Trung bình** (bảo mật cục bộ & khả năng chịu file lớn 50 GB+)
- **Phân tích & tình huống tái hiện:**
  1. Nếu client gửi request `Transfer-Encoding: chunked` (không có header `Content-Length`), `expected` là `None` (`routes.py:337`) → nhánh kiểm tra `DISK_MARGIN` ở dòng `339-342` bị bỏ qua hoàn toàn, có thể ghi tới khi cạn sạch ổ đĩa Windows.
  2. Nếu người dùng thả 2 file 40 GB cùng lúc trên UI (`app.js:779` gửi song song tất cả các file!) khi ổ chỉ còn trống 50 GB, cả 2 request đều vượt qua kiểm tra `free` ban đầu, sau đó ghi song song làm đầy cứng ổ đĩa.
- **Gợi ý sửa:**
  - Kiểm tra `shutil.disk_usage(inbox).free < DISK_MARGIN` định kỳ trong vòng lặp ghi (ví dụ mỗi 64–128 MB đã ghi), và cộng dồn số byte đang được dự trữ cho các upload đang chạy.
  - Ở `app.js`, xếp hàng upload tuần tự 1 file tại một thời điểm thay vì chạy song song nhiều XHR 50 GB+.

#### [SEC-03] Guard CSRF chỉ kiểm tra khi có header `Origin`, chưa tận dụng `Sec-Fetch-Site`
- **Vị trí:** `ps5hub/main.py:73-77`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - Hiện tại `_LocalOnlyGuard` chỉ chặn request ghi (`POST`/`DELETE`) khi `origin is not None` và không phải loopback. Nếu một trình duyệt/extension gửi request ghi cross-site trong bối cảnh không gắn `Origin` (hoặc bị strip), guard sẽ cho qua. Ngoài ra `POST /api/upload` chấp nhận bất kỳ `Content-Type` nào (kể cả `text/plain` là CORS simple request).
- **Gợi ý sửa:**
  - Trong `_LocalOnlyGuard`: với mọi method không thuộc `SAFE_METHODS`, nếu có `Sec-Fetch-Site` thì chỉ chấp nhận `"same-origin"` hoặc `"none"` (chặn `"cross-site"` và `"same-site"` khác cổng); nếu cả `Origin` lẫn `Referer` có mặt đều phải là loopback.

#### [COR-01] `tools/send_to_ps5.py`: xung đột xóa `.part` đang upload, bỏ qua nhầm file khác nội dung cùng size, không check dung lượng đĩa & bỏ lọt file bắt đầu bằng `.`/`~$`
- **Vị trí:** `tools/send_to_ps5.py:34-44, 58-77`
- **Mức độ:** **Trung bình** (đúng đắn & chịu file lớn 50 GB+)
- **Phân tích & tình huống tái hiện:**
  1. **Xóa nhầm `.part` đang ghi (dòng `61-62`):** Nếu Web UI đang upload `game.pkg` (đang ghi `inbox/game.pkg.part`, chưa có `inbox/game.pkg`) hoặc người dùng bấm Send To 2 lần liên tiếp với file 50 GB đang copy khác ổ, tiến trình thứ 2 thấy `inbox/game.pkg` chưa tồn tại → gọi `part.unlink(missing_ok=True)` gây lỗi `PermissionError` hoặc phá file đang copy.
  2. **So sánh trùng bằng `st_size` (dòng `40`):** `candidate.stat().st_size == src.stat().st_size` sẽ bỏ qua file khác hoàn toàn nếu tình cờ trùng tên (`update.pkg`) và trùng kích thước (ví dụ hai file lỗi/DLC có cùng kích thước block).
  3. **Thiếu kiểm tra chỗ trống ổ đĩa (dòng `73`):** Copy file 50 GB+ sang ổ khác bằng `shutil.copyfile` mà không kiểm tra `shutil.disk_usage(inbox).free` trước (khác với `/api/upload` có `DISK_MARGIN`), dễ làm đầy cứng ổ chứa `inbox`. Đồng thời chạy dưới `pythonw` không có feedback tiến trình khiến người dùng tưởng treo và bấm lại.
  4. **Tên file bị watcher bỏ qua (dòng `37`):** File có tên bắt đầu bằng `.` hoặc `~$` (vd `.game.pkg`) được `send_to_ps5.py` đưa vào inbox báo `✓`, nhưng `InboxWatcher.is_candidate` (`watcher/inbox.py:25, 43`) bỏ qua vĩnh viễn → không bao giờ xuất hiện trên UI.
- **Gợi ý sửa:**
  - Dùng `open(part, "xb")` hoặc đặt tên `.part` duy nhất theo PID (`f"{target.name}.{os.getpid()}.part"`) thay vì `part.unlink(missing_ok=True)`.
  - Ở `_free_target`, chỉ bỏ qua khi `same_file(candidate, src)` (trùng inode/hardlink), hoặc nếu muốn kiểm tra trùng nội dung thì đọc so sánh `parse_pkg` / header thay vì chỉ `st_size`.
  - Trước khi `copyfile`, kiểm tra dung lượng trống `>= src.stat().st_size + 512 MiB`.
  - Lọc/chuẩn hóa tên file đầu vào (từ chối hoặc bỏ tiền tố `.`/`~$`) khớp với `is_candidate`.

#### [COR-02] Race condition giữa `InstallQueue.enqueue` và `cancel`, cộng thêm `cancel` cho phép reset gói `FAILED`
- **Vị trí:** `ps5hub/install_queue/core.py:129-164`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  1. **Race `enqueue` ↔ `cancel`:** Ở `enqueue()` (`core.py:142-146`), `self.catalog.set_status(package_id, S.QUEUED)` chạy **ngoài** `with self._cond:`. Nếu luồng khác gọi `cancel(package_id)` ngay sau dòng 142 và trước dòng 144, `cancel` không thấy `package_id` trong `_pending`, đặt DB về `PARSED`, rồi `enqueue` mới vào lock và append job `PARSED` vào `_pending`. Hệ quả: `GET /api/queue` hiển thị gói đã hủy trong danh sách chờ (dù worker sau này sẽ bỏ qua).
  2. **`cancel` trên gói `FAILED`:** `cancel()` (`core.py:163`) không kiểm tra gói có đang là `QUEUED` không. Vì `models.py:53` cho phép chuyển `FAILED → PARSED`, gọi `POST /api/packages/{id}/cancel` với gói `FAILED` sẽ trả `200 OK`, xóa mất thông báo lỗi và đổi gói về `PARSED`.
- **Gợi ý sửa:**
  - Đặt kiểm tra + `set_status` + thao tác `_pending` trong cùng một lock (`with self._cond:`), hoặc kiểm tra lại trạng thái trước khi append vào `_pending`.
  - Trong `cancel()`, xác nhận gói đang có trong `_pending` (hoặc đang ở trạng thái `QUEUED`); nếu không thì raise `InvalidTransition`.

#### [COR-03] `InboxWatcher` dùng `Path` phân biệt chữ hoa/thường trên Windows → đổi tên hoa/thường gây báo xóa giả
- **Vị trí:** `ps5hub/watcher/inbox.py:101-102, 140, 156-165`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - `Catalog` chuẩn hóa đường dẫn bằng `os.path.normcase(str(path))` (`catalog/store.py:110`), nhưng `InboxWatcher` lại lưu key của `self._done` và `self._pending` là `Path` phân biệt hoa/thường.
  - Trên Windows, nếu người dùng đổi tên `game.pkg` → `Game.pkg` (cùng 1 file), `scan_once()` thấy `Path(".../game.pkg")` không còn trong `current` → gọi `on_removed(game.pkg)`! `Ingestor.handle_removed` tra DB theo `path_key` (không phân biệt hoa/thường) nên khớp đúng dòng đó và **xóa khỏi catalog** (hoặc ghi lỗi `"File đã bị xóa"` nếu đang `SENT`), dù file vẫn nằm nguyên trong inbox.
- **Gợi ý sửa:**
  - Dùng `os.path.normcase(str(path))` làm khóa trong `self._done` / `self._pending` (và lưu `Path` gốc làm trường bên trong value).

#### [COR-04] File bị tải thiếu (`PkgIncompleteError`) bị kẹt vĩnh viễn ở trạng thái `NEW` ("Đang đọc…")
- **Vị trí:** `ps5hub/watcher/inbox.py:174-176` và `ps5hub/ingest.py:44-47`
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - Người dùng copy/tải dở một file `.pkg` bị đứt giữa chừng (không còn tiến trình nào mở file, kích thước không đổi sau `stable_seconds`, nhưng nhỏ hơn `package_size` trong header).
  - Watcher đánh dấu `self._done[path] = sig` và gọi `handle_ready`. `Ingestor` bắt `PkgIncompleteError`, giữ `status = NEW` kèm `error = "Chưa đọc được: File chưa đủ..."`.
  - Trên Web UI, badge hiển thị `"Đang đọc…"` mãi mãi dù watcher không còn quét lại nữa trừ khi file thay đổi trên đĩa hoặc người dùng tự bấm **Đọc lại**.
- **Gợi ý sửa:**
  - Vì watcher đã xác nhận file ổn định `stable_seconds` **và** `CreateFileW(share=0)` thành công (không tiến trình nào đang mở ghi), một file vẫn thiếu dữ liệu so với header lúc này gần như chắc chắn là tải thiếu/cắt cụt — nên phân biệt rõ thông báo trên UI (vd `"File chưa đủ dữ liệu"` thay vì `"Đang đọc…"`), hoặc chuyển sang `INVALID` kèm thông điệp rõ ràng (khi file được chép lại đầy đủ, `register_file` sẽ tự đưa `INVALID → NEW` và đọc lại!).

#### [COR-05] `serve_pkg` chạy SQLite và `stat()` đồng bộ trực tiếp trên `asyncio` event loop chung của 2 server
- **Vị trí:** `ps5hub/server/pkg_server.py:179-198` (và `ps5hub/main.py:164`)
- **Mức độ:** **Trung bình**
- **Phân tích & tình huống tái hiện:**
  - `serve_pkg` được khai báo `async def`, nhưng bên trong gọi thẳng hàm đồng bộ `resolve_token(token)` (mở SQLite `timeout=10` s ở `store.py:134`) và `path.stat()` / `path.is_file()` ngay trên event loop chính.
  - Vì UI server và Pkg server chạy chung một vòng lặp asyncio (`asyncio.gather` ở `main.py:164`), nếu ổ đĩa chậm hoặc SQLite đang bận ghi, request tải từ PS5 có thể làm khựng toàn bộ event loop (bao gồm cả stream HTTP đang tải và API quản lý).
- **Gợi ý sửa:**
  - Bỏ từ khóa `async` khỏi `serve_pkg` (để FastAPI tự đẩy sang threadpool) hoặc bọc `resolve_token` + `stat` bằng `await anyio.to_thread.run_sync(...)`, và kiểm tra file bằng `stat.S_ISREG(st.st_mode)` thay vì gọi `path.is_file()` thêm 1 lần `stat`.

---

### Mức độ: NHỎ

#### [MIN-01] `Catalog.set_parsed` báo nhầm "gói trùng" khi 2 gói khác nhau cùng có `content_id == ""`
- **Vị trí:** `ps5hub/catalog/store.py:212-218` (kết hợp `ps5hub/pkg/parser.py:258`)
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:** Hai file `.pkg` homebrew/không chuẩn cùng thiếu `CONTENT_ID` (chỉ có `TITLE_ID` khác nhau) và cùng `APP_VER = "01.00"` → cả hai có `content_id = ""`, câu SQL `WHERE content_id = ? AND app_ver IS ?` sẽ khớp nhau và đánh gói thứ 2 là `INVALID` (trùng).
- **Gợi ý sửa:** Chỉ kiểm tra trùng theo `content_id` khi `info.content_id` khác rỗng; khi rỗng có thể kiểm tra theo `(title_id, pkg_kind, app_ver)`.

#### [MIN-02] `_FileStreamResponse` có thể trì hoãn đóng file handle trên Windows nếu client ngắt đúng lúc đọc đĩa
- **Vị trí:** `ps5hub/server/pkg_server.py:144-150`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:** Khi client ngắt kết nối đúng khoảnh khắc thread đọc đĩa đang chạy bên trong `_iter_file`, `self._generator.close()` ném `ValueError("generator already executing")` và bị `suppress(ValueError)` bỏ qua → file handle có thể còn mở đến tận chu kỳ garbage collection, tạm thời cản trở Windows xóa/di chuyển file `.pkg`.
- **Gợi ý sửa:** Dùng cờ `threading.Event` hủy để `_iter_file` tự đóng file ngay khi chunk hiện tại đọc xong, hoặc gọi `close()` lại sau khi threadpool hoàn tất bước đọc.

#### [MIN-03] Middleware `_IpWhitelist` và `_LocalOnlyGuard` bỏ qua `scope["type"] == "websocket"`
- **Vị trí:** `ps5hub/server/pkg_server.py:160-162` và `ps5hub/main.py:65-67`
- **Mức độ:** **Nhỏ** (phòng ngừa cho Phase 2 — hiện chưa có route WebSocket)
- **Tình huống tái hiện:** Nếu Phase 2 thêm WebSocket (ví dụ stream `klog` trực tiếp), các kết nối WebSocket sẽ đi xuyên qua cả `_LocalOnlyGuard` và `_IpWhitelist`.
- **Gợi ý sửa:** Kiểm tra `if scope["type"] not in ("http", "websocket"):` (hoặc áp dụng whitelist/Host/Origin cho cả `"websocket"`).

#### [MIN-04] `tests/test_safety_no_internet.py` chưa quét `tools/` và `run.bat`
- **Vị trí:** `tests/test_safety_no_internet.py:14-15, 32`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:** Hiện test chỉ quét `ps5hub/`. Nếu một URL ra internet vô tình lọt vào `tools/*.py`, `tools/*.ps1` hoặc `run.bat`, regression guard sẽ không báo.
- **Gợi ý sửa:** Mở rộng danh sách thư mục quét sang cả `tools/` và file `run.bat` (thêm hậu tố `.ps1`, `.bat`).

#### [MIN-05] Log injection từ ký tự xuống dòng `\r\n` trong `TITLE` / `CONTENT_ID` của `PARAM.SFO`
- **Vị trí:** `ps5hub/pkg/sfo.py:66`, `ps5hub/pkg/parser.py:174, 256`, `ps5hub/ingest.py:66`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:** File `.pkg` chứa `\r\n` trong trường `TITLE` của `PARAM.SFO` sẽ làm giả dòng log mới trong log console/file text. (Trên Web UI đã an toàn vì dùng `textContent`.)
- **Gợi ý sửa:** Thay thế ký tự điều khiển `[\r\n\x00-\x1f]` bằng khoảng trắng khi chuẩn hóa chuỗi trong `parser._build_info`.

#### [MIN-06] `run.bat` vẫn tự mở trình duyệt ngay cả khi `config.toml` bị lỗi cấu hình
- **Vị trí:** `run.bat:15-18`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:** Khi người dùng sửa nhầm IP public trong `config.toml`, dòng 15 không thoát mà rơi về `UIPORT=8000`, dòng 17 hẹn mở trình duyệt `http://127.0.0.1:8000` (báo lỗi kết nối) trong khi dòng 18 (`python -m ps5hub`) đã dừng ngay với exit code 2.
- **Gợi ý sửa:** Kiểm tra `if errorlevel 1 (pause & exit /b 2)` ngay sau lệnh đọc `load_config().ui.port` ở dòng 15 trước khi `start` mở trình duyệt.

#### [MIN-07] Xác minh thực tế còn treo trước khi chạy PS5 thật (T0 / T9)
- **Vị trí:** `ps5hub/pkg/parser.py:24-26`, `ps5hub/dpi/v1.py:6-8, 27`, `ps5hub/dpi/v2.py:8`, `ps5hub/server/pkg_server.py:242`
- **Gợi ý:** Giữ nguyên các điểm `CẦN XÁC MINH` này trong checklist T9:
  1. `package_size` ở `0x430` trên `.pkg` PS4 thật (retail & fPKG) có luôn bằng kích thước file thực tế không.
  2. DPI v1/v2 có yêu cầu URL kết thúc bằng `.pkg` không (`build_download_url(..., filename=)`).
  3. DPI v2 có báo từ chối bên trong HTTP `200 OK` (JSON lỗi) hay không.
  4. DPI v1 có ổn định khi nhận kết nối TCP rỗng (`ping`) nhiều lần hay không.

---

## 3. Thứ tự khuyến nghị cho Claude Sonnet 5.5 khi sửa

1. **Ưu tiên 1 (Bảo mật — sửa ngay):** `[SEC-01]` (`tools/inspect_pkg.py`), `[SEC-02]` (`api/routes.py` + xếp hàng upload tuần tự ở `app.js`), `[SEC-03]` (`main.py`).
2. **Ưu tiên 2 (An toàn PS5 & Đúng đắn cốt lõi):** `[SAFE-01]` (`core.py`), `[SAFE-02]` (`dpi/v1.py`), `[COR-02]` (`core.py`), `[COR-01]` (`tools/send_to_ps5.py`), `[COR-05]` (`pkg_server.py`).
3. **Ưu tiên 3 (Edge case Windows & ổn định):** `[SAFE-03]`, `[SAFE-04]`, `[COR-03]`, `[COR-04]`, và các mục `[MIN-01]` → `[MIN-06]`.
4. Sau khi sửa xong: bổ sung unit test cho từng lỗi đã sửa và chạy lại toàn bộ `pytest` + `tests/test_safety_no_internet.py`.

---

## 4. Kết quả xử lý (T8b — Claude Sonnet 5.5, 2026-12-08)

Test hồi quy cho từng mục: `tests/test_review_fixes.py` (43 test). Toàn bộ: **354 test pass**.
Đã chạy thử đầu-cuối (upload → đọc → cài qua DPI v1 giả lập → tải pkg) và chụp màn hình UI.

| Mục | Kết quả | Cách sửa |
| :-- | :-- | :-- |
| SEC-01 | ✅ Đã sửa | `icon_file_name` chỉ giữ `[A-Za-z0-9._-]`; `save_icon` kiểm tra file nằm đúng trong `--icon-out`. Mức thực tế: trung bình (tool CLI người dùng tự chạy, chỉ ghi PNG). |
| SAFE-01 | ✅ Đã sửa | `_last_submit` gán trong `finally` **sau** `submit_install`. |
| SAFE-02 | ✅ Đã sửa | `_read_reply` có tổng deadline, `settimeout(remaining)` trước mỗi `recv`. DPI v2 (`http.client`) vẫn là timeout theo từng thao tác — chấp nhận (v2 chưa dùng tới khi chưa có T0). |
| SAFE-03 | ✅ Đã sửa | UI poll trạng thái 15 s; cache ping 10 s; không ping khi hàng đợi đang gửi lệnh. Hành vi DPI với kết nối rỗng vẫn cần xác minh ở T9. |
| SAFE-04 | ✅ Đã sửa | Chuẩn hóa `ps5.ip`, `bind_host`, `allowed_ips`, IP client; URL IPv6 có `[...]`. |
| SEC-02 | ✅ Đã sửa | Trừ dung lượng các upload đang chạy khi kiểm tra ban đầu; kiểm tra lại mỗi 128 MB (cả khi không có Content-Length) → 507 `disk_full`; UI tải lần lượt từng file. |
| SEC-03 | ✅ Đã sửa | Guard chặn `Sec-Fetch-Site` khác `same-origin`/`none`, và `Origin`/`Referer` không phải loopback (cả `Origin: null`). Không ép Content-Type: `Sec-Fetch-Site` + `Origin` đã chặn request "simple" từ trang khác. |
| COR-01 | ✅ Đã sửa (1–4) | File tạm `<tên>.<pid>.part`; so trùng bằng size + 1 MiB đầu/cuối; kiểm tra chỗ trống trước khi copy; bỏ tiền tố `.`/`~$`; nếu tên bị chiếm giữa chừng thì chọn tên khác. **Chưa làm**: thanh tiến trình khi copy (pythonw không có cửa sổ). |
| COR-02 | ✅ Đã sửa | `enqueue` kiểm tra + đổi trạng thái + thêm vào hàng trong cùng khóa; `cancel` chỉ nhận gói QUEUED (gói FAILED giữ nguyên lỗi). |
| COR-03 | ✅ Đã sửa | Watcher dùng khóa `normcase(path)`. |
| COR-04 | ✅ Đã sửa (theo hướng khác) | Vẫn giữ NEW (không INVALID — `package_size` @0x430 chưa xác minh, xem D16); thông báo rõ "File chưa đủ dữ liệu…", UI hiện badge "Thiếu dữ liệu" và có nút Đọc lại. |
| COR-05 | ✅ Đã sửa | Tra token + `stat` chạy bằng `anyio.to_thread`; dùng `S_ISREG` thay `is_file()`. |
| MIN-01 | ✅ Đã sửa | `content_id` rỗng → so trùng theo `(title_id, pkg_kind, app_ver)`. |
| MIN-02 | ✅ Đã sửa | Nếu thread còn đang đọc, chờ (tối đa 5 s, có shield) rồi mới `close()` generator. |
| MIN-03 | ✅ Đã sửa | UI guard kiểm tra cả websocket (đóng mã 1008); pkg server luôn từ chối websocket. |
| MIN-04 | ✅ Đã sửa | Test an toàn quét thêm `tools/`, `run.bat`, `config.example.toml`, đuôi `.ps1/.bat/.cmd`. |
| MIN-05 | ✅ Đã sửa | Parser thay ký tự điều khiển trong metadata bằng khoảng trắng. |
| MIN-06 | ✅ Đã sửa | `run.bat` chạy `python -m ps5hub --check-config` trước; lỗi thì dừng, không mở trình duyệt. (Kèm: `--help` không còn lỗi mã hóa khi chuyển hướng output.) |
| MIN-07 | ⏳ T9 | Vẫn là các điểm CẦN XÁC MINH trên PS5 thật. |

---

## 5. Review lại T8b (T8c — Gemini, 2026-12-08)

> **Phạm vi đối chiếu:** `git diff 158d6c7 2033ffc`, toàn bộ module rủi ro cao và `tests/test_review_fixes.py`.  
> **Kết quả chạy test:** `.venv\Scripts\python -m pytest -q` → **354 passed, 1 warning** (`StarletteDeprecationWarning`).  
> **Kiểm tra Luật An toàn sau T8b:** **Đạt** — không có request ra internet (kể cả `tools/` và `run.bat`), không bind `0.0.0.0`, không ghi/xóa file trên PS5, không có đường nào gửi 2 lệnh cài song song (worker đơn + `self._cond` + `BEGIN IMMEDIATE` + `sent=True` không retry).

### 5.1. Bảng kết luận từng mục (SEC-01 … MIN-06)

| Mục | Kết luận | Ghi chú |
| :--- | :--- | :--- |
| **SEC-01** | **Đạt** | Path traversal bị chặn bằng whitelist ký tự + kiểm tra `icon_path.parent != root`; test thất bại trên code cũ. **Đồng ý hạ mức xuống Trung bình**: đây là tool CLI chạy tay cục bộ và chỉ ghi PNG đã kiểm tra chữ ký `\x89PNG`, không phải RCE từ xa. Còn 1 góc nhỏ với tên thiết bị Windows (`NEW-03`). |
| **SAFE-01** | **Đạt** | `_last_submit` gán trong `finally` sau `submit_install` đúng trên mọi nhánh (thành công, từ chối, retry, ngoại lệ); bất biến nghỉ ≥ `min_gap_seconds` giữ vững; test bắt được lỗi cũ. |
| **SAFE-02** | **Đạt** | `_read_reply` dùng tổng deadline `time.monotonic() + self.timeout` và `settimeout(remaining)` trước mỗi `recv`; mọi lỗi sau `sendall` đều trả `sent=True` hoặc `DpiProtocolError` (không bao giờ gửi lại); test bắt được lỗi cũ. |
| **SAFE-03** | **Đạt** | UI poll 15 s, cache 10 s, bỏ ping khi queue có `current_package_id`; test bắt được lỗi cũ. Lưu ý nhỏ: nếu PS5 tắt ngay giữa lệnh gửi và từ chối nhanh, thanh trên có thể hiển thị "Online" từ cache tối đa ~10–25 s trong khi banner hàng đợi đã tạm dừng ngay với lý do offline (không ảnh hưởng an toàn PS5). |
| **SAFE-04** | **Đạt** | Chuẩn hóa IP ở `config.py` + `is_allowed`, bọc `[...]` cho IPv6 ở `build_download_url`; test bắt được lỗi cũ. |
| **SEC-02** | **Đạt một phần** | Upload chunked kiểm tra lại mỗi 128 MB (`507 disk_full`) và UI xếp hàng tuần tự (`pumpUploads`) đã hoạt động và có test bắt được lỗi cũ; tuy nhiên vẫn còn **2 lỗi trung bình** ở `routes.py` (`NEW-01` race qua `await part.open("xb")` và `NEW-02` `finally` không shield nên hủy upload làm sót file `.part`) + 1 góc nhỏ ở `app.js` (`NEW-04`). |
| **SEC-03** | **Đạt** | `_reject_reason` chặn `Sec-Fetch-Site` khác `same-origin`/`none`, chặn `Origin`/`Referer` ngoài loopback (gồm `Origin: null`), không chặn nhầm Web UI (`127.0.0.1` / `localhost`) hay `tools/send_to_ps5.py` (`GET /health`); test bắt được lỗi cũ. Còn 1 góc nhỏ khi thiếu `Sec-Fetch-Site` (`NEW-05`). |
| **COR-01** | **Đạt** | File tạm `<name>.<pid>.part`, `same_content` so 1 MiB đầu + 1 MiB cuối, kiểm tra dung lượng trống trước khi copy, `inbox_name` bỏ `.`/`~$`, vòng lặp retry khi trùng tên lúc rename; hard link + `part.unlink()` chỉ giảm link count, không bao giờ xóa file gốc; 5 test bắt được lỗi cũ. |
| **COR-02** | **Đạt** | `enqueue` và `cancel` giữ `self._cond` quanh bước kiểm tra + SQLite; thứ tự khóa luôn là `_cond → SQLite` (worker/pause/`_fail` không giữ SQLite khi lấy `_cond`) nên **không có deadlock**; `cancel` từ chối `FAILED`/`PARSED`; bất biến tối đa 1 `SENDING` giữ nguyên; test bắt được lỗi cũ. |
| **COR-03** | **Đạt** | Khóa `normcase(path)` + `_paths` giữ chính tả mới nhất trên đĩa; đổi tên hoa/thường rồi xóa truyền đúng `Path` tới `on_removed` và khớp `path_key` trong Catalog; test bắt được lỗi cũ trên Windows. |
| **COR-04** | **Đạt** | **Đồng ý với quyết định D16** (giữ `NEW`, không chuyển `INVALID`): `package_size @0x430` chưa xác minh với fPKG thật, `NEW` không thuộc `SERVABLE_STATUSES` và không vào queue nên an toàn tương đương `INVALID`, đồng thời UI tách riêng badge `"Thiếu dữ liệu"` + nút `Đọc lại`. Lưu ý nhỏ: `test_review_fixes.py` chưa có test kiểm tra badge `"Thiếu dữ liệu"` trên `app.js` (mới kiểm tra thông điệp backend ở `test_ingest.py`). |
| **COR-05** | **Đạt** | Tra token + `stat` + `S_ISREG` đã chạy qua `anyio.to_thread.run_sync(_lookup_file, ...)` ngoài event loop. Lưu ý nhỏ: chưa có test hồi quy riêng trong `test_review_fixes.py` xác nhận `_lookup_file` chạy trên worker thread. |
| **MIN-01** | **Đạt** | `content_id == ""` so trùng theo `(title_id, pkg_kind, app_ver)`; test bắt được lỗi cũ. |
| **MIN-02** | **Đạt** | `_close_generator` chạy trong `CancelScope(shield=True)` chờ tối đa 5 s để chunk 1 MB đọc xong rồi `close()`, không làm treo tắt app và giải phóng handle trên Windows. Lưu ý nhỏ: chưa có test hồi quy riêng mô phỏng `ValueError("generator already executing")` trong `test_review_fixes.py`. |
| **MIN-03** | **Đạt** | UI guard kiểm tra websocket (đóng mã `1008`), pkg server từ chối mọi websocket mã `1008`; test bắt được lỗi cũ. |
| **MIN-04** | **Đạt** | `tests/test_safety_no_internet.py` quét thêm `tools/`, `run.bat`, `config.example.toml` và các đuôi `.ps1/.bat/.cmd`. |
| **MIN-05** | **Đạt** | `_clean` thay `[\x00-\x1f\x7f]+` bằng khoảng trắng cho mọi trường chuỗi và `content_id`; test bắt được lỗi cũ. |
| **MIN-06** | **Đạt** | `run.bat` chạy `python -m ps5hub --check-config` và thoát `exit /b 2` trước khi mở trình duyệt; test kiểm tra đúng thứ tự lệnh. Lưu ý nhỏ: `--check-config` chỉ kiểm tra `load_config()`, chưa kiểm tra `pkg_server_host()` (nếu PC mất mạng LAN thì server thoát sau khi `run.bat` đã hẹn mở trình duyệt). |

---

### 5.2. Danh sách lỗi mới / lỗ hổng còn sót trong bản sửa T8b

#### [NEW-01] Race condition giữ chỗ dung lượng upload qua `await part.open("xb")`
- **Vị trí:** `ps5hub/api/routes.py:346-358` (trái với nhận xét ở dòng `41-42`)
- **Mức độ:** **Trung bình**
- **Tình huống tái hiện:**
  - Comment dòng `42` ghi *"no await between check and update"*, nhưng thực tế dòng `353` có `f = await anyio.to_thread.run_sync(lambda: part.open("xb"))` nằm **giữa** bước đọc `reserved = sum(_upload_reservations.values())` (dòng `347`) và bước ghi `_upload_reservations[upload_id] = expected or 0` (dòng `358`).
  - Khi 2 tab trình duyệt (hoặc 2 client cục bộ) gửi đồng thời 2 request `POST /api/upload` cho 2 file 40 GB trên ổ còn trống 50 GB: request 1 vượt qua kiểm tra ở dòng `348` rồi nhường event loop ở `await part.open("xb")`; request 2 chạy ngay lúc đó thấy `_upload_reservations` vẫn rỗng nên cũng vượt qua dòng `348`, dẫn tới cả 2 cùng ghi vào ổ đĩa (chỉ dừng muộn sau khi đụng ngưỡng kiểm tra định kỳ `DISK_CHECK_EVERY`). Ngoài ra `shutil.disk_usage(inbox)` ở dòng `346` cũng chạy đồng bộ trên event loop chung.
- **Gợi ý sửa:**
  - Dùng khóa đếm tăng dần (`itertools.count`) thay cho `id(f)`, cộng đặt chỗ vào `_upload_reservations[upload_id]` **ngay trước** `await part.open("xb")` (sau khi `disk_usage` trả về, không có `await` xen giữa check và reserve), và giải phóng trong `try/finally` nếu `part.open("xb")` lỗi. Chạy `shutil.disk_usage` qua `anyio.to_thread.run_sync`.

#### [NEW-02] `finally` của `POST /api/upload` không bọc `CancelScope(shield=True)` → ngắt kết nối làm rò rỉ file `.part` và chặn vĩnh viễn lần upload lại
- **Vị trí:** `ps5hub/api/routes.py:381-386`
- **Mức độ:** **Trung bình**
- **Tình huống tái hiện:**
  - Trong lúc đang upload `game.pkg` (ví dụ 20 GB), người dùng bấm **Hủy** trên UI (`xhr.abort()`), đóng tab, hoặc tắt server khiến ASGI hủy coroutine của `upload()` (`CancelledError` phát sinh tại `request.stream()` hoặc `f.write`).
  - Luồng nhảy vào `finally:` (dòng `381`), nhưng dòng `383` gọi `await anyio.to_thread.run_sync(f.close)` **không có `anyio.CancelScope(shield=True)`**. Vì task đang ở trạng thái cancelled, lệnh `await` lập tức ném lại `CancelledError` mà **không chạy `f.close()` và bỏ qua dòng `384-386` (`part.unlink()`)**.
  - Hệ quả trên Windows: file tạm `inbox/game.pkg.part` (có thể hàng chục GB) không bị xóa, khiến mọi lần upload lại `game.pkg` sau đó đều bị từ chối với lỗi `409 exists ("game.pkg đang được tải lên")` cho đến khi người dùng tự vào thư mục `inbox` xóa file `.part`.
- **Gợi ý sửa:**
  - Bọc khối dọn dẹp trong `finally:` bằng `with anyio.CancelScope(shield=True):`, đóng `f` rồi mới `part.unlink(missing_ok=True)` trong `anyio.to_thread.run_sync` (tương tự cách `pkg_server.py:170` đã làm đúng).

#### [NEW-03] `tools/inspect_pkg.py:icon_file_name` chưa chặn tên thiết bị dành riêng của Windows (`CON`, `NUL`, `PRN`, `COM1`…)
- **Vị trí:** `tools/inspect_pkg.py:28-34, 40-43`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:**
  - File `.pkg` đặt `content_id = "CON"` (hoặc `"NUL"`, `"AUX"`, `"LPT1"`). `icon_file_name("CON")` trả về `"CON.png"`. Trên Windows, `CON.png` vẫn bị nhận là tên thiết bị hệ thống (không phải file thường trong `icon_out`), gây lỗi `OSError` / `ValueError` ở `save_icon` hoặc ghi dữ liệu PNG ra thiết bị console.
- **Gợi ý sửa:**
  - Kiểm tra `cleaned.split(".")[0].lower()` với tập tên dành riêng `_RESERVED` (như `ps5hub/api/routes.py:45, 323`) trong `icon_file_name` để bỏ qua ứng viên đó và chuyển sang fallback tiếp theo / `"icon.png"`.

#### [NEW-04] Hàng chờ upload trên Web UI bị kẹt nếu `xhr.send(file)` ném ngoại lệ đồng bộ
- **Vị trí:** `ps5hub/web/static/app.js:1379-1449` (cụ thể dòng `1381, 1448`)
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:**
  - Người dùng thả nhiều file `.pkg` vào hàng chờ upload; trước khi tới lượt file thứ 2, nguồn file bị rút/mất quyền đọc hoặc lỗi trình duyệt làm `xhr.send(file)` ném lỗi đồng bộ. Do không có `try/catch` quanh `xhr.open` / `xhr.send`, `item.status` kẹt mãi ở `"uploading"`, `finishUpload(item)` không được gọi, và điều kiện kiểm tra ở `pumpUploads()` (dòng `1362`) chặn toàn bộ các file `"waiting"` còn lại.
- **Gợi ý sửa:**
  - Bọc `xhr.open(...)` / `xhr.send(file)` trong `try { ... } catch (err) { item.status = "error"; item.message = ...; finishUpload(item); }`.

#### [NEW-05] `_reject_reason` chưa kiểm tra cổng khi header `Sec-Fetch-Site` không có mặt
- **Vị trí:** `ps5hub/main.py:88-95`
- **Mức độ:** **Nhỏ**
- **Tình huống tái hiện:**
  - Trên các trình duyệt không gửi `Sec-Fetch-Site` (ví dụ Safari bản cũ hoặc client nhúng), nếu một trang web cục bộ khác chạy ở `http://127.0.0.1:3000` gửi `POST` sang `http://127.0.0.1:8000` kèm `Origin: http://127.0.0.1:3000`, dòng `93` chỉ kiểm tra `_is_loopback_host(urlsplit(value).hostname)` (bỏ qua số cổng) nên request vẫn lọt qua dù comment ở dòng `87` ghi *"another local port is a different app"*. (Trên Chrome/Edge/Firefox hiện đại đã bị chặn bởi `Sec-Fetch-Site: same-site`.)
- **Gợi ý sửa:**
  - Khi `origin` (hoặc `referer`) có mặt, ngoài kiểm tra hostname là loopback, kiểm tra thêm cổng phải khớp cổng của header `Host` (hoặc so khớp toàn bộ `netloc` chuẩn hóa với `Host`).

---

## 6. Xử lý lỗi T8c (T8d — Claude Sonnet 5.5, 2026-12-08)

Toàn bộ: **368 test pass** (ổn định qua 3 lần chạy). Đã chạy thử trên uvicorn thật: upload bị ngắt
giữa chừng → `.part` bị xóa, upload lại cùng tên → 200.

| Mục | Kết quả | Cách sửa |
| :-- | :-- | :-- |
| NEW-01 | ✅ Đã sửa | Xác nhận lỗi bằng test trước khi sửa. Giờ giữ chỗ dung lượng **ngay sau** bước kiểm tra (không có `await` xen giữa), khóa lấy từ `itertools.count`; `disk_usage` chạy trong thread; giải phóng chỗ nếu mở file lỗi. Test: `test_parallel_uploads_cannot_both_pass_free_space_check`. |
| NEW-02 | ✅ Đã sửa | Xác nhận lỗi bằng test (task bị hủy → `.part` còn sót). Đóng + xóa file tạm trong `CancelScope(shield=True)`; bước `part.open` cũng được shield để không mất file handle khi bị hủy đúng lúc. Kèm: client ngắt kết nối giờ chỉ ghi 1 dòng INFO, không còn "Exception in ASGI application". Test: `test_cancelled_upload_removes_part_file`. |
| NEW-03 | ✅ Đã sửa | `icon_file_name` bỏ qua tên thiết bị Windows (`CON`, `NUL`, `COM1`…) và chuyển sang tên dự phòng. |
| NEW-04 | ✅ Đã sửa | `xhr.open`/`xhr.send` được bọc `try/catch` → `failUploadStart` đánh dấu lỗi và chạy tiếp hàng chờ. |
| NEW-05 | ✅ Đã sửa | `Origin`/`Referer` phải cùng **cổng** với `Host` (không chỉ là loopback); `Host` có cổng sai định dạng → 403. |
| Ghi chú MIN-06 | ✅ Đã làm | `--check-config` kiểm tra luôn IP LAN của PC (`pkg_server_host()`), nên `run.bat` dừng trước khi mở trình duyệt nếu PC mất mạng LAN. |
| Ghi chú SAFE-03 | Giữ nguyên | Thanh trạng thái có thể hiện "Online" từ cache tối đa ~10–25 s sau khi PS5 tắt; banner hàng đợi vẫn báo tạm dừng ngay. Không ảnh hưởng an toàn. |

Ngoài review: sửa test chạy lúc pass lúc fail `test_install_queue.py::test_install_one` (test đọc log
ngay khi thấy SENT, trong khi worker ghi log ngay sau đó) → chờ cả dòng log.
