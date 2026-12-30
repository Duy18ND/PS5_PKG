/* PS5 PKG Hub — Frontend Application (T6)
 * Pure ES6+ JS, zero external dependencies, zero CDN.
 * Security rule: NEVER use innerHTML with untrusted data (PARAM.SFO / file names / logs).
 * All DOM text is rendered strictly via textContent.
 */

(function () {
  "use strict";

  const SAFETY_STORAGE_KEY = "ps5hub_safety_checked_v1";
  const STATUS_POLL_MS = 15000; // each status poll may open an empty TCP connection to DPI on the PS5
  const DATA_POLL_MS = 4000;
  const FAST_POLL_MS = 2000;
  // Installed-games list read from the PS5 over FTP (server caches it 60 s); rare on purpose.
  const LIBRARY_POLL_MS = 60000;
  const LIBRARY_AFTER_INSTALL_MS = 8000; // the PS5 writes its library a few seconds after an install
  const SAFE_ICON_RE = /^\/icons\/\d+\.png$/;

  const KIND_LABELS = {
    base: "Base",
    update: "Update",
    dlc: "DLC",
    unknown: "Khác",
  };

  const STATUS_META = {
    new: { label: "Đang đọc…", cls: "badge--neutral" },
    parsed: { label: "Sẵn sàng", cls: "badge--ok" },
    invalid: { label: "Không hợp lệ", cls: "badge--danger" },
    queued: { label: "Trong hàng đợi", cls: "badge--warn" },
    sending: { label: "Đang gửi…", cls: "badge--info" },
    sent: { label: "Đã gửi DPI", cls: "badge--ok" },
    failed: { label: "Lỗi gửi", cls: "badge--danger" },
    installed_verified: { label: "Đã xác minh", cls: "badge--ok" },
  };

  const state = {
    activeTab: "games",
    config: null,
    ps5Status: null,
    library: null,
    lastQueueBusy: false,
    games: { titles: [], others: [] },
    gamesLoaded: false,
    gamesError: null,
    queue: null,
    logs: [],
    logsLoaded: false,
    logsError: null,
    searchQuery: "",
    statusFilter: "all",
    logSearch: "",
    logResultFilter: "all",
    uploads: [],
    busyPackages: new Set(),
    busyTitles: new Set(),
    lastRenderKeys: {
      games: null,
      queue: null,
      logs: null,
    },
    safetyAcknowledged: false,
    safetyForced: false,
    safetyRechecking: false,
    safetyRecheckTimer: null,
    pollTimers: {
      status: null,
      data: null,
      library: null,
    },
    inFlight: {
      status: false,
      games: false,
      queue: false,
      logs: false,
      library: false,
    },
  };

  // ---------------------------------------------------------------- DOM helpers

  function $(id) {
    return document.getElementById(id);
  }

  function el(tag, options, children) {
    const node = document.createElement(tag);
    if (options) {
      if (options.className) node.className = options.className;
      if (options.text !== undefined && options.text !== null) {
        node.textContent = String(options.text);
      }
      if (options.title) node.title = String(options.title);
      if (options.type) node.type = options.type;
      if (options.disabled) node.disabled = true;
      if (options.attrs) {
        for (const [k, v] of Object.entries(options.attrs)) {
          if (v !== undefined && v !== null) node.setAttribute(k, String(v));
        }
      }
      if (options.onClick) {
        node.addEventListener("click", options.onClick);
      }
    }
    if (children) {
      for (const child of children) {
        if (child !== null && child !== undefined) {
          node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
        }
      }
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function createSvgIcon(kind) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", kind === "disc" ? "icon icon--lg" : "icon");

    function add(tag, attrs) {
      const part = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) {
        part.setAttribute(k, v);
      }
      svg.appendChild(part);
    }

    if (kind === "disc") {
      add("circle", { cx: "12", cy: "12", r: "9" });
      add("circle", { cx: "12", cy: "12", r: "2.5" });
    } else if (kind === "warn") {
      add("path", { d: "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" });
      add("line", { x1: "12", y1: "9", x2: "12", y2: "13" });
      add("line", { x1: "12", y1: "17", x2: "12.01", y2: "17" });
    }
    return svg;
  }

  // ---------------------------------------------------------------- Formatters

  function formatBytes(bytes) {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "--";
    if (bytes < 1024) return bytes + " B";
    const units = ["KB", "MB", "GB", "TB"];
    let val = bytes / 1024;
    let idx = 0;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return val.toFixed(val >= 100 ? 0 : val >= 10 ? 1 : 2) + " " + units[idx];
  }

  function formatTime(iso) {
    if (!iso) return "--";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("vi-VN", {
      hour12: false,
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function safeIconUrl(url) {
    return typeof url === "string" && SAFE_ICON_RE.test(url) ? url : null;
  }

  // ---------------------------------------------------------------- Toast & Confirm Modal

  function showToast(message, variant) {
    const container = $("toast-container");
    const cls = variant ? "toast toast--" + variant : "toast";
    const toast = el("div", { className: cls }, [
      el("span", { text: message }),
      el("button", {
        className: "toast__close",
        type: "button",
        text: "×",
        attrs: { "aria-label": "Đóng thông báo" },
        onClick: function () {
          toast.remove();
        },
      }),
    ]);
    container.appendChild(toast);
    window.setTimeout(function () {
      toast.remove();
    }, 5000);
  }

  let confirmResolver = null;

  function openConfirmDialog(opts) {
    return new Promise(function (resolve) {
      confirmResolver = resolve;
      $("confirm-modal-title").textContent = opts.title || "Xác nhận";
      $("confirm-modal-message").textContent = opts.message || "";
      const detailNode = $("confirm-modal-detail");
      if (opts.detail) {
        detailNode.textContent = opts.detail;
        detailNode.hidden = false;
      } else {
        detailNode.textContent = "";
        detailNode.hidden = true;
      }
      const okBtn = $("btn-confirm-ok");
      okBtn.textContent = opts.okLabel || "Xác nhận";
      okBtn.className = opts.danger ? "btn btn--danger-ghost" : "btn btn--primary";
      $("btn-confirm-cancel").textContent = opts.cancelLabel || "Hủy";
      $("confirm-modal").hidden = false;
      document.body.classList.add("modal-open");
      // Destructive dialogs start on "Giữ lại": a stray Enter must never delete anything.
      (opts.danger ? $("btn-confirm-cancel") : okBtn).focus();
    });
  }

  function closeConfirmDialog(result) {
    $("confirm-modal").hidden = true;
    if ($("safety-modal").hidden) {
      document.body.classList.remove("modal-open");
    }
    if (confirmResolver) {
      const fn = confirmResolver;
      confirmResolver = null;
      fn(Boolean(result));
    }
  }

  // ---------------------------------------------------------------- API client

  async function apiFetch(path, options) {
    const controller = new AbortController();
    const timeoutId = window.setTimeout(function () {
      controller.abort();
    }, 15000);

    const fetchOpts = Object.assign({ signal: controller.signal }, options || {});
    if (fetchOpts.body && typeof fetchOpts.body === "object" && !(fetchOpts.body instanceof Blob)) {
      fetchOpts.headers = Object.assign({ "Content-Type": "application/json" }, fetchOpts.headers || {});
      fetchOpts.body = JSON.stringify(fetchOpts.body);
    }

    try {
      const resp = await fetch(path, fetchOpts);
      let data = null;
      const ctype = resp.headers.get("content-type") || "";
      if (ctype.includes("application/json")) {
        data = await resp.json();
      } else {
        const txt = await resp.text();
        data = txt ? { detail: txt } : null;
      }
      if (!resp.ok) {
        const err = new Error((data && data.detail) || "Lỗi HTTP " + resp.status);
        err.status = resp.status;
        err.code = data && data.code ? data.code : null;
        err.payload = data;
        throw err;
      }
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error("Quá thời gian phản hồi từ server cục bộ");
      }
      throw err;
    } finally {
      window.clearTimeout(timeoutId);
    }
  }

  // ---------------------------------------------------------------- Safety Checklist Modal

  // Items 1-4 (.safety-check) can only be confirmed by the user: the tool cannot read those PS5
  // settings. Item 5 ("exploit + DPI running") is NOT a user checkbox: it mirrors the live DPI ping
  // from /api/ps5/status. The server also re-checks DPI before every install command, so continuing
  // while the PS5 is offline only lets the user manage files — nothing is sent to the PS5.
  const SAFETY_RECHECK_MS = 5000; // while the modal waits for DPI (server caches pings ≥ 3-10 s anyway)

  function safetyManualChecks() {
    return Array.from(document.querySelectorAll(".safety-check"));
  }

  function safetyDpiState() {
    const st = state.ps5Status;
    if (state.safetyRechecking || !st) return "checking";
    if (st.online === true) return "ok";
    if (st.online === false) return "offline";
    return "unconfigured";
  }

  function renderSafetyDpi() {
    const item = $("safety-dpi-item");
    if (!item) return;
    const st = state.ps5Status || {};
    const ip = st.ps5_ip || (state.config && state.config.ps5_ip) || "PS5";
    const mode = (st.dpi_mode || "").toUpperCase();
    const dpiState = safetyDpiState();
    let text;
    if (dpiState === "ok") {
      text = "Đã kiểm tra: DPI " + mode + " trên " + ip + " đang trả lời.";
    } else if (dpiState === "offline") {
      text =
        "Không kết nối được DPI tại " + ip + ". Trên PS5: chạy exploit → nạp etaHEN → bật Direct PKG Installer" +
        " (v1 cổng 9090 / v2 cổng 12800), rồi bấm Kiểm tra lại.";
    } else if (dpiState === "unconfigured") {
      text = "Chưa cấu hình DPI trong config.toml — chưa cài được game.";
    } else {
      text = "Đang hỏi DPI trên PS5…";
    }
    item.dataset.state = dpiState === "unconfigured" ? "offline" : dpiState;
    $("safety-dpi-check").checked = dpiState === "ok";
    $("safety-dpi-hint").textContent = text;
    const recheck = $("btn-safety-recheck");
    recheck.hidden = dpiState === "ok" || dpiState === "unconfigured";
    recheck.disabled = dpiState === "checking";
    renderSafetyFooter();
  }

  function renderSafetyFooter() {
    const checks = safetyManualChecks();
    const checkedCount = checks.filter(function (c) {
      return c.checked;
    }).length;
    const total = checks.length;
    const manualOk = checkedCount === total;
    const dpiOk = safetyDpiState() === "ok";
    $("safety-progress").textContent =
      "Đã xác nhận " + checkedCount + "/" + total + " · PS5 " + (dpiOk ? "sẵn sàng" : "chưa sẵn sàng");
    const confirmBtn = $("btn-safety-confirm");
    confirmBtn.disabled = !manualOk;
    if (!manualOk) {
      confirmBtn.textContent = "Xác nhận đủ " + total + " mục để tiếp tục";
    } else if (dpiOk) {
      confirmBtn.textContent = "Tôi đã kiểm tra đủ — Tiếp tục";
    } else {
      confirmBtn.textContent = "Tiếp tục (PS5 chưa sẵn sàng — chưa cài được)";
    }
  }

  function updateSafetyRecheckTimer() {
    const waiting = !$("safety-modal").hidden && safetyDpiState() === "offline";
    if (waiting && !state.safetyRecheckTimer) {
      state.safetyRecheckTimer = window.setInterval(function () {
        fetchPs5Status();
      }, SAFETY_RECHECK_MS);
    } else if (!waiting && state.safetyRecheckTimer) {
      window.clearInterval(state.safetyRecheckTimer);
      state.safetyRecheckTimer = null;
    }
  }

  function initSafetyModal() {
    try {
      state.safetyAcknowledged = window.sessionStorage.getItem(SAFETY_STORAGE_KEY) === "1";
    } catch (_) {
      state.safetyAcknowledged = false;
    }

    const checks = safetyManualChecks();
    const confirmBtn = $("btn-safety-confirm");
    const closeBtn = $("btn-safety-close");

    checks.forEach(function (chk) {
      chk.addEventListener("change", renderSafetyFooter);
    });

    $("btn-safety-recheck").addEventListener("click", async function () {
      state.safetyRechecking = true;
      renderSafetyDpi();
      try {
        await fetchPs5Status({ refresh: true });
      } finally {
        state.safetyRechecking = false;
        renderSafetyDpi();
        updateSafetyRecheckTimer();
      }
    });

    confirmBtn.addEventListener("click", function () {
      const allChecked = checks.every(function (c) {
        return c.checked;
      });
      if (!allChecked) return;
      state.safetyAcknowledged = true;
      state.safetyForced = false;
      try {
        window.sessionStorage.setItem(SAFETY_STORAGE_KEY, "1");
      } catch (_) {
        // ignore storage restrictions
      }
      closeSafetyModal();
    });

    closeBtn.addEventListener("click", function () {
      if (!state.safetyForced) {
        closeSafetyModal();
      }
    });

    $("btn-open-safety").addEventListener("click", function () {
      openSafetyModal(!state.safetyAcknowledged);
    });

    $("safety-modal").addEventListener("click", function (ev) {
      if (ev.target === $("safety-modal") && !state.safetyForced) {
        closeSafetyModal();
      }
    });

    renderSafetyDpi();
    if (!state.safetyAcknowledged) {
      openSafetyModal(true);
    }
  }

  function openSafetyModal(forced) {
    state.safetyForced = Boolean(forced);
    if (state.safetyAcknowledged && !forced) {
      safetyManualChecks().forEach(function (c) {
        c.checked = true;
      });
    }
    renderSafetyDpi();
    $("btn-safety-close").hidden = state.safetyForced;
    $("safety-modal").hidden = false;
    document.body.classList.add("modal-open");
    updateSafetyRecheckTimer();
  }

  function closeSafetyModal() {
    $("safety-modal").hidden = true;
    if ($("confirm-modal").hidden) {
      document.body.classList.remove("modal-open");
    }
    updateSafetyRecheckTimer();
  }

  // ---------------------------------------------------------------- Rendering: Topbar & Banners

  function renderTopbar() {
    const cfg = state.config;
    const st = state.ps5Status;
    const q = state.queue;

    if (cfg && cfg.version) {
      $("app-version").textContent = "v" + cfg.version;
    }
    if (cfg && cfg.inbox_dir) {
      const hint = $("inbox-hint");
      hint.textContent = "Inbox: " + cfg.inbox_dir;
      hint.title = cfg.inbox_dir;
      $("empty-inbox-help").textContent =
        "Kéo thả file .pkg PS4 vào khung tải lên ở trên hoặc chép trực tiếp vào thư mục: " + cfg.inbox_dir;
    }

    // PS5 status pill
    const ps5Pill = $("ps5-status-pill");
    const ps5Text = $("ps5-status-text");
    const ps5Ip = $("ps5-ip-text");

    if (!st) {
      ps5Pill.className = "pill pill--neutral";
      ps5Text.textContent = "Đang kiểm tra PS5…";
      ps5Ip.textContent = "";
    } else {
      ps5Ip.textContent = st.ps5_ip || "";
      ps5Pill.title = st.message || "";
      if (st.online === true) {
        ps5Pill.className = "pill pill--ok";
        ps5Text.textContent = "PS5 Online";
      } else if (st.online === false) {
        ps5Pill.className = "pill pill--danger";
        ps5Text.textContent = "PS5 Offline";
      } else {
        ps5Pill.className = "pill pill--warn";
        ps5Text.textContent = "Chưa có DPI";
      }
    }

    // DPI mode pill
    const dpiPill = $("dpi-mode-pill");
    const dpiText = $("dpi-mode-text");
    const dpiMode = (st && st.dpi_mode) || (cfg && cfg.dpi_mode) || "--";
    const installAvailable =
      st && typeof st.install_available === "boolean"
        ? st.install_available
        : cfg && typeof cfg.install_available === "boolean"
          ? cfg.install_available
          : true;

    dpiText.textContent = dpiMode.toUpperCase();
    if (!installAvailable) {
      dpiPill.className = "pill pill--warn";
      dpiPill.title = (st && st.install_unavailable_reason) || "Chưa cấu hình gửi lệnh DPI";
    } else {
      dpiPill.className = "pill pill--neutral";
      dpiPill.title = "Chế độ etaHEN DPI " + dpiMode;
    }

    // Queue status pill
    const qPill = $("queue-status-pill");
    const qText = $("queue-status-text");
    if (!q) {
      qPill.className = "pill pill--neutral pill--button";
      qText.textContent = "Hàng đợi: --";
    } else if (!q.available) {
      qPill.className = "pill pill--warn pill--button";
      qText.textContent = "Hàng đợi: Chưa bật";
    } else if (q.paused) {
      const pendingN = (q.pending ? q.pending.length : 0) + (q.current ? 1 : 0);
      qPill.className = "pill pill--warn pill--button";
      qText.textContent = pendingN > 0 ? "Hàng đợi: Tạm dừng (" + pendingN + ")" : "Hàng đợi: Tạm dừng";
    } else if (q.current) {
      qPill.className = "pill pill--info pill--button";
      const dlPct = downloadPercent(q.current);
      qText.textContent =
        (dlPct === null ? "Đang gửi" : "PS5 tải " + dlPct.toFixed(0) + "%") +
        " (1/" + (1 + (q.pending ? q.pending.length : 0)) + ")";
    } else if (q.pending && q.pending.length > 0) {
      qPill.className = "pill pill--ok pill--button";
      qText.textContent = "Hàng đợi: Chờ (" + q.pending.length + ")";
    } else {
      qPill.className = "pill pill--ok pill--button";
      qText.textContent = "Hàng đợi: Sẵn sàng";
    }

    renderBanners();
  }

  function renderBanners() {
    const host = $("system-banners");
    clearNode(host);

    const st = state.ps5Status;
    const q = state.queue;

    if (st && st.install_available === false) {
      host.appendChild(
        el("div", { className: "callout callout--warn" }, [
          el("div", { className: "callout__text" }, [
            el("span", { className: "callout__title", text: "Chưa thể gửi lệnh cài sang PS5" }),
            el("span", {
              className: "callout__desc",
              text:
                st.install_unavailable_reason ||
                "Hãy cấu hình endpoint DPI v2 trong config.toml hoặc chuyển sang dpi_mode = \"v1\".",
            }),
          ]),
        ])
      );
    }

    const netWarnings = st && Array.isArray(st.network_warnings) ? st.network_warnings : [];
    if (netWarnings.length > 0) {
      host.appendChild(
        el("div", { className: "callout callout--danger" }, [
          el("div", { className: "callout__text" }, [
            el("span", { className: "callout__title", text: "PS5 có thể không tải được file từ PC" }),
          ].concat(
            netWarnings.map(function (w) {
              return el("span", { className: "callout__desc", text: w });
            })
          )),
        ])
      );
    }

    if (q && q.available && q.paused) {
      const pendingTotal = (q.pending ? q.pending.length : 0) + (q.current ? 1 : 0);
      host.appendChild(
        el("div", { className: "callout callout--warn" }, [
          el("div", { className: "callout__text" }, [
            el("span", {
              className: "callout__title",
              text:
                pendingTotal > 0
                  ? "Hàng đợi đang tạm dừng (" + pendingTotal + " gói đang chờ)"
                  : "Hàng đợi đang tạm dừng",
            }),
            el("span", {
              className: "callout__desc",
              text: q.pause_reason || "Bấm Tiếp tục khi PS5 đã sẵn sàng.",
            }),
          ]),
          el("button", {
            className: "btn btn--warn btn--sm",
            type: "button",
            text: "Tiếp tục hàng đợi",
            onClick: handleResumeQueue,
          }),
        ])
      );
    }
  }

  // ---------------------------------------------------------------- Rendering: Games Catalog

  function canInstallStatus(status) {
    return status === "parsed" || status === "failed" || status === "sent" || status === "installed_verified";
  }

  function isInstallAvailable() {
    if (state.ps5Status && typeof state.ps5Status.install_available === "boolean") {
      return state.ps5Status.install_available;
    }
    if (state.config && typeof state.config.install_available === "boolean") {
      return state.config.install_available;
    }
    return true;
  }

  function matchesFilter(pkgList, groupMeta) {
    const q = state.searchQuery.trim().toLowerCase();
    if (q) {
      const hay = [
        groupMeta ? groupMeta.title : "",
        groupMeta ? groupMeta.title_id : "",
      ]
        .concat(
          pkgList.map(function (p) {
            return [p.title, p.title_id, p.content_id, p.file_name, p.error].filter(Boolean).join(" ");
          })
        )
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }

    if (state.statusFilter === "ready") {
      return pkgList.some(function (p) {
        return p.status === "parsed";
      });
    }
    if (state.statusFilter === "sent") {
      return pkgList.some(function (p) {
        return p.status === "sent" || p.status === "installed_verified";
      });
    }
    if (state.statusFilter === "attention") {
      const missingBase = groupMeta && groupMeta.has_base === false;
      return (
        missingBase ||
        pkgList.some(function (p) {
          return p.status === "failed" || p.status === "invalid" || !p.file_exists || Boolean(p.error);
        })
      );
    }
    return true;
  }

  function buildCoverNode(iconUrl, titleText) {
    const wrap = el("div", { className: "game-cover" });
    const safeUrl = safeIconUrl(iconUrl);
    if (safeUrl) {
      const img = el("img", {
        attrs: {
          src: safeUrl,
          alt: titleText ? "Biểu tượng " + titleText : "Biểu tượng game",
          loading: "lazy",
        },
      });
      img.addEventListener("error", function () {
        clearNode(wrap);
        wrap.appendChild(createSvgIcon("disc"));
      });
      wrap.appendChild(img);
    } else {
      wrap.appendChild(createSvgIcon("disc"));
    }
    return wrap;
  }

  // % of the package being sent that the PS5 has downloaded (null if it is not the one, or not started).
  function downloadPercent(pkg) {
    const q = state.queue;
    if (!pkg || !q || !q.current || q.current.id !== pkg.id || !q.download) return null;
    return Math.max(0, Math.min(100, Number(q.download.percent) || 0));
  }

  function sendingStatusMeta(pkg) {
    if (pkg.status !== "sending") return null;
    const pct = downloadPercent(pkg);
    return pct === null ? null : { label: "PS5 tải " + pct.toFixed(0) + "%", cls: "badge--info" };
  }

  // true / false = on the PS5 or not (from its library); null = unknown (FTP off, never read).
  function libraryHas(titleId) {
    const lib = state.library;
    if (!lib || !lib.titles || !titleId) return null;
    if (!lib.available && !lib.checked_at) return null;
    return Object.prototype.hasOwnProperty.call(lib.titles, String(titleId).toUpperCase());
  }

  function libraryBadge(titleId) {
    const has = libraryHas(titleId);
    if (has === null) return null;
    const lib = state.library;
    const when = lib.checked_at ? " (đọc lúc " + formatTime(lib.checked_at) + ")" : "";
    const stale = lib.available ? "" : " — danh sách cũ, hiện không đọc được PS5";
    return el("span", {
      className: has ? "badge badge--ok" : "badge badge--neutral",
      text: has ? "Đã có trên PS5" : "Chưa có trên PS5",
      title: (has ? "Game này đang được cài trên PS5" : "Không thấy game này trong thư viện PS5") + when + stale,
    });
  }

  function libraryStatsText() {
    const lib = state.library;
    if (!lib) return "";
    if (lib.available) return " · PS5: " + (lib.ps4_count || 0) + " game PS4 đã cài";
    return lib.checked_at ? " · PS5: danh sách cũ" : "";
  }

  function buildPackageRow(pkg, opts) {
    const isDuplicate =
      pkg.status === "invalid" && typeof pkg.error === "string" && pkg.error.toLowerCase().includes("trùng");
    // NEW + error = the watcher already saw a stable, closed file that is still shorter than its header
    // says (copy/download cut short) — not "still reading".
    const isIncomplete = pkg.status === "new" && Boolean(pkg.error);
    const statusInfo = isDuplicate
      ? { label: "Gói trùng", cls: "badge--warn" }
      : isIncomplete
        ? { label: "Thiếu dữ liệu", cls: "badge--warn" }
        : sendingStatusMeta(pkg) || STATUS_META[pkg.status] || { label: pkg.status || "?", cls: "badge--neutral" };
    const kindLabel = KIND_LABELS[pkg.pkg_kind] || KIND_LABELS.unknown;
    const kindCls =
      pkg.pkg_kind === "base"
        ? "badge--kind-base"
        : pkg.pkg_kind === "update"
          ? "badge--kind-update"
          : pkg.pkg_kind === "dlc"
            ? "badge--kind-dlc"
            : "badge--neutral";

    const infoNodes = [
      el("span", { className: "badge " + kindCls, text: kindLabel }),
      el("span", { className: "badge " + statusInfo.cls, text: statusInfo.label }),
    ];

    if (pkg.app_ver || pkg.version) {
      infoNodes.push(
        el("span", {
          className: "mono",
          text: "v" + (pkg.app_ver || pkg.version),
          title: pkg.version && pkg.app_ver && pkg.version !== pkg.app_ver
            ? "APP_VER " + pkg.app_ver + " / VERSION " + pkg.version
            : "Phiên bản gói",
        })
      );
    }

    infoNodes.push(el("span", { className: "mono", text: formatBytes(pkg.file_size) }));

    if (!pkg.file_exists) {
      infoNodes.push(el("span", { className: "badge badge--danger", text: "Thiếu file trên ổ" }));
    }

    const busy = state.busyPackages.has(pkg.id);
    const installOk = isInstallAvailable();
    const actionNodes = [];

    if (pkg.status === "queued") {
      actionNodes.push(
        el("button", {
          className: "btn btn--secondary btn--xs",
          type: "button",
          text: busy ? "Đang hủy…" : "Hủy",
          disabled: busy,
          onClick: function () {
            handleCancelPackage(pkg);
          },
        })
      );
    } else if (canInstallStatus(pkg.status)) {
      const label =
        pkg.status === "sent" || pkg.status === "installed_verified"
          ? "Cài lại"
          : pkg.status === "failed"
            ? "Thử lại"
            : "Cài lên PS5";
      actionNodes.push(
        el("button", {
          className: pkg.status === "parsed" ? "btn btn--primary btn--xs" : "btn btn--secondary btn--xs",
          type: "button",
          text: busy ? "Đang xếp…" : label,
          disabled: busy || !installOk || !pkg.file_exists,
          title: !installOk
            ? "Chưa cấu hình DPI để gửi lệnh cài"
            : !pkg.file_exists
              ? "File .pkg không còn trên ổ đĩa"
              : "Đưa gói vào hàng đợi cài lên PS5",
          onClick: function () {
            handleInstallPackage(pkg);
          },
        })
      );
    }

    if (pkg.status !== "queued" && pkg.status !== "sending" && pkg.file_exists) {
      actionNodes.push(
        el("button", {
          className: "btn btn--ghost btn--xs",
          type: "button",
          text: "Đọc lại",
          disabled: busy,
          title: "Đọc lại metadata từ file .pkg trên đĩa",
          onClick: function () {
            handleRescanPackage(pkg);
          },
        })
      );
    }

    if ((pkg.status === "sent" || pkg.status === "installed_verified") && pkg.file_exists) {
      actionNodes.push(
        el("button", {
          className: "btn btn--danger-ghost btn--xs",
          type: "button",
          text: "Xóa file trên PC",
          disabled: busy,
          title: "Chuyển file .pkg vào Thùng rác để trống ổ PC (game trên PS5 giữ nguyên)",
          onClick: function () {
            handleDeleteFile(pkg);
          },
        })
      );
    }

    if (pkg.status !== "queued" && pkg.status !== "sending") {
      actionNodes.push(
        el("button", {
          className: "btn btn--ghost btn--xs",
          type: "button",
          text: "Ẩn khỏi danh sách",
          disabled: busy,
          title: "Chỉ ẩn trong tool — không xóa game trên PS5, không xóa file .pkg trên PC",
          onClick: function () {
            handleDeletePackage(pkg);
          },
        })
      );
    }

    const rowChildren = [
      el("div", { className: "pkg-row__main" }, [
        el("div", { className: "pkg-row__info" }, infoNodes),
        el("div", { className: "pkg-row__actions" }, actionNodes),
      ]),
      el("div", {
        className: "pkg-row__file mono",
        text: opts && opts.showContentId && pkg.content_id
          ? pkg.file_name + " · " + pkg.content_id
          : pkg.file_name,
        title: pkg.path,
      }),
    ];

    if (pkg.error) {
      rowChildren.push(el("div", { className: "pkg-row__error", text: pkg.error }));
    }

    return el("div", { className: "pkg-row" }, rowChildren);
  }

  function renderGames(force) {
    const renderKey = JSON.stringify([
      state.games,
      state.gamesLoaded,
      state.gamesError,
      state.searchQuery,
      state.statusFilter,
      isInstallAvailable(),
      Array.from(state.busyPackages).sort(),
      Array.from(state.busyTitles).sort(),
      state.library ? [state.library.available, state.library.checked_at, Object.keys(state.library.titles || {}).sort()] : null,
      // "PS5 tải x%" badge of the package being sent (changes without the games list changing)
      state.queue && state.queue.current ? [state.queue.current.id, downloadPercent(state.queue.current)] : null,
    ]);
    if (!force && renderKey === state.lastRenderKeys.games) return;
    state.lastRenderKeys.games = renderKey;

    const titles = state.games.titles || [];
    const others = state.games.others || [];

    const totalPackages =
      titles.reduce(function (acc, g) {
        return acc + (g.packages ? g.packages.length : 0);
      }, 0) + others.length;
    const totalBytes =
      titles.reduce(function (acc, g) {
        return acc + (g.total_size || 0);
      }, 0) +
      others.reduce(function (acc, p) {
        return acc + (p.file_size || 0);
      }, 0);

    $("badge-games-count").textContent = String(titles.length + others.length);
    const hiddenCount = (state.games && state.games.hiddenCount) || 0;
    const unhideBtn = $("btn-unhide");
    unhideBtn.textContent = "Hiện lại " + hiddenCount + " gói đã ẩn";
    unhideBtn.hidden = hiddenCount === 0;
    $("catalog-stats").textContent =
      titles.length + " game · " + totalPackages + " gói · " + formatBytes(totalBytes) + libraryStatsText();
    $("catalog-stats").title =
      state.library && !state.library.available && state.library.reason
        ? state.library.reason
        : state.library && state.library.available
          ? "Thư viện PS5 có " + state.library.count + " mục (game PS5, ứng dụng, homebrew…)"
          : "";

    $("games-loading").hidden = state.gamesLoaded || Boolean(state.gamesError);

    const errBox = $("games-error");
    if (state.gamesError) {
      errBox.textContent = "Không tải được danh mục game: " + state.gamesError;
      errBox.hidden = false;
    } else {
      errBox.hidden = true;
    }

    const filteredTitles = titles.filter(function (g) {
      return matchesFilter(g.packages || [], g);
    });
    const filteredOthers = others.filter(function (p) {
      return matchesFilter([p], null);
    });

    const grid = $("games-grid");
    clearNode(grid);

    const installOk = isInstallAvailable();

    filteredTitles.forEach(function (group) {
      const pkgs = group.packages || [];
      const installableCount = pkgs.filter(function (p) {
        return (p.status === "parsed" || p.status === "failed") && p.file_exists;
      }).length;
      const titleBusy = state.busyTitles.has(group.title_id);

      const installAllBtn = el("button", {
        className: "btn btn--primary btn--xs",
        type: "button",
        text: titleBusy ? "Đang xếp hàng…" : "Cài tất cả (đúng thứ tự)",
        disabled: titleBusy || !installOk || installableCount === 0,
        title: !installOk
          ? "Chưa cấu hình DPI để gửi lệnh cài"
          : installableCount === 0
            ? "Không có gói Sẵn sàng / Lỗi nào để xếp hàng"
            : "Xếp hàng Base → Update → DLC (" + installableCount + " gói)",
        onClick: function () {
          handleInstallTitle(group);
        },
      });

      const headActions = pkgs.length > 1 ? [installAllBtn] : [];
      const metaChildren = [
        el("h3", { className: "game-card__title", text: group.title || group.title_id }),
        el("div", { className: "game-card__sub" }, [
          el("span", { className: "cusa-tag mono", text: group.title_id }),
          el("span", { className: "mono", text: pkgs.length + " gói · " + formatBytes(group.total_size) }),
        ].concat(libraryBadge(group.title_id) || [])),
      ];
      if (headActions.length > 0) {
        metaChildren.push(el("div", { className: "game-card__head-actions" }, headActions));
      }

      const cardChildren = [
        el("div", { className: "game-card__head" }, [
          buildCoverNode(group.icon_url, group.title),
          el("div", { className: "game-card__meta" }, metaChildren),
        ]),
      ];

      if (!group.has_base) {
        cardChildren.push(
          el("div", { className: "game-card__warn" }, [
            createSvgIcon("warn"),
            el("span", {
              text: "Thiếu gói Base — hiện chỉ có Update/DLC. Hãy thêm bản gốc hoặc xác nhận nếu PS5 đã có sẵn Base.",
            }),
          ])
        );
      }

      const pkgListNode = el(
        "div",
        { className: "pkg-list" },
        pkgs.map(function (pkg) {
          return buildPackageRow(pkg, { showContentId: false });
        })
      );
      cardChildren.push(pkgListNode);

      const card = el(
        "article",
        { className: group.has_base ? "game-card" : "game-card game-card--warning" },
        cardChildren
      );
      grid.appendChild(card);
    });

    // Others section
    const othersSection = $("others-section");
    const othersList = $("others-list");
    clearNode(othersList);
    if (filteredOthers.length > 0) {
      $("others-count").textContent = String(filteredOthers.length);
      filteredOthers.forEach(function (pkg) {
        othersList.appendChild(buildPackageRow(pkg, { showContentId: true }));
      });
      othersSection.hidden = false;
    } else {
      othersSection.hidden = true;
    }

    // Empty state
    const hasAnyVisible = filteredTitles.length > 0 || filteredOthers.length > 0;
    const emptyEl = $("games-empty");
    if (state.gamesLoaded && !state.gamesError && !hasAnyVisible) {
      const hasRawData = titles.length > 0 || others.length > 0;
      emptyEl.querySelector(".empty-state__title").textContent = hasRawData
        ? "Không tìm thấy gói nào khớp bộ lọc"
        : "Chưa có gói .pkg nào trong danh mục";
      emptyEl.hidden = false;
    } else {
      emptyEl.hidden = true;
    }
  }

  // ---------------------------------------------------------------- Rendering: Queue

  function buildQueueItem(pkg, indexLabel, allowCancel) {
    const kindLabel = KIND_LABELS[pkg.pkg_kind] || KIND_LABELS.unknown;
    const statusInfo = sendingStatusMeta(pkg) || STATUS_META[pkg.status] || { label: pkg.status, cls: "badge--neutral" };
    const busy = state.busyPackages.has(pkg.id);

    const subNodes = [
      el("span", { className: "badge badge--neutral", text: kindLabel }),
      el("span", { className: "badge " + statusInfo.cls, text: statusInfo.label }),
    ];
    if (pkg.title_id) subNodes.push(el("span", { className: "mono", text: pkg.title_id }));
    if (pkg.app_ver || pkg.version) subNodes.push(el("span", { className: "mono", text: "v" + (pkg.app_ver || pkg.version) }));
    subNodes.push(el("span", { className: "mono", text: formatBytes(pkg.file_size) }));

    const rightNodes = [];
    if (allowCancel) {
      rightNodes.push(
        el("button", {
          className: "btn btn--danger-ghost btn--xs",
          type: "button",
          text: busy ? "Đang hủy…" : "Hủy khỏi hàng đợi",
          disabled: busy,
          onClick: function () {
            handleCancelPackage(pkg);
          },
        })
      );
    }

    return el("div", { className: "queue-item" }, [
      el("div", { className: "queue-item__left" }, [
        el("span", { className: "queue-index mono", text: indexLabel }),
        el("div", null, [
          el("div", { className: "queue-item__title", text: pkg.title || pkg.file_name }),
          el("div", { className: "queue-item__sub" }, subNodes),
        ]),
      ]),
      el("div", null, rightNodes),
    ]);
  }

  // DPI v2 confirms an install only after the PS5 downloaded the whole file: while the package is being
  // sent, show how much of it the PS5 has fetched from the pkg server (q.download, null = not started).
  function buildDownloadProgress(dl) {
    let text;
    let pct = 0;
    let barCls = "progress-bar";
    if (!dl) {
      text = "Đã gửi lệnh — chờ PS5 bắt đầu tải file…";
    } else {
      pct = Math.max(0, Math.min(100, Number(dl.percent) || 0));
      const amount = formatBytes(dl.covered) + " / " + formatBytes(dl.size);
      const idle = Number(dl.idle_seconds) || 0;
      if (pct >= 99.9) {
        barCls = "progress-bar progress-bar--ok";
        text = "PS5 đã tải xong (" + amount + ") — chờ DPI xác nhận…";
      } else if (idle >= 20) {
        text = "PS5 tạm ngừng tải " + Math.round(idle) + " giây · " + pct.toFixed(0) + "% (" + amount + ")";
      } else {
        text = "PS5 đang tải " + pct.toFixed(0) + "% · " + amount;
      }
    }
    const bar = el("div", { className: barCls });
    bar.style.width = pct.toFixed(1) + "%";
    return el("div", { className: "queue-download" }, [
      el("div", { className: "queue-download__text", text: text }),
      el("div", { className: "progress-track", attrs: { role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct.toFixed(0), "aria-label": "Tiến độ PS5 tải file" } }, [bar]),
      el("div", {
        className: "queue-download__hint",
        text: "Đừng đóng app khi PS5 đang tải. Gói tiếp theo chỉ được gửi khi gói này xong.",
      }),
    ]);
  }

  function renderQueue(force) {
    const renderKey = JSON.stringify([state.queue, Array.from(state.busyPackages).sort()]);
    if (!force && renderKey === state.lastRenderKeys.queue) return;
    state.lastRenderKeys.queue = renderKey;

    const q = state.queue;
    const notice = $("queue-notice");
    const pauseBtn = $("btn-queue-pause");
    const resumeBtn = $("btn-queue-resume");
    const runBadge = $("queue-running-badge");
    const currentWrap = $("queue-current");
    const pendingWrap = $("queue-pending");

    clearNode(currentWrap);
    clearNode(pendingWrap);

    if (!q) {
      $("badge-queue-count").textContent = "0";
      $("queue-pending-count").textContent = "0";
      pauseBtn.disabled = true;
      resumeBtn.disabled = true;
      runBadge.className = "badge badge--neutral";
      runBadge.textContent = "Đang tải…";
      currentWrap.appendChild(el("div", { className: "queue-empty", text: "Đang tải trạng thái hàng đợi…" }));
      pendingWrap.appendChild(el("div", { className: "queue-empty", text: "Đang tải danh sách chờ…" }));
      notice.hidden = true;
      return;
    }

    const pending = q.pending || [];
    const totalCount = pending.length + (q.current ? 1 : 0);
    $("badge-queue-count").textContent = String(totalCount);
    $("queue-pending-count").textContent = String(pending.length);

    if (!q.available) {
      pauseBtn.disabled = true;
      resumeBtn.disabled = true;
      runBadge.className = "badge badge--warn";
      runBadge.textContent = "Chưa bật";
      notice.className = "callout callout--warn";
      clearNode(notice);
      notice.appendChild(
        el("div", { className: "callout__text" }, [
          el("span", { className: "callout__title", text: "Hàng đợi cài chưa khả dụng" }),
          el("span", { className: "callout__desc", text: q.reason || "Chưa cấu hình DPI client." }),
        ])
      );
      notice.hidden = false;
    } else {
      pauseBtn.disabled = Boolean(q.paused);
      resumeBtn.disabled = !q.paused;

      if (q.paused) {
        runBadge.className = "badge badge--warn";
        runBadge.textContent = "Tạm dừng";
        notice.className = "callout callout--warn";
        clearNode(notice);
        notice.appendChild(
          el("div", { className: "callout__text" }, [
            el("span", { className: "callout__title", text: "Hàng đợi đang tạm dừng" }),
            el("span", {
              className: "callout__desc",
              text: q.pause_reason || "Bấm Tiếp tục để tiếp tục gửi lệnh sang PS5.",
            }),
          ])
        );
        notice.hidden = false;
      } else {
        runBadge.className = q.current ? "badge badge--info" : "badge badge--ok";
        runBadge.textContent = q.current ? "Đang gửi" : "Đang chạy";
        notice.hidden = true;
      }
    }

    if (q.current) {
      currentWrap.appendChild(buildQueueItem(q.current, "▶", false));
      currentWrap.appendChild(buildDownloadProgress(q.download));
    } else {
      currentWrap.appendChild(el("div", { className: "queue-empty", text: "Hiện không có gói nào đang gửi." }));
    }

    if (pending.length > 0) {
      pending.forEach(function (pkg, idx) {
        pendingWrap.appendChild(buildQueueItem(pkg, String(idx + 1), true));
      });
    } else {
      pendingWrap.appendChild(el("div", { className: "queue-empty", text: "Hàng đợi chờ đang trống." }));
    }
  }

  // ---------------------------------------------------------------- Rendering: Logs

  function renderLogs(force) {
    const renderKey = JSON.stringify([
      state.logs,
      state.logsLoaded,
      state.logsError,
      state.logSearch,
      state.logResultFilter,
    ]);
    if (!force && renderKey === state.lastRenderKeys.logs) return;
    state.lastRenderKeys.logs = renderKey;

    const logs = state.logs || [];
    $("badge-logs-count").textContent = String(logs.length);
    $("logs-loading").hidden = state.logsLoaded || Boolean(state.logsError);

    const errEl = $("logs-error");
    if (state.logsError) {
      errEl.textContent = "Không tải được nhật ký: " + state.logsError;
      errEl.hidden = false;
    } else {
      errEl.hidden = true;
    }

    const q = state.logSearch.trim().toLowerCase();
    const okResults = new Set(["ok", "sent", "queued", "resumed"]);
    const warnResults = new Set(["warn", "skipped", "duplicate", "paused", "removed"]);
    const filtered = logs.filter(function (row) {
      if (state.logResultFilter === "ok" && !okResults.has(row.result)) return false;
      if (state.logResultFilter === "error" && okResults.has(row.result)) return false;
      if (q) {
        const hay = [row.action, row.result, row.message, row.package_id != null ? "#" + row.package_id : ""]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const tbody = $("logs-tbody");
    clearNode(tbody);

    if (filtered.length === 0) {
      $("logs-table-wrap").hidden = true;
      $("logs-empty").hidden = !state.logsLoaded || Boolean(state.logsError);
      return;
    }

    $("logs-empty").hidden = true;
    $("logs-table-wrap").hidden = false;

    filtered.forEach(function (row) {
      const resCls = okResults.has(row.result)
        ? "badge--ok"
        : warnResults.has(row.result)
          ? "badge--warn"
          : "badge--danger";
      const tr = el("tr", null, [
        el("td", { className: "mono", text: formatTime(row.at) }),
        el("td", { className: "mono", text: row.action || "--" }),
        el("td", null, [el("span", { className: "badge " + resCls, text: row.result || "--" })]),
        el("td", { className: "mono", text: row.package_id != null ? "#" + row.package_id : "—" }),
        el("td", { className: "log-msg", text: row.message || "" }),
      ]);
      tbody.appendChild(tr);
    });
  }

  // ---------------------------------------------------------------- Actions

  async function handleInstallPackage(pkg, confirmMissingBase) {
    state.busyPackages.add(pkg.id);
    renderGames();
    try {
      await apiFetch("/api/packages/" + encodeURIComponent(pkg.id) + "/install", {
        method: "POST",
        body: { confirm_missing_base: Boolean(confirmMissingBase) },
      });
      showToast("Đã đưa vào hàng đợi: " + (pkg.title || pkg.file_name), "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      if (err && err.status === 409 && err.code === "missing_base" && !confirmMissingBase) {
        state.busyPackages.delete(pkg.id);
        renderGames();
        const confirmed = await openConfirmDialog({
          title: "Cảnh báo thiếu gói Base",
          message:
            "Gói " +
            (KIND_LABELS[pkg.pkg_kind] || pkg.pkg_kind) +
            " này cần bản Base trên PS5 trước. Bạn có chắc muốn gửi lệnh cài sang PS5 không?",
          detail: err.message,
          okLabel: "Vẫn cài lên PS5",
          cancelLabel: "Hủy",
        });
        if (confirmed) {
          await handleInstallPackage(pkg, true);
        }
        return;
      }
      showToast(err.message || "Không thể xếp hàng cài đặt", "danger");
    } finally {
      state.busyPackages.delete(pkg.id);
      renderGames();
      renderQueue();
    }
  }

  async function handleInstallTitle(group) {
    if (!group.has_base) {
      const confirmed = await openConfirmDialog({
        title: "Thiếu gói Base cho " + (group.title || group.title_id),
        message: "Game này hiện chưa có gói Base trong danh mục. Bạn vẫn muốn xếp hàng cài các gói Update/DLC hiện có không?",
        detail: "Thứ tự cài dự kiến: Update theo phiên bản tăng dần → DLC.",
        okLabel: "Vẫn xếp hàng cài",
        cancelLabel: "Hủy",
      });
      if (!confirmed) return;
    }

    state.busyTitles.add(group.title_id);
    renderGames();
    try {
      await apiFetch("/api/titles/" + encodeURIComponent(group.title_id) + "/install", {
        method: "POST",
      });
      showToast("Đã xếp hàng toàn bộ gói của " + (group.title || group.title_id), "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không thể cài toàn bộ game", "danger");
    } finally {
      state.busyTitles.delete(group.title_id);
      renderGames();
      renderQueue();
    }
  }

  async function handleCancelPackage(pkg) {
    state.busyPackages.add(pkg.id);
    renderGames();
    renderQueue();
    try {
      await apiFetch("/api/packages/" + encodeURIComponent(pkg.id) + "/cancel", {
        method: "POST",
      });
      showToast("Đã hủy khỏi hàng đợi: " + (pkg.title || pkg.file_name), "warn");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không thể hủy gói", "danger");
    } finally {
      state.busyPackages.delete(pkg.id);
      renderGames();
      renderQueue();
    }
  }

  async function handleRescanPackage(pkg) {
    state.busyPackages.add(pkg.id);
    renderGames();
    try {
      await apiFetch("/api/packages/" + encodeURIComponent(pkg.id) + "/rescan", {
        method: "POST",
      });
      showToast("Đã đọc lại thông tin: " + pkg.file_name, "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không đọc lại được gói", "danger");
    } finally {
      state.busyPackages.delete(pkg.id);
      renderGames();
    }
  }

  async function handleDeletePackage(pkg) {
    const confirmed = await openConfirmDialog({
      title: "Ẩn gói khỏi danh sách?",
      message: "Ẩn “" + (pkg.title || pkg.file_name) + "” khỏi danh sách của tool?",
      detail:
        "Chỉ ẩn trong tool: game trên PS5 KHÔNG bị xóa, file " + pkg.file_name + " trên PC vẫn giữ nguyên " +
        "(mở lại app vẫn ẩn; muốn xem lại: nút “Hiện lại … gói đã ẩn” cạnh bộ lọc). " +
        "Muốn xóa game trên PS5: chọn game trên PS5 → nút Options → Xóa.",
      okLabel: "Ẩn khỏi danh sách",
      cancelLabel: "Giữ lại",
      danger: false,
    });
    if (!confirmed) return;

    state.busyPackages.add(pkg.id);
    renderGames();
    try {
      await apiFetch("/api/packages/" + encodeURIComponent(pkg.id), {
        method: "DELETE",
      });
      showToast("Đã ẩn khỏi danh sách (game trên PS5 và file trên PC giữ nguyên)", "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không thể ẩn gói", "danger");
    } finally {
      state.busyPackages.delete(pkg.id);
      renderGames();
    }
  }

  async function handleUnhideAll() {
    const btn = $("btn-unhide");
    btn.disabled = true;
    try {
      const data = await apiFetch("/api/catalog/unhide-all", { method: "POST" });
      const n = Array.isArray(data.unhidden) ? data.unhidden.length : 0;
      showToast("Đã hiện lại " + n + " gói", "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không thể hiện lại các gói đã ẩn", "danger");
    } finally {
      btn.disabled = false;
    }
  }

  async function handleDeleteFile(pkg) {
    const onPs5 = libraryHas(pkg.title_id);
    const warn =
      onPs5 === false
        ? " ⚠ Danh sách game của PS5 hiện KHÔNG có game này — nếu xóa file, muốn cài lại phải chép lại file."
        : "";
    const confirmed = await openConfirmDialog({
      title: "Xóa file .pkg trên PC?",
      message: "Chuyển “" + pkg.file_name + "” (" + formatBytes(pkg.file_size) + ") vào Thùng rác?",
      detail:
        "Game đã cài trên PS5 giữ nguyên. Lỡ tay có thể khôi phục từ Thùng rác của Windows " +
        "(nếu file quá lớn so với Thùng rác, Windows sẽ hỏi trước khi xóa hẳn)." + warn,
      okLabel: "Chuyển vào Thùng rác",
      cancelLabel: "Giữ lại",
      danger: true,
    });
    if (!confirmed) return;

    state.busyPackages.add(pkg.id);
    renderGames();
    try {
      const res = await apiFetch("/api/packages/" + encodeURIComponent(pkg.id) + "/delete-file", {
        method: "POST",
      });
      showToast("Đã chuyển vào Thùng rác, trống thêm " + formatBytes(res && res.freed_bytes), "ok");
      await refreshGamesAndQueue();
    } catch (err) {
      showToast(err.message || "Không xóa được file", "danger");
    } finally {
      state.busyPackages.delete(pkg.id);
      renderGames();
    }
  }

  async function handlePauseQueue() {
    try {
      state.queue = await apiFetch("/api/queue/pause", { method: "POST" });
      renderTopbar();
      renderQueue();
      showToast("Đã tạm dừng hàng đợi", "warn");
    } catch (err) {
      showToast(err.message || "Không thể tạm dừng hàng đợi", "danger");
    }
  }

  async function handleResumeQueue() {
    try {
      state.queue = await apiFetch("/api/queue/resume", { method: "POST" });
      renderTopbar();
      renderQueue();
      showToast("Đã tiếp tục hàng đợi", "ok");
    } catch (err) {
      showToast(err.message || "Không thể tiếp tục hàng đợi", "danger");
    }
  }

  // ---------------------------------------------------------------- Upload (Raw Body via XHR)

  function renderUploads() {
    const wrap = $("upload-list");
    clearNode(wrap);
    if (state.uploads.length === 0) {
      wrap.hidden = true;
      return;
    }
    wrap.hidden = false;

    state.uploads.forEach(function (item) {
      const pct = item.total > 0 ? Math.min(100, Math.round((item.loaded / item.total) * 100)) : 0;
      const barCls =
        item.status === "done"
          ? "progress-bar progress-bar--ok"
          : item.status === "error" || item.status === "aborted"
            ? "progress-bar progress-bar--error"
            : "progress-bar";
      const bar = el("div", { className: barCls });
      bar.style.width = (item.status === "done" ? 100 : pct) + "%";

      const metaParts = [];
      if (item.status === "uploading") {
        const speedText = item.speedBps > 0 ? " · " + formatBytes(item.speedBps) + "/s" : "";
        metaParts.push(
          el("span", {
            className: "mono",
            text: formatBytes(item.loaded) + " / " + formatBytes(item.total) + " (" + pct + "%)" + speedText,
          })
        );
        metaParts.push(
          el("button", {
            className: "btn btn--danger-ghost btn--xs",
            type: "button",
            text: "Hủy",
            onClick: function () {
              if (item.xhr) item.xhr.abort();
            },
          })
        );
      } else if (item.status === "waiting") {
        metaParts.push(el("span", { className: "badge badge--neutral", text: "Chờ tới lượt" }));
        metaParts.push(
          el("button", {
            className: "btn btn--danger-ghost btn--xs",
            type: "button",
            text: "Hủy",
            onClick: function () {
              item.status = "aborted";
              item.message = "Đã hủy tải lên";
              item.file = null;
              renderUploads();
            },
          })
        );
      } else if (item.status === "done") {
        metaParts.push(el("span", { className: "badge badge--ok", text: "Đã nhận — đang chờ đọc metadata" }));
        metaParts.push(
          el("button", {
            className: "btn btn--ghost btn--xs",
            type: "button",
            text: "Ẩn",
            onClick: function () {
              removeUploadItem(item.id);
            },
          })
        );
      } else {
        metaParts.push(el("span", { className: "badge badge--danger", text: item.message || "Tải lên thất bại" }));
        metaParts.push(
          el("button", {
            className: "btn btn--ghost btn--xs",
            type: "button",
            text: "Ẩn",
            onClick: function () {
              removeUploadItem(item.id);
            },
          })
        );
      }

      wrap.appendChild(
        el("div", { className: "upload-item" }, [
          el("div", { className: "upload-item__top" }, [
            el("span", { className: "upload-item__name mono", text: item.name }),
            el("div", { className: "upload-item__meta" }, metaParts),
          ]),
          el("div", { className: "progress-track" }, [bar]),
        ])
      );
    });
  }

  function removeUploadItem(uploadId) {
    state.uploads = state.uploads.filter(function (u) {
      return u.id !== uploadId;
    });
    renderUploads();
  }

  // First 4 bytes: "\x7fCNT" = PS4 pkg (supported), "\x7fFIH" = native PS5 pkg (cannot be installed by
  // this tool). Checked BEFORE uploading, so a multi-GB PS5 package is not copied into the inbox for nothing.
  function readPkgMagic(file) {
    return file.slice(0, 4).arrayBuffer().then(function (buf) {
      const b = new Uint8Array(buf);
      const tag = String.fromCharCode.apply(null, Array.from(b.slice(1)));
      if (b.length === 4 && b[0] === 0x7f && tag === "CNT") return "ps4";
      if (b.length === 4 && b[0] === 0x7f && tag === "FIH") return "ps5";
      return "other";
    });
  }

  async function startUploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;

    for (const file of files) {
      if (!file.name.toLowerCase().endsWith(".pkg")) {
        showToast("Bỏ qua “" + file.name + "”: chỉ nhận file .pkg", "warn");
        continue;
      }
      let kind = "ps4";
      try {
        kind = await readPkgMagic(file);
      } catch (_) {
        kind = "ps4"; // unreadable here: let the server decide (it checks the same bytes)
      }
      if (kind === "ps5") {
        showToast(
          "Bỏ qua “" + file.name + "”: đây là PKG định dạng PS5 — tool chỉ cài được PKG PS4 (fPKG CUSA…)",
          "danger"
        );
        continue;
      }
      if (kind === "other") {
        showToast("Bỏ qua “" + file.name + "”: không phải file PKG PS4 (sai định dạng)", "danger");
        continue;
      }
      state.uploads.unshift({
        id: String(Date.now()) + "-" + Math.random().toString(36).slice(2, 8),
        name: file.name,
        file: file,
        loaded: 0,
        total: file.size,
        speedBps: 0,
        status: "waiting",
        message: "",
        xhr: null,
      });
    }
    renderUploads();
    pumpUploads();
  }

  // One upload at a time: several 50 GB+ files written in parallel fight for the disk and could
  // all pass the server's free-space check before any of them fills it.
  function pumpUploads() {
    if (state.uploads.some(function (u) { return u.status === "uploading"; })) return;
    for (let i = state.uploads.length - 1; i >= 0; i--) {
      // list is newest-first → walk from the end to start the oldest waiting file
      if (state.uploads[i].status === "waiting") {
        uploadOne(state.uploads[i]);
        return;
      }
    }
  }

  function finishUpload(item) {
    item.xhr = null;
    item.file = null;
    renderUploads();
    pumpUploads();
  }

  function uploadOne(item) {
    const file = item.file;
    item.status = "uploading";
    renderUploads();

    const xhr = new XMLHttpRequest();
    item.xhr = xhr;
    let lastTime = Date.now();
    let lastLoaded = 0;

    try {
      xhr.open("POST", "/api/upload?name=" + encodeURIComponent(file.name), true);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
    } catch (err) {
      failUploadStart(item, err);
      return;
    }

    xhr.upload.onprogress = function (ev) {
      if (ev.lengthComputable) {
        item.loaded = ev.loaded;
        item.total = ev.total;
        const now = Date.now();
        const dt = (now - lastTime) / 1000;
        if (dt >= 0.35) {
          item.speedBps = Math.max(0, (ev.loaded - lastLoaded) / dt);
          lastTime = now;
          lastLoaded = ev.loaded;
        }
        renderUploads();
      }
    };

    xhr.onload = function () {
      item.xhr = null;
      if (xhr.status >= 200 && xhr.status < 300) {
        item.loaded = item.total;
        item.status = "done";
        showToast("Đã tải lên: " + file.name, "ok");
        refreshGamesAndQueue();
        // Follow-up refreshes while watcher finishes stability check
        window.setTimeout(refreshGamesAndQueue, 2500);
        window.setTimeout(refreshGamesAndQueue, 6500);
      } else {
        item.status = "error";
        let detail = "Lỗi HTTP " + xhr.status;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (parsed && parsed.detail) detail = parsed.detail;
        } catch (_) {
          // keep default error text
        }
        item.message = detail;
        showToast("Upload lỗi (" + file.name + "): " + detail, "danger");
      }
      finishUpload(item);
    };

    xhr.onerror = function () {
      item.xhr = null;
      item.status = "error";
      item.message = "Mất kết nối tới server cục bộ";
      showToast("Upload thất bại: " + file.name, "danger");
      finishUpload(item);
    };

    xhr.onabort = function () {
      item.xhr = null;
      item.status = "aborted";
      item.message = "Đã hủy tải lên";
      showToast("Đã hủy tải lên: " + file.name, "warn");
      finishUpload(item);
    };

    try {
      xhr.send(file);
    } catch (err) {
      failUploadStart(item, err);
    }
  }

  // A synchronous throw from open()/send() fires none of the xhr events: without this the item
  // would stay "uploading" forever and pumpUploads() would never start the files waiting behind it.
  function failUploadStart(item, err) {
    item.status = "error";
    item.message = "Không đọc được file để tải lên" + (err && err.message ? " (" + err.message + ")" : "");
    showToast("Upload thất bại: " + item.name, "danger");
    finishUpload(item);
  }

  function initUploadZone() {
    const dropzone = $("dropzone");
    const fileInput = $("file-input");
    const pickBtn = $("btn-pick-files");
    const overlay = $("global-drop-overlay");

    pickBtn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      fileInput.click();
    });

    dropzone.addEventListener("click", function () {
      fileInput.click();
    });

    dropzone.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        fileInput.click();
      }
    });

    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files.length > 0) {
        startUploadFiles(fileInput.files);
        fileInput.value = "";
      }
    });

    dropzone.addEventListener("dragover", function (ev) {
      ev.preventDefault();
      dropzone.classList.add("dropzone--over");
    });

    dropzone.addEventListener("dragleave", function () {
      dropzone.classList.remove("dropzone--over");
    });

    dropzone.addEventListener("drop", function (ev) {
      ev.preventDefault();
      dropzone.classList.remove("dropzone--over");
      overlay.hidden = true;
      if (ev.dataTransfer && ev.dataTransfer.files) {
        startUploadFiles(ev.dataTransfer.files);
      }
    });

    // Global drag & drop support
    let dragDepth = 0;
    window.addEventListener("dragenter", function (ev) {
      if (ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes("Files")) {
        dragDepth += 1;
        overlay.hidden = false;
      }
    });
    window.addEventListener("dragover", function (ev) {
      if (ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes("Files")) {
        ev.preventDefault();
      }
    });
    window.addEventListener("dragleave", function () {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) overlay.hidden = true;
    });
    window.addEventListener("drop", function (ev) {
      dragDepth = 0;
      overlay.hidden = true;
      if (ev.target !== dropzone && !dropzone.contains(ev.target)) {
        if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length > 0) {
          ev.preventDefault();
          startUploadFiles(ev.dataTransfer.files);
        }
      }
    });
  }

  // ---------------------------------------------------------------- Polling & Data Fetching

  async function fetchConfig() {
    try {
      state.config = await apiFetch("/api/config");
      renderTopbar();
    } catch (_) {
      // /api/config optional if running UI without services (e.g. unit test)
    }
  }

  async function fetchPs5Status(opts) {
    if (state.inFlight.status) return;
    state.inFlight.status = true;
    try {
      const refresh = Boolean(opts && opts.refresh);
      state.ps5Status = await apiFetch("/api/ps5/status" + (refresh ? "?refresh=true" : ""));
      renderTopbar();
      renderSafetyDpi();
      updateSafetyRecheckTimer();
      if (state.gamesLoaded) renderGames();
    } catch (_) {
      // keep previous state silently on transient hiccup
    } finally {
      state.inFlight.status = false;
    }
  }

  async function fetchGames() {
    if (state.inFlight.games) return;
    state.inFlight.games = true;
    try {
      const data = await apiFetch("/api/games");
      state.games = {
        titles: Array.isArray(data.titles) ? data.titles : [],
        others: Array.isArray(data.others) ? data.others : [],
        hiddenCount: Number(data.hidden_count) || 0,
      };
      state.gamesError = null;
      state.gamesLoaded = true;
    } catch (err) {
      state.gamesError = err.message || "Lỗi kết nối";
      state.gamesLoaded = true;
    } finally {
      state.inFlight.games = false;
      renderGames();
    }
  }

  async function fetchLibrary(opts) {
    if (state.inFlight.library) return;
    state.inFlight.library = true;
    try {
      const refresh = Boolean(opts && opts.refresh);
      state.library = await apiFetch("/api/ps5/library" + (refresh ? "?refresh=true" : ""));
    } catch (_) {
      // keep the last known library on a transient hiccup
    } finally {
      state.inFlight.library = false;
      if (state.gamesLoaded) renderGames();
    }
  }

  function scheduleLibraryPoll(delayMs, refresh) {
    window.clearTimeout(state.pollTimers.library);
    state.pollTimers.library = window.setTimeout(async function () {
      if (!document.hidden) {
        await fetchLibrary({ refresh: Boolean(refresh) });
      }
      scheduleLibraryPoll(LIBRARY_POLL_MS, false);
    }, delayMs);
  }

  async function fetchQueue() {
    if (state.inFlight.queue) return;
    state.inFlight.queue = true;
    try {
      state.queue = await apiFetch("/api/queue");
      const busy = Boolean(state.queue && state.queue.current);
      if (state.lastQueueBusy && !busy) {
        scheduleLibraryPoll(LIBRARY_AFTER_INSTALL_MS, true); // an install just ended: re-read the PS5 soon
      }
      state.lastQueueBusy = busy;
    } catch (_) {
      // keep last known queue state
    } finally {
      state.inFlight.queue = false;
      renderTopbar();
      renderQueue();
      if (state.gamesLoaded) renderGames(); // cheap no-op unless the download % changed
    }
  }

  async function fetchLogs() {
    if (state.inFlight.logs) return;
    state.inFlight.logs = true;
    try {
      const data = await apiFetch("/api/logs?limit=200");
      state.logs = Array.isArray(data) ? data : [];
      state.logsError = null;
      state.logsLoaded = true;
    } catch (err) {
      state.logsError = err.message || "Lỗi kết nối";
      state.logsLoaded = true;
    } finally {
      state.inFlight.logs = false;
      renderLogs();
    }
  }

  async function refreshGamesAndQueue() {
    await Promise.all([fetchGames(), fetchQueue()]);
  }

  async function refreshAll() {
    await Promise.all([fetchPs5Status(), fetchGames(), fetchQueue(), fetchLogs(), fetchLibrary()]);
  }

  function scheduleStatusPoll() {
    window.clearTimeout(state.pollTimers.status);
    state.pollTimers.status = window.setTimeout(async function () {
      if (!document.hidden) {
        await fetchPs5Status();
      }
      scheduleStatusPoll();
    }, STATUS_POLL_MS);
  }

  function scheduleDataPoll() {
    window.clearTimeout(state.pollTimers.data);
    const activeJob = state.queue && (state.queue.current || (state.queue.pending && state.queue.pending.length > 0));
    const interval = activeJob ? FAST_POLL_MS : DATA_POLL_MS;
    state.pollTimers.data = window.setTimeout(async function () {
      if (!document.hidden) {
        await refreshGamesAndQueue();
        if (state.activeTab === "logs") {
          await fetchLogs();
        }
      }
      scheduleDataPoll();
    }, interval);
  }

  // ---------------------------------------------------------------- Navigation & Events

  function switchTab(tabName) {
    state.activeTab = tabName;
    const tabs = ["games", "queue", "logs"];
    tabs.forEach(function (name) {
      const btn = $("tab-btn-" + name);
      const panel = $("panel-" + name);
      const isActive = name === tabName;
      btn.classList.toggle("tab--active", isActive);
      btn.setAttribute("aria-selected", isActive ? "true" : "false");
      panel.hidden = !isActive;
    });

    if (tabName === "queue") {
      fetchQueue();
    } else if (tabName === "logs") {
      fetchLogs();
    }
  }

  function bindEvents() {
    document.querySelectorAll(".tab[data-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchTab(btn.getAttribute("data-tab"));
      });
    });

    $("queue-status-pill").addEventListener("click", function () {
      switchTab("queue");
    });

    $("btn-refresh-all").addEventListener("click", function () {
      refreshAll();
    });

    $("games-search").addEventListener("input", function (ev) {
      state.searchQuery = ev.target.value;
      renderGames();
    });

    document.querySelectorAll(".chip[data-filter]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        state.statusFilter = chip.getAttribute("data-filter");
        document.querySelectorAll(".chip[data-filter]").forEach(function (c) {
          c.classList.toggle("chip--active", c === chip);
        });
        renderGames();
      });
    });

    $("btn-unhide").addEventListener("click", handleUnhideAll);
    $("btn-queue-pause").addEventListener("click", handlePauseQueue);
    $("btn-queue-resume").addEventListener("click", handleResumeQueue);

    $("logs-search").addEventListener("input", function (ev) {
      state.logSearch = ev.target.value;
      renderLogs();
    });

    $("logs-result-filter").addEventListener("change", function (ev) {
      state.logResultFilter = ev.target.value;
      renderLogs();
    });

    $("btn-logs-refresh").addEventListener("click", function () {
      fetchLogs();
    });

    // Confirm modal bindings
    $("btn-confirm-ok").addEventListener("click", function () {
      closeConfirmDialog(true);
    });
    $("btn-confirm-cancel").addEventListener("click", function () {
      closeConfirmDialog(false);
    });
    $("confirm-modal").addEventListener("click", function (ev) {
      if (ev.target === $("confirm-modal")) {
        closeConfirmDialog(false);
      }
    });

    window.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        if (!$("confirm-modal").hidden) {
          closeConfirmDialog(false);
        } else if (!$("safety-modal").hidden && !state.safetyForced) {
          closeSafetyModal();
        }
      }
    });

    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) {
        refreshAll();
      }
    });
  }

  // ---------------------------------------------------------------- Bootstrap

  async function boot() {
    initSafetyModal();
    initUploadZone();
    bindEvents();

    $("games-loading").hidden = false;
    await fetchConfig();
    await refreshAll();
    scheduleStatusPoll();
    scheduleDataPoll();
    scheduleLibraryPoll(LIBRARY_POLL_MS, false);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
