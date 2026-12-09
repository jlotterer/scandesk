/* ScanDesk Frontend Application Logic (Google Drive Edition) */
(() => {
  "use strict";

  const state = {
    scans: [],
    total: 0,
    selectedId: null,
    selectedScan: null,
    dirty: false,
    previewMode: "doc",
    filters: {
      q: "",
      status: "all",
      folder: "all",
      tax_year: "",
      sort: "scanned_desc",
    },
    stats: {
      total: 0,
      needs_review: 0,
      filed: 0,
      by_folder: {},
      tax_years: [],
      configured_folders: [],
      has_api_key: false,
      drive_connected: false,
      drive_user_email: "",
      drive_inbox_folder: "ScanSnap",
      drive_archive_folder: "Scans Archive",
    },
    tags: [],
    settings: null,
    lastKnownTotal: -1,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatMoney(val) {
    if (val === null || val === undefined || val === "") return "";
    const num = Number(val);
    if (Number.isNaN(num)) return "";
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: "USD",
    }).format(num);
  }

  function formatAmountInput(val) {
    if (val === null || val === undefined || val === "") return "";
    const num = Number(val);
    if (!Number.isFinite(num)) return "";
    return num.toFixed(2);
  }

  function formatRelativeTime(iso) {
    if (!iso) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
    if (diffSec < 60) return "just now";
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
    if (diffSec < 86400 * 7) return `${Math.floor(diffSec / 86400)}d ago`;
    return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  }

  function splitFilename(name) {
    const idx = name.lastIndexOf(".");
    if (idx <= 0) return { stem: name, ext: ".pdf" };
    return { stem: name.slice(0, idx), ext: name.slice(idx) };
  }

  function toast(message, type = "info", duration = 3400) {
    const stack = $("toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 200ms ease";
      setTimeout(() => el.remove(), 220);
    }, duration);
  }

  async function api(url, options = {}) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        if (body.detail) detail = body.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return res.json();
  }

  // ─── Data Loading ───────────────────────────────────────────────────────────

  async function refreshStats() {
    const stats = await api("/api/scans/stats");
    const prevTotal = state.lastKnownTotal;
    state.stats = stats;
    state.lastKnownTotal = stats.total;
    renderStats();
    if (prevTotal >= 0 && stats.total > prevTotal) {
      const diff = stats.total - prevTotal;
      toast(`${diff} new scan${diff > 1 ? "s" : ""} synced from Google Drive`, "success");
      await loadScans({ preserveSelection: true });
    }
  }

  async function loadScans({ preserveSelection = true, autoSelect = true } = {}) {
    const params = new URLSearchParams();
    if (state.filters.q.trim()) params.set("q", state.filters.q.trim());
    if (state.filters.status !== "all") params.set("status", state.filters.status);
    if (state.filters.folder !== "all") params.set("folder", state.filters.folder);
    if (state.filters.tax_year) params.set("tax_year", state.filters.tax_year);
    params.set("sort", state.filters.sort);

    const data = await api(`/api/scans?${params.toString()}`);
    state.scans = data.items || [];
    state.total = data.total || 0;

    renderScanList();

    if (!autoSelect) return;

    if (preserveSelection && state.selectedId) {
      const stillVisible = state.scans.some((s) => s.id === state.selectedId);
      if (!stillVisible && state.scans.length > 0 && !state.dirty) {
        await selectScan(state.scans[0].id);
      } else if (!stillVisible && state.scans.length === 0 && !state.dirty) {
        clearSelection();
      }
    } else if (!state.selectedId && state.scans.length > 0) {
      await selectScan(state.scans[0].id);
    } else if (state.scans.length === 0) {
      clearSelection();
    }
  }

  async function selectScan(scanId) {
    if (state.dirty && state.selectedId && state.selectedId !== scanId) {
      const ok = window.confirm("You have unsaved edits on this scan. Discard changes and switch?");
      if (!ok) return;
    }
    state.selectedId = scanId;
    state.dirty = false;
    highlightSelectedCard();

    try {
      const full = await api(`/api/scans/${scanId}`);
      state.selectedScan = full;
      renderPreview(full);
      renderInspector(full);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function clearSelection() {
    state.selectedId = null;
    state.selectedScan = null;
    state.dirty = false;
    $("preview-toolbar").style.display = "none";
    $("preview-stage").style.display = "none";
    $("preview-empty").style.display = "flex";
    $("inspector-form").style.display = "none";
    $("inspector-empty").style.display = "flex";
    $("inspector-actions").hidden = true;
  }

  // ─── Rendering: Stats & Filters ─────────────────────────────────────────────

  function renderStats() {
    const s = state.stats;
    $("count-all").textContent = s.total;
    $("count-review").textContent = s.needs_review;
    $("count-filed").textContent = s.filed;

    const syncBtn = $("watcher-pill");
    const iconOk = $("sync-icon-ok");
    const iconProblem = $("sync-icon-problem");
    const hasSyncErr = Boolean((s.last_sync_error || "").trim());

    if (s.drive_connected && !hasSyncErr) {
      syncBtn.classList.remove("problem");
      syncBtn.classList.add("synced");
      iconOk.style.display = "block";
      iconProblem.style.display = "none";
      const tip = `Google Drive synced (${s.drive_user_email || "connected"}) — click to sync now`;
      syncBtn.title = tip;
      syncBtn.setAttribute("aria-label", tip);
    } else {
      syncBtn.classList.remove("synced");
      syncBtn.classList.add("problem");
      iconOk.style.display = "none";
      iconProblem.style.display = "block";
      const tip = !s.drive_connected
        ? "Sync problem: Google Drive not connected — click to connect"
        : `Sync problem: ${s.last_sync_error} — click to retry`;
      syncBtn.title = tip;
      syncBtn.setAttribute("aria-label", tip);
    }

    const banner = $("setup-banner");
    const bannerText = $("setup-banner-text");
    const bannerBtn = $("setup-banner-btn");
    if (!s.drive_connected) {
      bannerText.innerHTML =
        "<strong>Google Drive not connected yet.</strong> Connect your Google Drive to sync ScanSnap Cloud scans and store filed PDFs in Drive.";
      bannerBtn.textContent = "Connect Google Drive";
      bannerBtn.dataset.targetTab = "drive";
      banner.classList.add("visible");
    } else if (!s.has_api_key) {
      bannerText.innerHTML =
        "<strong>Gemini API key not set yet.</strong> Scans will land in <em>_NeedsReview</em> on Google Drive until you add your Gemini key.";
      bannerBtn.textContent = "Add Gemini Key";
      bannerBtn.dataset.targetTab = "gemini";
      banner.classList.add("visible");
    } else {
      banner.classList.remove("visible");
    }

    const folderSel = $("filter-folder");
    const currentFolder = state.filters.folder;
    const folders = s.configured_folders || [];
    folderSel.innerHTML = [
      `<option value="all">All Folders</option>`,
      ...folders.map((f) => {
        const cnt = (s.by_folder && s.by_folder[f.name]) || 0;
        return `<option value="${escapeHtml(f.name)}">${escapeHtml(f.name)} (${cnt})</option>`;
      }),
    ].join("");
    folderSel.value = currentFolder;

    const yearSel = $("filter-year");
    const currentYear = state.filters.tax_year;
    const years = s.tax_years || [];
    yearSel.innerHTML = [
      `<option value="">All Tax Years</option>`,
      ...years.map((y) => `<option value="${y}">Tax Year ${y}</option>`),
    ].join("");
    yearSel.value = currentYear;

    const inspFolderSel = $("f-folder");
    const prevInspVal = inspFolderSel.value;
    inspFolderSel.innerHTML = folders
      .map((f) => `<option value="${escapeHtml(f.name)}">${escapeHtml(f.name)}</option>`)
      .join("");
    if (prevInspVal) {
      if (!folders.some((f) => f.name === prevInspVal)) {
        inspFolderSel.insertAdjacentHTML(
          "beforeend",
          `<option value="${escapeHtml(prevInspVal)}">${escapeHtml(prevInspVal)}</option>`
        );
      }
      inspFolderSel.value = prevInspVal;
    }
  }

  function updateFilterIndicator() {
    let activeCount = 0;
    if (state.filters.folder !== "all") activeCount += 1;
    if (state.filters.tax_year) activeCount += 1;
    if (state.filters.sort !== "scanned_desc") activeCount += 1;

    const btn = $("filter-toggle-btn");
    const badge = $("filter-active-badge");
    const resetBtn = $("filter-reset-btn");
    const hasActive = activeCount > 0;

    btn.classList.toggle("has-active", hasActive);
    badge.hidden = !hasActive;
    badge.textContent = hasActive ? String(activeCount) : "";
    resetBtn.hidden = !hasActive;
  }

  function setFilterPanelOpen(open) {
    const panel = $("filter-panel");
    const btn = $("filter-toggle-btn");
    panel.hidden = !open;
    btn.classList.toggle("active", open);
    btn.setAttribute("aria-expanded", String(open));
  }

  // ─── Rendering: Scan List ───────────────────────────────────────────────────

  function renderScanList() {
    const listEl = $("scan-list");
    const queryActive = Boolean(state.filters.q.trim());

    if (state.scans.length === 0) {
      listEl.innerHTML = `
        <div class="empty-state" style="padding: 40px 16px;">
          <h2 style="font-size:14px;">${queryActive ? "No matching scans" : "No scans yet"}</h2>
          <p style="font-size:12.5px;">
            ${
              queryActive
                ? "Try a different vendor, filename, tag, or phrase from the document text."
                : "Connect Google Drive, then scan with ScanSnap Cloud or click Upload to file a PDF straight into Google Drive."
            }
          </p>
        </div>
      `;
      return;
    }

    listEl.innerHTML = state.scans
      .map((scan) => {
        const isSel = scan.id === state.selectedId;
        const displayTitle = scan.title || splitFilename(scan.current_filename).stem;
        const amountStr = formatMoney(scan.amount);
        const confPct = Math.round((scan.confidence || 0) * 100);
        const confClass = confPct >= 80 ? "high" : confPct > 0 ? "low" : "";
        const dateLabel = scan.document_date || "No date";
        const vendorLabel = scan.vendor || scan.original_filename;
        const snippetHtml =
          queryActive && scan.text_snippet
            ? `<div class="scan-snippet">${scan.text_snippet}</div>`
            : "";

        return `
          <div class="scan-card ${isSel ? "selected" : ""}" data-id="${scan.id}" role="option" aria-selected="${isSel}">
            <div class="scan-card-top">
              <div class="scan-card-title-wrap">
                <span class="scan-state-dot ${escapeHtml(scan.status)}" title="${scan.status === "filed" ? "Filed in Google Drive" : "Needs Review"}"></span>
                <span class="scan-card-title" title="${escapeHtml(scan.current_filename)}">${escapeHtml(displayTitle)}</span>
              </div>
              ${amountStr ? `<span class="scan-card-amount">${escapeHtml(amountStr)}</span>` : ""}
            </div>
            <div class="scan-card-meta">
              <span class="scan-card-vendor">${escapeHtml(vendorLabel)}</span>
              <span>·</span>
              <span class="scan-card-date">${escapeHtml(dateLabel)}</span>
            </div>
            <div class="scan-card-bottom">
              <span class="folder-chip">${escapeHtml(scan.folder || "Unassigned")}</span>
              <div class="scan-card-right-meta">
                ${confPct > 0 ? `<span class="conf-pill ${confClass}">${confPct}%</span>` : ""}
                <span>${escapeHtml(formatRelativeTime(scan.scanned_at))}</span>
              </div>
            </div>
            ${snippetHtml}
          </div>
        `;
      })
      .join("");
  }

  function highlightSelectedCard() {
    document.querySelectorAll(".scan-card").forEach((el) => {
      const id = Number(el.dataset.id);
      const isSel = id === state.selectedId;
      el.classList.toggle("selected", isSel);
      el.setAttribute("aria-selected", String(isSel));
    });
  }

  // ─── Rendering: Preview Pane ────────────────────────────────────────────────

  function renderPreview(scan) {
    $("preview-empty").style.display = "none";
    $("preview-toolbar").style.display = "flex";
    $("preview-stage").style.display = "flex";

    const folderDisplay = scan.status === "filed" ? scan.folder : `Review → ${scan.folder}`;
    $("preview-folder").textContent = folderDisplay;
    $("preview-filename").textContent = scan.current_filename;
    $("preview-filename").title = scan.current_filename;

    const fileUrl = `/api/scans/${scan.id}/file?t=${encodeURIComponent(scan.updated_at || Date.now())}`;

    const frameWrap = $("preview-frame-wrap");
    if (!scan.drive_file_id) {
      frameWrap.innerHTML = `<div class="empty-state"><h2>No Google Drive file linked</h2></div>`;
    } else if ((scan.mime_type || "").startsWith("image/")) {
      frameWrap.innerHTML = `<img class="preview-image" src="${fileUrl}" alt="${escapeHtml(scan.current_filename)}" />`;
    } else {
      frameWrap.innerHTML = `<iframe class="preview-iframe" src="${fileUrl}#navpanes=0&view=FitH" title="${escapeHtml(scan.current_filename)}"></iframe>`;
    }

    const ocrEl = $("ocr-text-body");
    const rawText = (scan.extracted_text || "").trim();
    if (!rawText) {
      ocrEl.textContent = "No embedded text extracted from this scan yet.";
    } else if (state.filters.q.trim()) {
      const tokens = state.filters.q
        .trim()
        .split(/\s+/)
        .filter((t) => t.length >= 2)
        .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      let html = escapeHtml(rawText);
      if (tokens.length > 0) {
        const re = new RegExp(`(${tokens.join("|")})`, "gi");
        html = html.replace(re, "<mark>$1</mark>");
      }
      ocrEl.innerHTML = html;
    } else {
      ocrEl.textContent = rawText;
    }

    applyPreviewMode();
  }

  function applyPreviewMode() {
    const isDoc = state.previewMode === "doc";
    $("view-doc-btn").classList.toggle("active", isDoc);
    $("view-ocr-btn").classList.toggle("active", !isDoc);
    $("preview-frame-wrap").style.display = isDoc ? "flex" : "none";
    $("ocr-viewer").classList.toggle("active", !isDoc);
  }

  // ─── Rendering: Inspector Pane ──────────────────────────────────────────────

  function renderInspector(scan) {
    $("inspector-empty").style.display = "none";
    $("inspector-form").style.display = "flex";
    $("inspector-actions").hidden = false;

    const confPct = Math.round((scan.confidence || 0) * 100);

    const folders = state.stats.configured_folders || [];
    const folderSel = $("f-folder");
    folderSel.innerHTML = folders
      .map((f) => `<option value="${escapeHtml(f.name)}">${escapeHtml(f.name)}</option>`)
      .join("");
    if (scan.folder && !folders.some((f) => f.name === scan.folder)) {
      folderSel.insertAdjacentHTML(
        "beforeend",
        `<option value="${escapeHtml(scan.folder)}">${escapeHtml(scan.folder)}</option>`
      );
    }
    folderSel.value = scan.folder || (folders[0] ? folders[0].name : "");
    renderQuickFolderPills(folderSel.value);
    renderFolderSuggestion();

    const { stem, ext } = splitFilename(scan.current_filename || "scan.pdf");
    $("f-filename").value = stem;
    $("f-ext").textContent = ext;

    $("f-date").value = scan.document_date || "";
    $("f-tax-year").value = scan.tax_year ?? "";
    $("f-vendor").value = scan.vendor || "";
    $("f-title").value = scan.title || "";
    $("f-amount").value = formatAmountInput(scan.amount);
    $("f-summary").value = scan.summary || "";
    $("f-notes").value = scan.notes || "";

    state.tags = Array.isArray(scan.tags) ? [...scan.tags] : [];
    renderTagChips();

    $("ai-confidence-text").textContent = confPct > 0 ? `${confPct}% confidence` : "Not analyzed";
    $("ai-reasoning-text").textContent = scan.ai_reasoning || scan.error_message || "No AI notes recorded.";
    $("ai-disk-path").textContent = scan.drive_path || "";
    renderPagesActions(scan);

    const primaryBtn = $("primary-save-btn");
    const secondaryBtn = $("secondary-save-btn");
    if (scan.status === "needs_review") {
      primaryBtn.textContent = "Approve & File";
      secondaryBtn.textContent = "Save Draft";
    } else {
      primaryBtn.textContent = "Save & Update in Drive";
      secondaryBtn.textContent = "Move to Review";
    }

    state.dirty = false;
  }

  // A filed scan keeps its folder when it is re-analyzed. If the new analysis
  // points somewhere else, offer it; the file moves only when the user saves.
  function renderFolderSuggestion() {
    const scan = state.selectedScan;
    const folderSel = $("f-folder");
    const suggested = scan && scan.status === "filed" ? scan.suggested_folder : "";
    const offer =
      Boolean(suggested) &&
      suggested !== scan.folder &&
      suggested !== folderSel.value &&
      Array.from(folderSel.options).some((o) => o.value === suggested);
    $("folder-suggestion-name").textContent = offer ? suggested : "";
    $("folder-suggestion").hidden = !offer;
  }

  function renderQuickFolderPills(activeFolder) {
    const folders = state.stats.configured_folders || [];
    $("folder-quick-pills").innerHTML = folders
      .map(
        (f) => `
        <button
          type="button"
          class="folder-pill ${f.name === activeFolder ? "active" : ""}"
          data-folder="${escapeHtml(f.name)}"
          title="${escapeHtml(f.description || f.name)}"
        >${escapeHtml(f.name)}</button>
      `
      )
      .join("");
  }

  function renderTagChips() {
    const box = $("tags-box");
    const input = $("tag-input");
    box.querySelectorAll(".tag-chip").forEach((el) => el.remove());
    state.tags.forEach((tag, idx) => {
      const chip = document.createElement("span");
      chip.className = "tag-chip";
      chip.innerHTML = `${escapeHtml(tag)} <button type="button" data-idx="${idx}" aria-label="Remove tag">&times;</button>`;
      box.insertBefore(chip, input);
    });
  }

  function addTag(raw) {
    const cleaned = raw
      .trim()
      .toLowerCase()
      .replace(/\s+/g, "-")
      .replace(/[^a-z0-9-_]/g, "");
    if (!cleaned || state.tags.includes(cleaned)) return;
    state.tags.push(cleaned);
    state.dirty = true;
    renderTagChips();
  }

  function gatherInspectorPayload() {
    const stem = $("f-filename").value.trim();
    const ext = $("f-ext").textContent || ".pdf";
    const amountRaw = $("f-amount").value.trim();
    const yearRaw = $("f-tax-year").value.trim();

    return {
      folder: $("f-folder").value,
      current_filename: `${stem}${ext}`,
      document_date: $("f-date").value.trim(),
      vendor: $("f-vendor").value.trim(),
      title: $("f-title").value.trim(),
      amount: amountRaw === "" ? null : Number(Number(amountRaw).toFixed(2)),
      tax_year: yearRaw === "" ? null : Number.parseInt(yearRaw, 10),
      tags: [...state.tags],
      summary: $("f-summary").value.trim(),
      notes: $("f-notes").value.trim(),
    };
  }

  async function saveScan({ approve = false, moveToReview = false } = {}) {
    if (!state.selectedScan) return;
    const scanId = state.selectedScan.id;
    const payload = gatherInspectorPayload();
    if (moveToReview) {
      payload.status = "needs_review";
    }

    const primaryBtn = $("primary-save-btn");
    const secondaryBtn = $("secondary-save-btn");
    primaryBtn.disabled = true;
    secondaryBtn.disabled = true;

    try {
      const endpoint = approve ? `/api/scans/${scanId}/approve` : `/api/scans/${scanId}`;
      const method = approve ? "POST" : "PATCH";
      const updated = await api(endpoint, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      state.selectedScan = updated;
      state.dirty = false;

      if (approve) {
        toast(`Filed in Google Drive: ${updated.folder}/${updated.current_filename}`, "success");
      } else if (moveToReview) {
        toast("Moved to _NeedsReview in Google Drive", "info");
      } else {
        toast(`Updated in Google Drive: ${updated.folder}/${updated.current_filename}`, "success");
      }

      await refreshStats();
      await loadScans({ preserveSelection: true });

      if (approve && state.filters.status === "needs_review") {
        if (state.scans.length > 0) {
          await selectScan(state.scans[0].id);
        } else {
          clearSelection();
        }
      } else if (state.selectedId === updated.id) {
        renderPreview(updated);
        renderInspector(updated);
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      primaryBtn.disabled = false;
      secondaryBtn.disabled = false;
    }
  }

  // ─── Settings & Google Drive OAuth Modal ────────────────────────────────────

  function renderDriveConnectionUI(drive) {
    const card = $("drive-conn-card");
    const title = $("drive-conn-title");
    const sub = $("drive-conn-sub");
    const syncBtn = $("drive-sync-btn");
    const discBtn = $("drive-disconnect-btn");
    const oauthBox = $("drive-oauth-box");
    const clientStatus = $("drive-client-status");

    if (drive?.connected) {
      card.classList.add("connected");
      title.textContent = `Connected to Google Drive`;
      sub.textContent = `Signed in as ${drive.user_email || "Google Account"}. All scans are stored and moved directly in your Google Drive.`;
      syncBtn.style.display = "inline-flex";
      discBtn.style.display = "inline-flex";
      oauthBox.style.display = "none";
    } else {
      card.classList.remove("connected");
      title.textContent = "Not connected to Google Drive";
      sub.textContent = "Complete the 2-step OAuth setup below so ScanDesk can watch ScanSnap Cloud and file scans into Google Drive.";
      syncBtn.style.display = "none";
      discBtn.style.display = "none";
      oauthBox.style.display = "block";
    }

    clientStatus.textContent = drive?.has_client_credentials
      ? `Saved OAuth client: ${drive.client_id_masked}`
      : "No OAuth credentials saved yet.";
    $("drive-start-auth-btn").disabled = !drive?.has_client_credentials;
  }

  async function openSettings(tab = "drive") {
    try {
      const s = await api("/api/settings");
      state.settings = s;

      renderDriveConnectionUI(s.drive);

      $("s-drive-inbox").value = s.drive_inbox_folder || "ScanSnap";
      $("s-drive-inbox-id").value = s.drive_inbox_folder_id || "";
      $("s-drive-archive").value = s.drive_archive_folder || "Scans Archive";
      $("s-drive-archive-id").value = s.drive_archive_folder_id || "";
      $("s-poll").value = s.poll_interval_seconds || 15;
      $("inbox-picker-list").style.display = "none";
      $("archive-picker-list").style.display = "none";

      $("s-api-key").value = "";
      $("s-api-status").textContent = s.has_api_key
        ? `Active key: ${s.gemini_api_key_masked}${s.using_env_api_key ? " (from GEMINI_API_KEY env var)" : ""}. Leave blank to keep current key.`
        : "No key configured. Get a key at aistudio.google.com.";

      const modelSel = $("s-model");
      if (![...modelSel.options].some((o) => o.value === s.gemini_model)) {
        modelSel.insertAdjacentHTML(
          "beforeend",
          `<option value="${escapeHtml(s.gemini_model)}">${escapeHtml(s.gemini_model)}</option>`
        );
      }
      modelSel.value = s.gemini_model;

      $("s-autofile").checked = Boolean(s.auto_file_enabled);
      const pct = Math.round((s.confidence_threshold ?? 0.8) * 100);
      $("s-threshold").value = pct;
      $("s-threshold-val").textContent = `${pct}%`;
      $("s-template").value = s.filename_template || "{date}_{vendor}_{title}";
      $("guide-inbox-path").textContent = `My Drive / ${s.drive_inbox_folder || "ScanSnap"}`;

      renderFolderRuleEditor(s.folders || []);
      switchModalTab(tab);
      $("settings-modal").classList.add("open");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function closeSettings() {
    $("settings-modal").classList.remove("open");
  }

  function switchModalTab(tabName) {
    document.querySelectorAll(".modal-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.modalTab === tabName);
    });
    document.querySelectorAll(".modal-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `modal-panel-${tabName}`);
    });
  }

  async function browseDriveFolders(targetInputId, targetHiddenId, listElId) {
    const listEl = $(listElId);
    listEl.style.display = "flex";
    listEl.innerHTML = `<span class="help-text" style="margin:0;">Loading Google Drive folders…</span>`;
    try {
      const data = await api("/api/drive/folders?parent_id=root");
      const folders = data.folders || [];
      if (folders.length === 0) {
        listEl.innerHTML = `<span class="help-text" style="margin:0;">No folders found in My Drive root — type any folder name above and ScanDesk will create it automatically.</span>`;
        return;
      }
      listEl.innerHTML = folders
        .map(
          (f) =>
            `<button type="button" class="folder-pill" data-id="${escapeHtml(f.id)}" data-name="${escapeHtml(f.name)}">${escapeHtml(f.name)}</button>`
        )
        .join("");

      listEl.onclick = (e) => {
        const btn = e.target.closest(".folder-pill");
        if (!btn) return;
        $(targetInputId).value = btn.dataset.name;
        $(targetHiddenId).value = btn.dataset.id;
        listEl.style.display = "none";
        toast(`Selected Google Drive folder "${btn.dataset.name}"`, "info");
      };
    } catch (err) {
      listEl.innerHTML = `<span class="help-text" style="margin:0; color:var(--danger);">${escapeHtml(err.message)}</span>`;
    }
  }

  function renderFolderRuleEditor(folders) {
    const container = $("folder-rule-list");
    container.innerHTML = "";
    folders.forEach((f) => appendFolderRuleRow(f.name, f.description || ""));
  }

  function appendFolderRuleRow(name = "", description = "") {
    const row = document.createElement("div");
    row.className = "folder-rule-row";
    row.innerHTML = `
      <input class="input fr-name" type="text" placeholder="Folder name (e.g. Taxes)" value="${escapeHtml(name)}" required />
      <input class="input fr-desc" type="text" placeholder="AI hint: what documents belong in this folder?" value="${escapeHtml(description)}" />
      <button class="btn btn-icon btn-danger-ghost fr-remove" type="button" title="Remove folder" aria-label="Remove folder">&times;</button>
    `;
    row.querySelector(".fr-remove").addEventListener("click", () => {
      if ($("folder-rule-list").children.length <= 1) {
        toast("At least one destination folder is required.", "error");
        return;
      }
      row.remove();
    });
    $("folder-rule-list").appendChild(row);
  }

  async function saveSettings(evt) {
    evt.preventDefault();
    const folders = [...document.querySelectorAll(".folder-rule-row")]
      .map((row) => ({
        name: row.querySelector(".fr-name").value.trim(),
        description: row.querySelector(".fr-desc").value.trim(),
      }))
      .filter((f) => f.name.length > 0);

    if (folders.length === 0) {
      toast("Please add at least one destination folder.", "error");
      return;
    }

    const payload = {
      drive_inbox_folder: $("s-drive-inbox").value.trim() || "ScanSnap",
      drive_inbox_folder_id: $("s-drive-inbox-id").value.trim(),
      drive_archive_folder: $("s-drive-archive").value.trim() || "Scans Archive",
      drive_archive_folder_id: $("s-drive-archive-id").value.trim(),
      review_subfolder: state.settings?.review_subfolder || "_NeedsReview",
      poll_interval_seconds: Math.max(5, Number.parseInt($("s-poll").value || "15", 10)),
      gemini_api_key: $("s-api-key").value.trim() || null,
      gemini_model: $("s-model").value,
      confidence_threshold: Number($("s-threshold").value) / 100,
      auto_file_enabled: $("s-autofile").checked,
      filename_template: $("s-template").value.trim() || "{date}_{vendor}_{title}",
      folders,
    };

    const saveBtn = $("settings-save-btn");
    saveBtn.disabled = true;
    try {
      state.settings = await api("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      closeSettings();
      toast("Settings saved & Google Drive folders synced", "success");
      await refreshStats();
      if (state.selectedScan) {
        renderInspector(state.selectedScan);
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      saveBtn.disabled = false;
    }
  }

  // ─── Adding Pages: Merge Into Another Scan, Add Pages From a File ───────────

  const PDF_MIME = "application/pdf";
  const combine = { target: null, searchTimer: null, searchSeq: 0, busy: false };

  function isPdfScan(scan) {
    return Boolean(scan && scan.drive_file_id) && (scan.mime_type || PDF_MIME) === PDF_MIME;
  }

  function pagesLabel(count) {
    const n = Number(count) || 0;
    return `${n} page${n === 1 ? "" : "s"}`;
  }

  function renderPagesActions(scan) {
    const isPdf = isPdfScan(scan);
    $("pages-actions").hidden = !isPdf;
    $("merge-btn").hidden = !isPdf;
    $("add-pages-btn").hidden = !isPdf;
    $("pages-count-text").textContent = pagesLabel(scan.page_count);
  }

  function chosenPosition(name) {
    const picked = document.querySelector(`input[name="${name}"]:checked`);
    return picked ? picked.value : "end";
  }

  function resetPosition(name) {
    document.querySelectorAll(`input[name="${name}"]`).forEach((radio) => {
      radio.checked = radio.value === "end";
    });
  }

  function showCombineError(id, message) {
    $(id).textContent = message || "";
    $(id).hidden = !message;
  }

  function canStartCombining() {
    if (!isPdfScan(state.selectedScan)) return false;
    if (state.dirty) {
      toast("Save your edits to this scan before adding pages.", "error");
      return false;
    }
    return true;
  }

  function versionNote(kept) {
    return kept
      ? "The earlier version is kept in Google Drive's version history."
      : "The earlier version was not kept.";
  }

  async function showCombinedScan(target) {
    state.dirty = false;
    state.selectedId = target.id;
    state.selectedScan = target;
    renderPreview(target);
    renderInspector(target);
    await refreshStats();
    await loadScans({ preserveSelection: true });
    highlightSelectedCard();
  }

  // Merge into…

  function openMergeDialog() {
    if (!canStartCombining()) return;
    combine.target = null;
    $("merge-source-name").textContent = state.selectedScan.current_filename;
    $("merge-search").value = "";
    resetPosition("merge-position");
    showCombineError("merge-error", "");
    renderMergeSummary();
    $("merge-modal").classList.add("open");
    $("merge-search").focus();
    searchMergeTargets();
  }

  function closeMergeDialog() {
    if (combine.busy) return;
    $("merge-modal").classList.remove("open");
  }

  async function searchMergeTargets() {
    const source = state.selectedScan;
    if (!source) return;
    const seq = ++combine.searchSeq;
    const params = new URLSearchParams({ limit: "50", sort: "scanned_desc" });
    const q = $("merge-search").value.trim();
    if (q) params.set("q", q);
    const box = $("merge-results");
    try {
      const data = await api(`/api/scans?${params.toString()}`);
      if (seq !== combine.searchSeq) return; // a newer search has replaced this one
      const candidates = (data.items || []).filter((s) => s.id !== source.id && isPdfScan(s));
      if (candidates.length === 0) {
        box.innerHTML = `<div class="merge-results-note">${
          q ? "No other PDF scans match." : "There are no other PDF scans to merge into."
        }</div>`;
        return;
      }
      box.innerHTML = candidates
        .map((s) => {
          const where = s.status === "filed" ? s.folder : `Review → ${s.folder}`;
          const meta = [where, pagesLabel(s.page_count), s.document_date].filter(Boolean).join(" · ");
          const selected = combine.target && combine.target.id === s.id;
          return `
            <button type="button" class="merge-result ${selected ? "selected" : ""}" role="option"
              aria-selected="${selected ? "true" : "false"}" data-id="${s.id}">
              <span class="merge-result-name">${escapeHtml(s.current_filename)}</span>
              <span class="merge-result-meta">${escapeHtml(meta)}</span>
            </button>`;
        })
        .join("");
      box.querySelectorAll(".merge-result").forEach((btn) => {
        btn.addEventListener("click", () => {
          combine.target = candidates.find((s) => s.id === Number(btn.dataset.id)) || null;
          box.querySelectorAll(".merge-result").forEach((other) => {
            const on = other === btn;
            other.classList.toggle("selected", on);
            other.setAttribute("aria-selected", on ? "true" : "false");
          });
          showCombineError("merge-error", "");
          renderMergeSummary();
        });
      });
    } catch (err) {
      if (seq !== combine.searchSeq) return;
      box.innerHTML = `<div class="merge-results-note">${escapeHtml(err.message)}</div>`;
    }
  }

  function renderMergeSummary() {
    const source = state.selectedScan;
    const target = combine.target;
    $("merge-submit-btn").disabled = !target || combine.busy;
    $("merge-summary").hidden = !target;
    if (!source || !target) return;
    const where = chosenPosition("merge-position") === "start" ? "at the beginning of" : "at the end of";
    $("merge-summary").textContent =
      `The ${pagesLabel(source.page_count)} of "${source.current_filename}" will be added ${where} ` +
      `"${target.current_filename}". "${source.current_filename}" will stop being a separate scan, ` +
      `and its file will be moved to Google Drive Trash.`;
  }

  async function submitMerge() {
    const source = state.selectedScan;
    const target = combine.target;
    if (!source || !target || combine.busy) return;
    const btn = $("merge-submit-btn");
    combine.busy = true;
    btn.disabled = true;
    btn.textContent = "Merging…";
    showCombineError("merge-error", "");
    try {
      const result = await api(`/api/scans/${source.id}/merge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_id: target.id, position: chosenPosition("merge-position") }),
      });
      combine.busy = false;
      closeMergeDialog();
      await showCombinedScan(result.target);
      toast(
        `Merged into "${result.target.current_filename}". ${versionNote(result.previous_version_kept)}`,
        "success",
        7000
      );
      if (result.warning) toast(result.warning, "error", 20000);
    } catch (err) {
      showCombineError("merge-error", err.message);
    } finally {
      combine.busy = false;
      btn.textContent = "Merge";
      btn.disabled = !combine.target;
    }
  }

  // Add pages

  function openAddPagesDialog() {
    if (!canStartCombining()) return;
    $("add-pages-target-name").textContent = state.selectedScan.current_filename;
    $("add-pages-file").value = "";
    $("add-pages-submit-btn").disabled = true;
    resetPosition("add-pages-position");
    showCombineError("add-pages-error", "");
    $("add-pages-modal").classList.add("open");
    $("add-pages-file").focus();
  }

  function closeAddPagesDialog() {
    if (combine.busy) return;
    $("add-pages-modal").classList.remove("open");
  }

  async function submitAddPages() {
    const target = state.selectedScan;
    const file = $("add-pages-file").files[0];
    if (!target || !file || combine.busy) return;
    const btn = $("add-pages-submit-btn");
    const form = new FormData();
    form.append("file", file);
    form.append("position", chosenPosition("add-pages-position"));
    combine.busy = true;
    btn.disabled = true;
    btn.textContent = "Adding…";
    showCombineError("add-pages-error", "");
    try {
      const result = await api(`/api/scans/${target.id}/pages`, { method: "POST", body: form });
      combine.busy = false;
      closeAddPagesDialog();
      await showCombinedScan(result.target);
      toast(
        `Added the pages of "${file.name}". ${versionNote(result.previous_version_kept)}`,
        "success",
        7000
      );
    } catch (err) {
      showCombineError("add-pages-error", err.message);
    } finally {
      combine.busy = false;
      btn.textContent = "Add pages";
      btn.disabled = !$("add-pages-file").files[0];
    }
  }

  function bindCombineEvents() {
    $("merge-btn").addEventListener("click", openMergeDialog);
    $("merge-close-btn").addEventListener("click", closeMergeDialog);
    $("merge-cancel-btn").addEventListener("click", closeMergeDialog);
    $("merge-modal").addEventListener("click", (e) => {
      if (e.target === $("merge-modal")) closeMergeDialog();
    });
    $("merge-search").addEventListener("input", () => {
      clearTimeout(combine.searchTimer);
      combine.searchTimer = setTimeout(searchMergeTargets, 200);
    });
    document.querySelectorAll('input[name="merge-position"]').forEach((radio) => {
      radio.addEventListener("change", renderMergeSummary);
    });
    $("merge-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitMerge();
    });

    $("add-pages-btn").addEventListener("click", openAddPagesDialog);
    $("add-pages-close-btn").addEventListener("click", closeAddPagesDialog);
    $("add-pages-cancel-btn").addEventListener("click", closeAddPagesDialog);
    $("add-pages-modal").addEventListener("click", (e) => {
      if (e.target === $("add-pages-modal")) closeAddPagesDialog();
    });
    $("add-pages-file").addEventListener("change", () => {
      $("add-pages-submit-btn").disabled = !$("add-pages-file").files[0];
      showCombineError("add-pages-error", "");
    });
    $("add-pages-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitAddPages();
    });
  }

  // ─── File Upload & Drag-and-Drop ────────────────────────────────────────────

  async function uploadFiles(fileList) {
    const files = [...fileList];
    if (files.length === 0) return;

    toast(`Uploading ${files.length} scan${files.length > 1 ? "s" : ""} to Google Drive…`, "info");
    let lastRecord = null;
    let successCount = 0;

    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      try {
        lastRecord = await api("/api/scans/upload", { method: "POST", body: form });
        successCount += 1;
      } catch (err) {
        toast(`${file.name}: ${err.message}`, "error");
      }
    }

    if (successCount > 0) {
      toast(
        successCount === 1 && lastRecord
          ? lastRecord.status === "filed"
            ? `Auto-filed in Google Drive: ${lastRecord.folder}/${lastRecord.current_filename}`
            : `Queued "${lastRecord.current_filename}" in Drive _NeedsReview`
          : `Uploaded & processed ${successCount} scans`,
        "success"
      );
      await refreshStats();
      await loadScans({ preserveSelection: false });
      if (lastRecord) {
        await selectScan(lastRecord.id);
      }
    }
  }

  // ─── Event Wiring ───────────────────────────────────────────────────────────

  let searchTimer = null;

  function wireEvents() {
    const searchInput = $("search-input");
    const searchClear = $("search-clear");
    const searchKbd = $("search-kbd");

    function syncSearchChrome() {
      const hasText = Boolean(searchInput.value);
      searchClear.classList.toggle("visible", hasText);
      searchKbd.style.display = hasText ? "none" : "inline-block";
    }

    searchInput.addEventListener("input", () => {
      syncSearchChrome();
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.filters.q = searchInput.value;
        loadScans({ preserveSelection: true, autoSelect: false });
      }, 180);
    });

    searchClear.addEventListener("click", () => {
      searchInput.value = "";
      state.filters.q = "";
      syncSearchChrome();
      loadScans({ preserveSelection: true, autoSelect: false });
      searchInput.focus();
    });

    document.querySelectorAll("#status-filter-tabs .status-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#status-filter-tabs .status-tab").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-selected", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        state.filters.status = btn.dataset.status;
        loadScans({ preserveSelection: true });
      });
    });

    $("filter-toggle-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      setFilterPanelOpen($("filter-panel").hidden);
    });

    document.addEventListener("click", (e) => {
      if (!$("filter-panel").hidden && !$("filter-menu-wrap").contains(e.target)) {
        setFilterPanelOpen(false);
      }
    });

    $("filter-reset-btn").addEventListener("click", () => {
      state.filters.folder = "all";
      state.filters.tax_year = "";
      state.filters.sort = "scanned_desc";
      $("filter-folder").value = "all";
      $("filter-year").value = "";
      $("filter-sort").value = "scanned_desc";
      updateFilterIndicator();
      loadScans({ preserveSelection: true });
    });

    $("filter-folder").addEventListener("change", (e) => {
      state.filters.folder = e.target.value;
      updateFilterIndicator();
      loadScans({ preserveSelection: true });
    });

    $("filter-year").addEventListener("change", (e) => {
      state.filters.tax_year = e.target.value;
      updateFilterIndicator();
      loadScans({ preserveSelection: true });
    });

    $("filter-sort").addEventListener("change", (e) => {
      state.filters.sort = e.target.value;
      updateFilterIndicator();
      loadScans({ preserveSelection: true });
    });

    $("scan-list").addEventListener("click", (e) => {
      const card = e.target.closest(".scan-card");
      if (!card) return;
      const id = Number(card.dataset.id);
      if (id !== state.selectedId) {
        selectScan(id);
      }
    });

    $("view-doc-btn").addEventListener("click", () => {
      state.previewMode = "doc";
      applyPreviewMode();
    });
    $("view-ocr-btn").addEventListener("click", () => {
      state.previewMode = "ocr";
      applyPreviewMode();
    });
    $("copy-ocr-btn").addEventListener("click", async () => {
      if (!state.selectedScan?.extracted_text) return;
      await navigator.clipboard.writeText(state.selectedScan.extracted_text);
      toast("Extracted text copied to clipboard", "success");
    });

    const form = $("inspector-form");
    form.addEventListener("input", () => {
      state.dirty = true;
    });
    form.addEventListener("change", () => {
      state.dirty = true;
    });

    $("f-amount").addEventListener("blur", (e) => {
      const formatted = formatAmountInput(e.target.value.trim());
      if (formatted !== e.target.value) {
        e.target.value = formatted;
      }
    });

    $("f-folder").addEventListener("change", (e) => {
      renderQuickFolderPills(e.target.value);
      renderFolderSuggestion();
    });
    $("folder-quick-pills").addEventListener("click", (e) => {
      const pill = e.target.closest(".folder-pill");
      if (!pill) return;
      $("f-folder").value = pill.dataset.folder;
      renderQuickFolderPills(pill.dataset.folder);
      renderFolderSuggestion();
      state.dirty = true;
    });
    $("folder-suggestion-apply").addEventListener("click", () => {
      const suggested = state.selectedScan?.suggested_folder;
      if (!suggested) return;
      $("f-folder").value = suggested;
      renderQuickFolderPills(suggested);
      renderFolderSuggestion();
      state.dirty = true;
    });

    $("auto-format-btn").addEventListener("click", () => {
      const parts = [];
      const dt = $("f-date").value.trim();
      const vendor = $("f-vendor").value.trim().replace(/\s+/g, "-");
      const title = $("f-title").value.trim().replace(/\s+/g, "-");
      if (dt) parts.push(dt);
      if (vendor) parts.push(vendor);
      if (title) parts.push(title);
      if (parts.length > 0) {
        $("f-filename").value = parts.join("_").replace(/[<>:"/\\|?*]+/g, "-");
        state.dirty = true;
      }
    });

    const tagInput = $("tag-input");
    $("tags-box").addEventListener("click", (e) => {
      const rmBtn = e.target.closest("button[data-idx]");
      if (rmBtn) {
        state.tags.splice(Number(rmBtn.dataset.idx), 1);
        state.dirty = true;
        renderTagChips();
        return;
      }
      tagInput.focus();
    });
    tagInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === ",") {
        e.preventDefault();
        if (tagInput.value.trim()) {
          addTag(tagInput.value);
          tagInput.value = "";
        }
      } else if (e.key === "Backspace" && !tagInput.value && state.tags.length > 0) {
        state.tags.pop();
        state.dirty = true;
        renderTagChips();
      }
    });
    tagInput.addEventListener("blur", () => {
      if (tagInput.value.trim()) {
        addTag(tagInput.value);
        tagInput.value = "";
      }
    });

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!state.selectedScan) return;
      saveScan({ approve: state.selectedScan.status === "needs_review" });
    });

    $("secondary-save-btn").addEventListener("click", () => {
      if (!state.selectedScan) return;
      if (state.selectedScan.status === "needs_review") {
        saveScan({ approve: false });
      } else {
        saveScan({ approve: false, moveToReview: true });
      }
    });

    $("reanalyze-btn").addEventListener("click", async () => {
      if (!state.selectedScan) return;
      const btn = $("reanalyze-btn");
      btn.disabled = true;
      btn.classList.add("is-busy");
      btn.title = "Analyzing…";
      try {
        const updated = await api(`/api/scans/${state.selectedScan.id}/reanalyze`, {
          method: "POST",
        });
        state.selectedScan = updated;
        state.dirty = false;
        renderPreview(updated);
        renderInspector(updated);
        await refreshStats();
        await loadScans({ preserveSelection: true });
        toast("Re-analyzed with Gemini", "success");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.classList.remove("is-busy");
        btn.title = "Re-analyze with Gemini";
      }
    });

    bindCombineEvents();

    $("delete-btn").addEventListener("click", async () => {
      if (!state.selectedScan) return;
      const name = state.selectedScan.current_filename;
      if (!window.confirm(`Move "${name}" to Google Drive Trash and remove it from ScanDesk?`)) return;
      try {
        await api(`/api/scans/${state.selectedScan.id}?trash_in_drive=true`, { method: "DELETE" });
        toast(`Moved ${name} to Google Drive Trash`, "info");
        state.dirty = false;
        state.selectedId = null;
        await refreshStats();
        await loadScans({ preserveSelection: false });
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Top-bar Drive Sync Icon: Sync now if connected, else open Google Drive settings
    $("watcher-pill").addEventListener("click", async () => {
      if (!state.stats.drive_connected) {
        openSettings("drive");
        return;
      }
      const btn = $("watcher-pill");
      btn.classList.add("spinning");
      try {
        toast("Syncing Google Drive Inbox…", "info");
        const res = await api("/api/drive/sync", { method: "POST" });
        if (res.processed_count > 0) {
          toast(`Filed ${res.processed_count} new scan(s) from Google Drive`, "success");
          await refreshStats();
          await loadScans({ preserveSelection: true });
        } else {
          toast("Google Drive Inbox is up to date", "info");
          await refreshStats();
        }
      } catch (err) {
        toast(err.message, "error");
        await refreshStats().catch(() => {});
      } finally {
        btn.classList.remove("spinning");
      }
    });

    // Upload & Drag-and-Drop
    $("upload-btn").addEventListener("click", () => $("file-upload-input").click());
    $("file-upload-input").addEventListener("change", (e) => {
      if (e.target.files.length > 0) {
        uploadFiles(e.target.files);
        e.target.value = "";
      }
    });

    let dragCounter = 0;
    const overlay = $("drop-overlay");
    window.addEventListener("dragenter", (e) => {
      if (e.dataTransfer?.types?.includes("Files")) {
        dragCounter += 1;
        overlay.classList.add("active");
      }
    });
    window.addEventListener("dragleave", () => {
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0) overlay.classList.remove("active");
    });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      dragCounter = 0;
      overlay.classList.remove("active");
      if (e.dataTransfer?.files?.length) {
        uploadFiles(e.dataTransfer.files);
      }
    });

    // Settings modal navigation
    $("settings-btn").addEventListener("click", () => openSettings("drive"));
    $("setup-banner-btn").addEventListener("click", (e) =>
      openSettings(e.currentTarget.dataset.targetTab || "drive")
    );
    $("empty-drive-btn").addEventListener("click", () => openSettings("drive"));
    $("empty-setup-btn").addEventListener("click", () => openSettings("guide"));
    $("settings-close-btn").addEventListener("click", closeSettings);
    $("settings-cancel-btn").addEventListener("click", closeSettings);
    $("settings-modal").addEventListener("click", (e) => {
      if (e.target === $("settings-modal")) closeSettings();
    });
    document.querySelectorAll(".modal-tab").forEach((tabBtn) => {
      tabBtn.addEventListener("click", () => switchModalTab(tabBtn.dataset.modalTab));
    });
    $("s-threshold").addEventListener("input", (e) => {
      $("s-threshold-val").textContent = `${e.target.value}%`;
    });
    $("add-folder-rule-btn").addEventListener("click", () => appendFolderRuleRow("", ""));
    $("settings-form").addEventListener("submit", saveSettings);

    // Clear hidden explicit ID if user edits folder path text manually
    $("s-drive-inbox").addEventListener("input", () => {
      $("s-drive-inbox-id").value = "";
    });
    $("s-drive-archive").addEventListener("input", () => {
      $("s-drive-archive-id").value = "";
    });

    // Google Drive OAuth buttons inside Settings
    $("drive-upload-json-btn").addEventListener("click", () => $("drive-json-file").click());
    $("drive-json-file").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      try {
        const status = await api("/api/drive/credentials/upload", { method: "POST", body: form });
        renderDriveConnectionUI(status);
        toast("Google OAuth credentials.json saved!", "success");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        e.target.value = "";
      }
    });

    $("drive-save-creds-btn").addEventListener("click", async () => {
      const cid = $("drive-client-id").value.trim();
      const csec = $("drive-client-secret").value.trim();
      if (!cid || !csec) {
        toast("Enter both Client ID and Client Secret (or upload credentials.json).", "error");
        return;
      }
      try {
        const status = await api("/api/drive/credentials", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client_id: cid, client_secret: csec }),
        });
        $("drive-client-id").value = "";
        $("drive-client-secret").value = "";
        renderDriveConnectionUI(status);
        toast("OAuth credentials saved — now click Open Google Sign-In.", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("drive-start-auth-btn").addEventListener("click", async () => {
      try {
        const res = await api("/api/drive/auth/start", { method: "POST" });
        window.open(res.auth_url, "_blank", "noopener");
        toast("Sign in on Google, then paste the redirected URL into Step 2.", "info");
        $("drive-redirect-input").focus();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("drive-finish-auth-btn").addEventListener("click", async () => {
      const raw = $("drive-redirect-input").value.trim();
      if (!raw) {
        toast("Paste the redirected http://127.0.0.1:8765/... URL from Google first.", "error");
        return;
      }
      const btn = $("drive-finish-auth-btn");
      btn.disabled = true;
      btn.textContent = "Connecting…";
      try {
        const status = await api("/api/drive/auth/finish", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ redirect_url_or_code: raw }),
        });
        $("drive-redirect-input").value = "";
        renderDriveConnectionUI(status);
        toast(`Connected Google Drive (${status.user_email || "ready"})!`, "success");
        await refreshStats();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Complete Connection";
      }
    });

    $("drive-sync-btn").addEventListener("click", async () => {
      try {
        const res = await api("/api/drive/sync", { method: "POST" });
        toast(
          res.processed_count > 0
            ? `Synced ${res.processed_count} scan(s) from Google Drive`
            : "Google Drive Inbox is up to date",
          "success"
        );
        await refreshStats();
        await loadScans({ preserveSelection: true });
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("drive-disconnect-btn").addEventListener("click", async () => {
      if (!window.confirm("Disconnect Google Drive from ScanDesk?")) return;
      try {
        const status = await api("/api/drive/disconnect", { method: "POST" });
        renderDriveConnectionUI(status);
        toast("Disconnected from Google Drive", "info");
        await refreshStats();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("pick-inbox-btn").addEventListener("click", () =>
      browseDriveFolders("s-drive-inbox", "s-drive-inbox-id", "inbox-picker-list")
    );
    $("pick-archive-btn").addEventListener("click", () =>
      browseDriveFolders("s-drive-archive", "s-drive-archive-id", "archive-picker-list")
    );

    // Keyboard shortcuts
    window.addEventListener("keydown", (e) => {
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      const inInput = tag === "input" || tag === "textarea" || tag === "select";

      if (e.key === "Escape") {
        if (!$("filter-panel").hidden) setFilterPanelOpen(false);
        if ($("settings-modal").classList.contains("open")) closeSettings();
        closeMergeDialog();
        closeAddPagesDialog();
        return;
      }

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        if (state.selectedScan && !document.querySelector(".modal-backdrop.open")) {
          e.preventDefault();
          saveScan({ approve: state.selectedScan.status === "needs_review" });
        }
        return;
      }

      if (e.key === "/" && !inInput) {
        e.preventDefault();
        searchInput.focus();
        searchInput.select();
        return;
      }

      if (!inInput && (e.key === "ArrowDown" || e.key === "ArrowUp") && state.scans.length > 0) {
        e.preventDefault();
        const curIdx = state.scans.findIndex((s) => s.id === state.selectedId);
        const nextIdx =
          e.key === "ArrowDown"
            ? Math.min(state.scans.length - 1, curIdx + 1)
            : Math.max(0, curIdx - 1);
        if (nextIdx >= 0 && state.scans[nextIdx].id !== state.selectedId) {
          selectScan(state.scans[nextIdx].id);
        }
      }
    });
  }

  async function init() {
    wireEvents();
    updateFilterIndicator();
    try {
      state.settings = await api("/api/settings");
      await refreshStats();
      await loadScans({ preserveSelection: false });
    } catch (err) {
      toast(`Failed to load ScanDesk: ${err.message}`, "error");
    }

    setInterval(() => {
      refreshStats().catch(() => {});
    }, 5000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
