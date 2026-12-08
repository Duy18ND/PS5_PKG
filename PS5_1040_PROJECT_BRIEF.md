# PS5 10.40 Homebrew & LAN PKG Auto-Install Tool — Project Brief

> **Mục đích tài liệu:** Tóm tắt toàn bộ bối cảnh, kiến thức kỹ thuật đã trao đổi, và ý tưởng thiết kế công cụ (tool) cho máy **PS5 Firmware 10.40** để Claude (hoặc lập trình viên khác) đọc và tiếp tục lên kiến trúc / lập trình mà không cần hỏi lại từ đầu.
> **Phạm vi sử dụng:** Học hỏi kiến trúc homebrew, quản lý gói cài đặt cá nhân/homebrew hợp lệ trên phần cứng PS5 của người dùng qua mạng LAN nội bộ.

---

## 1. Bối cảnh thiết bị & nhu cầu của người dùng

- **Thiết bị:** PlayStation 5 đang ở **Firmware 10.40**, đã cài môi trường jailbreak/homebrew.
- **Môi trường làm việc (PC):** Windows, thư mục dự án tại `d:\BAITAP\PS5`.
- **Mục tiêu người dùng:**
  1. Tìm hiểu sâu cách hệ sinh thái PS5 Jailbreak / Homebrew (10.40) hoạt động.
  2. Tự viết một công cụ thực tế để dùng hằng ngày, giải quyết bài toán **không muốn phải chép file `.pkg` PS4 qua USB cắm đi cắm lại**.
  3. **Ý tưởng cốt lõi người dùng mong muốn:**
     > *"Bắn file `.pkg` PS4 (qua FileZilla hoặc kéo thả) → có 1 tool tự động tiếp nhận → 'giải nén' / cài đặt → trả về và hiển thị danh mục game rõ ràng → chơi được trực tiếp trên PS5."*

---

## 2. Tóm tắt kiến thức kỹ thuật đã trao đổi

### 2.1. Cơ chế PS5 10.40 Jailbreak (Semi-tethered)
- **Semi-tethered:** Mỗi lần tắt hẳn máy (Power Off) hoặc gặp Kernel Panic, máy trở về trạng thái gốc và cần kích lại exploit.
- **Chuỗi 3 lớp:** `Userland Exploit` → `Kernel Exploit` (FW 10.40 nằm trong vùng hỗ trợ của các chuỗi exploit mới như *Relapse* ≤ 13.60) → `Payloads` nạp vào RAM (`etaHEN`, `kstuff`, `websrv`, `ftpsrv`...).
- **Nguyên tắc an toàn bắt buộc:** Không cập nhật FW, tắt auto-download/install update, chặn server Sony (DNS/Router/LAN nội bộ), không đăng nhập PSN trên môi trường hack.

### 2.2. Cách đưa file `.pkg` từ PC sang PS5 qua mạng LAN
1. **Qua FileZilla (FTP) + cài cục bộ:**
   - Upload `.pkg` vào `/data/pkg` (hoặc `/data/etaHEN/pkgs`), sau đó cài bằng Itemzflow / Package Installer rồi xóa `.pkg` gốc.
   - *Nhược điểm:* Tốn **gấp đôi dung lượng ổ PS5** tạm thời và mất **2 lần thời gian** (chờ upload xong mới cài).
2. **Qua `etaHEN` Direct Package Installer (DPI) — Khuyên dùng:**
   - **DPI v1 (TCP port `9090`):** Nhận JSON `{"type": "direct", "url": "http://<PC_IP>:<PORT>/file.pkg"}` và trả về kết quả (ví dụ `{"res":"0"}`).
   - **DPI v2 (HTTP port `12800`):** Có sẵn Web UI tại `http://<PS5_IP>:12800` cùng các endpoint HTTP API (`/ping`, `/status`, gửi URL cài đặt).
   - *Ưu điểm:* PC host file `.pkg` qua HTTP cục bộ, PS5 **vừa tải vừa giải nén/cài đặt trực tiếp** qua `libSceAppInstUtil.sprx`, hiện trên thanh Downloads của PS5 — **không cần USB, không tốn gấp đôi dung lượng**.

### 2.3. Định dạng nén PS5: `.ffpfsc` & PS5 FFPFSC Pro
- Người dùng từng nghe về *"nén PS5PRO `.ffpcd`"* — thực tế trong cộng đồng PS5 đây là **`.ffpfsc`** và công cụ giao diện PC **PS5 FFPFSC Pro** (chạy trên lõi `MkPFS` / `FFPFS`, dùng thuật toán nén **`zstd`**).
- **Bản chất:** Bản dump PS5 gốc gồm hàng chục nghìn file lẻ (copy rất chậm và nặng). Đóng gói thành `.ffpfsc` giúp gom thành **1 file duy nhất** và giảm **30%–50% dung lượng** nhờ `zstd`.
- **Cách chạy trên PS5:** Chép file `.ffpfsc` sang ổ trong/ngoài của PS5 rồi dùng trình mount chạy nền như **ShadowMount / ShadowMountPlus** để gắn ảo lên màn hình chính XMB (không cài theo kiểu `.pkg`).

---

## 3. Phân tích kỹ thuật cho ý tưởng "Bắn FileZilla → Tool nhận `.pkg` PS4 → Giải nén → Danh mục game chơi được trên PS5"

### Lưu ý kỹ thuật quan trọng (PS4 `.pkg` khác với thư mục dump PS5)
- Trên PS5, file **`.pkg` của PS4 không thể chỉ "giải nén ra thư mục thô rồi mount chơi"** như game PS5 (`.ffpfsc`).
- Để chơi được trên PS5 (khi đã bật `kstuff`), gói `.pkg` PS4 **bắt buộc phải đi qua trình cài đặt gốc của hệ thống (`libSceAppInstUtil.sprx` / `etaHEN DPI`)** để hệ điều hành giải nén lớp PFS, cấp quyền và đăng ký vào cơ sở dữ liệu `app.db` (từ đó hiện lên danh mục game / XMB).
- Tuy nhiên, trải nghiệm người dùng *"bắn qua FileZilla/LAN → tự động xử lý/cài đặt → hiển thị danh mục game → chơi luôn"* **hoàn toàn làm được** bằng 1 trong 2 kiến trúc dưới đây (hoặc kết hợp cả hai).

---

## 4. Đề xuất 2 Kiến trúc triển khai cho Tool

### Phương án A (Khuyên dùng cho bản v1): **PC-Side "PS5 PKG Receiver & Catalog Hub"**
Tool chạy trên PC (Python hoặc Node.js/TypeScript + Web UI cục bộ), vừa hỗ trợ kéo-thả trên giao diện **vừa mở sẵn một FTP Server ảo nội bộ** nếu người dùng muốn dùng **FileZilla** để bắn file vào.

#### Luồng hoạt động:
1. **Tiếp nhận file `.pkg`:**
   - Người dùng bắn `.pkg` bằng **FileZilla** vào FTP Server của tool (ví dụ `127.0.0.1:2121`), **hoặc** thả vào thư mục Inbox / giao diện Web của tool.
2. **Tự động đọc Metadata `.pkg` (không cần giải nén toàn bộ):**
   - Đọc header nhị phân PS4 PKG (magic `\x7fCNT`) để trích xuất bảng entry (`PARAM.SFO` và `ICON0.PNG`).
   - Tự lấy ra: **Tên game**, **Title ID (`CUSAxxxxx`)**, **Version**, **Loại gói (Base / Update / DLC)**, **Dung lượng**, và **Ảnh bìa (Icon)**.
3. **Hiển thị Danh mục Game (Game Catalog UI):**
   - Gom nhóm theo `Title ID` (tự nhận diện đâu là bản gốc Base, đâu là bản vá Update/DLC để tự xếp đúng thứ tự cài: Base → Update → DLC).
   - Hiển thị trạng thái từng game: `Sẵn sàng` / `Đang đẩy sang PS5` / `Đã cài trên PS5`.
4. **Tự động "giải nén & cài" thẳng lên PS5 (Zero Double-Storage):**
   - Tool bật sẵn HTTP Server (hỗ trợ `Range` requests) trỏ tới file `.pkg`.
   - Bấm nút **Install to PS5** (hoặc bật chế độ **Auto-Install ngay khi FileZilla gửi xong**): tool gọi API **etaHEN DPI v2 (`12800`)** hoặc **DPI v1 (`9090`)** đẩy URL sang PS5.
   - PS5 tự tải qua LAN, giải nén và đăng ký vào XMB để chơi ngay.
5. **Mở rộng (Phase 2):**
   - Đọc danh sách game đã cài từ PS5 qua FTP (`app.db` hoặc thư mục `/user/appmeta`) để đồng bộ danh mục 2 chiều.
   - Thêm tab quản lý/đẩy file nén PS5 **`.ffpfsc` / `.ffpkg`** qua FTP đa luồng vào thư mục ShadowMount.

#### Ưu & nhược điểm Phương án A:
- **Ưu điểm:** Không tốn gấp đôi dung lượng ổ cứng PS5; không có rủi ro làm crash/Kernel Panic PS5; phát triển và debug cực nhanh trên Windows; đọc được ảnh bìa + thông tin game đẹp mắt.
- **Nhược điểm:** Cần bật PC chạy tool khi muốn đẩy file.

---

### Phương án B (Nâng cao — Chạy trực tiếp trên PS5): **PS5-Side "FTP Inbox Auto-Installer" Daemon/Plugin**
Tool viết bằng **C/C++ (`ps5-payload-sdk`)** chạy nền trực tiếp trên máy PS5.

#### Luồng hoạt động:
1. Người dùng dùng **FileZilla** kết nối thẳng vào **FTP của PS5** và bắn file `.pkg` vào thư mục quy định, ví dụ `/data/pkg_inbox/`.
2. Một tiến trình nền (`.elf` payload hoặc `etaHEN` plugin) trên PS5 định kỳ quét `/data/pkg_inbox/`:
   - Kiểm tra file `.pkg` nào đã upload hoàn tất (dung lượng không đổi trong N giây và không còn tiến trình giữ file).
   - Tự động gọi `etaHEN DPI` cục bộ (`127.0.0.1:12800` / `9090`) hoặc trực tiếp `sceAppInstUtilInstallByPackage` để giải nén và đăng ký lên màn hình chính PS5.
   - Gửi thông báo góc màn hình PS5 (notification toast) khi cài xong.
   - Tùy chọn **tự động xóa file `.pkg` gốc** trong `/data/pkg_inbox/` sau khi cài thành công để giải phóng ổ cứng.
   - (Tùy chọn) Mở một trang Web nhẹ ngay trên PS5 (`http://<PS5_IP>:8088`) hiển thị danh mục game & log cài đặt.

#### Ưu & nhược điểm Phương án B:
- **Ưu điểm:** Đúng nghĩa "chỉ cần dùng FileZilla bắn thẳng vào PS5 là máy tự lo hết"; bài học tuyệt vời về lập trình hệ thống C/C++ trên FreeBSD/Orbis OS.
- **Nhược điểm:** Tạm thời vẫn tốn gấp đôi dung lượng SSD PS5 trong lúc upload + giải nén; biên dịch/debug phức tạp hơn và có rủi ro crash payload nếu code chưa chuẩn.

---

### Đề xuất lộ trình tốt nhất (Hybrid)
1. **Giai đoạn 1:** Xây dựng **Phương án A** trên PC trước để có công cụ chạy ổn định, an toàn, có giao diện danh mục game đẹp, hỗ trợ cả kéo-thả lẫn FileZilla và cài siêu nhanh không tốn 2x dung lượng qua `etaHEN DPI`.
2. **Giai đoạn 2 (nếu muốn học lập trình PS5 native):** Viết thêm **Phương án B** dạng payload `.elf` nhẹ bằng `ps5-payload-sdk`.

---

## 5. Thông số kỹ thuật tham chiếu nhanh (Cho Claude khi bắt đầu code)

| Thành phần | Giao thức / Cổng mặc định | Ghi chú |
| :--- | :--- | :--- |
| **etaHEN DPI v1** | TCP `9090` | Gửi JSON `{"type":"direct","url":"http://..."}` |
| **etaHEN DPI v2** | HTTP `12800` | Web UI + REST API (`/ping`, `/status`, submit URL) |
| **FTP Server (etaHEN / ftpsrv)** | TCP `1337` hoặc `2121` / `21` | Truy cập `/data`, `/user/appmeta`, `/mnt/usb0` |
| **Payload Loader (elfldr)** | TCP `9020` / `9021` | Gửi raw binary `.elf` / `.bin` |
| **Kernel Log (`klog`)** | TCP `9081` | Đọc log hệ thống thời gian thực để debug |
| **PS4 PKG Header** | Magic bytes `7F 43 4E 54` (`\x7fCNT`) | Chứa entry table để đọc `PARAM.SFO` (ID `0x1000`) & `ICON0.PNG` (ID `0x1200`) |

---

## 6. Những câu hỏi Claude nên chốt với người dùng trước khi code
1. Chọn triển khai **Phương án A (PC Hub + Virtual FTP + DPI)**, **Phương án B (PS5 Native Daemon)**, hay **Hybrid (A trước, B sau)**?
2. Chọn ngôn ngữ / stack cho Phương án A:
   - **Python** (FastAPI + Web UI gọn nhẹ + `pyftpdlib` cho Virtual FTP + parser `.pkg` thuần Python).
   - **Node.js / TypeScript + React** (Web App hiện đại).
   - **C# (.NET / WPF)** (Desktop app thuần Windows).
3. Hiện tại trên máy PS5 10.40 của người dùng đã bật **etaHEN** phiên bản nào và đã bật **DPI v2 (cổng 12800)** hay **DPI v1 (cổng 9090)** chưa?
