# PS5 PKG Hub — Kiến trúc (v1)

> Tài liệu chuẩn cho T2–T9. Đổi interface ở đây thì phải đổi code tương ứng và ngược lại.
> Bối cảnh: [PS5_1040_PROJECT_BRIEF.md](../PS5_1040_PROJECT_BRIEF.md) · Kế hoạch: [PS5_AI_TASKS.md](../PS5_AI_TASKS.md)

## 1. Tổng quan

Tool chạy trên PC Windows. Nhận file `.pkg` PS4 (thư mục Inbox / kéo-thả / Send To), đọc metadata,
hiện danh mục, rồi **gửi URL tải** cho etaHEN DPI trên PS5. PS5 tự tải qua LAN và cài bằng trình cài
gốc của hệ thống. Tool **không** giải nén, **không** ghi file lên PS5, **không** ra internet.

```
                         PC (Windows) — 1 process Python
 ┌───────────────────────────────────────────────────────────────────────────────┐
 │                                                                               │
 │  Inbox dir ──► InboxWatcher ──on_ready──► parse_pkg ──► Catalog (SQLite)      │
 │  (Send To,       (T5)                       (T2)          (T5)   ▲            │
 │   kéo-thả)                                                       │ status     │
 │                                                                  │            │
 │  ┌──── UI/API server ── 127.0.0.1:8000 ─────┐            InstallQueue (T4)    │
 │  │ Web UI (T6) + /api/* (T5) + /health      │──enqueue──►  1 worker thread    │
 │  │ Host/Origin guard: chỉ loopback          │               │ ping, submit    │
 │  └──────────────────────────────────────────┘               ▼                 │
 │                                                       DpiClient v1/v2 (T4) ───┼──┐
 │  ┌──── Pkg server ── <IP LAN PC>:8800 ──────┐                                 │  │
 │  │ CHỈ GET/HEAD /pkg/{token}, Range (T3)    │◄─── PS5 tải file ───────────────┼──┼─┐
 │  │ Whitelist IP: PS5 + 127.0.0.1            │                                 │  │ │
 │  └──────────────────────────────────────────┘                                 │  │ │
 └───────────────────────────────────────────────────────────────────────────────┘  │ │
                                                                                    │ │
  PS5 (FW 10.40 + etaHEN) ◄── {"url": "http://<IP LAN PC>:8800/pkg/<token>"} ───────┘ │
     DPI tải + cài (libSceAppInstUtil) ───────────────────────────────────────────────┘
```

### Hai server tách biệt (quyết định an toàn quan trọng nhất)

| Server | Bind | Phục vụ | Ai truy cập được |
| :--- | :--- | :--- | :--- |
| **UI/API** | `127.0.0.1:8000` (config bắt buộc loopback) | Web UI, `/api/*`, `/health` | Chỉ trình duyệt trên chính PC |
| **Pkg** | IP LAN của PC (`auto` = IP trên đường tới PS5), cổng 8800 | **Chỉ** `GET/HEAD /pkg/{token}` | PS5 (whitelist) + 127.0.0.1 |

Lý do: một lỗi trong API quản lý (T5) không bao giờ lộ quyền điều khiển tool ra LAN. Server pkg
không có docs/openapi/health (đã có test kiểm tra).

UI/API còn có **guard Host/Origin** (`main.create_ui_app`):
- `Host` phải là loopback → chặn DNS-rebinding.
- Request ghi (POST/PUT/DELETE…) và handshake websocket → 403 nếu `Sec-Fetch-Site` khác
  `same-origin`/`none`, hoặc `Origin`/`Referer` (khi có) không phải loopback → chặn trang web khác
  trong cùng trình duyệt gửi lệnh cài (CSRF). `Origin`/`Referer` còn phải cùng cổng với `Host`. Pkg server không bao giờ nhận websocket.

## 2. Cấu trúc thư mục

```
ps5hub/
  __init__.py          __version__
  __main__.py          python -m ps5hub
  main.py              create_ui_app, serve (2 server), main()          [T1 ✔]
  config.py            load_config / parse_config + kiểm tra an toàn     [T1 ✔]
  netutil.py           is_lan_address, resolve_lan_ip                    [T1 ✔]
  models.py            PkgInfo, Package, PackageStatus, PkgKind, ...     [T1 ✔]
  pkg/parser.py        parse_pkg, sha256_file, PkgParseError             [T2]
  pkg/sfo.py           parse_sfo                                         [T2]
  server/pkg_server.py create_pkg_app (whitelist + Range), build_download_url [T3]
  dpi/base.py          DpiClient (ABC), DpiError, DpiUnavailable, ...    [T1 ✔ interface]
  dpi/v1.py, v2.py     DpiV1Client, DpiV2Client                          [T4 ✔]
  dpi/factory.py       create_dpi_client(config)                         [T4 ✔]
  install_queue/core.py InstallQueue, QueueSnapshot, MissingBase        [T4 ✔]
  catalog/store.py     Catalog (SQLite), TitleGroup, DuplicatePackage    [T5 ✔]
  watcher/inbox.py     InboxWatcher (polling + kiểm tra khóa file)       [T5 ✔]
  ingest.py            Ingestor: file sẵn sàng → parse → catalog         [T5 ✔]
  services.py          build_services: gom catalog/dpi/queue/watcher     [T5 ✔]
  api/routes.py        /api/* + /icons/* (gắn vào UI app)                [T5 ✔]
  web/static/          index.html, app.js, style.css (không CDN)         [T6]
tools/                 inspect_pkg.py (T2), send_test.py (T4), send_to_ps5.py + .ps1 (T7)
tests/                 pytest
docs/                  ARCHITECTURE.md, PS5_ENV.md (T0), REVIEW.md (T8), TEST_REPORT.md (T9)
config.example.toml    mẫu; config.toml thật bị gitignore
inbox/, data/          dữ liệu runtime (gitignore). data/ chứa ps5hub.sqlite3 và icons/
```

## 3. Kiểu dữ liệu chung (`ps5hub/models.py`)

| Kiểu | Ý nghĩa |
| :--- | :--- |
| `PkgKind` | `base` / `update` / `dlc` / `unknown`. `from_category("gd"/"gp"/"ac")`. `install_order`: base=0, update=1, dlc=2, unknown=3 |
| `PkgInfo` | Kết quả `parse_pkg`: content_id, title_id, title, app_ver, version, category, pkg_kind, system_ver, file_size, declared_size, icon_png |
| `Package` | 1 dòng catalog: id, path, file_size, status, token, + các trường metadata, icon_path, sha256, error, created_at, updated_at |
| `PackageStatus` | Xem state machine bên dưới |
| `SubmitResult` | `accepted` (DPI nhận lệnh, **≠ đã cài xong**), `message`, `raw` |
| `DpiStatus` | Tùy chọn, cho DPI v2: `busy`, `message`, `raw` |

**Text lấy từ pkg (title, content_id…) là dữ liệu không tin cậy** → UI phải escape (dùng
`textContent`, không `innerHTML`).

## 4. State machine trạng thái gói

```
            ┌──────────► INVALID ──(file đổi)──► NEW
            │
   NEW ──► PARSED ──► QUEUED ──► SENDING ──► SENT ──(Phase 2)──► INSTALLED_VERIFIED
             ▲  │        │          │          │                        │
             │  └─► NEW  │          ▼          ├──► QUEUED (cài lại)    ├──► QUEUED
             │           │                     └──► NEW (file bị thay)  └──► NEW
             └── (hủy) ──┘        FAILED ──► QUEUED (thử lại) / PARSED / NEW
```

- Bảng chuyển hợp lệ: `models.ALLOWED_TRANSITIONS`. `Catalog.set_status` **bắt buộc** kiểm tra,
  sai thì raise `InvalidTransition`.
- `INVALID`: file không phải pkg hợp lệ/chép dở → **không bao giờ** được vào hàng đợi.
- `SENT` chỉ nghĩa là DPI đã nhận lệnh. Kiểm chứng đã cài thật (FTP `/user/appmeta`) là Phase 2.
- Bất biến: tại mọi thời điểm có **tối đa 1** gói ở `SENDING`.

## 5. Interface từng module

Chữ ký đầy đủ + docstring hợp đồng nằm trong code stub (đã tạo ở T1). Tóm tắt:

### 5.1 `pkg` (T2 ✔)
```python
parse_pkg(path: Path) -> PkgInfo            # raise PkgIncompleteError | PkgParseError
sha256_file(path: Path, chunk_size=4 MiB) -> str
parse_sfo(data: bytes) -> dict[str, str | int]   # raise SfoParseError
debug_dump(path: Path) -> dict              # chỉ cho tools/inspect_pkg.py --raw
```
Đọc bằng seek, không load cả file, không giải mã. Định dạng chi tiết: docstring đầu
`pkg/parser.py` và `pkg/sfo.py`.

Cách catalog (T5) xử lý lỗi:
- `PkgIncompleteError` → file có thể đang chép: giữ `NEW`, thử lại sau.
- `PkgParseError` khác (sai magic, PKG PS5 `\x7fFIH`, PARAM.SFO mã hóa, gói hỏng) → `INVALID`, lưu
  thông điệp lỗi vào `error` để hiện trên UI.

### 5.2 `server` (T3 ✔)
```python
class TokenResolver(Protocol): def __call__(self, token: str) -> Path | None
create_pkg_app(config: Config, resolve_token: TokenResolver) -> FastAPI
build_download_url(host: str, port: int, token: str, filename: str | None = None) -> str
parse_range(header: str | None, size: int) -> ByteRange | None   # raise RangeNotSatisfiable
```
Route: `GET/HEAD /pkg/{token}` và `/pkg/{token}/{filename}` (filename chỉ để hiển thị).
Token hợp lệ: `[A-Za-z0-9_-]{16,128}`. Resolver phải trả file `.pkg`, nếu không → 404.
Whitelist dùng `config.pkg_server.is_allowed(client_ip)`. Token → đường dẫn **chỉ** qua resolver.

### 5.3 `dpi` (T4 ✔)
```python
class DpiClient(ABC):
    mode: ClassVar[str]                       # "v1" | "v2"
    def ping(self) -> bool                    # TCP connect tới cổng DPI, không gửi lệnh; không raise
    def submit_install(self, url) -> SubmitResult
        # raise DpiUnavailable(sent=bool) | DpiProtocolError | DpiNotConfigured
create_dpi_client(config) -> DpiV1Client | DpiV2Client
```
- Client **đồng bộ**, chỉ worker của hàng đợi gọi `submit_install` (API chỉ gọi `ping`, có cache 10 s; không ping khi đang gửi lệnh).
- DPI v1: `timeout` là **tổng** thời hạn chờ trả lời (không phải mỗi lần `recv`).
- Khoảng nghỉ `min_gap_seconds` tính từ lúc lệnh trước **trả lời xong**.
- `DpiUnavailable.sent`: `False` = lỗi trước khi lệnh rời PC (kết nối bị từ chối) → được thử lại 1 lần;
  `True` = lệnh có thể đã tới PS5 (timeout chờ trả lời…) → **không bao giờ** tự gửi lại (tránh cài 2 lần).
- **v1** (`dpi/v1.py`): TCP 9090, gửi `{"type":"direct","url":...}`, đọc tới khi đủ 1 object JSON /
  kết nối đóng / timeout. `res` = 0 (chuỗi hoặc số) → nhận; khác → từ chối; không phải JSON → lỗi giao thức.
- **v2** (`dpi/v2.py`): request gửi URL **lấy từ config** `ps5.dpi_v2_submit_{path,method,body,content_type}`
  (người dùng chép từ request thật ở T0). `{url}` được escape theo kiểu body (JSON / form / URL-encode
  trong path). Chưa cấu hình → `DpiNotConfigured`, và `build_services` không tạo hàng đợi (API cài → 503
  kèm hướng dẫn). HTTP 2xx = nhận, 4xx/5xx = từ chối. **CẦN XÁC MINH**: DPI v2 có báo lỗi trong body 2xx không.

### 5.4 `install_queue` (T4 ✔)
```python
InstallQueue(catalog, dpi, url_for_token, min_gap_seconds, retry_delay_seconds=3.0)
  start() / stop()
  enqueue(package_id, confirm_missing_base=False)   # raise MissingBase | InvalidTransition | PackageNotFound
  enqueue_title(title_id) -> list[int]              # mọi gói PARSED/FAILED của game, tự xác nhận thiếu base
  cancel(package_id)                                # chỉ gói QUEUED; 409 nếu đang SENDING / trạng thái khác
  pause(reason=None) / resume()
  snapshot() -> QueueSnapshot(running, paused, pause_reason, current_package_id, pending_package_ids)
```
- 1 worker thread → tối đa 1 gói SENDING (có test 6 thread enqueue đồng thời: `max_in_flight == 1`).
- Thứ tự: FIFO giữa các game; trong cùng `title_id` chọn gói có `install_sort_key` nhỏ nhất
  (base → update theo app_ver → dlc), dù người dùng bấm theo thứ tự nào.
- Mỗi job: file còn không → ping → SENDING → submit → SENT / FAILED. Nghỉ ≥ `min_gap_seconds` giữa 2 lần gửi.
- PS5 offline lúc ping → job quay lại đầu hàng, hàng đợi **tạm dừng**, chờ người dùng bấm Tiếp tục.
- Mất kết nối khi gửi / DPI chưa cấu hình → gói FAILED và hàng đợi **tạm dừng trước** (không đốt các
  gói còn lại). DPI từ chối 1 gói → gói đó FAILED, hàng đợi chạy tiếp.
- Khởi động: SENDING (app tắt giữa chừng) → FAILED "kiểm tra trên PS5 trước khi cài lại";
  QUEUED → nạp lại và hàng đợi **khởi động ở trạng thái tạm dừng**.

### 5.5 `catalog` (T5 ✔)
```python
Catalog(db_path, icons_dir)
  init_schema()
  register_file(path, size, mtime_ns) -> RegisterResult(package, needs_parse)
  add_file(path) -> Package                      # = register_file với stat của file
  set_parsed(id, info: PkgInfo) -> Package       # NEW → PARSED; raise DuplicatePackage(existing_id)
  set_status(id, status, error=None) -> Package  # enforce ALLOWED_TRANSITIONS, atomic
  set_error(id, error) / set_sha256(id, hex) / relocate(id, new_path, clear_error_if=None) / relocate(id, new_path, clear_error_if=None)
  get(id) / require(id) / get_by_token(token) / get_by_path(path)
  list_all() / list_title(title_id) / list_grouped() -> list[TitleGroup] / list_ungrouped() / has_base(title_id)
  delete(id)                                     # xóa bản ghi + icon cache, KHÔNG xóa file .pkg
  log(package_id, action, result, message="") / list_logs(limit=200)
  icon_file(id) -> Path                          # data/icons/<id>.png
```
- Schema: `packages(id, path, path_key UNIQUE = normcase(path), file_size, file_mtime_ns, sha256,
  content_id, title_id, title, app_ver, version, category, pkg_kind, icon_path, status, error,
  token UNIQUE, created_at, updated_at)` · `install_log(id, package_id FK ON DELETE SET NULL, action,
  result, message, at)` · WAL, `PRAGMA user_version = 1`.
- Mỗi lệnh 1 kết nối SQLite; thao tác đọc-kiểm-ghi chạy trong `BEGIN IMMEDIATE` (có test 8 thread
  tranh nhau QUEUED→SENDING: chỉ 1 thắng).
- File đổi trên đĩa (size/mtime khác) → về `NEW`, **đổi token mới**, xóa metadata — trừ khi đang
  QUEUED/SENDING (giữ nguyên).
- Trùng = cùng `content_id` + `app_ver` với gói đã đọc được và còn file trên đĩa (không tính NEW/INVALID hoặc bản ghi lịch sử đã xóa file).
- Icon lưu theo **id** (`<id>.png`), không theo content_id (dữ liệu không tin cậy).

### 5.6 `watcher` (T5 ✔) và `ingest` (T5 ✔)
```python
InboxWatcher(inbox_dir, on_ready, stable_seconds, on_removed=None, poll_interval=1.0)
  start() / stop() / scan_once()
Ingestor(catalog, queue=None, auto_install=False)
  handle_ready(path) / handle_removed(path) / rescan(package_id) / reconcile_inbox(inbox_dir) / reconcile_inbox(inbox_dir)
```
- Watcher **polling** (không phụ thuộc thư viện ngoài), chỉ thư mục gốc inbox, file `*.pkg`
  (bỏ `.part/.crdownload/.tmp`, `~$*`, file ẩn).
- "Sẵn sàng" = size + mtime không đổi `stable_seconds` **và** `CreateFileW(share=0)` thành công
  (không tiến trình nào còn mở file — Explorer có thể cấp đủ kích thước ngay khi bắt đầu chép).
- Khóa theo `normcase(path)`: đổi tên hoa/thường trên Windows không bị coi là xóa + thêm.
- Ingestor: `PkgIncompleteError` → giữ NEW + lỗi "File chưa đủ dữ liệu" (UI: badge "Thiếu dữ liệu";
  đọc lại khi file đổi hoặc bấm Đọc lại) — xem D16;
  lỗi khác / trùng → INVALID + lỗi; PARSED + `auto_install` → `queue.enqueue` (MissingBase → giữ PARSED).
- File bị xóa: gói NEW/PARSED/INVALID/FAILED → xóa khỏi danh mục; QUEUED/SENDING/SENT/VERIFIED →
  giữ lại làm lịch sử, ghi lỗi "File đã bị xóa".

### 5.7 `services` (T5 ✔)
`build_services(config, pkg_host)` tạo Catalog, DPI client + InstallQueue (nếu T4 có — chưa có thì
`queue=None`, `unavailable_reason` giải thích, API cài trả 503), Ingestor, Watcher.
`Services.resolve_token` cho pkg server — **chỉ phục vụ** gói ở `SERVABLE_STATUSES` (không bao giờ
NEW/INVALID). `Services.ping_ps5()` cache 10 giây, 1 ping tại một thời điểm, không ping khi hàng đợi
đang gửi lệnh; UI hỏi trạng thái PS5 mỗi 15 giây. Pkg server tra token + `stat` trong thread
(không chặn event loop chung của 2 server).

### 5.8 API (T5 ✔) — `ps5hub/api/routes.py`, chỉ trên UI server loopback
Lỗi: `{"detail": "...", "code": "..."}`, code ∈ not_found · invalid_state · missing_base ·
dpi_unavailable · file_missing · bad_name · exists · too_large · incomplete.

| Method | Path | Ghi chú |
| :--- | :--- | :--- |
| GET | `/api/config` | ps5_ip, dpi_mode, auto_install, inbox_dir, pkg_server, install_available |
| GET | `/api/ps5/status` | `online`: true/false/null (null = chưa có DPI client) + `message` |
| GET | `/api/games` | `{"titles": [nhóm theo CUSA, gói theo thứ tự cài], "others": [gói chưa có metadata]}` |
| GET | `/api/packages/{id}` | 1 gói (không bao giờ lộ token) |
| DELETE | `/api/packages/{id}` | **ẩn** khỏi danh sách (cột `hidden`, giữ dòng + file; file đã mất → xóa dòng); 409 nếu đang QUEUED/SENDING |
| POST | `/api/catalog/unhide-all` | hiện lại mọi gói đã ẩn (`/api/games` trả `hidden_count`) |
| POST | `/api/packages/{id}/delete-file` | T14: chuyển `.pkg` vào Thùng rác (SHFileOperationW + FOF_ALLOWUNDO, Windows hỏi trước khi xóa hẳn) rồi xóa khỏi danh mục; chỉ khi SENT/INSTALLED_VERIFIED, file nằm trong inbox, PS5 không đang tải (409 invalid_state / file_missing / outside_inbox / busy / trash_failed) |
| GET | `/api/ps5/library?refresh=` | T14: game đã cài trên PS5 — **chỉ đọc** `/system_data/priv/mms/app.db` (`tbl_contentinfo`) qua FTP PS5 (passive, cổng `ps5.ftp_port`), cache 60 s (refresh ≥ 10 s), không bao giờ 500; tắt bằng `ps5.library_check = false` |
| POST | `/api/packages/{id}/rescan` | đọc lại file; 409 file_missing |
| POST | `/api/packages/{id}/install` | body `{"confirm_missing_base": bool}`; 409 missing_base → hỏi người dùng |
| POST | `/api/packages/{id}/cancel` | bỏ khỏi hàng đợi → PARSED |
| POST | `/api/titles/{title_id}/install` | cả game theo thứ tự |
| GET | `/api/queue` | `available, running, paused, pause_reason, current, pending` |
| POST | `/api/queue/pause` · `/api/queue/resume` | |
| GET | `/api/logs?limit=200` | mới nhất trước |
| POST | `/api/upload?name=<file>.pkg` | **body thô** (`fetch(url, {method:"POST", body:file})`), không multipart; ghi `.part` rồi đổi tên; 409 exists, 507 too_large (tính cả dung lượng các upload đang chạy) / disk_full (kiểm tra lại mỗi 128 MB khi ghi) / 400 aborted (client ngắt: file tạm luôn bị xóa, kể cả khi task bị hủy); UI tải lần lượt từng file |
| GET | `/icons/{id}.png` | icon đã cache |

Gói JSON: `id, file_name, path, file_exists, file_size, status, pkg_kind, title, title_id,
content_id, app_ver, version, category, icon_url, sha256, error, created_at, updated_at`.

## 6. Mô hình luồng (threading)

| Luồng | Chạy gì |
| :--- | :--- |
| Event loop asyncio (main thread) | 2 server uvicorn, xử lý tín hiệu Ctrl+C (`main._stop_on_signals`) |
| Worker hàng đợi (1 thread) | Gọi DpiClient (blocking) — nguồn **duy nhất** gửi lệnh tới PS5 |
| Watcher (1 thread) | Theo dõi inbox, gọi `parse_pkg` + `Catalog` |

Endpoint FastAPI không bao giờ gọi DpiClient trực tiếp (trừ `ping` cho `/api/ps5/status`) — mọi
lệnh cài đi qua `InstallQueue`. Khởi động/tắt queue + watcher gắn vào lifespan của UI app
(`Services.start/stop`). Upload ghi file qua threadpool để không chặn event loop (pkg server dùng
chung loop).

## 7. Cấu hình (`config.toml`)

Xem [config.example.toml](../config.example.toml). `load_config` từ chối khởi động nếu:
- `ps5.ip` hoặc `pkg_server.allowed_ips` không phải IP LAN/loopback;
- `ui.host` không phải loopback;
- `pkg_server.bind_host` không phải `"auto"` hay IP LAN (cấm `0.0.0.0`, IP public);
- cổng sai, `dpi_mode` ∉ {v1, v2}, số âm, hai server trùng cổng.

Đường dẫn tương đối tính từ thư mục chứa file config. Biến môi trường `PS5HUB_CONFIG` chọn file khác.

## 8. Các điểm thực thi luật an toàn

| Luật | Thực thi ở đâu |
| :--- | :--- |
| Không ra internet | Không có HTTP client tới host ngoài; `tests/test_safety_no_internet.py` quét mọi URL/domain Sony trong `ps5hub/`, `tools/`, `run.bat` |
| Chỉ LAN | `config.py` kiểm tra + chuẩn hóa IP; `netutil.resolve_lan_ip` chỉ nhận đích LAN |
| UI không lộ ra LAN | `ui.host` bắt buộc loopback + guard Host/Origin |
| Pkg server tối thiểu | Chỉ `/pkg/{token}`, whitelist IP, token ngẫu nhiên (test: không có route quản lý) |
| 1 lệnh cài mỗi lần | 1 worker thread + bất biến "tối đa 1 SENDING" (test ở T4); nghỉ `min_gap_seconds` sau khi lệnh trước trả lời |
| Không làm phiền DPI | Ping thưa (cache 10 s, UI 15 s), không ping khi đang gửi lệnh |
| Không ghi/xóa trên PS5 | Không có client FTP ghi trong v1; Phase 2 FTP chỉ đọc |

## 9. Quyết định & lệch so với kế hoạch gốc

| # | Quyết định | Lý do |
| :-- | :--- | :--- |
| D1 | 2 server (UI loopback / pkg LAN) thay vì 1 | Giảm bề mặt tấn công từ LAN |
| D2 | Package `install_queue/core.py` thay cho `queue/` | Tránh nhầm với module chuẩn `queue` |
| D3 | Thêm trạng thái `INVALID` (tách khỏi `FAILED`) | Gói hỏng không bao giờ được cài; FAILED chỉ cho lỗi gửi |
| D4 | DPI client đồng bộ + 1 worker thread | Đơn giản, dễ test, đảm bảo tuần tự |
| D5 | Python ≥ 3.12 (máy đang có 3.13) | `tomllib`, `StrEnum` có sẵn |
| D6 | Bỏ FTP ảo trên PC ở v1 | Inbox + kéo-thả + Send To đủ dùng |
| D7 | Watcher dùng polling, không dùng `watchdog` | Không thêm thư viện; ổn định trên Windows/ổ mạng |
| D8 | Upload body thô thay vì multipart | Không cần `python-multipart`; stream thẳng file 50 GB+ |
| D9 | Icon lưu theo id gói | content_id là dữ liệu không tin cậy, không dùng làm tên file |
| D10 | SENT/INSTALLED_VERIFIED → NEW khi file bị thay | File mới cùng tên phải được đọc lại |
| D11 | Guard Host/Origin + whitelist IP là middleware ASGI thuần | BaseHTTPMiddleware cản trở stream lớn |
| D12 | DPI v2: request gửi URL cấu hình được thay vì viết cứng | Endpoint chưa xác minh (T0) — không đoán |
| D13 | Ping DPI = TCP connect, không gọi HTTP/gửi JSON | Không giả định endpoint `/ping`; không gửi lệnh khi chỉ kiểm tra |
| D14 | Thêm chuyển `QUEUED → FAILED` | Gói hỏng trước khi gửi (file bị xóa) |
| D15 | Không tự gửi lại khi lệnh có thể đã tới PS5 | Tránh cài 2 lần một gói |
| D16 | File ngắn hơn header (`PkgIncompleteError`) giữ NEW, không chuyển INVALID (T8b, COR-04) | Lúc quyết định `package_size` @0x430 chưa xác minh (nay đã đúng trên 1 fPKG thật, vẫn giữ để thận trọng); NEW không bao giờ được phục vụ; UI báo "Thiếu dữ liệu" |
| D17 | Send To so trùng bằng kích thước + 1 MiB đầu/cuối, file tạm riêng theo PID (T8b, COR-01) | Không đọc lại 50 GB; 2 lần Send To không đụng nhau |
| D18 | DPI v2 im lặng quá `dpi_timeout` nhưng pkg server thấy PS5 đang tải đúng gói → chờ tiếp câu trả lời thật (dừng nếu 120 s không có byte nào) | Elf Arsenal DPI v2 chỉ trả lời sau khi tải xong; vẫn 1 lệnh/lần, không đoán kết quả, gói kế tiếp không chen vào lúc PS5 đang tải |
| D19 | `netdiag.py`: trước mỗi lệnh cài kiểm tra đường tới PS5 vẫn đi qua IP của pkg server (sai → không gửi, tạm dừng); UI hiện cảnh báo Firewall/mạng Public đọc từ Windows (PowerShell chỉ đọc, chạy nền, cache 60 s) | Pkg server chỉ bind 1 IP lúc mở app; Windows hay đổi dây LAN về Public → PS5 báo 0x80431068 mà tool không thấy request nào |
| D20 | Update/DLC chỉ vào hàng đợi không cần hỏi khi Base đã QUEUED/SENDING/SENT; gói lỗi mà còn gói cùng game đang chờ → tạm dừng | Hàng đợi rảnh thì gói bấm trước đi trước: DLC từng tới PS5 trước Base |
| D21 | `Ingestor.reconcile_inbox` chạy lúc `Services.start()` (trước queue + watcher): tự `relocate` đường dẫn khi thư mục portable bị dời/chép, dọn gói chưa cài đã bị xóa lúc tắt app; kiểm tra trùng bỏ qua bản ghi lịch sử đã mất file trên đĩa | App `.exe` dạng portable lưu đường dẫn tuyệt đối trong SQLite: dời thư mục từng làm gói cũ thành "mất file" và gói thật bị đánh `INVALID` ("Trùng với gói #1") |
| D22 | Tối ưu đường truyền `v0.3.3`: `pkg_server` đọc `buffering=0` khối `4 MB`, `timeout_keep_alive=30`, `access_log=False` (tránh ghi log trùng); `POST /api/upload` ghi `buffering=0` khối `8 MB` không sao chép kép và gọi `ingestor.handle_ready` ngay sau khi đổi tên `.part` | Tăng tốc độ stream `pkg_server` `431 → 886 MiB/s`, tốc độ upload `125 → 225 MiB/s`, và hiển thị game ngay lập tức sau upload thay vì chờ `stable_seconds` (5 s) |
| D21 | Khi mở app, `Ingestor.reconcile_inbox` đồng bộ lại đường dẫn SQLite với `inbox_dir` trước khi chạy queue/watcher (tự cập nhật `path`/`icon_path` khi di chuyển/sao chép thư mục portable, hoặc dọn bản ghi file đã xóa lúc tắt app); kiểm tra trùng chỉ tính gói còn file trên đĩa | Di chuyển thư mục portable (`D:\BAITAP\PS5` → `D:\BAITAP\Tool\PS5`) trước đây làm bản ghi cũ kẹt đường dẫn cũ và đánh gói thật trong `inbox/` thành `INVALID` ("Trùng với gói #1") |
| D23 | `v0.4.1`: "Ẩn khỏi danh sách" đặt cờ `packages.hidden` (schema v2, tự `ALTER TABLE` từ v1) thay vì xóa dòng; file không đổi → vẫn ẩn, file bị thay → hiện lại, file mất → xóa dòng; base đã cài bị ẩn vẫn tính là Base; trùng lặp bỏ qua dòng ẩn | Xóa dòng làm watcher thêm lại file còn trong inbox thành gói mới mỗi lần mở app (thật 2026-12-29: `FC27Unlock.pkg` bị ẩn 4 lần), game đã cài bị ẩn quay lại thành "chưa cài" |
| D24 | `v0.4.1` app `.exe`: 1 bản duy nhất (mutex `Local\PS5PKGHub-single-instance`, mở lần 2 → đưa cửa sổ đang chạy lên trước); kiểm tra trước cổng UI + pkg bằng `bind` y như uvicorn, báo tên chương trình giữ cổng (`netstat -ano` + `QueryFullProcessImageNameW`); lần đầu chạy hỏi tạo lối tắt Desktop + Start Menu (`IShellLinkW`, không dùng `WScript.Shell` vì hỏng với đường dẫn tiếng Việt) | Thật 2026-12-29: cổng 8800 bị chiếm, 8000 trống → app qua được kiểm tra cũ, uvicorn lỗi vài giây sau với hộp thoại chung chung |

## 10. Câu hỏi mở

- ~~Endpoint DPI v2~~ → **đã xác minh** (Elf Arsenal DPI v2, 2026-12-09): `POST /api/install` `{"url": ...}` →
  `{"res":"0"}`; cài thật thành công. PS5 thêm query `?product=…&serverIpAddr=…&r=…` vào URL (server bỏ qua),
  đọc header 64 KB nhiều lần rồi tải song song các đoạn 16 MB bằng Range.
- ~~DPI v2 chỉ trả lời sau khi PS5 tải xong file~~ → **đã xử lý** (2026-12-09, D18): pkg server ghi lại
  PS5 tải token nào bao nhiêu (`server/downloads.py`); hết `dpi_timeout` mà PS5 còn đang tải đúng gói đó
  thì DPI v2 client chờ tiếp câu trả lời thật, hàng đợi giữ SENDING (vẫn 1 lệnh/lần), UI hiện %. Không
  có byte nào trong `DOWNLOAD_STALL_SECONDS` (120 s) → FAILED + tạm dừng, thông báo ghi % đã tải.
  Còn chờ thử trên 1 game 50 GB+ thật.
- DPI v1 chịu được kết nối TCP rỗng (ping) không; ý nghĩa các mã `res` khác 0.
- ~~`package_size` @0x430 = kích thước file thật~~ → **đã xác minh** trên fPKG homebrew thật (PS5-Xplorer.pkg, 2026-12-08); SFO/ICON không mã hóa. Còn chờ: 1 pkg game lớn 50 GB+.
- DPI có báo tiến trình cài không (`get_status`) — tùy phiên bản etaHEN.
