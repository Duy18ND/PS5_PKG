# Hướng dẫn sử dụng PS5 PKG Hub

**PS5 PKG Hub** là công cụ chạy trên **PC Windows** giúp bạn quản lý thư viện file `.pkg` (định dạng PS4) và gửi lệnh cài trực tiếp sang **PS5 (FW 10.40 + etaHEN DPI)** qua mạng LAN.

PS5 sẽ **tự tải file trực tiếp từ PC và tự cài** bằng trình cài đặt gốc của hệ thống — **không cần USB**, **không phải chép trước qua FTP**, **không tốn gấp đôi dung lượng ổ cứng PS5**, và **không cần cài thêm phần mềm nào lên PS5** ngoài `etaHEN` bạn đã có.

---

## 1. Luồng hoạt động & Kết quả trên PS5

### Sơ đồ luồng đầu-cuối (End-to-End)

```mermaid
flowchart LR
    A["PC: File .pkg PS4\n(Kéo-thả / Send To / inbox)"] --> B["InboxWatcher\nChờ chép xong & không bị khóa"]
    B --> C["Parser .pkg\nĐọc nhanh Header + PARAM.SFO + ICON0"]
    C --> D["Danh mục Game (Web UI / App)\nNhóm CUSA · Xếp Base → Update → DLC"]
    D -->|"Bấm Cài lên PS5\n(1 gói mỗi lần)"| E["etaHEN DPI v2 (cổng 12800)\nNhận URL nội bộ trên LAN"]
    E -->|"PS5 tự tải stream HTTP Range\n(PC cổng 8800, chỉ IP PS5)"| F["Trình cài gốc PS5\n(libSceAppInstUtil)"]
    F --> G["Giải nén PFS & đăng ký app.db\nHiện icon thẳng trên Home / XMB"]
    G --> H["Bấm mở game chơi trực tiếp\n(khi đang bật etaHEN + kstuff)"]
```

### Cài xong game có hiện lên màn hình chính PS5 và vào chơi được không?

**Có!** Vì PS5 PKG Hub gửi lệnh trực tiếp tới **etaHEN DPI** để gọi trình cài đặt gốc của hệ điều hành PS5 (`libSceAppInstUtil`):
1. PS5 tự tải file `.pkg` từ PC qua mạng LAN (hiện thông báo và tiến trình trên mục **Downloads / Notifications** của PS5).
2. PS5 tự giải nén và đăng ký vào cơ sở dữ liệu hệ thống (`app.db`) giống hệt như khi bạn cài từ USB.
3. Khi cài hoàn tất, **biểu tượng (icon) game tự xuất hiện ngay trên màn hình chính (Home / XMB) và Game Library của PS5**.
4. Bạn chỉ cần bấm vào icon là **vào game chơi bình thường**, với 3 điều kiện:
   - Đã chạy exploit và nạp **etaHEN** có bật **kstuff** (mỗi lần tắt hẳn PS5 rồi mở lại cần kích lại exploit/etaHEN).
   - Cài đúng thứ tự **Base → Update → DLC** (nút **"Cài tất cả (đúng thứ tự)"** trên tool tự lo việc này).
   - Gói `.pkg` PS4 tương thích với firmware PS5 của bạn (vd FW 10.40) và **không đóng app trên PC** trong lúc PS5 đang tải.

> **Lưu ý về trạng thái:** Khi tool báo **"Đã gửi DPI"**, nghĩa là PS5 đã nhận gói (với DPI v2 là đã tải xong dữ liệu từ PC) và đang hoàn tất bước cài đặt nội bộ. Hãy kiểm tra thông báo cài xong trên màn hình PS5 trước khi mở game.

---

## 2. Luật an toàn (đọc trước)

- **PS5 không được ra internet:** tắt Auto-Update, tắt Rest Mode, không đăng nhập PSN. Cách an toàn nhất là **cắm dây LAN thẳng PS5 ↔ PC** (mục 3.3) — PC không chia sẻ internet nên PS5 hoàn toàn không có đường ra ngoài.
- **Tool 100% offline nội bộ:** không bao giờ gọi ra internet, không ghi/xóa file trên PS5, chỉ gửi **1 lệnh cài mỗi lần** theo thứ tự an toàn.
- **Cách ly mạng:** giao diện quản lý chỉ mở trên chính PC (`127.0.0.1:8000`); máy chủ phát file (`:8800`) chỉ chấp nhận đúng IP của PS5 trong whitelist.

---

## 3. Chuẩn bị (chỉ làm 1 lần)

### 3.1. Cài tool — chọn 1 trong 2 cách

**Cách A — App `PS5PKGHub.exe` (khuyên dùng, không cần cài Python, mở cửa sổ riêng)**

1. Tải `PS5PKGHub.exe` ở trang **Releases** của repo (hoặc tự đóng gói từ mã nguồn bằng `packaging\build_exe.bat` → file ra ở `dist\PS5PKGHub.exe`).
2. Tạo **1 thư mục riêng** (vd `D:\PS5PKGHub`) rồi đặt `PS5PKGHub.exe` vào đó — các thư mục/file `config.toml`, `data\`, `inbox\` sẽ tự được tạo ngay cạnh file `.exe`.
3. Bấm đúp `PS5PKGHub.exe`. Lần đầu chạy, app tự tạo `config.toml` và mở Notepad → sửa mục `[ps5]` theo bước 3.2 → lưu → mở lại app.
4. Nếu Windows SmartScreen hiện cảnh báo (app mã nguồn mở chưa ký số): chọn *More info → Run anyway*.
5. Yêu cầu **Microsoft Edge WebView2 Runtime** (Windows 10/11 thường có sẵn).

**Cách B — Chạy từ mã nguồn (Python 3.12+)**

Mở PowerShell tại thư mục dự án:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -e .
```

Chạy bằng `run.bat` (tự mở trình duyệt tại `http://127.0.0.1:8000`) hoặc `.venv\Scripts\ps5hub-app` (mở cửa sổ app giống Cách A).

---

### 3.2. Cấu hình `config.toml`

- **Cách A:** app tự tạo file `config.toml` ngay cạnh `PS5PKGHub.exe`.
- **Cách B:** copy `config.example.toml` thành `config.toml`.

Sửa mục `[ps5]` theo IP thực tế của PS5:

```toml
[ps5]
ip = "192.168.13.2"            # IP LAN của PS5
dpi_mode = "v2"                # DPI v2 (cổng 12800) hoặc "v1" (cổng 9090)
dpi_v2_submit_path = "/api/install"
dpi_v2_submit_method = "POST"
dpi_v2_submit_body = '{"url": "{url}"}'
dpi_v2_submit_content_type = "application/json"
```

> Các tham số DPI v2 ở trên đã được xác minh chạy thật trên PS5 FW 10.40 với **"Elf Arsenal — DPI v2"**. Nếu bạn dùng bản etaHEN/DPI khác: mở `http://<IP_PS5>:12800` bằng trình duyệt, bấm `F12 → Network`, cài thử 1 gói từ URL rồi chép request vào `config.toml`.
>
> File `config.toml` chứa IP riêng của bạn nên đã nằm trong `.gitignore` (không đưa lên GitHub).

---

### 3.3. Nối PS5 với PC bằng dây LAN thẳng (khuyên dùng)

Cắm trực tiếp 1 sợi dây mạng LAN giữa cổng Ethernet của PS5 và cổng Ethernet của PC, rồi đặt IP tĩnh:

| Máy | Nơi cài đặt | IP | Subnet mask | Gateway |
| :-- | :-- | :-- | :-- | :-- |
| **PC** | Settings → Network & internet → **Ethernet** → IP assignment → **Manual** → IPv4 | `192.168.13.1` | `255.255.255.0` | *để trống* |
| **PS5** | Settings → Network → Settings → Set Up Internet Connection → mạng LAN → **Advanced Settings** → IP Address Settings: **Manual** | `192.168.13.2` | `255.255.255.0` | `192.168.13.1` |

Trên PS5, mục DNS điền tùy ý (vd `192.168.13.1`). Vì PC **không chia sẻ internet**, PS5 hoàn toàn không có đường ra internet.

> **Kiểm tra PC không bật chia sẻ internet:** mở Control Panel → Network Connections → chuột phải card Wi-Fi → *Properties* → tab **Sharing** → đảm bảo **không** tick *"Allow other network users to connect…"*.

*(Bạn vẫn có thể nối PC và PS5 qua cùng router nếu muốn — khi đó điền IP PS5 do router cấp vào `config.toml`, đặt IP tĩnh trên router và chặn internet của PS5 trên router.)*

---

### 3.4. Mở Windows Firewall chỉ cho PS5 (bắt buộc)

Nếu bỏ qua bước này: DPI trên PS5 nhận được lệnh cài nhưng **PS5 không tải được file từ PC** (tool sẽ báo *"DPI v2 không trả lời sau 10 giây"*).

Mở **PowerShell bằng quyền Administrator** (chuột phải Start → *Terminal (Admin)*) và chạy:

```powershell
# 1) Chuyển mạng dây nối PS5 sang "Private" (Wi-Fi vẫn giữ Public)
#    Xem đúng tên card mạng trước bằng lệnh: Get-NetAdapter
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Private

# 2) Cho phép rule Inbound hoạt động trên mạng Private
Set-NetFirewallProfile -Profile Private -AllowInboundRules True

# 3) Mở hẹp duy nhất cổng TCP 8800 và chỉ chấp nhận từ IP PS5
New-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 8800 -RemoteAddress 192.168.13.2 -Profile Private
```

**Hoàn tác khi không dùng nữa (Admin):**

```powershell
Remove-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)"
Set-NetFirewallProfile -Profile Private -AllowInboundRules False
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Public
```

---

### 3.5. Lối tắt tiện dụng (tùy chọn)

- **Shortcut ngoài Desktop:** chuột phải `PS5PKGHub.exe` (hoặc `run.bat`) → *Send to → Desktop (create shortcut)*.
- **Chuột phải file `.pkg` → Send to → PS5 PKG Hub** *(chỉ dùng cho Cách B có Python)*:
  ```powershell
  powershell -ExecutionPolicy Bypass -File tools\install_sendto.ps1     # gỡ: tools\uninstall_sendto.ps1
  ```
  Send To tạo **hard link** nếu file cùng ổ đĩa với `inbox\` (tức thì, không tốn thêm dung lượng), khác ổ thì copy an toàn qua file `.part`.

---

## 4. Hướng dẫn từng bước mỗi lần cài game (kèm ảnh)

### Bước 1: Bật PS5 và mở app trên PC
1. **Trên PS5:** bật máy → chạy exploit → nạp **etaHEN** (bật **kstuff** và **DPI v2**).
2. **Trên PC:** mở **PS5PKGHub.exe** (hoặc `run.bat`).

### Bước 2: Xác nhận Hộp kiểm tra an toàn (Safety Checklist)
Mỗi phiên mở app, hộp thoại **"Kiểm tra an toàn trước khi dùng PS5"** sẽ hiện ra:
- **4 mục đầu** (Auto-Update, Rest Mode, chặn internet/Sony, không đăng nhập PSN): bạn tự kiểm tra thật trên PS5 rồi tick xác nhận.
- **Mục 5** (exploit/etaHEN + DPI): **tool tự kiểm tra trực tiếp tới PS5**. Nếu DPI phản hồi, khung tự chuyển xanh kèm dấu tick; nếu chưa mở etaHEN, khung báo đỏ cùng nút **Kiểm tra lại**.

![Hộp thoại Kiểm tra an toàn trước khi dùng PS5](images/01-safety-checklist.png)

Tick đủ 4 mục đầu và bấm **"Tôi đã kiểm tra đủ — Tiếp tục"** để vào màn hình chính. *(Bạn có thể mở lại hộp thoại này bất cứ lúc nào từ nút **An toàn** ở góc trên phải.)*

---

### Bước 3: Đưa file `.pkg` vào và quản lý Danh mục game
1. Kiểm tra góc trên phải hiện **`PS5 Online`** (xanh) và **`DPI V2`** (hoặc `V1`).
2. Đưa file `.pkg` PS4 vào tool bằng 1 trong 3 cách:
   - Kéo-thả trực tiếp file `.pkg` vào khung tải lên (hoặc bất kỳ đâu trong cửa sổ app) / bấm **Chọn file .pkg**.
   - Chuột phải file `.pkg` → *Show more options* → **Send to → PS5 PKG Hub** *(Cách B)*.
   - Chép thẳng file `.pkg` vào thư mục `inbox\` của tool.
3. Sau vài giây (chờ file ghi xong và ổn định), tool tự đọc `PARAM.SFO` + `ICON0.PNG` mà **không giải nén cả file**, tự nhóm các gói cùng mã **CUSA** theo đúng thứ tự **Base → Update → DLC**:

![Màn hình Danh mục game PS5 PKG Hub](images/02-catalog-games.png)

- Với game có nhiều gói (Base + Update + DLC): bấm **"Cài tất cả (đúng thứ tự)"** để tool tự xếp hàng cài lần lượt từ bản gốc tới bản vá và DLC.
- Với từng gói lẻ: bấm **"Cài lên PS5"**.
- Nếu một game chỉ có **Update / DLC mà thiếu gói Base**, thẻ game sẽ nổi viền vàng cảnh báo. Khi bạn vẫn bấm cài gói đó, tool sẽ hỏi xác nhận để tránh cài nhầm:

![Hộp thoại cảnh báo thiếu gói Base](images/03-missing-base-confirm.png)

---

### Bước 4: Theo dõi tiến trình tải trên Tab Hàng đợi (đặc biệt với game lớn)
DPI v2 **chỉ trả phản hồi sau khi PS5 tải xong toàn bộ file `.pkg`**. Với game lớn vài chục GB, PS5 PKG Hub tự theo dõi lưu lượng PS5 đang tải từ cổng `8800` để hiển thị **thanh tiến trình % theo thời gian thực** trong tab **Hàng đợi**:

![Tab Hàng đợi hiển thị tiến trình PS5 đang tải](images/04-queue-downloading.png)

- Gói đang cài hiện **`Đang gửi…`** kèm thanh **`PS5 đang tải XX% · đã tải / tổng dung lượng`**.
- Bạn có thể bấm **Tạm dừng** / **Tiếp tục** hàng đợi hoặc **Hủy** các gói đang chờ (chưa gửi).
- **Quan trọng:** **Không đóng app trên PC** khi thanh tiến trình PS5 đang tải (đóng app sẽ làm đứt kết nối tải của PS5).
- Nếu PS5 ngừng tải quá 2 phút (đầy ổ SSD, rớt dây LAN, tắt PS5…), tool tự đánh **`Lỗi gửi`** ghi rõ phần trăm đã tải và **tạm dừng hàng đợi** để bảo vệ PS5.

---

### Bước 5: Kiểm tra Nhật ký & mở game trên PS5
- Khi PS5 tải xong và DPI xác nhận (`{"res": "0"}`), trạng thái chuyển thành **`Đã gửi DPI`**. Bạn có thể xem lịch sử chi tiết từng thao tác ở tab **Nhật ký**:

![Tab Nhật ký hoạt động](images/05-logs.png)

- Chuyển sang màn hình TV của **PS5** → xem mục **Downloads / Notifications** đợi cài hoàn tất → **bấm vào icon game ngay trên màn hình chính PS5 để chơi!**
- Sau khi cài xong, file `.pkg` gốc vẫn nằm trên PC. Bạn có thể bấm **Gỡ** (chỉ gỡ khỏi danh mục, không xóa file) rồi tự xóa file trong `inbox\` nếu muốn giải phóng ổ cứng PC.

---

## 5. Bảng ý nghĩa trạng thái

| Trạng thái | Ý nghĩa |
| :-- | :-- |
| **Đang đọc…** | Tool đang chờ file ổn định và đọc metadata |
| **Thiếu dữ liệu** | File chép/tải chưa đủ dung lượng so với header → chép lại file đầy đủ hoặc bấm **Đọc lại** |
| **Sẵn sàng** | Đọc metadata xong, sẵn sàng cài lên PS5 |
| **Không hợp lệ** | Không phải `.pkg` PS4, file bị hỏng, hoặc là `.pkg` định dạng **PS5** (tool chỉ hỗ trợ `.pkg` PS4) |
| **Gói trùng** | Đã có gói trùng Content ID + phiên bản trong danh mục |
| **Trong hàng đợi / Đang gửi…** | Đang xếp hàng chờ / PS5 đang tải file từ PC |
| **Đã gửi DPI** | PS5 đã nhận gói — xem tiến trình cài đặt hoàn tất trên PS5 |
| **Lỗi gửi** | Gửi lệnh hoặc tải không thành công — xem dòng lỗi chi tiết & mục 6 |

---

## 6. Xử lý sự cố thường gặp

| Hiện tượng | Nguyên nhân & Cách xử lý |
| :-- | :-- |
| Báo **"Lỗi cấu hình: …"** khi khởi động | Sửa lại `config.toml` theo dòng lỗi (thường do nhập sai IP PS5 hoặc nhập IP không phải IP LAN). |
| Báo **"Cổng 8000 đang bận"** | Đang có một cửa sổ `PS5PKGHub.exe` hoặc `run.bat` khác chạy sẵn → đóng bản cũ đi. |
| **"Không tìm được IP LAN của PC"** | PC và PS5 chưa cùng mạng → kiểm tra lại dây LAN và IP tĩnh ở mục 3.3. |
| Góc trên báo **"PS5 Offline"** (đỏ) | PS5 chưa chạy exploit/etaHEN, chưa bật DPI, hoặc sai IP trong `config.toml`. Kiểm tra nhanh: `.venv\Scripts\python tools\send_test.py`. |
| **"DPI v2 không trả lời sau 10 giây"**, PS5 không tải gì | Windows Firewall đang chặn kết nối từ PS5 tới cổng `8800` → chạy lại lệnh mở Firewall ở mục 3.4. |
| **"PS5 đã tải x% rồi ngừng…"** | PS5 ngừng tải giữa chừng (đầy SSD, lỏng dây LAN, PS5 tắt). Kiểm tra trên PS5 rồi bấm **Tiếp tục** / **Cài lại**. |
| **"PS5 đã tải xong file nhưng DPI v2 không trả lời"** | Thường PS5 vẫn đang cài ngầm — kiểm tra mục Downloads trên PS5, **đừng** bấm cài lại ngay. |
| **"DPI v2 từ chối (res=…)"** | PS5 từ chối gói (thiếu dung lượng, gói lỗi, hoặc đã cài sẵn) — xem thông báo lỗi trực tiếp trên PS5. |
| Upload báo **"Ổ đĩa không đủ chỗ"** / **"Ổ đĩa sắp đầy"** | Ổ chứa thư mục `inbox\` trên PC còn dưới 512 MB dự phòng — dọn bớt ổ đĩa. |
| Hàng đợi tự **Tạm dừng** | Đọc lý do trên thanh cảnh báo màu vàng, xử lý xong bấm **Tiếp tục hàng đợi**. |

Xem nhật ký chi tiết tại tab **Nhật ký** trên giao diện, hoặc file `data\ps5hub.log` (Cách A) / cửa sổ console (Cách B).

---

## 7. Kiểm tra file `.pkg` nhanh trên PC (không cần PS5)

```powershell
.venv\Scripts\python tools\inspect_pkg.py D:\game.pkg          # xem tên game, Title ID, loại, phiên bản
.venv\Scripts\python tools\inspect_pkg.py D:\thu_muc_pkg       # quét toàn bộ *.pkg trong thư mục
```
