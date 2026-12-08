# PS5 PKG Hub — Kế hoạch chia task cho từng model AI

> Đọc kèm: [PS5_1040_PROJECT_BRIEF.md](PS5_1040_PROJECT_BRIEF.md).
> File này là **chuỗi prompt chạy lần lượt**. Mỗi task = 1 phiên chat mới với model được gợi ý. Copy nguyên khối prompt, dán vào, chờ xong, kiểm tra "Tiêu chí xong", rồi mới sang task kế tiếp.

---

## 0. Quyết định đã chốt cho v1

| Mục | Quyết định |
| :--- | :--- |
| Phương án | **A — PC Hub** (Phương án B để sau, chỉ khi muốn học native) |
| Stack | **Python 3.12 + FastAPI + Uvicorn**, UI = HTML/JS thuần (không build step), lưu trạng thái bằng **SQLite** |
| Cách nhận file | **Thư mục Inbox** + **kéo-thả trên Web UI** + **chuột phải → Send to → PS5**. **Không** làm FTP ảo trên PC ở v1 |
| Cài lên PS5 | Qua **etaHEN DPI**, viết dạng **adapter** (v1 TCP 9090 / v2 HTTP 12800) |
| Hàng đợi | **Cài 1 gói mỗi lần**, thứ tự Base → Update → DLC |
| Để Phase 2 | Kiểm chứng "Đã cài" qua FTP `/user/appmeta`, tự dò PS5 trong LAN, tab klog, đóng gói `.exe`, đẩy `.ffpfsc`, Phương án B |

## 1. Bảng phân công

| # | Task | Model gợi ý | Effort | Vì sao |
| :-- | :--- | :--- | :--- | :--- |
| T0 | Kiểm tra PS5 thực tế | **Bạn (người)** | — | Không AI nào thay được |
| T1 | Kiến trúc + khung dự án | Claude Opus 5.5 | high | Quyết định nền tảng, ảnh hưởng mọi task sau |
| T2 | Parser PKG + PARAM.SFO | Claude Opus 5.5 | high | Đọc nhị phân, dễ sai offset/endianness |
| T3 | HTTP server hỗ trợ Range + whitelist IP | Claude Sonnet 5.5 | medium | Phạm vi rõ, chuẩn HTTP |
| T4 | Adapter DPI + hàng đợi cài | Claude Opus 5.5 | high | Logic trạng thái + an toàn cho PS5 |
| T5 | Inbox watcher + Catalog (SQLite) | Claude Sonnet 5.5 | medium | CRUD + theo dõi file |
| T6 | Web UI danh mục + Safety Checklist | Gemini (bản mạnh nhất bạn có) | high | Giao diện, model khác góc nhìn |
| T7 | Send To + script chạy nhanh | Claude Haiku 5.5 / Sonnet 5.5 | low | Việc nhỏ, rõ ràng |
| T8 | Review chéo toàn bộ (bảo mật + an toàn PS5) | Gemini high **nếu T1–T5 do Claude viết** | high | Model khác review sẽ bắt lỗi tốt hơn |
| T9 | Test tích hợp trên PS5 thật | **Bạn** + Claude Sonnet 5.5 hỗ trợ sửa lỗi | medium | Cần phần cứng |

> Quy tắc chọn model: **việc khó/khó sửa sau → model mạnh + high**; **việc rõ ràng → model rẻ hơn**; **người review khác người viết**.

## 2. Quy trình chung cho mọi task

1. Mở **phiên chat mới**, mở đúng thư mục `d:\BAITAP\PS5`.
2. Dán **Khối Luật Chung** (mục 3) + **prompt của task**.
3. Khi xong: model phải cập nhật `PROGRESS.md` (đã làm gì, file nào, còn nợ gì, cách chạy test).
4. Bạn chạy test (`pytest`) → xanh mới sang task kế. Đỏ → dán lỗi lại cho **cùng model** sửa.
5. Mỗi task xong nên **sao lưu** (git commit hoặc nén thư mục) để quay lại được.

---

## 3. Khối Luật Chung (dán ở đầu MỌI prompt)

```text
BỐI CẢNH: Dự án "PS5 PKG Hub" tại d:\BAITAP\PS5 (Windows). Đọc trước:
PS5_1040_PROJECT_BRIEF.md, PS5_AI_TASKS.md (mục 0), docs/ARCHITECTURE.md và PROGRESS.md nếu đã có.
Stack: Python 3.12, FastAPI, Uvicorn, SQLite, HTML/JS thuần. Test bằng pytest.

LUẬT AN TOÀN BẮT BUỘC (máy PS5 đã jailbreak, tuyệt đối không để bị ban/brick):
1. Code KHÔNG được gọi ra internet: không telemetry, không check update, không tải ảnh/thư viện từ CDN,
   không gọi bất kỳ domain Sony/PlayStation nào. Chỉ giao tiếp trong LAN.
2. Server chỉ phục vụ IP PS5 trong whitelist + 127.0.0.1. Không UPnP, không gợi ý port forwarding.
3. Chỉ gửi 1 lệnh cài tại một thời điểm. Luôn ping DPI trước khi gửi. Không spam request tới PS5.
4. Không bao giờ ghi/xóa file trên PS5 ở v1 (chỉ gửi URL cài qua DPI).
5. Nếu không chắc một chi tiết API/định dạng nhị phân: ghi "CẦN XÁC MINH" trong code + PROGRESS.md,
   KHÔNG bịa giá trị.

CÁCH LÀM: Chỉ làm đúng phạm vi task này. Viết test cho phần mình làm. Cuối cùng cập nhật PROGRESS.md
và tóm tắt: file đã tạo/sửa, cách chạy, điểm còn nghi ngờ.
```

---

## T0 — Kiểm tra PS5 (Bạn tự làm)

Làm và ghi kết quả vào `docs/PS5_ENV.md`:

- [ ] Phiên bản etaHEN (hiện ở thông báo khi load payload)
- [ ] IP PS5 + IP PC (cùng dải mạng?) — dây LAN hay Wi-Fi?
- [ ] `http://<IP_PS5>:12800` mở được không? (→ DPI v2). Chụp màn hình Web UI.
- [ ] `Test-NetConnection <IP_PS5> -Port 9090` → True/False (→ DPI v1)
- [ ] Cài thử bằng tay: `python -m http.server 8000` trong thư mục có `.pkg` → dán URL `http://<IP_PC>:8000/<file>.pkg` vào DPI → PS5 có tải & cài được không?
- [ ] Nếu có thể: mở DevTools (F12 → Network) khi bấm cài trên Web UI DPI v2, **ghi lại request thật** (method, URL, body). Đây là thông tin vàng cho T4.
      → Chép vào `config.toml`: `[ps5] dpi_v2_submit_path`, `dpi_v2_submit_method`, `dpi_v2_submit_body` (thay URL bằng `{url}`), `dpi_v2_submit_content_type`. Kiểm tra bằng `tools\send_test.py --url <url> --yes`.
- [ ] An toàn: đã tắt auto-update, tắt Rest Mode, chặn domain Sony/chặn internet của PS5, không đăng nhập PSN.

> Chưa xong T0 vẫn làm được T1–T3 (không cần PS5). **T4 bắt buộc cần kết quả T0.**

---

## T1 — Kiến trúc + khung dự án · Claude Opus 5.5 · high

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T1: Thiết kế kiến trúc và dựng khung dự án (chưa code logic nghiệp vụ).

Yêu cầu:
1. Viết docs/ARCHITECTURE.md: sơ đồ module, luồng dữ liệu (Inbox → Parser → Catalog → Queue → HTTP
   server → DPI → PS5), state machine trạng thái gói
   (NEW → PARSED → QUEUED → SENDING → SENT → FAILED; "INSTALLED_VERIFIED" để Phase 2),
   và interface (chữ ký hàm/class) cho từng module.
2. Cấu trúc thư mục đề xuất:
   ps5hub/ (package) gồm: config.py, pkg/ (parser), server/ (range http), dpi/ (adapter),
   queue/, catalog/ (sqlite), watcher/, web/ (static UI), main.py
   tests/, docs/, inbox/ (gitignore), data/ (sqlite, icons; gitignore)
3. config: đọc từ config.toml (ps5_ip, dpi_mode = "v1"|"v2", dpi ports, http_port, inbox_dir,
   allowed_ips). Kèm config.example.toml.
4. Định nghĩa interface DpiClient (abstract): ping(), submit_install(url) -> SubmitResult,
   get_status() -> optional. Chưa cài đặt.
5. pyproject.toml (hoặc requirements.txt), README.md (cách cài, chạy), .gitignore, PROGRESS.md.
6. main.py khởi động FastAPI rỗng với endpoint /health; test /health chạy pass.

Không làm: parser, server range, DPI thật, UI. Chỉ khung + interface + tài liệu.
Tiêu chí xong: `pytest` pass; ARCHITECTURE.md đủ để model khác code từng module độc lập.
```

---

## T2 — Parser PKG + PARAM.SFO · Claude Opus 5.5 · high

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T2: Cài đặt ps5hub/pkg/ — đọc metadata PS4 .pkg mà KHÔNG giải nén toàn bộ file.

Đầu ra: điền các stub đã có ở ps5hub/pkg/parser.py (parse_pkg, sha256_file) và ps5hub/pkg/sfo.py
(parse_sfo). parse_pkg trả về đúng dataclass PkgInfo trong ps5hub/models.py (content_id, title_id,
title, app_ver, version, category, pkg_kind = PkgKind.from_category(...), system_ver, file_size,
declared_size, icon_png). KHÔNG đổi chữ ký/trường; cần đổi thì sửa cả docs/ARCHITECTURE.md.

Tham chiếu định dạng (PHẢI tự kiểm chứng với tài liệu công khai, ví dụ psdevwiki, và file thật;
chỗ nào không chắc ghi "CẦN XÁC MINH"):
- Header PKG: big-endian, magic 0x7F434E54 ("\x7fCNT") tại 0x00. Có trường số entry và offset
  bảng entry; content_id (chuỗi 0x24 byte, dạng "UP0000-CUSA00000_00-XXXXXXXXXXXXXXXX") ở vùng đầu header.
- Bảng entry: mỗi entry 32 byte (id, filename_offset, flags1, flags2, offset, size, padding).
  Entry id 0x1000 = param.sfo, 0x1200 = icon0.png. Bit mã hóa nằm trong flags; nếu entry bị mã hóa
  thì bỏ qua và báo, KHÔNG cố giải mã.
- PARAM.SFO: little-endian, magic "\0PSF", key table + data table, index entry 16 byte
  (key_offset u16, data_fmt u16, data_len u32, data_max_len u32, data_offset u32).
  Key cần: TITLE, TITLE_ID, CONTENT_ID, APP_VER, VERSION, CATEGORY, SYSTEM_VER.
- CATEGORY: "gd" → base, "gp" → update, "ac" → dlc, khác → unknown.

Yêu cầu kỹ thuật:
- Chỉ đọc các vùng cần thiết bằng seek (file có thể 50GB+). Không load cả file vào RAM.
- Mọi lỗi định dạng → raise PkgParseError có thông điệp rõ (magic sai, file bị cắt cụt, entry thiếu).
- Phát hiện file đang chép dở: kích thước file nhỏ hơn kích thước khai báo trong header → báo lỗi riêng
  (nếu header có trường tổng kích thước; nếu không chắc vị trí, ghi CẦN XÁC MINH).
- Test: tự tạo file PKG giả tổng hợp (synthetic) trong test có header + entry table + SFO + PNG nhỏ;
  test cả các ca lỗi. Thêm script tools/inspect_pkg.py <file> in JSON metadata để bạn thử với file thật.

Tiêu chí xong: pytest pass; inspect_pkg.py chạy được với 1 file .pkg thật và in đúng tên/CUSA/version.
```

---

## T3 — HTTP server hỗ trợ Range · Claude Sonnet 5.5 · medium

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T3: Cài đặt ps5hub/server/pkg_server.py (create_pkg_app) — phục vụ file .pkg cho PS5 tải qua LAN.
Server này đã được main.py chạy riêng trên IP LAN (tách khỏi UI 127.0.0.1) — chỉ thêm route + middleware,
KHÔNG thêm route nào khác ngoài /pkg/{token}.

Yêu cầu:
- Route GET/HEAD /pkg/{token} (token ngẫu nhiên ánh xạ tới đường dẫn file trong catalog,
  KHÔNG cho phép truyền đường dẫn trực tiếp → chống path traversal).
- Hỗ trợ đầy đủ Range: "bytes=a-b", "bytes=a-", "bytes=-n"; trả 206 + Content-Range,
  416 khi range sai; 200 khi không có Range. Có Accept-Ranges: bytes, Content-Length chính xác,
  Content-Type: application/octet-stream.
- Stream theo khối (vd 1–4 MB), không load cả file vào RAM.
- Middleware whitelist IP: dùng config.pkg_server.is_allowed(ip); IP khác → 403 và ghi log.
- (Bind IP LAN đã làm ở T1 trong main.py + config.py — không đổi.)
- Ghi log mỗi request: IP, range, bytes gửi — để debug khi PS5 tải lỗi.
- build_download_url(host, port, token) đã có sẵn (T1).
- Test: các ca Range, HEAD, 403, 416, token không tồn tại, path traversal.

Tiêu chí xong: pytest pass; `curl -r 0-99` tải đúng 100 byte đầu từ một file thử.
```

---

## T4 — Adapter DPI + hàng đợi cài · Claude Opus 5.5 · high

```text
[DÁN KHỐI LUẬT CHUNG]

Đọc thêm docs/PS5_ENV.md (kết quả kiểm tra PS5 thật của người dùng, gồm request DPI đã bắt được).

TASK T4: Cài đặt ps5hub/dpi/ (v1.py, v2.py, factory.py theo interface DpiClient ở dpi/base.py)
và ps5hub/install_queue/core.py (InstallQueue — chữ ký đã có sẵn).

1. DpiV1Client (TCP 9090): mở socket, gửi JSON {"type":"direct","url":"<url>"}, đọc phản hồi
   (ví dụ {"res":"0"}), timeout rõ ràng, đóng socket đúng cách. Phản hồi không đúng dạng → lỗi rõ.
2. DpiV2Client (HTTP 12800): ping qua /ping; endpoint gửi URL lấy ĐÚNG theo docs/PS5_ENV.md.
   Nếu PS5_ENV.md chưa có thông tin này: để NotImplementedError + "CẦN XÁC MINH", KHÔNG đoán endpoint.
3. Factory chọn client theo config.dpi_mode.
4. InstallQueue:
   - Chỉ 1 job chạy tại một thời điểm (worker đơn).
   - Sắp xếp: cùng title_id thì base → update (theo app_ver tăng dần) → dlc.
   - Update/DLC mà chưa có base trong catalog → đánh dấu cảnh báo, chờ người dùng xác nhận.
   - Trước mỗi job: ping DPI; fail → tạm dừng queue, trạng thái "PS5 chưa sẵn sàng (chưa chạy exploit?)".
   - Cập nhật trạng thái gói qua catalog interface (NEW/PARSED/QUEUED/SENDING/SENT/FAILED).
   - Có thể pause/resume/hủy job chưa chạy. Không retry tự động quá 1 lần.
   - Khoảng nghỉ tối thiểu giữa 2 lệnh gửi (cấu hình, mặc định vài giây) để không dồn PS5.
5. Test: dùng fake DPI server (socket/HTTP giả lập trong test), test thứ tự, ping fail, timeout,
   phản hồi lỗi, đảm bảo không bao giờ có 2 job SENDING cùng lúc.

Lưu ý: "SENT" chỉ nghĩa là DPI đã nhận lệnh, không phải đã cài xong (kiểm chứng để Phase 2).
Tiêu chí xong: pytest pass; tools/send_test.py <url> gửi thử 1 lệnh tới PS5 thật thành công.
```

---

## T5 — Inbox watcher + Catalog · Claude Sonnet 5.5 · medium

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T5: Cài đặt ps5hub/catalog/ (SQLite) và ps5hub/watcher/, nối vào main.py.

Catalog:
- Bảng packages: id, path, file_size, sha256 (nullable), content_id, title_id, title, app_ver,
  version, category, pkg_kind, icon_path, status, error, token, created_at, updated_at.
- Bảng install_log: id, package_id, action, result, message, at.
- Icon lưu ra data/icons/<content_id>.png, phục vụ qua /icons/... (chỉ file local).
- API nội bộ: add/update/list grouped by title_id/get/delete (delete chỉ xóa bản ghi, KHÔNG xóa file
  trừ khi người dùng bật tùy chọn chuyển file sang inbox/Installed/).
- Phát hiện trùng: cùng content_id + app_ver đã có → không thêm lần 2, báo "trùng".

Watcher:
- Theo dõi inbox_dir (dùng watchdog hoặc polling).
- File .pkg mới → chờ "ổn định": kích thước không đổi trong N giây (cấu hình) VÀ mở được ở chế độ đọc
  độc quyền trên Windows → rồi mới gọi parse_pkg, thêm catalog.
- Bỏ qua file tạm (.part, .crdownload, .tmp). Khi khởi động thì quét lại inbox.
- Tùy chọn auto_install: parse xong tự đẩy vào queue (mặc định TẮT).

REST API (FastAPI, đặt trong ps5hub/api/, gắn vào UI app trong main.create_ui_app TRƯỚC dòng mount
static; thay resolve_token stub trong main.serve bằng catalog; khởi động queue + watcher trong lifespan):
GET /api/games (nhóm theo title_id), GET /api/packages/{id},
POST /api/packages/{id}/install, POST /api/queue/pause|resume, GET /api/queue, GET /api/logs,
POST /api/upload (nhận file kéo-thả, ghi stream vào inbox), GET /api/ps5/status (ping DPI).
Test cho catalog, watcher (dùng tmp dir) và các endpoint.

Tiêu chí xong: pytest pass; thả 1 file .pkg vào inbox → GET /api/games thấy game đúng thông tin.
```

---

## T6 — Web UI + Safety Checklist · Gemini · high

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T6: Viết giao diện trong ps5hub/web/ (HTML + CSS + JS thuần, KHÔNG dùng CDN, KHÔNG font/ảnh
từ internet — mọi tài nguyên đặt local). FastAPI phục vụ static tại "/".
Đọc docs/ARCHITECTURE.md và các endpoint /api/* đã có trong code (không tự bịa endpoint mới;
nếu thiếu, ghi vào PROGRESS.md đề xuất).

Màn hình:
1. Thanh trạng thái trên cùng: PS5 online/offline (poll /api/ps5/status mỗi ~5s), chế độ DPI,
   trạng thái queue (đang chạy/tạm dừng).
2. Danh mục game dạng lưới thẻ: icon, tên, CUSA, nhóm con Base/Update/DLC kèm version + dung lượng
   + badge trạng thái; nút "Install to PS5" từng gói và "Install all (đúng thứ tự)" cho cả game.
   Cảnh báo rõ khi có Update/DLC mà thiếu Base, hoặc gói trùng.
3. Vùng kéo-thả upload (hiện tiến trình upload). API nhận BODY THÔ, không multipart:
   POST /api/upload?name=<tên>.pkg với body = File (dùng XMLHttpRequest để có upload.onprogress).
   Bảng endpoint + mã lỗi: docs/ARCHITECTURE.md §5.8. Lỗi 409 code "missing_base" → hỏi người dùng rồi
   gửi lại với {"confirm_missing_base": true}.
4. Tab Queue (danh sách job, pause/resume/hủy) và tab Log.
5. Safety Checklist: modal hiện khi mở lần đầu mỗi phiên, người dùng tick đủ mới đóng:
   tắt auto-update; tắt Rest Mode; PS5 bị chặn internet/domain Sony; không đăng nhập PSN;
   PS5 đã chạy exploit (etaHEN). Có link mở lại checklist từ menu.
Yêu cầu: tiếng Việt, responsive, dark theme dễ nhìn, trạng thái loading/lỗi/rỗng rõ ràng,
không chặn UI khi gọi API lâu.

Tiêu chí xong: chạy app, mở trình duyệt thấy danh mục từ dữ liệu thật; F12 tab Network không có
request nào ra ngoài localhost/LAN.
```

---

## T7 — Send To + script chạy nhanh · Claude Haiku 5.5 hoặc Sonnet 5.5 · low

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T7: Tiện ích Windows.
1. tools/send_to_ps5.py <file.pkg>...: gửi file tới app đang chạy — nếu file nằm ngoài inbox thì
   copy (hoặc hard-link nếu cùng ổ, cấu hình được) vào inbox; nếu app chưa chạy thì báo rõ.
2. tools/install_sendto.ps1: tạo shortcut "PS5" trong thư mục shell:sendto trỏ tới script trên
   (dùng pythonw để không bật cửa sổ đen); kèm uninstall_sendto.ps1.
3. run.bat: khởi động server + mở trình duyệt tới UI.
4. Cập nhật README: cách cài Send To, cách gỡ.
Tiêu chí xong: chuột phải 1 file .pkg → Send to → PS5 → game xuất hiện trong UI.
```

---

## T8 — Review chéo · Gemini · high (model KHÁC model đã viết code)

```text
[DÁN KHỐI LUẬT CHUNG]

TASK T8: Review toàn bộ code dự án. KHÔNG sửa code, chỉ viết báo cáo docs/REVIEW.md.
Ưu tiên theo thứ tự:
1. Vi phạm Luật An toàn: bất kỳ request ra internet, bind 0.0.0.0 không cần thiết, thiếu whitelist IP,
   khả năng gửi 2 lệnh cài song song, ghi/xóa file trên PS5.
2. Bảo mật: path traversal, upload ghi đè file ngoài inbox, token đoán được, XSS trong UI
   (tên game lấy từ PARAM.SFO là dữ liệu không tin cậy).
3. Đúng đắn: parser với file lỗi/cắt cụt, Range off-by-one, race condition trong queue/watcher,
   file đang chép dở bị parse.
4. Khả năng chịu file lớn (50GB+): có chỗ nào đọc cả file vào RAM không.
Mỗi vấn đề: file:dòng, mức độ (nghiêm trọng/trung bình/nhỏ), tình huống tái hiện cụ thể, gợi ý sửa.
Sau đó: dán REVIEW.md cho Claude Sonnet 5.5 (phiên mới) để sửa từng mục.
```

---

## T9 — Test tích hợp trên PS5 thật · Bạn + Claude Sonnet 5.5

Checklist chạy tay (ghi kết quả vào `docs/TEST_REPORT.md`):

- [ ] Chạy exploit + etaHEN → UI báo PS5 online
- [ ] Tắt PS5/không chạy exploit → UI báo offline rõ ràng, queue tự tạm dừng
- [ ] Cài 1 gói Base nhỏ → hiện trên thanh Downloads PS5 → chơi được
- [ ] Cài Base + Update cùng game → đúng thứ tự
- [ ] Rút dây mạng giữa chừng → cắm lại → PS5 tải tiếp (Range) hay báo lỗi rõ?
- [ ] Thử truy cập server từ 1 máy khác trong LAN → bị 403
- [ ] F12 trên UI: không có request ra internet
- [ ] Sau buổi test: kiểm tra lại PS5 vẫn bị chặn internet, chưa có update nào được tải

Lỗi gặp phải → dán log (log app + klog nếu có) cho Claude Sonnet 5.5 để sửa.

---

## Phase 2 (sau khi v1 chạy ổn định)

| Task | Model gợi ý |
| :--- | :--- |
| Kiểm chứng "Đã cài" qua FTP `/user/appmeta/CUSAxxxxx` (chỉ đọc) | Claude Sonnet 5.5 · medium |
| Tự dò PS5 trong LAN (quét cổng 12800/9090) | Claude Sonnet 5.5 · medium |
| Tab xem klog (TCP 9081) | Claude Sonnet 5.5 · medium |
| Đóng gói `.exe` (PyInstaller) + icon khay hệ thống | Claude Sonnet 5.5 · medium |
| Tab đẩy `.ffpfsc` cho ShadowMount | Claude Opus 5.5 · high |
| Phương án B: payload `.elf` trên PS5 (`ps5-payload-sdk`) | Claude Opus 5.5 · high — chỉ khi muốn học native |
