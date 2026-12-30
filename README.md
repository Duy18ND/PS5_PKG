# PS5 PKG Hub

Tool Windows giúp quản lý file `.pkg` (PS4) trên PC và cài trực tiếp sang **PS5 (FW 10.40 + etaHEN DPI)** qua mạng LAN — **không cần USB, không tốn gấp đôi dung lượng, 100% offline nội bộ**.

**👉 [Tải PS5PKGHub.exe (bản mới nhất)](https://github.com/Duy18ND/PS5_PKG/releases/latest/download/PS5PKGHub.exe)** · **[Trang Releases & SHA-256](https://github.com/Duy18ND/PS5_PKG/releases)**

![Giao diện PS5 PKG Hub](docs/images/02-catalog-games.png)

## Dùng nhanh (3 bước)

1. **Tải app:** tải [`PS5PKGHub.exe`](https://github.com/Duy18ND/PS5_PKG/releases/latest) ở trang [Releases](https://github.com/Duy18ND/PS5_PKG/releases) (hoặc tự build: `packaging\build_exe.bat`), đặt vào một thư mục riêng.
2. **Cấu hình lần đầu:** mở `PS5PKGHub.exe` (chọn **Yes** để tạo lối tắt trên Desktop) → điền IP LAN của PS5 vào `config.toml` → mở Windows Firewall cổng `8800` cho IP PS5 *(xem [Bước 4 trong Hướng dẫn](docs/HUONG_DAN_SU_DUNG.md#bước-4-mở-windows-firewall-cho-ps5-bắt-buộc))*.
3. **Cài game:** bật **etaHEN** trên PS5 → kéo-thả `.pkg` vào app → bấm **Cài lên PS5** → chờ PS5 tải xong và mở game ngay trên màn hình chính PS5.

> **Chạy từ mã nguồn (Python 3.12+):**
> ```powershell
> python -m venv .venv
> .venv\Scripts\python -m pip install -r requirements.txt -e .
> copy config.example.toml config.toml   # sửa IP PS5
> run.bat                                # hoặc .venv\Scripts\ps5hub-app
> ```

## Luồng hoạt động

`Kéo-thả .pkg vào PC` → `Tool gửi URL nội bộ cho etaHEN DPI v2` → `PS5 tự tải stream qua LAN (cổng 8800)` → `Tự cài lên màn hình chính PS5 (chơi với kstuff)`

Sau khi cài: thẻ game hiện **Đã có trên PS5** (tool chỉ *đọc* danh sách game của PS5 qua FTP etaHEN) · **Xóa file trên PC** chuyển `.pkg` vào Thùng rác để trống ổ · **Ẩn khỏi danh sách** chỉ ẩn trong tool (vẫn ẩn khi mở lại app; có nút *Hiện lại*). Xóa game trên PS5: làm trên PS5 (Options → Xóa).

## Lưu ý an toàn

- **PS5:** tắt Auto-Update, tắt Rest Mode, không đăng nhập PSN, chặn internet (khuyên dùng dây LAN thẳng PS5 ↔ PC).
- **Tool:** không gọi ra internet, giao diện chỉ mở tại `127.0.0.1`, server phát file chỉ cho đúng IP PS5 tải, gửi từng gói một (Base → Update → DLC).

## Tài liệu

- **[Hướng dẫn sử dụng chi tiết (có ảnh từng bước & xử lý lỗi)](docs/HUONG_DAN_SU_DUNG.md)**
- [Kiến trúc hệ thống](docs/ARCHITECTURE.md) · [Tiến độ dự án](PROGRESS.md) · [Giấy phép MIT](LICENSE)

```powershell
# Chạy bộ test (dev)
.venv\Scripts\python -m pytest
```
