# Hướng dẫn sử dụng PS5 PKG Hub

Tool chạy trên **PC Windows**. Bạn đưa file game `.pkg` (định dạng PS4) vào tool, bấm **Cài lên PS5**, PS5 tự tải
file từ PC qua dây LAN rồi cài. Không cần USB, không phải chép file sang PS5 trước, **không cài gì thêm
lên PS5** ngoài etaHEN bạn đã có.

```
 PC: tool + file .pkg  ──(1) lệnh "cài file ở URL này"──▶  PS5: etaHEN DPI v2
                       ◀──(2) PS5 tự tải file .pkg ─────── (rồi cài như game thường)
```

---

## 1. Luật an toàn (đọc trước)

- PS5 **không được ra internet**: tắt Auto-Update, tắt Rest Mode, không đăng nhập PSN. Cách an toàn nhất là
  **cắm dây LAN thẳng PS5 ↔ PC** (mục 2.3) — PC không chia sẻ internet nên PS5 không có đường ra ngoài.
- Tool **không bao giờ** gọi ra internet, không ghi/xóa file trên PS5, chỉ gửi **1 lệnh cài mỗi lần**.
- Giao diện web chỉ mở được trên chính PC này (`127.0.0.1`); máy khác trong mạng không điều khiển được.

---

## 2. Chuẩn bị (chỉ làm 1 lần)

### 2.1. Cài tool — chọn 1 trong 2 cách

**Cách A — app `PS5PKGHub.exe` (khuyên dùng, không cần Python, không mở trình duyệt)**

1. Tải `PS5PKGHub.exe` ở trang **Releases** của repo (hoặc tự build: `packaging\build_exe.bat`).
2. Tạo **1 thư mục riêng** (vd `D:\PS5PKGHub`) và để file exe vào đó — `config.toml`, `data\`, `inbox\`
   sẽ được tạo ngay cạnh exe.
3. Bấm đúp exe. Lần đầu app tạo `config.toml` và mở Notepad → làm mục 2.2 → lưu → mở lại app.
4. Windows SmartScreen có thể cảnh báo (exe chưa ký số): *More info → Run anyway*.
5. Cần **Microsoft Edge WebView2 Runtime** — Windows 10/11 thường có sẵn.

**Cách B — chạy từ mã nguồn (Python 3.12+)**. Mở PowerShell trong thư mục tool:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -e .
```
Chạy bằng `run.bat` (mở trong trình duyệt) hoặc `.venv\Scripts\ps5hub-app` (mở cửa sổ app như cách A).

### 2.2. Sửa `config.toml`

Cách A: app tự tạo file này. Cách B: chép `config.example.toml` thành `config.toml`. Sửa phần `[ps5]`:

```toml
[ps5]
ip = "192.168.13.2"            # IP của PS5
dpi_mode = "v2"                # DPI v2, cổng 12800
dpi_v2_submit_path = "/api/install"
dpi_v2_submit_method = "POST"
dpi_v2_submit_body = '{"url": "{url}"}'
dpi_v2_submit_content_type = "application/json"
```

> Các giá trị DPI v2 ở trên đã chạy thật với **"Elf Arsenal — DPI v2"**. Nếu bạn đổi bản etaHEN/DPI khác:
> mở `http://<IP_PS5>:12800` trên trình duyệt, F12 → Network, cài thử 1 gói, chép request vừa gửi.

`config.toml` chứa IP của bạn nên **không bao giờ được đưa lên GitHub** (đã có trong `.gitignore`).

### 2.3. Nối PS5 với PC bằng dây LAN (khuyên dùng)

Cắm dây từ cổng LAN của PS5 vào cổng LAN của PC, rồi đặt IP tĩnh cho cả hai:

| Máy | Đặt ở đâu | IP | Subnet mask | Gateway |
| :-- | :-- | :-- | :-- | :-- |
| PC | Settings → Network & internet → **Ethernet** → IP assignment → **Manual** → IPv4 | `192.168.13.1` | `255.255.255.0` | để trống |
| PS5 | Settings → Network → Settings → Set Up Internet Connection → mạng LAN → **Advanced Settings** → IP Address Settings **Manual** | `192.168.13.2` | `255.255.255.0` | `192.168.13.1` |

Ở PS5, DNS điền tùy ý (vd `192.168.13.1`): PC **không** chia sẻ internet nên PS5 vẫn không ra được ngoài.

> Kiểm tra PC không chia sẻ internet: Control Panel → Network Connections → chuột phải card Wi-Fi →
> Properties → tab **Sharing** → **không** tick "Allow other network users to connect…".

Dùng chung router thay vì dây thẳng cũng được: khi đó `ip` trong `config.toml` là IP PS5 do router cấp,
và nên đặt IP cố định cho PS5 trên router. Mạng khách (guest) / điểm phát điện thoại thường chặn các máy
nói chuyện với nhau → tool sẽ không thấy PS5.

### 2.4. Mở Windows Firewall cho PS5 (bắt buộc)

Nếu bỏ qua bước này: DPI nhận lệnh nhưng **PS5 không tải được file** (tool báo "DPI v2 không trả lời sau 10 giây").

Mở **PowerShell bằng quyền Administrator** (chuột phải Start → *Terminal (Admin)*), chạy:

```powershell
# 1) Mạng dây nối PS5 là "Private" (Wi-Fi vẫn để Public)
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Private   # đổi tên card nếu khác (Get-NetAdapter)

# 2) Trên mạng Private, cho phép rule hoạt động (Windows có thể đang bật "Block all incoming connections")
Set-NetFirewallProfile -Profile Private -AllowInboundRules True

# 3) Chỉ cho PS5 tải file: TCP 8800, chỉ từ IP PS5
New-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 8800 -RemoteAddress 192.168.13.2 -Profile Private
```

Hoàn tác (Admin):

```powershell
Remove-NetFirewallRule -DisplayName "PS5 PKG Hub - pkg server (chi PS5)"
Set-NetFirewallProfile -Profile Private -AllowInboundRules False
Set-NetConnectionProfile -InterfaceAlias "Ethernet 2" -NetworkCategory Public
```

### 2.5. Lối tắt (tùy chọn)

- **Shortcut Desktop**: chuột phải `PS5PKGHub.exe` (cách B: `run.bat`) → *Send to* → *Desktop (create
  shortcut)*, đổi tên thành "PS5 PKG Hub".
- **Menu chuột phải "Send to → PS5 PKG Hub"** cho file `.pkg` (chỉ cách B — cần Python):
  ```powershell
  powershell -ExecutionPolicy Bypass -File tools\install_sendto.ps1     # gỡ: tools\uninstall_sendto.ps1
  ```

---

## 3. Mỗi lần cài game

1. **PS5**: bật máy → chạy exploit → nạp **etaHEN** (phải làm lại sau mỗi lần tắt/bật PS5).
2. **PC**: bấm đúp shortcut **PS5 PKG Hub**.
   - **Cách A (exe)**: cửa sổ app hiện ra. **Đóng cửa sổ = tắt tool** (lệnh cài đã gửi sang PS5 không bị ảnh
     hưởng, nhưng PS5 đang tải file thì sẽ bị đứt — chờ PS5 tải xong rồi hãy đóng).
   - **Cách B (`run.bat`)**: một **cửa sổ đen** hiện ra = tool đang chạy, **đừng đóng** khi còn dùng; trình
     duyệt tự mở <http://127.0.0.1:8000>.
3. Lần đầu mỗi phiên, hộp **"Kiểm tra an toàn trước khi dùng PS5"** hiện ra:
   - **4 mục đầu** (Auto-Update, Rest Mode, chặn internet, PSN) bạn **tự tick**. Tool không đọc được các cài
     đặt này trên PS5 — tick bừa thì tool **không** báo gì, nên hãy làm thật.
   - **Mục 5** (exploit/etaHEN + DPI) **tool tự kiểm tra**, bạn không tick được: hỏi được DPI trên PS5 thì tự
     xanh + tick; chưa hack thì **khung đỏ** kèm cách khắc phục. Chạy etaHEN xong bấm **Kiểm tra lại** (hoặc
     chờ vài giây, tool tự hỏi lại).
   - Tick đủ 4 mục là vào được app. Nếu mục 5 còn đỏ, nút ghi **"Tiếp tục (PS5 chưa sẵn sàng — chưa cài
     được)"**: vẫn thêm/xem game được, nhưng không lệnh cài nào được gửi — trước mỗi lệnh cài tool đều hỏi lại
     DPI, không có thì **không gửi gì** sang PS5 và tạm dừng hàng đợi.
4. Góc trên phải phải hiện **"PS5 Online"** (màu xanh). Nếu là **"PS5 Offline"** (màu đỏ) → xem mục 5.
5. **Đưa file `.pkg` vào** (chọn 1 cách):
   - bấm **Chọn file .pkg**, hoặc kéo-thả file vào cửa sổ (nhiều file sẽ tải lên lần lượt), hoặc
   - chuột phải file → *Show more options* → **Send to → PS5 PKG Hub** (cách B), hoặc
   - chép file vào thư mục `inbox\` của tool.
6. Chờ vài giây → game hiện kèm icon, trạng thái **"Sẵn sàng"**.
7. Bấm **Cài lên PS5** (1 gói) hoặc **Cài tất cả (đúng thứ tự)** (tự cài Base → Update → DLC).
8. Xem tiến trình trên PS5: **Downloads / Notifications**.
9. Xong việc: đóng cửa sổ app (cách A) hoặc cửa sổ đen (cách B) để tắt tool.

File `.pkg` vẫn nằm trên PC. Cài xong có thể bấm **Gỡ** (chỉ gỡ khỏi danh mục, **không** xóa file) rồi
tự xóa file trong `inbox\` nếu muốn lấy lại dung lượng.

### Ý nghĩa trạng thái

| Trạng thái | Nghĩa |
| :-- | :-- |
| Đang đọc… | tool đang đọc thông tin file |
| Thiếu dữ liệu | file chép/tải chưa đủ → chép lại file đầy đủ hoặc bấm **Đọc lại** |
| Sẵn sàng | đọc xong, có thể cài |
| Không hợp lệ | không phải pkg PS4, file hỏng, hoặc là pkg **PS5** (tool chỉ nhận pkg PS4) |
| Gói trùng | đã có gói cùng Content ID + phiên bản trong danh sách |
| Trong hàng đợi / Đang gửi… | chờ tới lượt / đang gửi lệnh cho PS5 |
| Đã gửi DPI | PS5 đã nhận lệnh — xem tiến trình trên PS5 |
| Lỗi gửi | gửi lệnh không thành công — xem dòng lỗi bên dưới và mục 5 |

---

## 4. Game lớn

DPI v2 **chỉ trả lời sau khi PS5 tải xong cả file** — game vài chục GB có thể mất nhiều phút. Tool tự theo
dõi PS5 tải file từ PC nên **không báo lỗi** trong lúc đó:

- Gói đang cài hiện **"Đang gửi…"**, khung hàng đợi có thanh **"PS5 đang tải 37% · 12 GB / 33 GB"**.
- Gói tiếp theo **chỉ được gửi khi PS5 tải xong gói này** (vẫn 1 lệnh mỗi lần).
- Tải xong và DPI xác nhận → **"Đã gửi DPI"**; PS5 tiếp tục cài, xem trong Downloads/Notifications.
- **Đừng đóng app** khi PS5 đang tải: PS5 tải file từ chính app này.
- Nếu PS5 **ngừng tải quá 2 phút** (đầy bộ nhớ, rớt mạng, tắt PS5…) → **"Lỗi gửi"** ghi rõ đã tải bao
  nhiêu %, hàng đợi tạm dừng. Xem trên PS5 trước khi bấm "Cài lại".

---

## 5. Xử lý sự cố

| Hiện tượng | Cách xử lý |
| :-- | :-- |
| Hộp thoại (cách A) hoặc cửa sổ đen (cách B) báo **"Lỗi cấu hình: …"** | sửa theo dòng lỗi (thường là IP PS5 sai hoặc không phải IP LAN) |
| App báo **"Cổng 8000 đang bận"** | tool đang chạy ở chỗ khác (cửa sổ app khác hoặc `run.bat`) → đóng bản đó |
| **"Không tìm được IP LAN của PC"** | PC và PS5 chưa cùng mạng: kiểm tra dây LAN / IP tĩnh mục 2.3 |
| Góc trên báo **"PS5 Offline"** (rê chuột vào: "Không kết nối được DPI — PS5 tắt hoặc chưa chạy exploit/etaHEN?") | PS5 chưa nạp etaHEN, DPI chưa bật, hoặc sai IP. Kiểm tra: `.venv\Scripts\python tools\send_test.py` |
| **"DPI v2 không trả lời sau 10 giây"**, PS5 không tải gì | Windows Firewall đang chặn → làm lại mục 2.4 |
| **"PS5 đã tải x% rồi ngừng…"** | PS5 dừng tải giữa chừng (đầy bộ nhớ? rớt dây? PS5 tắt?) — xem trên PS5, xử lý rồi bấm Tiếp tục / Cài lại |
| **"PS5 đã tải xong file nhưng DPI v2 không trả lời"** | thường PS5 vẫn đang cài — xem Downloads trên PS5, **đừng** cài lại ngay |
| **"DPI v2 từ chối (res=…)"** | PS5 từ chối gói (thiếu chỗ trống, gói lỗi, đã cài…) — xem thông báo trên PS5 |
| Upload báo **"Ổ đĩa không đủ chỗ"** / **"Ổ đĩa sắp đầy"** | ổ chứa `inbox\` gần đầy — dọn bớt |
| Hàng đợi **tạm dừng** | đọc lý do trên banner, xử lý xong bấm **Tiếp tục** |

Xem nhật ký chi tiết ở khung **Nhật ký hoạt động** trên giao diện, hoặc file `data\ps5hub.log` (cách A) /
cửa sổ đen (cách B).

---

## 6. Kiểm tra file pkg (không cần PS5)

```powershell
.venv\Scripts\python tools\inspect_pkg.py D:\game.pkg          # tên game, Title ID, loại, phiên bản
.venv\Scripts\python tools\inspect_pkg.py D:\thu_muc_pkg       # mọi file .pkg trong thư mục
```
