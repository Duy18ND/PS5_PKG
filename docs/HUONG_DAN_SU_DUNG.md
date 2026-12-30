# Hướng dẫn sử dụng PS5 PKG Hub

## Tool này làm gì?

Thay vì chép game `.pkg` (PS4) ra USB rồi cắm sang PS5, bạn chỉ cần **bấm nút trên PC**:

```mermaid
flowchart LR
    A["1. Thả file .pkg\nvào app trên PC"] --> B["2. Bấm Cài lên PS5\n(gửi lệnh qua LAN)"]
    B --> C["3. PS5 tự tải từ PC\nvà tự cài vào SSD"]
    C --> D["4. Game hiện lên màn chính PS5\n→ Bấm vào chơi luôn!"]
```

- **Không cần USB**, không tốn gấp đôi dung lượng trên PS5.
- **Cài xong game tự hiện icon trên màn hình chính PS5** (cần bật **etaHEN + kstuff** để vào chơi).
- **100% nội bộ qua dây LAN**, tool không bao giờ kết nối ra internet.

---

## 3 quy tắc an toàn cho PS5 (bắt buộc)

1. **Không cho PS5 ra internet** (tốt nhất cắm dây LAN thẳng từ PS5 vào PC).
2. Trên PS5: **tắt Auto-Update** và **tắt Rest Mode**.
3. **Không đăng nhập tài khoản PSN** trên máy đang chạy hack.

---

## Phần A — Thiết lập lần đầu (chỉ làm 1 lần)

### Bước 1: Tải app về PC
1. Tải **[PS5PKGHub.exe](https://github.com/Duy18ND/PS5_PKG/releases/latest/download/PS5PKGHub.exe)** *(từ trang [Releases](https://github.com/Duy18ND/PS5_PKG/releases))*.
2. Tạo 1 thư mục riêng (ví dụ `D:\PS5PKGHub`) rồi bỏ file `PS5PKGHub.exe` vào đó.
   *(Nếu Windows SmartScreen hỏi, bấm **More info → Run anyway**.)*

### Bước 2: Cắm dây LAN thẳng PS5 ↔ PC và đặt IP tĩnh
Cắm dây mạng nối trực tiếp cổng LAN của PS5 với cổng LAN của PC, rồi đặt IP cố định:

| Máy | Vào mục nào | IP | Subnet mask | Gateway |
| :--- | :--- | :--- | :--- | :--- |
| **PC** | Settings → Network & internet → **Ethernet** → IP assignment → **Manual (IPv4)** | `192.168.13.1` | `255.255.255.0` | *(để trống)* |
| **PS5** | Settings → Network → Set Up Internet Connection → LAN → **Advanced Settings** → **Manual** | `192.168.13.2` | `255.255.255.0` | `192.168.13.1` |

*(DNS trên PS5 điền `192.168.13.1`. PC không chia sẻ mạng nên PS5 hoàn toàn không ra được internet.)*

### Bước 3: Lưu IP PS5 vào `config.toml`
1. Bấm đúp `PS5PKGHub.exe`. Lần đầu chạy, app tự tạo file `config.toml` và mở sẵn bằng Notepad. App hỏi thêm **tạo lối tắt trên Desktop và Start Menu** → chọn **Yes** để lần sau mở app ngay từ màn hình Desktop.
2. Sửa đúng dòng `ip` thành IP PS5 của bạn, giữ nguyên các dòng DPI v2 bên dưới rồi **Lưu (Ctrl+S)** và mở lại app:

```toml
[ps5]
ip = "192.168.13.2"
dpi_mode = "v2"
dpi_v2_submit_path = "/api/install"
dpi_v2_submit_method = "POST"
dpi_v2_submit_body = '{"url": "{url}"}'
dpi_v2_submit_content_type = "application/json"
```

### Bước 4: Mở Windows Firewall cho PS5 (bắt buộc)
> Nếu bỏ qua bước này, PS5 sẽ bị Windows chặn và **không tải được file từ PC**.

Chuột phải nút **Start** → mở **Terminal (Admin)** / PowerShell quyền Admin → dán 3 lệnh sau rồi nhấn Enter:

```powershell
# Đổi "Ethernet 2" theo đúng tên cổng dây LAN của bạn (xem bằng lệnh: Get-NetAdapter)
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Private
Set-NetFirewallProfile -Profile Private -AllowInboundRules True
New-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 8800 -RemoteAddress 192.168.13.2 -Profile Private
```

> **Máy này đã cài sẵn tác vụ tự sửa** `PS5 PKG Hub - LAN PS5 Private` (Task Scheduler): mỗi khi dây LAN kết nối lại, nó tự đặt `Ethernet 2` về Private sau vài giây. Gỡ (Admin): `schtasks /Delete /TN "PS5 PKG Hub - LAN PS5 Private" /F`.
>
> **Không rút dây LAN / tắt-bật card mạng khi PS5 đang bật**: DPI v2 trên PS5 sẽ ngừng nhận lệnh (app báo PS5 Offline dù PS5 vẫn chạy) → phải chạy lại Elf Arsenal/etaHEN trên PS5.

> **Windows hay tự đổi dây LAN về `Public`** (sau khi rút/cắm dây, đổi driver, cập nhật Windows). Khi đó app hiện
> khung đỏ **"PS5 có thể không tải được file từ PC"** và PS5 báo lỗi `0x80431068`. Chỉ cần chạy lại dòng
> `Set-NetConnectionProfile ...` ở trên (PowerShell Admin), rồi bấm **Tiếp tục** trong app.

---

## Phần B — Cách cài game hằng ngày (4 bước)

### Bước 1: Bật hack trên PS5 & mở app trên PC
- **Trên PS5:** bật máy → chạy exploit → nạp **etaHEN** (đảm bảo đã bật **kstuff** và **DPI v2**).
- **Trên PC:** bấm đúp **PS5PKGHub.exe**.

### Bước 2: Xác nhận bảng kiểm tra an toàn
- Tự kiểm tra và tick đủ **4 ô đầu tiên**.
- **Ô thứ 5** app tự hỏi PS5 giúp bạn — thấy hiện khung xanh **"PS5 sẵn sàng"** là kết nối đã thông! Bấm **Tiếp tục**.

![Bảng kiểm tra an toàn](images/01-safety-checklist.png)

### Bước 3: Thả file `.pkg` vào app và bấm Cài
1. Kiểm tra góc trên phải hiện **`PS5 Online`** (màu xanh).
2. **Kéo-thả file `.pkg`** vào cửa sổ app (hoặc bấm **Chọn file .pkg**, hoặc chép vào thư mục `inbox\`).
3. Đợi vài giây để app đọc tên game + ảnh bìa và tự xếp thứ tự **Base → Update → DLC**:
   - Game nhiều gói: bấm **"Cài tất cả (đúng thứ tự)"**.
   - Cài lẻ 1 gói: bấm **"Cài lên PS5"**.

![Màn hình Danh mục game](images/02-catalog-games.png)

> Nếu bạn cài **Update / DLC** mà bản **Base** chưa có trong app, hoặc có nhưng **chưa được gửi cài**, app sẽ hỏi lại
> để Base luôn tới PS5 trước (cách nhanh nhất: bấm **"Cài tất cả (đúng thứ tự)"**):
>
> ![Cảnh báo thiếu gói Base](images/03-missing-base-confirm.png)

### Bước 4: Chờ tải xong & mở game trên PS5
- Chuyển sang tab **Hàng đợi** để xem tiến trình PS5 đang tải từ PC (**đừng đóng app trên PC khi đang tải!**):

![Tab Hàng đợi hiện tiến trình PS5 đang tải](images/04-queue-downloading.png)

- Khi tải xong 100%, trạng thái chuyển sang **`Đã gửi DPI`** (xem lại lịch sử ở tab **Nhật ký**):

![Tab Nhật ký hoạt động](images/05-logs.png)

- Nhìn sang TV **PS5** → vào **Downloads / Notifications** chờ cài hoàn tất → **bấm vào icon game ngay trên màn hình chính PS5 để chơi!**
- Thẻ game hiện nhãn **`Đã có trên PS5`** khi game đã nằm trong thư viện PS5 (tool **chỉ đọc** danh sách game của PS5 qua FTP của etaHEN, khoảng 1 phút/lần — không ghi hay xóa gì trên PS5). PS5 tắt / chưa chạy etaHEN thì nhãn này tạm ẩn.
- Cài xong muốn trống ổ PC: bấm **`Xóa file trên PC`** → file `.pkg` được chuyển vào **Thùng rác** của Windows (lỡ tay vẫn khôi phục được; game trên PS5 giữ nguyên).
- **`Ẩn khỏi danh sách`** chỉ ẩn gói trong tool — **không** xóa game trên PS5, **không** xóa file trên PC. Mở lại app gói vẫn ẩn; muốn xem lại bấm **`Hiện lại … gói đã ẩn`** (cạnh bộ lọc).
- **Xóa game trên PS5**: làm trên PS5 (chọn game → nút **Options** → **Xóa**). Tool không gỡ cài được game vì DPI v2 chỉ có lệnh cài.

---

## Xử lý nhanh khi gặp lỗi

| Lỗi thấy trên app | Nguyên nhân & cách sửa nhanh |
| :--- | :--- |
| **`PS5 Offline`** (đỏ) | PS5 chưa chạy `etaHEN` / chưa bật DPI v2, hoặc sai IP trong `config.toml`. |
| Khung đỏ **`PS5 có thể không tải được file từ PC`**, hoặc lỗi **`… PS5 chưa tải byte nào từ PC`** (PS5 báo `0x80431068`) | Windows Firewall chặn cổng `8800` — thường do Windows đã đổi dây LAN về **Public** → chạy lại **Bước 4 (Phần A)** rồi bấm **Tiếp tục**. |
| **`… PS5 đã đọc được 64 KB của file … PS5 đã nhận gói nhưng chưa tải`** (DPI trả `{"res":"-1","error":"install failed"}`) | Mạng/PC đã ổn: PS5 đã nhận gói (tạo mục tải) nhưng hàng tải của PS5 không chạy. Mở **Downloads/Uploads** trên PS5 → nếu gói nằm **Đang chờ**: hủy mục tải khác đang kẹt (bản cập nhật/game cũ không bao giờ chạy xong) hoặc chọn gói → bắt đầu tải. App vẫn phát file nên PS5 tải được ngay. Xem thêm thông báo/mã lỗi, dung lượng SSD → bấm **Thử lại**. Vẫn lỗi: gói có thể không phải fPKG (bản PSN gốc) hoặc bị hỏng → dùng bản fPKG khác. |
| **`Đường mạng tới PS5 đã đổi`** / **`PS5 không cùng mạng với IP PC`** | Mở app lúc dây LAN tới PS5 chưa cắm (app đã chọn IP Wi-Fi) → cắm dây, **tắt app rồi mở lại**. App không gửi lệnh nào khi gặp lỗi này. |
| **`… là PKG định dạng PS5`** | File `.pkg` gốc của PS5 (`\x7fFIH`, ví dụ gói unlock/DLC PS5) — tool chỉ cài được **PKG PS4** (fPKG `CUSA…`). |
| **`PS5 đã tải x% rồi ngừng…`** | Đầy ổ SSD PS5, lỏng dây LAN, hoặc PS5 bị tắt giữa chừng → kiểm tra trên PS5 rồi bấm **Cài lại**. |
| **`Cổng 8000/8800 (…) đang bị chương trình khác dùng: <tên.exe> (PID …)`** | App báo đúng chương trình đang giữ cổng. Là `PS5PKGHub.exe`/`python.exe` chạy ngầm → **Task Manager → End task** rồi mở lại; chương trình khác → đổi `port` trong `config.toml`. *(Bấm mở app lần 2 khi app đang chạy thì app chỉ đưa cửa sổ đang mở lên trước.)* |
| **`Không tìm được IP LAN của PC`** | Dây LAN chưa cắm chặt hoặc chưa đặt IP tĩnh ở **Bước 2 (Phần A)**. |
| **`Ổ đĩa không đủ chỗ`** | Ổ cứng chứa thư mục `inbox\` trên PC sắp đầy → dọn bớt ổ đĩa. |

---

<details>
<summary><b>Mục nâng cao (cho người dùng Python / lập trình / hoàn tác Firewall)</b></summary>

### 1. Chạy từ mã nguồn (Python 3.12+)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -e .
copy config.example.toml config.toml   # sửa IP PS5
run.bat                                # mở trình duyệt http://127.0.0.1:8000
# hoặc: .venv\Scripts\ps5hub-app       (mở cửa sổ app giống file .exe)
```

### 2. Cài menu chuột phải "Send to → PS5 PKG Hub" (chỉ bản Python)
```powershell
powershell -ExecutionPolicy Bypass -File tools\install_sendto.ps1
# Gỡ: tools\uninstall_sendto.ps1
```
Send To tự tạo **hard link** nếu file cùng ổ đĩa (tức thì, không tốn thêm dung lượng), khác ổ thì copy an toàn.

### 3. Hoàn tác lệnh mở Windows Firewall (PowerShell Admin)
```powershell
Remove-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)"
Set-NetFirewallProfile -Profile Private -AllowInboundRules False
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Public
```

### 4. Kiểm tra nhanh kết nối DPI & đọc metadata file `.pkg`
```powershell
.venv\Scripts\python tools\send_test.py               # kiểm tra ping tới DPI trên PS5
.venv\Scripts\python tools\inspect_pkg.py D:\game.pkg # xem tên game, CUSA, phiên bản
```

</details>
