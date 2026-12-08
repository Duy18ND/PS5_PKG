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
- Request ghi (POST/PUT/DELETE…) có header `Origin` không phải loopback → 403 → chặn trang web khác
  trong cùng trình duyệt gửi lệnh cài (CSRF).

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
  dpi/v1.py, v2.py     DpiV1Client, DpiV2Client                          [T4]
  dpi/factory.py       create_dpi_client(config)                         [T4]
  install_queue/core.py InstallQueue, QueueSnapshot                      [T4]
  catalog/store.py     Catalog (SQLite), TitleGroup, DuplicatePackage    [T5]
  watcher/inbox.py     InboxWatcher                                      [T5]
  api/                 router FastAPI /api/* (gắn vào UI app)            [T5]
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
             │  └─► NEW  │          ▼          └──► QUEUED (cài lại)    └──► QUEUED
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

### 5.3 `dpi` (T4)
```python
class DpiClient(ABC):
    mode: ClassVar[str]                       # "v1" | "v2"
    def __init__(self, host, port, timeout)
    def ping(self) -> bool                    # không raise khi PS5 offline
    def submit_install(self, url) -> SubmitResult   # raise DpiUnavailable | DpiProtocolError
    def get_status(self) -> DpiStatus | None  # mặc định None
create_dpi_client(config) -> DpiClient
```
Client **đồng bộ** (socket có timeout), chỉ được gọi từ worker của hàng đợi.
DPI v1: TCP 9090, JSON `{"type":"direct","url":...}` → ví dụ `{"res":"0"}`.
DPI v2: HTTP 12800, `/ping`; **endpoint gửi URL: CẦN XÁC MINH** từ `docs/PS5_ENV.md` (T0).

### 5.4 `install_queue` (T4)
```python
InstallQueue(catalog, dpi, url_for_token: Callable[[str], str], min_gap_seconds)
  start() / stop()
  enqueue(package_id, confirm_missing_base=False)
  enqueue_title(title_id)
  cancel(package_id) / pause(reason=None) / resume()
  snapshot() -> QueueSnapshot(running, paused, pause_reason, current_package_id, pending_package_ids)
```
1 worker thread; ping trước mỗi job (fail → pause "PS5 chưa sẵn sàng"); thứ tự base → update
(app_ver tăng) → dlc; nghỉ ≥ `min_gap_seconds` giữa 2 lần gửi; retry tự động tối đa 1 lần.

### 5.5 `catalog` (T5)
```python
Catalog(db_path, icons_dir)
  init_schema()
  add_file(path) -> Package                      # NEW; path đã có → trả bản ghi cũ
  set_parsed(id, info: PkgInfo) -> Package       # PARSED; raise DuplicatePackage(existing_id)
  set_status(id, status, error=None) -> Package  # enforce ALLOWED_TRANSITIONS
  get(id) / get_by_token(token) -> Package | None
  list_grouped() -> list[TitleGroup]             # theo title_id, gói xếp theo install order
  delete(id)                                     # chỉ xóa bản ghi, KHÔNG xóa file
  log(package_id, action, result, message="") / list_logs(limit=200)
```
Schema:
- `packages(id PK, path UNIQUE, file_size, sha256, content_id, title_id, title, app_ver, version,
  category, pkg_kind, icon_path, status, error, token UNIQUE, created_at, updated_at)`
- `install_log(id PK, package_id FK NULL, action, result, message, at)`
- Trùng = cùng `content_id` + `app_ver`.
- Kết nối SQLite mới mỗi lần gọi (worker thread + request thread dùng chung an toàn).
- Token: `secrets.token_urlsafe(24)`.

### 5.6 `watcher` (T5)
```python
InboxWatcher(inbox_dir, on_ready: Callable[[Path], None], stable_seconds)
  start() / stop()
```
File "sẵn sàng" = kích thước không đổi `stable_seconds` **và** mở độc quyền được trên Windows.
Bỏ qua `.part/.crdownload/.tmp`. Quét lại khi khởi động.

### 5.7 API `/api/*` (T5, gắn vào UI app, **trước** dòng mount static trong `create_ui_app`)
`GET /api/games` · `GET /api/packages/{id}` · `POST /api/packages/{id}/install` ·
`POST /api/titles/{title_id}/install` · `POST /api/queue/pause|resume` · `GET /api/queue` ·
`GET /api/logs` · `POST /api/upload` · `GET /api/ps5/status` · `GET /icons/{file}`

## 6. Mô hình luồng (threading)

| Luồng | Chạy gì |
| :--- | :--- |
| Event loop asyncio (main thread) | 2 server uvicorn, xử lý tín hiệu Ctrl+C (`main._stop_on_signals`) |
| Worker hàng đợi (1 thread) | Gọi DpiClient (blocking) — nguồn **duy nhất** gửi lệnh tới PS5 |
| Watcher (1 thread) | Theo dõi inbox, gọi `parse_pkg` + `Catalog` |

Endpoint FastAPI không bao giờ gọi DpiClient trực tiếp (trừ `ping` cho `/api/ps5/status`) — mọi
lệnh cài đi qua `InstallQueue`. Khởi động/tắt queue + watcher gắn vào lifespan của UI app (T5).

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
| Không ra internet | Không có HTTP client tới host ngoài; `tests/test_safety_no_internet.py` quét mọi URL/domain Sony trong `ps5hub/` |
| Chỉ LAN | `config.py` kiểm tra IP; `netutil.resolve_lan_ip` chỉ nhận đích LAN |
| UI không lộ ra LAN | `ui.host` bắt buộc loopback + guard Host/Origin |
| Pkg server tối thiểu | Chỉ `/pkg/{token}`, whitelist IP, token ngẫu nhiên (test: không có route quản lý) |
| 1 lệnh cài mỗi lần | 1 worker thread + bất biến "tối đa 1 SENDING" (test ở T4) |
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

## 10. Câu hỏi mở

- Endpoint + body gửi URL của **DPI v2** (chờ T0).
- `package_size` @0x430 có đúng bằng kích thước file PKG PS4 thật không (T2 đã dùng, chờ file thật để xác minh).
- DPI có báo tiến trình cài không (`get_status`) — tùy phiên bản etaHEN.
