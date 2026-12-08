# Tiến độ

| Task | Trạng thái | Ghi chú |
| :--- | :--- | :--- |
| T0 Kiểm tra PS5 | ⏳ Chờ người dùng | Ghi kết quả vào `docs/PS5_ENV.md` — **T4 cần** |
| T1 Kiến trúc + khung | ✅ Xong (2026-12-08, Claude Opus 5.5) | 60 test pass. Repo: github.com/Duy18ND/PS5_PKG |
| T2 Parser PKG | ✅ Xong (2026-12-08, Claude Opus 5.5) | 100 test pass; cần thử với 1 PKG **PS4** thật |
| T3 Pkg server Range | ⬜ | |
| T4 DPI + hàng đợi | ⬜ | Cần T0 |
| T5 Catalog + watcher + API | ⬜ | |
| T6 Web UI | ⬜ | |
| T7 Send To | ⬜ | |
| T8 Review chéo | ⬜ | |
| T9 Test PS5 thật | ⬜ | |

---

## T2 — Parser PKG + PARAM.SFO

**Đã làm**
- `ps5hub/pkg/sfo.py` — `parse_sfo`: đọc PARAM.SFO (utf8, utf8-không-NUL, int32), kiểm tra biên
  mọi offset, bỏ qua định dạng lạ.
- `ps5hub/pkg/parser.py`:
  - `parse_pkg(path) -> PkgInfo`: chỉ seek tới header (0x440 byte), bảng entry, PARAM.SFO (0x1000),
    ICON0.PNG (0x1200). Đã có test chứng minh đọc < 16 KB trên file 64 MB.
  - Phân loại lỗi: `PkgIncompleteError` (file nhỏ hơn `package_size` @0x430 / header cụt / dữ liệu
    vượt EOF khi chưa biết kích thước) vs `PkgParseError` (sai magic, PKG PS5 `\x7fFIH`, thiếu/mã hóa
    PARAM.SFO, entry trỏ ra ngoài file đã đủ kích thước = gói hỏng, số entry vô lý, thiếu Title ID).
  - Icon thiếu / mã hóa / không phải PNG / quá 8 MB → `icon_png=None` (không phải lỗi).
  - Title ID: `TITLE_ID` trong SFO, dự phòng lấy từ content_id (`UP0000-CUSA12345_00-...`).
  - `sha256_file` (stream 4 MB), `debug_dump` (header + bảng entry + toàn bộ SFO).
- `tools/inspect_pkg.py <file|thư mục> [--icon-out DIR] [--sha256] [--raw]` → JSON.
- `tests/pkgbuilder.py`: tạo PKG/SFO tổng hợp cho test.

**Test**: 100 pass (40 test mới: `test_sfo.py`, `test_pkg_parser.py`, `test_inspect_tool.py`).

**Kiểm tra với file thật**: máy chỉ có `FC27Unlock.pkg` — là **PKG PS5** (`\x7fFIH`), không phải PS4,
nên parser từ chối đúng (đã thêm thông báo riêng). **Chưa có PKG PS4 thật để xác minh.**

**CẦN XÁC MINH** (chạy `tools\inspect_pkg.py <file PS4>.pkg --raw` với 1 gói PS4 thật):
1. `package_size` @0x430 == kích thước file thật → xem `size_matches_header: true`.
2. Entry 0x1000 / 0x1200 không mã hóa (`"encrypted": false`), title/CUSA/version đúng.

**Lưu ý cho T5 (watcher)**: Windows Explorer có thể cấp trước đủ kích thước file khi bắt đầu chép
→ kiểm tra kích thước có thể "lọt". Vì vậy watcher **bắt buộc** chờ ổn định + mở độc quyền được
rồi mới gọi `parse_pkg`; `PkgIncompleteError` → giữ `NEW` và thử lại sau, không đánh `INVALID`.

---

## T1 — Kiến trúc + khung dự án

**Đã làm**
- `docs/ARCHITECTURE.md`: sơ đồ, 2 server, state machine, interface từng module, threading, luật an toàn.
- Khung `ps5hub/`: `config.py`, `netutil.py`, `models.py`, `main.py` chạy thật; các module
  `pkg/`, `server/`, `dpi/`, `install_queue/`, `catalog/`, `watcher/` là **stub** có chữ ký +
  docstring hợp đồng, thân hàm `raise NotImplementedError("Tn")`.
- `main.py`: chạy 2 server uvicorn trong 1 process (UI `127.0.0.1:8000`, pkg `<IP LAN>:8800`),
  1 handler Ctrl+C dừng cả hai gọn gàng (đã thử: exit code 0, cả 2 shutdown hoàn tất).
- UI app có guard Host/Origin (chống DNS-rebinding + CSRF). Pkg app không có route quản lý nào.
- `config.py` từ chối khởi động nếu cấu hình vi phạm luật an toàn (IP public, `0.0.0.0`, UI không
  loopback...).
- `pyproject.toml`, `config.example.toml`, `.gitignore`, `README.md`.

**Test** (`.venv\Scripts\python -m pytest`): 60 pass
- `test_app.py`: /health, trang chủ, guard Host/Origin, pkg app không lộ route quản lý.
- `test_config.py`: file mẫu hợp lệ, đường dẫn tương đối, 15 ca cấu hình sai/không an toàn.
- `test_models.py`: map CATEGORY → kind, thứ tự cài, chuyển trạng thái hợp lệ/cấm.
- `test_netutil.py`: phân loại IP LAN, `resolve_lan_ip`.
- `test_safety_no_internet.py`: quét toàn bộ `ps5hub/` tìm URL ra ngoài/domain Sony — **giữ test này
  xanh ở mọi task sau**.

**Lệch so với kế hoạch** (chi tiết: ARCHITECTURE.md §9)
- `ps5hub/queue/` → `ps5hub/install_queue/core.py`.
- Server phát pkg nằm ở `ps5hub/server/pkg_server.py`.
- Thêm trạng thái `INVALID`.
- Máy có Python 3.13 (yêu cầu ≥ 3.12). Dự án dùng `.venv` riêng vì `httpx` cài global bị hỏng.

**Còn nợ / lưu ý cho task sau**
- T3: thêm middleware whitelist + route `/pkg/{token}` trong `create_pkg_app`.
- T5: thay `resolve_token=lambda token: None` trong `main.serve` bằng catalog; gắn router `/api`
  **trước** dòng `app.mount("/", StaticFiles...)`; khởi động queue + watcher trong lifespan.
- Cảnh báo `StarletteDeprecationWarning` (httpx với TestClient) — vô hại, bỏ qua.
- Dòng log "chỉ cho phép: 127.0.0.1 + 127.0.0.1" khi test với PS5 = loopback — chỉ là hiển thị.
