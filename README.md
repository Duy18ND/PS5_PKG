# PS5 PKG Hub

Tool chạy trên PC Windows: nhận file `.pkg` PS4, hiện danh mục game, gửi lệnh cài sang PS5
(FW 10.40 + etaHEN DPI) qua mạng LAN. PS5 tự tải và cài — không cần USB, không tốn gấp đôi dung lượng.

> Trạng thái: **T1 — khung dự án**. Chưa đọc pkg / chưa cài được. Xem [PROGRESS.md](PROGRESS.md).

## Luật an toàn (đọc trước)

- PS5: **không cập nhật firmware**, tắt auto-update, **tắt Rest Mode**, chặn internet/domain Sony
  cho PS5, **không đăng nhập PSN**.
- Tool **không bao giờ ra internet**, giao diện chỉ mở trên `127.0.0.1`, server phát file chỉ cho
  IP của PS5 tải. Không mở port forwarding trên router.

## Cài đặt

Yêu cầu: Windows, Python 3.12+.

```powershell
cd d:\BAITAP\PS5
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy config.example.toml config.toml
notepad config.toml    # sửa [ps5] ip = IP PS5, dpi_mode = "v2" hoặc "v1"
```

## Chạy

```powershell
.venv\Scripts\python -m ps5hub
```

Mở trình duyệt: <http://127.0.0.1:8000>. Dừng: `Ctrl+C`.

- Lỗi `ps5.ip ... phải là IP LAN`: kiểm tra lại IP PS5 trong `config.toml`.
- Lỗi `không tìm được IP LAN của PC`: PC và PS5 chưa cùng mạng, hoặc ghi thẳng IP LAN của PC vào
  `[pkg_server] bind_host`.
- Windows Firewall có thể hỏi quyền cho Python khi chạy lần đầu: chỉ cho phép **Private network**.

## Test

```powershell
.venv\Scripts\python -m pytest
```

## Tài liệu

- [PS5_1040_PROJECT_BRIEF.md](PS5_1040_PROJECT_BRIEF.md) — bối cảnh, kiến thức kỹ thuật
- [PS5_AI_TASKS.md](PS5_AI_TASKS.md) — kế hoạch chia task T0–T9
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — kiến trúc, interface, state machine
- [PROGRESS.md](PROGRESS.md) — tiến độ
