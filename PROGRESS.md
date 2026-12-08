# Tiến độ

| Task | Trạng thái | Ghi chú |
| :--- | :--- | :--- |
| T0 Kiểm tra PS5 | ⏳ Chờ người dùng | Ghi kết quả vào `docs/PS5_ENV.md` — **T4 cần** |
| T1 Kiến trúc + khung | ✅ Xong (2026-12-08, Claude Opus 5.5) | 60 test pass |
| T2 Parser PKG | ⬜ | |
| T3 Pkg server Range | ⬜ | |
| T4 DPI + hàng đợi | ⬜ | Cần T0 |
| T5 Catalog + watcher + API | ⬜ | |
| T6 Web UI | ⬜ | |
| T7 Send To | ⬜ | |
| T8 Review chéo | ⬜ | |
| T9 Test PS5 thật | ⬜ | |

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
