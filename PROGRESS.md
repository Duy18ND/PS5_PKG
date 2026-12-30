# Tiến độ

| Task | Trạng thái | Ghi chú |
| :--- | :--- | :--- |
| T0 Kiểm tra PS5 | ✅ Xong (2026-12-09, Claude Opus 5.5) | DPI v2 (Elf Arsenal) `POST /api/install`; parser đúng trên pkg thật; firewall PC phải mở cho PS5 — xem [docs/PS5_ENV.md](docs/PS5_ENV.md) |
| T1 Kiến trúc + khung | ✅ Xong (2026-12-08, Claude Opus 5.5) | 60 test pass. Repo: github.com/Duy18ND/PS5_PKG |
| T2 Parser PKG | ✅ Xong (2026-12-08, Claude Opus 5.5) | 100 test pass; đã đúng trên 1 fPKG PS4 thật (package_size @0x430, SFO, ICON) |
| T3 Pkg server Range | ✅ Xong (2026-12-08, Claude Sonnet 5.5) | 158 test pass; đã thử curl trên uvicorn thật |
| T4 DPI + hàng đợi | ✅ Code xong (2026-12-08, Claude Opus 5.5) | 294 test pass; v1 đầy đủ; v2 chờ T0 điền endpoint vào config |
| T5 Catalog + watcher + API | ✅ Xong (2026-12-08, Claude Sonnet 5.5) | 242 test pass; đã chạy thử đầu-cuối |
| T6 Web UI | ✅ Xong (2026-12-08; viết trong phiên bị dừng, review + kiểm tra bởi Claude Sonnet 5.5) | 5 test; đã chụp màn hình desktop + mobile |
| T7 Send To | ✅ Xong (2026-12-08, Claude Sonnet 5.5) | 10 test mới; đã thử cài/gỡ shortcut thật |
| T8 Review chéo | ✅ Xong (2026-12-08, Gemini) | Báo cáo review (đã xóa 2026-12-30, xem git history): 1 nghiêm trọng, 11 trung bình, 7 nhỏ; không sửa code |
| T8b Sửa theo review | ✅ Xong (2026-12-08, Claude Sonnet 5.5) | 18/19 mục đã sửa (MIN-07 chờ T9); 354 test pass |
| T8c Review lại T8b | ✅ Xong (2026-12-08, Gemini) | 17/18 mục Đạt, 1 Đạt một phần (`SEC-02`); 5 lỗi mới/sót (0 nghiêm trọng, 2 trung bình, 3 nhỏ); 354 test pass |
| T8d Sửa lỗi T8c | ✅ Xong (2026-12-08, Claude Sonnet 5.5) | NEW-01 → NEW-05 đã sửa; 368 test pass |
| T9 Test PS5 thật | ⏳ Đang làm | ✅ Đã lập [docs/TEST_REPORT.md](docs/TEST_REPORT.md) (4/8 mục Đạt: PS5 online, PS5 offline + cảnh báo mạng, chặn 403 LAN/Host, 0 internet request; cài thật `PS5-Xplorer.pkg` 81 MB qua Range thành công); ⏳ chờ bật PS5 thật xác nhận mở app trên TV, Base+Update/50 GB+, rút dây LAN. **2026-12-23 (Claude Opus 5.5):** lỗi "PS5 chưa tải byte nào" = `Ethernet 2` bị Windows đổi về Public → đã đặt lại Private (UAC), cảnh báo mạng hết, PS5 đọc được file. Nhưng `7th.Sector.pkg` (#4) và `outlast.pkg` (#5): PS5 đọc header 64 KB rồi ngừng, ~90 s sau DPI trả HTTP 500 `{"res":"-1","error":"install failed"}`. Header giống hệt PS5-Xplorer đã cài được (DRM 0x0F, flags 0x0A000000) → PS5 từ chối, phía PC không lỗi (thử lại lần 3 lúc 21:09–21:11 vẫn vậy). Đã thêm gợi ý `PS5_REJECTED_HINT` (`install_queue/core.py`) khi PS5 đọc một phần file mà DPI vẫn từ chối + dòng trong bảng lỗi của Hướng dẫn; **429 test pass**; build `dist\PS5PKGHub.exe` (chưa thay exe ở gốc vì app đang chạy, chưa commit). Đọc log/`bgft.db` PS5 qua FTP passive: tác vụ BGFT được tạo nhưng không bao giờ chạy (`status=1000`), có mục kẹt `CUSA03041` 20 GB `status=1015` — chi tiết [PS5_ENV.md lần 4](docs/PS5_ENV.md); gợi ý lỗi đã sửa theo đó. ✅ **Khởi động lại PS5 + đặt lại Private → 7th Sector & Outlast cài thành công** (bgft 1036, có trong app.db). **Next (cũ):** người dùng xem lỗi trên màn hình PS5 (thông báo, Downloads, dung lượng SSD, mục tải lỗi cũ lúc 20:51/20:52) rồi bấm Cài lại |
| T10 App .exe + SonarCloud | ✅ Xong (2026-12-09, Claude Opus 5.5) | `PS5PKGHub.exe` (pywebview/WebView2 + PyInstaller, 1 file, không console); workflow build + Release khi đẩy tag `v*`; sửa 27 lỗi SonarCloud; 383 test pass |
| T11 Gói lớn (DPI v2 trả lời sau khi tải xong) | ✅ Code xong (2026-12-09, Claude Opus 5.5) | Theo dõi PS5 tải qua pkg server, chờ tiếp khi PS5 còn tải, UI hiện %; 397 test pass (có test đầu-cuối); ⏳ chờ thử game 50 GB+ thật |
| T12 Audit E2E (QA + bảo mật) | ✅ Xong (2026-12-14, Claude Opus 5.5) | v0.3.2: cảnh báo mạng/Firewall (Public, đổi đường mạng), không gửi lệnh khi đường tới PS5 đã đổi, gợi ý Firewall khi PS5 không tải byte nào, Update/DLC chờ Base, Base lỗi → dừng, chặn upload PKG PS5 từ 4 byte đầu, tắt app trong ~3 s khi PS5 đang tải; 422 test pass (`tests/test_audit_fixes.py`) |
| T12b Đồng bộ thư mục Portable trước T9 | ✅ Xong (2026-12-17, Gemini 4 Carbon High) | Sửa lỗi di chuyển/sao chép thư mục portable (`D:\BAITAP\PS5` → `D:\BAITAP\Tool\PS5`) làm kẹt đường dẫn cũ trong SQLite & báo trùng giả (`Catalog.relocate`, `Ingestor.reconcile_inbox`, D21); khử flake `test_end_to_end_big_package`; build lại `PS5PKGHub.exe`; **426 test pass** |
| T13 Tối ưu tốc độ & bản v0.3.3 | ✅ Xong (2026-12-17, Gemini 4 Carbon High) | `v0.3.3` (D22): `pkg_server` `4 MB` + `buffering=0` + `timeout_keep_alive=30` + `access_log=False` (`431.2 → 886.1 MiB/s`); `POST /api/upload` `8 MB` + `buffering=0` + parse ngay sau khi đổi tên (`124.7 → 225.0 MiB/s`, bỏ chờ watcher 5–6 s); sửa link hướng dẫn trong `.github/workflows/release.yml`; build `PS5PKGHub.exe` v0.3.3 + SHA-256; **426 test pass** |
| T13b Hoàn thiện giấy phép, metadata `.exe` & BOM (`v0.3.4`) | ✅ Xong (2026-12-17, Gemini 4 Neon High) | `v0.3.4`: thêm `LICENSE` (MIT) + khai báo `license`/`license-files` trong `pyproject.toml` & link trong `README.md`; bổ sung `VSVersionInfo` tự đọc phiên bản từ `pyproject.toml` trong `packaging/ps5hub.spec`; hỗ trợ `config.toml` có UTF-8 BOM (`utf-8-sig`, Notepad/PowerShell Windows); build & kiểm chứng `VersionInfo` (`0.3.4.0` / `0.3.4`) + smoke test thư mục sạch + **427 test pass** |
| T14 Ẩn / xóa file PC / "Đã có trên PS5" | ✅ Xong (2026-12-24, Claude Opus 5.5) | "Gỡ" → **Ẩn khỏi danh sách** (nói rõ không xóa game PS5/file PC); **Xóa file trên PC** (`POST /api/packages/{id}/delete-file`, Thùng rác qua `ps5hub/trash.py`, chỉ SENT + trong inbox + PS5 không đang tải; hộp thoại chọn sẵn "Giữ lại"); nhãn **Đã có trên PS5** (`ps5hub/ps5library.py`: chỉ RETR `app.db` qua FTP passive, cache 60 s, `ps5.library_check`/`ps5.ftp_port`). Đọc thật PS5: 46 mục, đúng 7th Sector/Outlast/PS5-Xplorer. **449 test pass**; chụp UI desktop + hẹp (Edge headless); exe gốc thay bằng bản mới (bản cũ: `PS5PKGHub.v0.3.4-old.exe`). Không làm: dung lượng trống PS5 (FTP không có lệnh), gỡ game trên PS5 (DPI v2 chỉ có lệnh cài). Chưa commit |
| T14b Giữ LAN PS5 ở Private | ✅ Xong (2026-12-24, Claude Opus 5.5) | Tác vụ `PS5 PKG Hub - LAN PS5 Private` (SYSTEM, sự kiện NetworkProfile 10000 + khởi động) → `Ethernet 2` Public→Private; thử tắt/bật card: tự về Private sau 6 s, cảnh báo app hết. Chính sách Unidentified→Private không ăn ngay → đã gỡ. ⚠ Lần thử tắt/bật card làm DPI v2 trên PS5 chết (`accept 0xa3`) → **người dùng phải chạy lại Elf Arsenal/etaHEN**. Chi tiết [PS5_ENV.md](docs/PS5_ENV.md) |
| T15 Phát hành `v0.4.0` | ✅ Xong (2026-12-24, Claude Opus 5.5) | Nâng `0.3.4 → 0.4.0` (`pyproject.toml`, `__init__.py`); 449 test pass; `node --check` + `compileall` sạch; build exe (VersionInfo `0.4.0.0`, SHA-256 `F0A750FD…39`), smoke test exe: `/api/config` 0.4.0, `/api/ps5/library`, `app.js` mới; README thêm tính năng sau cài. Commit `766ee4d` → fast-forward `main` + tag `v0.4.0` đã push; GitHub Actions "Build exe" #51609690336 ✅ (test + build + Release), Release `v0.4.0` có `PS5PKGHub.exe` + `.sha256` |
| T16 Test toàn bộ + `v0.4.1` | ✅ Xong (2026-12-30, Claude Opus 5.5) | Chạy lại 449 test (pass) + đọc log/DB thật → sửa 3 lỗi: (1) **Ẩn khỏi danh sách** xóa dòng SQLite nên watcher thêm lại file còn trong inbox mỗi lần mở app (thật: `FC27Unlock.pkg` bị ẩn 4 lần), game đã cài bị ẩn quay lại "chưa cài" → cột `hidden` (schema v2, tự migrate), nút **Hiện lại N gói đã ẩn**, `POST /api/catalog/unhide-all` (D23); (2) mở app khi cổng 8800 bị chiếm (8000 trống, thật 2026-12-29) → hộp thoại chung chung sau vài giây → kiểm tra trước cả 2 cổng, báo tên chương trình + PID giữ cổng; app chỉ 1 bản (mutex), mở lần 2 đưa cửa sổ cũ lên (D24); (3) lần đầu chạy hỏi tạo **lối tắt Desktop + Start Menu** (`IShellLinkW` — `WScript.Shell` hỏng với đường dẫn tiếng Việt, test bắt được). **467 test pass**; `node --check` + `compileall` sạch; build exe VersionInfo `0.4.1.0`, SHA-256 `064E98F1…5D07`; smoke test exe (thư mục sạch): `/api/config` 0.4.1, ẩn → tắt → mở lại vẫn ẩn → hiện lại, mở lần 2 thoát mã 0 sau 2 s; mở app thật qua lối tắt Desktop: DB thật lên `user_version 2`, giữ 2 game SENT. Lối tắt đã tạo: `OneDrive\Desktop\PS5 PKG Hub.lnk` + Start Menu → `D:\BAITAP\Tool\PS5\PS5PKGHub.exe`. Tag `v0.4.1` → GitHub Actions build Release |
| T17 Dọn dự án | ✅ Xong (2026-12-30, Claude Opus 5.5) | Xóa rác local (~64 MB: `build/`, `dist/`, `PS5PKGHub.v0.3.4-old.exe`, `__pycache__`, `.pytest_cache`, `ps5hub.egg-info`, file tạm `data/tmp`); người dùng chọn xóa 3 tài liệu nội bộ `PS5_1040_PROJECT_BRIEF.md`, `PS5_AI_TASKS.md`, `docs/REVIEW.md` (còn trong git history), sửa link trỏ tới chúng; 467 test pass |

---

## T8b — Sửa theo báo cáo review T8

**Đã làm**:
- An toàn PS5: khoảng nghỉ giữa 2 lệnh tính từ lúc PS5 trả lời xong; DPI v1 có tổng thời hạn chờ;
  ping thưa hơn (UI 15 s, cache 10 s) và không ping khi đang gửi lệnh; chuẩn hóa IP/IPv6.
- Bảo mật: tên icon an toàn ở `inspect_pkg --icon-out`; upload kiểm tra chỗ trống liên tục + tính các
  upload song song, UI tải lần lượt; guard CSRF dùng `Sec-Fetch-Site`/`Referer`, chặn websocket lạ.
- Đúng đắn: enqueue/cancel không còn race, không hủy được gói FAILED; watcher không phân biệt
  hoa/thường; file thiếu dữ liệu hiện "Thiếu dữ liệu"; pkg server không chặn event loop;
  Send To dùng file tạm riêng, so trùng theo nội dung, kiểm tra chỗ trống; `run.bat` dừng khi config lỗi.
- Test: `tests/test_review_fixes.py` (43 test mới). Chạy thử đầu-cuối với DPI v1 giả lập + chụp UI.

**Còn lại**: thanh tiến trình khi Send To copy file lớn khác ổ; DPI v2 chưa có tổng thời hạn chờ
(chờ T0); các điểm CẦN XÁC MINH ở T9.

---

## T8 — Review chéo (An toàn PS5, Bảo mật, Đúng đắn, File 50 GB+)

**Đã làm** (báo cáo `docs/REVIEW.md`, đã xóa 2026-12-30 — còn trong git history) — chỉ kiểm toán, **không sửa code nguồn**:
- Đọc kiểm toán toàn bộ `ps5hub/`, `ps5hub/web/static/`, `tools/`, `run.bat`, `tests/test_safety_no_internet.py` tại commit `4e0b6d4`.
- **An toàn PS5**: không phát hiện request ra internet, không domain Sony, không bind `0.0.0.0`, không ghi/xóa trên PS5; phát hiện 3 mục trung bình (`min_gap_seconds` bị đo trước `submit_install`, `_read_reply` thiếu tổng deadline, ping TCP rỗng mỗi 5 s + chuẩn hóa IPv6).
- **Bảo mật**: 1 lỗi **nghiêm trọng** (Path Traversal ở `tools/inspect_pkg.py --icon-out` do `content_id`/`title_id` chưa sanitize); 2 mục trung bình (`POST /api/upload` bỏ qua check ổ đĩa khi chunked/song song; CSRF chưa check `Sec-Fetch-Site`). UI không có XSS (`textContent` 100%), token 192-bit an toàn.
- **Đúng đắn & 50 GB+**: `parse_range` không off-by-one, không chỗ nào đọc cả file 50 GB+ vào RAM; phát hiện 5 mục trung bình (`send_to_ps5.py` xóa `.part` đang ghi / so trùng bằng `st_size` / thiếu check chỗ trống ổ đĩa; race `enqueue`↔`cancel` & `cancel` reset `FAILED`; `InboxWatcher` phân biệt hoa/thường trên Windows; `PkgIncompleteError` kẹt ở `NEW`; `serve_pkg` gọi SQLite đồng bộ trên event loop) và 7 mục nhỏ.

---

## T6 — Web UI

Code được viết trong một phiên bị dừng giữa chừng; phiên sau review, chạy thật và commit.

**Có gì** (`ps5hub/web/static/`: `index.html`, `style.css`, `app.js` — HTML/CSS/JS thuần, không CDN)
- Thanh trên: PS5 online/offline (poll `/api/ps5/status`), chế độ DPI, trạng thái hàng đợi, nút An toàn.
- Danh mục: thẻ theo game (icon, CUSA, số gói, dung lượng), gói xếp Base → Update → DLC, nút Cài / Đọc lại /
  Gỡ từng gói, "Cài tất cả (đúng thứ tự)"; cảnh báo thiếu Base; mục riêng cho gói lỗi/trùng kèm lý do;
  tìm kiếm + lọc trạng thái.
- Kéo-thả / chọn file → upload body thô qua XHR có thanh tiến trình; kéo thả được ở bất kỳ đâu.
- Tab Hàng đợi (tạm dừng/tiếp tục/hủy) và Nhật ký.
- Safety Checklist 5 mục bắt buộc tick mỗi phiên (sessionStorage), mở lại từ nút An toàn.
- 409 `missing_base` → hộp thoại xác nhận rồi gửi lại với `confirm_missing_base: true`.
- Không dùng `innerHTML` với dữ liệu từ pkg (chỉ `textContent`/tạo node) → chống XSS.

**Kiểm tra**: 5 test (`tests/test_web_ui.py`); `node --check app.js` OK; chạy app thật với dữ liệu mẫu
(tên game chứa `<img onerror>`, base + update, game chỉ có DLC, file hỏng) và chụp màn hình bằng Edge
headless ở 1440px và 520px: XSS hiện thành chữ, thứ tự đúng, cảnh báo thiếu Base, gói lỗi có lý do,
bố cục mobile không tràn (đã đo `scrollWidth == clientWidth`).

**Ghi chú**: phiên T6 bị dừng để lại 1 tiến trình thử nghiệm chiếm cổng 18000/19090 (PS5 giả trong thư
mục tạm `ps5hub_t6_qa_*`) — đã tắt.

**Bổ sung sau QA trình duyệt (Gemini)**
- Chống dựng lại DOM khi poll `/api/games`, `/api/queue`, `/api/logs` không đổi (`lastRenderKeys`), giữ
  nguyên focus bàn phím và tránh ngắt thao tác click.
- Tab Nhật ký: kết quả `sent`/`queued`/`resumed` dùng badge xanh (`ok`), mở rộng ô tìm kiếm log tránh cắt chữ.
- Mobile (`≤ 480px`): giữ nhãn 3 tab trên 1 dòng; ẩn nút "Cài tất cả (đúng thứ tự)" trên thẻ chỉ có 1 gói.

---

## T7 — Send To + run.bat

**Đã làm**
- `tools/send_to_ps5.py`: đưa 1 hay nhiều `.pkg` vào inbox — cùng ổ → hard link, khác ổ → copy;
  ghi `.part` rồi đổi tên; không ghi đè (trùng tên khác nội dung → `game (2).pkg`); đã có → bỏ qua;
  chạy bằng pythonw, báo kết quả bằng hộp thoại; báo nếu tool chưa chạy (file vẫn được xử lý khi mở).
- `tools/install_sendto.ps1` / `uninstall_sendto.ps1`: tạo/gỡ "PS5 PKG Hub" trong `shell:sendto`.
- `run.bat`: kiểm tra `.venv` + `config.toml`, khởi động tool, tự mở trình duyệt đúng cổng.

**Test**: 10 test mới (`test_send_to.py`). Đã chạy thật install → kiểm tra shortcut trỏ đúng
`pythonw.exe` + script → uninstall.


---

## T4 — Adapter DPI + hàng đợi cài

**Bối cảnh**: chưa có `docs/PS5_ENV.md` (T0) → endpoint gửi URL của DPI v2 chưa biết. Không đoán:
v2 được làm **cấu hình được**, v1 làm đầy đủ theo giao thức đã biết.

**Đã làm**
- `dpi/v1.py`: TCP JSON `{"type":"direct","url":...}`, đọc phản hồi chịu được trả về từng mảnh / có
  xuống dòng / `res` là số hoặc chuỗi.
- `dpi/v2.py`: HTTP theo `ps5.dpi_v2_submit_{path,method,body,content_type}` trong config.toml; `{url}`
  escape đúng kiểu (JSON / form / query). Chưa cấu hình → không tạo hàng đợi, API cài trả 503 kèm hướng dẫn.
- Ping cả 2 bản = TCP connect (không gửi lệnh, không giả định `/ping`).
- `DpiUnavailable.sent`: chỉ tự thử lại (tối đa 1 lần) khi lệnh **chắc chắn chưa tới PS5**.
- `install_queue/core.py`: 1 worker; thứ tự base → update → dlc trong cùng game; khoảng nghỉ giữa
  2 lệnh; PS5 offline → giữ gói, tạm dừng; mất kết nối khi gửi → FAILED + tạm dừng **trước khi** lấy gói
  kế tiếp; mở lại app → SENDING thành FAILED, QUEUED nạp lại nhưng **tạm dừng** chờ người dùng.
- `tools/send_test.py`: mặc định chỉ ping; `--url ...` in lệnh sẽ gửi; `--url ... --yes` mới gửi thật;
  chỉ nhận URL `http://` tới IP LAN.
- `services.py`: luôn tạo DPI client (để ping); chỉ tạo hàng đợi khi gửi được lệnh. `/api/ps5/status`
  thêm `install_available` + `install_unavailable_reason`.

**Lỗi tìm thấy khi viết test & đã sửa**
- Gói `enqueue` trước `start()` bị bước khôi phục nạp **lần 2** (trùng trong hàng đợi).
- Race: gói FAILED được ghi trước khi hàng đợi tạm dừng → worker có thể kịp lấy gói kế tiếp và gửi tiếp
  khi PS5 đang mất kết nối. Giờ tạm dừng **trước**.

**Test**: 294 pass (51 test mới: `test_dpi.py` với server TCP/HTTP giả, `test_install_queue.py`);
chạy lặp 5 lần không chập chờn.

**Chạy thử đầu-cuối** với PS5 giả (DPI v1 nhận lệnh rồi tải thật qua Range): `send_test.py` báo đúng
khi PS5 tắt; bấm cài cả game → base gửi trước update, cách ≥ 1 s; file PS5 giả tải về trùng SHA-256
với file gốc; trạng thái SENT, log `{"res":"0"}`.

**CẦN LÀM VỚI PS5 THẬT (T0 → T9)**
1. DPI v2: mở `http://<IP_PS5>:12800`, F12 → Network, cài thử 1 gói từ URL, chép method/path/body/
   Content-Type vào `[ps5] dpi_v2_submit_*` trong config.toml. Hoặc dùng `dpi_mode = "v1"` nếu cổng 9090 mở.
2. `tools\send_test.py` → ping OK; `--url <url LAN> --yes` → PS5 hiện tải trên thanh Downloads.
3. Kiểm tra: DPI có cần URL đuôi `.pkg` không (nếu có: thêm tên file vào URL — `build_download_url(..., filename=)`).

---

## T5 — Catalog + watcher + API

**Đã làm**
- `catalog/store.py`: SQLite (WAL), đổi trạng thái nguyên tử bằng `BEGIN IMMEDIATE`, phát hiện file
  bị thay (size/mtime) → NEW + token mới, phát hiện trùng, icon cache theo id, log cài đặt.
- `watcher/inbox.py`: polling; file sẵn sàng khi ổn định `stable_seconds` **và** không tiến trình nào
  còn mở (`CreateFileW` share=0); báo cả file bị xóa.
- `ingest.py`: file sẵn sàng → parse → PARSED / NEW (đang chép) / INVALID (hỏng, trùng);
  `auto_install` (mặc định tắt) đẩy vào hàng đợi; file bị xóa → xóa khỏi danh mục hoặc giữ lịch sử.
- `services.py`: gom mọi thành phần; **chưa có T4 thì app vẫn chạy**, API cài trả 503 kèm lý do.
  Pkg server chỉ phục vụ gói hợp lệ (không bao giờ NEW/INVALID).
- `api/routes.py`: 14 endpoint (bảng đầy đủ: ARCHITECTURE §5.8). Upload body thô, ghi `.part` rồi
  đổi tên, kiểm tra tên file (chặn `..`, ký tự cấm Windows, `CON`…), chỗ trống ổ đĩa, không ghi đè.
- `main.py`: nối services vào cả 2 server, lifespan start/stop; guard Host/Origin chuyển sang ASGI thuần.
- `install_queue/core.py`: thêm ngoại lệ `MissingBase` (API trả 409 `missing_base`); `models.py`:
  thêm SENT/INSTALLED_VERIFIED → NEW (file bị thay), `SERVABLE_STATUSES`, `BUSY_STATUSES`,
  trường `Package.file_mtime_ns`.

**Test**: 242 pass (84 test mới: catalog, watcher, ingest, api).

**Chạy thử đầu-cuối** (app thật, cổng 18000/18800): chép `Base Game.pkg` vào inbox + upload
`update.pkg` qua API + 1 file rác → `/api/games` nhóm đúng CUSA, Base trước Update, file rác INVALID
kèm lý do; icon 200; cài → 503 "đang chờ T4"; PS5 tải qua pkg server trùng byte; token của gói
INVALID → 404; xóa file rác → biến khỏi danh mục; log đầy đủ.

**Lưu ý cho T4**
- `InstallQueue.enqueue` phải raise `MissingBase` / `InvalidTransition` / `PackageNotFound` (API đã
  map sẵn). Dùng `Catalog.set_status` cho mọi thay đổi trạng thái, `catalog.has_base(title_id)`,
  `catalog.list_title(title_id)` (đã xếp đúng thứ tự cài).
- Khi `create_dpi_client` không còn raise `NotImplementedError`, `build_services` tự bật hàng đợi.
- Hàng đợi nằm trong RAM: khi app khởi động lại, `start()` phải khôi phục từ catalog — gói `SENDING`
  (app tắt giữa chừng) → FAILED; gói `QUEUED` → nạp lại vào hàng đợi (hoặc về PARSED), không bỏ quên.

**Chưa làm (để sau)**: tùy chọn chuyển file đã cài sang `inbox/Installed/`; SHA-256 tự động
(có `set_sha256` nhưng chưa ai gọi — file lớn tính rất lâu).

---

## T3 — Pkg server hỗ trợ Range

**Đã làm** (`ps5hub/server/pkg_server.py`)
- `GET/HEAD /pkg/{token}` và `/pkg/{token}/{tên-tùy-ý}` (tên chỉ để URL kết thúc bằng `.pkg`, server
  bỏ qua — **CẦN XÁC MINH** DPI có cần URL đuôi `.pkg` không; `build_download_url(..., filename=)` hỗ trợ cả 2).
- Range 1 đoạn: `a-b`, `a-`, `-n` → 206 + `Content-Range`; ngoài file → 416 `bytes */size`; header sai
  cú pháp / nhiều đoạn / đơn vị khác → bỏ qua, trả 200 cả file (đúng RFC 9110). `If-Range` + `ETag`
  (size+mtime): file đổi giữa 2 lần tải tiếp → trả lại cả file thay vì ghép sai dữ liệu.
- Stream khối 1 MB. Response riêng `_FileStreamResponse` **luôn đóng file** khi client ngắt giữa chừng
  (Starlette mặc định không đóng → giữ handle, Windows không xóa/di chuyển được file).
- Whitelist IP bằng middleware ASGI thuần: `config.pkg_server.is_allowed`, chuẩn hóa IPv4-mapped IPv6
  (`::ffff:192.168.1.50`). IP lạ → 403 cho **mọi** đường dẫn + log cảnh báo.
- Token phải khớp `[A-Za-z0-9_-]{16,128}` mới được đưa vào resolver; resolver trả file không phải `.pkg`,
  thư mục, hoặc file đã bị xóa → 404. Chỉ GET/HEAD (POST/DELETE → 405).
- Log mỗi request: IP, range, byte thực gửi, hoàn tất hay ngắt giữa chừng.

**Test**: 158 pass (58 test mới trong `test_pkg_server.py`).

**Kiểm tra thật** (uvicorn + curl, file 50 MB): `curl -r 0-99` = 100 byte; HEAD đúng
`Content-Length`; tải cả file trùng SHA-256; tải tiếp (`-r 0-19999999` rồi `-C 20000000`) ghép đúng
byte-for-byte; ngắt giữa chừng → log "đã gửi 2,097,152/50,000,000 byte (ngắt giữa chừng)".

**Lưu ý cho T5**: thay `resolve_token=lambda token: None` trong `main.serve` bằng
`lambda t: (p := catalog.get_by_token(t)) and p.path`; token tạo bằng `secrets.token_urlsafe(24)`
(32 ký tự, khớp regex).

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
