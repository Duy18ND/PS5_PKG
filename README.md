# PS5 PKG Hub

Tool chạy trên PC Windows: nhận file `.pkg` PS4, hiện danh mục game, gửi lệnh cài sang PS5
(FW 10.40 + etaHEN DPI) qua mạng LAN. PS5 tự tải và cài — không cần USB, không tốn gấp đôi dung lượng.

> Trạng thái: T1–T8 xong; T0 xong (DPI v2 "Elf Arsenal" trên PS5 10.40 đã xác minh); T9 đã cài thật thành công
> 1 pkg qua DPI v2; gói lớn: tool chờ PS5 tải xong và hiện %. Còn lại: thử 1 game 50 GB+ thật. Xem [PROGRESS.md](PROGRESS.md).
>
> **Người dùng mới: đọc [docs/HUONG_DAN_SU_DUNG.md](docs/HUONG_DAN_SU_DUNG.md) (có ảnh hướng dẫn từng bước & sơ đồ luồng).** Cách dễ nhất: tải
> `PS5PKGHub.exe` ở trang Releases (app cửa sổ, không cần Python). Tự build: `packaging\build_exe.bat`.

![Giao diện PS5 PKG Hub](docs/images/02-catalog-games.png)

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
- **Windows Firewall** (bắt buộc kiểm tra — nếu sai, DPI nhận lệnh nhưng PS5 không tải được file):
  - Mạng nối với PS5 phải là **Private**; Wi-Fi công cộng để **Public**.
  - Nếu firewall đang bật *"Block all incoming connections, including those in the list of allowed apps"*
    thì mọi rule cho phép đều bị bỏ qua → tắt mục đó cho **Private** (giữ nguyên cho Public).
  - Thêm rule hẹp (PowerShell **admin**, thay IP):
    ```powershell
    New-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)" -Direction Inbound -Action Allow `
      -Protocol TCP -LocalPort 8800 -RemoteAddress <IP_PS5> -Profile Private
    ```
    Gỡ: `Remove-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)"`.

## Dùng hằng ngày

- **Khởi động**: bấm đúp `run.bat` → tự mở <http://127.0.0.1:8000>. Đóng cửa sổ để tắt.
- **Đưa game vào**: chép `.pkg` vào thư mục `inbox\`, kéo-thả lên giao diện web, hoặc chuột phải
  file → **Send to → PS5 PKG Hub**.

Cài menu Send to (một lần):

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_sendto.ps1     # gỡ: tools\uninstall_sendto.ps1
```

Send to tạo **hard link** nếu file cùng ổ với inbox (tức thì, không tốn thêm dung lượng), khác ổ thì
copy. Không bao giờ ghi đè file trong inbox. Windows 11: chuột phải → *Show more options* → *Send to*.

## Kết nối PS5 (DPI)

```powershell
.venv\Scripts\python tools\send_test.py          # ping DPI theo config.toml
```

- **DPI v1** (`dpi_mode = "v1"`, cổng 9090): dùng được ngay.
- **DPI v2** (`dpi_mode = "v2"`, cổng 12800): cần điền `dpi_v2_submit_path` / `_method` / `_body` /
  `_content_type` trong `config.toml` — mở `http://<IP_PS5>:12800`, F12 → Network, cài thử 1 gói từ URL,
  chép request vừa gửi. Chưa điền thì tool vẫn quản lý danh mục nhưng không gửi lệnh cài.
  - Đã chạy thật với **"Elf Arsenal — DPI v2"**: `dpi_v2_submit_path = "/api/install"`, method `POST`,
    body `{"url": "{url}"}`, `application/json` (giá trị mặc định trong `config.example.toml`).

## Test

```powershell
.venv\Scripts\python -m pytest
```

## Tài liệu

- [docs/HUONG_DAN_SU_DUNG.md](docs/HUONG_DAN_SU_DUNG.md) — hướng dẫn sử dụng từng bước
- [PS5_1040_PROJECT_BRIEF.md](PS5_1040_PROJECT_BRIEF.md) — bối cảnh, kiến thức kỹ thuật
- [PS5_AI_TASKS.md](PS5_AI_TASKS.md) — kế hoạch chia task T0–T9
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — kiến trúc, interface, state machine
- [PROGRESS.md](PROGRESS.md) — tiến độ
