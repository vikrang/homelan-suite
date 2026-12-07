(() => {
  "use strict";

  // ==================== Global State ====================
  const state = {
    view: "files",
    localInfo: null,
    devices: [],
    activeNodeId: "local",
    activePeerOffline: false,
    deferredPwaPrompt: null,
    drives: [],
    activeRootId: "",
    currentRelPath: "",
    breadcrumbs: [],
    items: [],
    searchMode: false,
    searchQuery: "",
    viewMode: localStorage.getItem("hl_viewMode") || "grid",
    sortBy: "name",
    sortDir: "asc",
    navHistory: [], // [{ nodeId, rootId, relPath }]
    navIndex: -1,
    selected: new Set(),
    clipboard: null, // { nodeId, rootId, items: [rel_path], mode: 'copy'|'move' }
    mediaFilter: "all",
    mediaMode: "folders", // folders | albums | artists | genres | all | consolidate | drive
    mediaContainerId: "lib",
    mediaSearch: "",
    mediaItems: [],
    mediaContainers: [],
    dlnaStatus: null,
    consDefaults: null,
    consScanResult: null,
    consSelectedIds: new Set(),
    previewGallery: [],
    previewIndex: -1,
    editingTextTarget: null,
    audioQueue: [],
    audioIndex: -1,
    audioRootId: "",
    audioNodeId: "local",
    audioLoop: "next", // "next" (auto-advance) | "one" (repeat track) | "off"
    audioModalOpen: false,
    audioMinimizing: false,
    audioVolume: Number(localStorage.getItem("hl_audio_vol") ?? "100"),
    audioMuted: false,
  };

  // ==================== Helpers ====================
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    const val = bytes / Math.pow(1024, i);
    return `${val >= 100 ? val.toFixed(0) : val >= 10 ? val.toFixed(1) : val.toFixed(2)} ${units[i]}`;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    } catch {
      return iso;
    }
  }

  function toast(msg, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("#toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function apiBase(nodeId = state.activeNodeId) {
    return !nodeId || nodeId === "local" ? "/api" : `/api/peer/${encodeURIComponent(nodeId)}`;
  }

  function directStreamUrl(rootId, relPath, download = false, nodeId = state.activeNodeId) {
    const params = new URLSearchParams({ root_id: rootId, rel_path: relPath });
    if (download) params.set("download", "true");
    // Use proxy URL so mixed-origin / iPad Safari never hits CORS issues
    return `${apiBase(nodeId)}/files/stream?${params.toString()}`;
  }

  async function apiFetch(path, options = {}, nodeId = state.activeNodeId) {
    const res = await fetch(`${apiBase(nodeId)}${path}`, { cache: "no-store", ...options });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        detail = err.detail || err.message || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    const ct = res.headers.get("content-type") || "";
    return ct.includes("application/json") ? res.json() : res;
  }

  function applyTheme(theme) {
    const t = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem("hl_theme", t);
    const sun = $("#themeIconSun");
    const moon = $("#themeIconMoon");
    if (sun && moon) {
      // Show Moon in light mode (click to switch to dark), Sun in dark mode (click to switch to light)
      sun.classList.toggle("hidden", t === "light");
      moon.classList.toggle("hidden", t === "dark");
    }
  }

  function iconForCategory(cat, isDir, size = 34) {
    const cls = isDir ? "ico-folder" : `ico-${cat || "other"}`;
    const base = `viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" class="${cls}"`;
    if (isDir) {
      return `<svg ${base}><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>`;
    }
    switch (cat) {
      case "image":
        return `<svg ${base}><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5L5 20"/></svg>`;
      case "video":
        return `<svg ${base}><rect x="2" y="4" width="20" height="16" rx="2"/><polygon points="10 9 15 12 10 15 10 9"/></svg>`;
      case "audio":
        return `<svg ${base}><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`;
      case "pdf":
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>`;
      case "comic":
      case "ebook":
        return `<svg ${base}><path d="M2 4h7a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H2z"/><path d="M22 4h-7a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h8z"/></svg>`;
      case "office":
        return `<svg ${base}><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="9" y1="9" x2="9" y2="21"/></svg>`;
      case "archive":
        return `<svg ${base}><path d="M21 8v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8"/><rect x="1" y="3" width="22" height="5" rx="1"/><line x1="10" y1="12" x2="14" y2="12"/></svg>`;
      case "text":
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/></svg>`;
      default:
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>`;
    }
  }

  function iconForDrive(kind) {
    const base = `viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"`;
    if (kind === "cloud") return `<svg ${base} class="ico-image"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>`;
    if (kind === "android") return `<svg ${base} class="ico-audio"><rect x="6" y="2" width="12" height="20" rx="2"/><line x1="11" y1="18" x2="13" y2="18"/></svg>`;
    if (kind === "pinned") return `<svg ${base} class="ico-folder"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>`;
    if (kind === "removable") return `<svg ${base} class="ico-archive"><rect x="6" y="4" width="12" height="14" rx="2"/><path d="M9 18v3h6v-3"/></svg>`;
    if (kind === "network") return `<svg ${base} class="ico-image"><circle cx="12" cy="12" r="9"/><path d="M2 12h20M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>`;
    return `<svg ${base} class="ico-folder"><rect x="3" y="5" width="18" height="14" rx="2"/><line x1="3" y1="14" x2="21" y2="14"/><circle cx="7" cy="16.5" r="0.8" fill="currentColor"/></svg>`;
  }

  // ==================== Bootstrap & Data Loading ====================
  async function loadLocalInfo() {
    try {
      const data = await apiFetch("/info", {}, "local");
      state.localInfo = data;
      const n = data.node;
      $("#hostBadge").textContent = `${n.node_name} • ${n.ip}`;
      const lanUrl = `http://${n.ip}:${n.port}`;
      $("#lanUrlText").textContent = lanUrl;
      $("#sysStatsBadge").textContent = `CPU ${Math.round(data.stats.cpu_percent)}% • RAM ${Math.round(data.stats.memory_percent)}%`;

      const jfBtn = $("#btnOpenJellyfin");
      if (n.jellyfin_url) {
        jfBtn.href = n.jellyfin_url;
        jfBtn.classList.remove("hidden");
      } else {
        jfBtn.classList.add("hidden");
      }
      renderArchiveCapabilities();
    } catch (e) {
      toast(`Failed to load node info: ${e.message}`, "error");
    }
  }

  function markActivePeerOffline(dev) {
    const wasOffline = state.activePeerOffline;
    state.activePeerOffline = true;
    state.drives = [];
    state.items = [];
    state.breadcrumbs = [];
    state.activeRootId = "";
    state.currentRelPath = "";
    state.selected.clear();
    updateSelectionBar();
    updateNavButtons();

    const name = dev?.name || "Remote Machine";
    $("#sidebarDrivesTitle").textContent = `${name} (Offline)`;
    $("#sidebarDrives").innerHTML = `<div class="muted" style="padding:8px;">${esc(name)} is offline.</div>`;
    const cloudEl = $("#sidebarClouds");
    if (cloudEl) cloudEl.innerHTML = `<div class="muted" style="padding:6px 4px; font-size:0.78rem;">Offline</div>`;
    $("#breadcrumbs").innerHTML = `<span class="crumb current">${esc(name)} — Offline</span>`;
    $("#subfolderPills").innerHTML = `<span class="muted" style="font-size:0.78rem;">Machine disconnected</span>`;
    $("#dirStatsSummary").textContent = "Offline";
    $("#drivesCardGrid").innerHTML = `<div class="panel-card" style="grid-column:1/-1;"><div class="muted">${esc(name)} is offline or sleeping.</div></div>`;

    const wakeBtn = dev?.mac
      ? `<button type="button" class="btn btn-success" id="btnOfflineWake">⚡ Wake ${esc(name)} (WOL)</button>`
      : "";
    $("#fileListContainer").className = "file-grid";
    $("#fileListContainer").innerHTML = `
      <div class="empty-state">
        <div style="font-size:2.2rem; margin-bottom:8px;">○</div>
        <h3 style="margin:0 0 6px;">${esc(name)} is Offline</h3>
        <p class="muted" style="margin:0 0 14px;">This machine disconnected or went to sleep. Its drives have been cleared so you don't see stale files.</p>
        <div class="card-actions" style="justify-content:center;">
          ${wakeBtn}
          <button type="button" class="btn btn-primary" id="btnOfflineSwitchLocal">Switch to This PC</button>
        </div>
      </div>`;

    const wb = $("#btnOfflineWake");
    if (wb && dev?.mac) wb.addEventListener("click", () => triggerWol(dev.mac, dev.ip));
    const sb = $("#btnOfflineSwitchLocal");
    if (sb) {
      sb.addEventListener("click", async () => {
        state.activeNodeId = "local";
        state.activePeerOffline = false;
        renderSidebarNodes();
        await loadDrives(false);
      });
    }
    if (!wasOffline) {
      toast(`${name} went offline — cleared its drives.`, "info");
    }
  }

  async function loadDevices() {
    try {
      const data = await apiFetch("/devices", {}, "local");
      state.devices = data.devices || [];
      renderSidebarNodes();
      renderDevicesPage();

      // Detect if the remote peer we are currently browsing went offline (or came back online!)
      if (state.activeNodeId && state.activeNodeId !== "local") {
        const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
        if (!activeDev || !activeDev.online) {
          markActivePeerOffline(activeDev);
        } else if (state.activePeerOffline && activeDev.online) {
          state.activePeerOffline = false;
          toast(`${activeDev.name} is back online! Loading its drives…`, "success");
          await loadDrives(false);
        }
      }
    } catch (e) {
      toast(`Device refresh failed: ${e.message}`, "error");
    }
  }

  async function loadDrives(preserveSelection = true) {
    if (state.activeNodeId !== "local") {
      const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
      if (activeDev && !activeDev.online) {
        markActivePeerOffline(activeDev);
        return;
      }
    }
    try {
      const data = await apiFetch("/drives");
      state.activePeerOffline = false;
      state.drives = data.drives || [];
      const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
      $("#sidebarDrivesTitle").textContent = activeDev ? `${activeDev.name} Drives` : "Storage Pool";

      if (!preserveSelection || !state.drives.some((d) => d.id === state.activeRootId)) {
        state.activeRootId = state.drives[0]?.id || "";
        state.currentRelPath = "";
      }
      renderSidebarDrives();
      renderDrivesPage();
      if (state.activeRootId) {
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } else {
        $("#fileListContainer").innerHTML = `<div class="empty-state">No drives detected on this machine.</div>`;
      }
    } catch (e) {
      if (state.activeNodeId !== "local" && /unreachable|502|failed to fetch/i.test(e.message)) {
        const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
        markActivePeerOffline(activeDev);
        return;
      }
      toast(`Could not read drives: ${e.message}`, "error");
    }
  }

  function updateNavButtons() {
    const backBtn = $("#btnNavBack");
    const fwdBtn = $("#btnNavForward");
    const upBtn = $("#btnNavUp");
    const stripUp = $("#btnStripUp");
    if (backBtn) backBtn.disabled = state.navIndex <= 0;
    if (fwdBtn) fwdBtn.disabled = state.navIndex < 0 || state.navIndex >= state.navHistory.length - 1;
    const hasParent = Boolean(state.currentRelPath);
    if (upBtn) upBtn.disabled = !hasParent;
    if (stripUp) stripUp.classList.toggle("hidden", !hasParent);
  }

  function closeCrumbDropdown() {
    document.querySelectorAll(".crumb-dropdown").forEach((d) => d.remove());
    document.querySelectorAll(".crumb-drop-btn.open").forEach((b) => b.classList.remove("open"));
  }

  async function loadDirectory(rootId, relPath = "", { pushHistory = true } = {}) {
    closeCrumbDropdown();
    state.activeRootId = rootId;
    state.currentRelPath = relPath;
    state.searchMode = false;
    state.selected.clear();
    updateSelectionBar();
    renderSidebarDrives();

    if (pushHistory) {
      const top = state.navHistory[state.navIndex];
      const same = top && top.nodeId === state.activeNodeId && top.rootId === rootId && top.relPath === relPath;
      if (!same) {
        state.navHistory = state.navHistory.slice(0, state.navIndex + 1);
        state.navHistory.push({ nodeId: state.activeNodeId, rootId, relPath });
        if (state.navHistory.length > 60) state.navHistory.shift();
        state.navIndex = state.navHistory.length - 1;
      }
    }
    updateNavButtons();

    try {
      const params = new URLSearchParams({ root_id: rootId, rel_path: relPath });
      const data = await apiFetch(`/files/list?${params.toString()}`);
      state.breadcrumbs = data.breadcrumbs || [];
      state.items = data.items || [];
      renderBreadcrumbs();
      renderDirNavStrip();
      renderFileList();
    } catch (e) {
      if (state.activeNodeId !== "local" && /unreachable|502|failed to fetch/i.test(e.message)) {
        const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
        markActivePeerOffline(activeDev);
        return;
      }
      if (/storage root not found/i.test(e.message)) {
        toast("That drive is no longer mounted — refreshing drives list…", "info");
        await loadDrives(false);
        return;
      }
      toast(`Cannot open folder: ${e.message}`, "error");
    }
  }

  async function navigateHistory(delta) {
    const nextIdx = state.navIndex + delta;
    if (nextIdx < 0 || nextIdx >= state.navHistory.length) return;
    const entry = state.navHistory[nextIdx];
    state.navIndex = nextIdx;
    if (entry.nodeId !== state.activeNodeId) {
      state.activeNodeId = entry.nodeId;
      renderSidebarNodes();
      const drv = await apiFetch("/drives");
      state.drives = drv.drives || [];
      renderSidebarDrives();
    }
    await loadDirectory(entry.rootId, entry.relPath, { pushHistory: false });
  }

  function navigateUp() {
    if (!state.currentRelPath) return;
    const parts = state.currentRelPath.split("/").filter(Boolean);
    parts.pop();
    loadDirectory(state.activeRootId, parts.join("/"));
  }

  async function runSearch(query) {
    const q = query.trim();
    if (!q) {
      await loadDirectory(state.activeRootId, state.currentRelPath);
      return;
    }
    if (!state.activeRootId) return;
    state.searchMode = true;
    state.searchQuery = q;
    state.selected.clear();
    updateSelectionBar();
    $("#fileListContainer").innerHTML = `<div class="empty-state">Searching for "${esc(q)}"…</div>`;
    try {
      const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: state.currentRelPath, q });
      const data = await apiFetch(`/files/search?${params.toString()}`);
      state.items = data.results || [];
      renderBreadcrumbs();
      renderFileList();
    } catch (e) {
      toast(`Search failed: ${e.message}`, "error");
    }
  }

  // ==================== Rendering: Sidebar ====================
  function renderSidebarNodes() {
    const el = $("#sidebarNodes");
    el.innerHTML = state.devices
      .map((d) => {
        const active = d.id === state.activeNodeId ? "active" : "";
        const statusCls = d.online ? "online" : "offline";
        const canBrowse = d.online && d.is_homelan;
        const wakeBtn = !d.online && d.mac
          ? `<button class="mini-btn" data-wake-mac="${esc(d.mac)}" data-wake-ip="${esc(d.ip)}" title="Wake PC">⚡ Wake</button>`
          : "";
        return `
          <div class="node-item ${active}" data-node-id="${esc(d.id)}" data-browsable="${canBrowse}">
            <div class="node-row">
              <div class="node-name">
                <span class="status-dot ${statusCls}"></span>
                <span>${esc(d.name)}${d.is_self ? " (This PC)" : ""}</span>
              </div>
              ${wakeBtn}
            </div>
            <div class="node-sub">
              <span>${esc(d.os || "LAN")}</span>
              <span>${esc(d.ip || d.mac || "Offline")}</span>
            </div>
          </div>`;
      })
      .join("");

    el.querySelectorAll(".node-item").forEach((nodeEl) => {
      nodeEl.addEventListener("click", async (ev) => {
        const wakeTarget = ev.target.closest("[data-wake-mac]");
        if (wakeTarget) {
          ev.stopPropagation();
          await triggerWol(wakeTarget.dataset.wakeMac, wakeTarget.dataset.wakeIp);
          return;
        }
        const nid = nodeEl.dataset.nodeId;
        if (nodeEl.dataset.browsable !== "true") {
          toast("This machine is offline or not running HomeLAN Suite. Click Wake (WOL) first!", "info");
          return;
        }
        state.activeNodeId = nid;
        renderSidebarNodes();
        await loadDrives(false);
        $("#sidebar").classList.remove("open");
      });
    });
  }

  function renderSidebarDrives() {
    const el = $("#sidebarDrives");
    const cloudEl = $("#sidebarClouds");
    const localDrives = state.drives.filter((d) => d.kind !== "cloud");
    const cloudDrives = state.drives.filter((d) => d.kind === "cloud");

    const buildItem = (d) => {
      const active = d.id === state.activeRootId ? "active" : "";
      const fillCls = d.percent > 90 ? "crit" : d.percent > 75 ? "warn" : "";
      const icon = iconForDrive(d.kind);
      const badgeCls = d.kind === "android" ? "badge-android" : d.kind === "cloud" ? "badge-net" : "";
      const capHtml = d.kind === "android"
        ? `<div class="drive-meta"><span>${esc(d.path)}</span><span>Phone</span></div>`
        : (d.kind === "cloud" || d.is_cloud_virtual) && !d.total
          ? `<div class="drive-meta"><span>${esc(d.path)}</span><span>Cloud Storage</span></div>`
          : `<div class="drive-meta"><span>${formatBytes(d.free)} free</span><span>${formatBytes(d.total)}</span></div>
             <div class="cap-bar"><div class="cap-fill ${fillCls}" style="width:${Math.min(100, d.percent || 0)}%"></div></div>`;
      return `
        <div class="drive-item ${active}" data-root-id="${esc(d.id)}">
          <div class="drive-title-row">
            <span class="drive-title-left">${icon} <span>${esc(d.name)}</span></span>
            <span class="badge ${badgeCls}">${esc(d.fstype)}</span>
          </div>
          ${capHtml}
        </div>`;
    };

    el.innerHTML = localDrives.length
      ? localDrives.map(buildItem).join("")
      : `<div class="muted" style="padding:8px;">No drives found</div>`;

    if (cloudEl) {
      cloudEl.innerHTML = cloudDrives.length
        ? cloudDrives.map(buildItem).join("")
        : `<div class="muted" style="padding:6px 4px; font-size:0.78rem;">No cloud drives mounted yet. Click <strong>+ Cloud</strong>.</div>`;
    }

    document.querySelectorAll("#sidebarDrives .drive-item, #sidebarClouds .drive-item").forEach((item) => {
      item.addEventListener("click", async () => {
        const rid = item.dataset.rootId;
        if (state.view === "media") {
          state.activeRootId = rid;
          state.currentRelPath = "";
          renderSidebarDrives();
          await loadMediaHub();
        } else {
          switchView("files");
          await loadDirectory(rid, "");
        }
        $("#sidebar").classList.remove("open");
      });
    });
  }

  // ==================== Rendering: File Manager ====================
  async function openCrumbDropdown(btnEl, dirPath, activeChildName = "") {
    const wasOpen = btnEl.classList.contains("open");
    closeCrumbDropdown();
    if (wasOpen) return;

    btnEl.classList.add("open");
    const menu = document.createElement("div");
    menu.className = "crumb-dropdown";
    menu.innerHTML = `<div class="muted" style="padding:6px 9px;">Loading folders…</div>`;
    document.body.appendChild(menu);

    const rect = btnEl.getBoundingClientRect();
    menu.style.top = `${Math.min(window.innerHeight - 60, rect.bottom + 4)}px`;
    menu.style.left = `${Math.min(window.innerWidth - 220, Math.max(8, rect.left - 10))}px`;

    try {
      const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: dirPath });
      const data = await apiFetch(`/files/list?${params.toString()}`);
      const subdirs = (data.items || []).filter((x) => x.is_dir);
      if (!subdirs.length) {
        menu.innerHTML = `<div class="muted" style="padding:6px 9px;">No subfolders</div>`;
        return;
      }
      menu.innerHTML = subdirs
        .map((sd) => {
          const isAct = activeChildName && sd.name.toLowerCase() === activeChildName.toLowerCase();
          return `<button type="button" class="crumb-drop-item ${isAct ? "active-branch" : ""}" data-jump-rel="${esc(sd.rel_path)}">
            ${iconForCategory("folder", true, 15)} <span>${esc(sd.name)}</span>
          </button>`;
        })
        .join("");
      menu.querySelectorAll("[data-jump-rel]").forEach((itemBtn) => {
        itemBtn.addEventListener("click", () => {
          closeCrumbDropdown();
          $("#fileSearchInput").value = "";
          loadDirectory(state.activeRootId, itemBtn.dataset.jumpRel);
        });
      });
    } catch (err) {
      menu.innerHTML = `<div class="muted" style="padding:6px 9px;">${esc(err.message)}</div>`;
    }
  }

  function renderBreadcrumbs() {
    const el = $("#breadcrumbs");
    const drive = state.drives.find((d) => d.id === state.activeRootId);
    const rootLabel = drive ? drive.name : state.activeRootId;
    const firstChild = state.breadcrumbs[0]?.name || "";

    let html = `
      <span class="crumb-seg">
        <button class="crumb ${!state.currentRelPath && !state.searchMode ? "current" : ""}" data-path="">${esc(rootLabel)}</button>
        <button class="crumb-drop-btn" data-drop-path="" data-active-child="${esc(firstChild)}" title="Browse subfolders">▾</button>
      </span>`;

    state.breadcrumbs.forEach((b, idx) => {
      const isLast = idx === state.breadcrumbs.length - 1 && !state.searchMode;
      const nextChild = state.breadcrumbs[idx + 1]?.name || "";
      html += `
        <span class="crumb-seg">
          <button class="crumb ${isLast ? "current" : ""}" data-path="${esc(b.rel_path)}">${esc(b.name)}</button>
          <button class="crumb-drop-btn" data-drop-path="${esc(b.rel_path)}" data-active-child="${esc(nextChild)}" title="Browse subfolders of ${esc(b.name)}">▾</button>
        </span>`;
    });

    if (state.searchMode) {
      html += `<span class="crumb-seg"><span class="crumb current">Search: "${esc(state.searchQuery)}" (${state.items.length})</span></span>`;
    }
    el.innerHTML = html;

    el.querySelectorAll("button.crumb").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#fileSearchInput").value = "";
        loadDirectory(state.activeRootId, btn.dataset.path);
      });
    });

    el.querySelectorAll("button.crumb-drop-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openCrumbDropdown(btn, btn.dataset.dropPath, btn.dataset.activeChild);
      });
    });
  }

  function renderDirNavStrip() {
    const pillsEl = $("#subfolderPills");
    const statsEl = $("#dirStatsSummary");
    const scrollL = $("#btnSubScrollLeft");
    const scrollR = $("#btnSubScrollRight");
    if (!pillsEl || !statsEl) return;

    const dirs = state.items.filter((x) => x.is_dir);
    const files = state.items.filter((x) => !x.is_dir);
    const totalBytes = files.reduce((acc, f) => acc + (f.size || 0), 0);
    statsEl.textContent = `${dirs.length} folder${dirs.length === 1 ? "" : "s"} • ${files.length} file${files.length === 1 ? "" : "s"}${files.length ? ` • ${formatBytes(totalBytes)}` : ""}`;

    if (!dirs.length) {
      pillsEl.innerHTML = `<span class="muted" style="font-size:0.78rem; padding:0 4px;">No subfolders in this directory</span>`;
      scrollL.classList.add("hidden");
      scrollR.classList.add("hidden");
      return;
    }

    pillsEl.innerHTML = dirs
      .map((d) => `<button type="button" class="strip-nav-btn" data-sub-jump="${esc(d.rel_path)}">${iconForCategory("folder", true, 13)} <span>${esc(d.name)}</span> ▸</button>`)
      .join("");

    pillsEl.querySelectorAll("[data-sub-jump]").forEach((btn) => {
      btn.addEventListener("click", () => loadDirectory(state.activeRootId, btn.dataset.subJump));
    });

    requestAnimationFrame(() => {
      const overflows = pillsEl.scrollWidth > pillsEl.clientWidth + 6;
      scrollL.classList.toggle("hidden", !overflows);
      scrollR.classList.toggle("hidden", !overflows);
    });
  }

  function sortedItems() {
    const arr = [...state.items];
    const mult = state.sortDir === "desc" ? -1 : 1;
    arr.sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
      let cmp = 0;
      switch (state.sortBy) {
        case "size": cmp = (a.size || 0) - (b.size || 0); break;
        case "date": cmp = (a.mtime || 0) - (b.mtime || 0); break;
        case "type": cmp = (a.ext || a.category || "").localeCompare(b.ext || b.category || ""); break;
        default: cmp = a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }); break;
      }
      return cmp * mult;
    });
    return arr;
  }

  function setSort(column) {
    if (state.sortBy === column) {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
    } else {
      state.sortBy = column;
      state.sortDir = column === "size" || column === "date" ? "desc" : "asc";
    }
    $("#sortSelect").value = state.sortBy;
    $("#btnSortDir").textContent = state.sortDir === "asc" ? "▲" : "▼";
    renderFileList();
  }

  function renderFileList() {
    const container = $("#fileListContainer");
    const items = sortedItems();

    if (!items.length) {
      container.className = "file-grid";
      container.innerHTML = `<div class="empty-state">📂 This folder is empty. Drag &amp; drop files here to upload.</div>`;
      return;
    }

    if (state.viewMode === "list") {
      const arrow = (col) => (state.sortBy === col ? (state.sortDir === "asc" ? " ▲" : " ▼") : "");
      container.className = "";
      container.innerHTML = `
        <table class="file-list-table">
          <thead>
            <tr>
              <th style="width:36px;"></th>
              <th class="sortable-th" data-sort-col="name">Name${arrow("name")}</th>
              <th class="sortable-th" data-sort-col="size">Size${arrow("size")}</th>
              <th class="sortable-th" data-sort-col="date">Modified${arrow("date")}</th>
              <th style="text-align:right;">Actions</th>
            </tr>
          </thead>
          <tbody>
            ${items
              .map((it) => {
                const checked = state.selected.has(it.rel_path) ? "checked" : "";
                const selCls = checked ? "selected" : "";
                const archBtn = it.is_archive
                  ? `<button class="mini-btn" data-act="extract" data-rel="${esc(it.rel_path)}">Extract</button>`
                  : "";
                const dlBtn = !it.is_dir
                  ? `<a class="mini-btn" href="${esc(directStreamUrl(state.activeRootId, it.rel_path, true))}" download>⬇</a>`
                  : "";
                return `
                  <tr class="${selCls}" data-rel="${esc(it.rel_path)}">
                    <td><input type="checkbox" class="row-check" data-rel="${esc(it.rel_path)}" ${checked} /></td>
                    <td>
                      <div class="name-cell" data-open="${esc(it.rel_path)}">
                        <span>${iconForCategory(it.category, it.is_dir, 18)}</span>
                        <span>${esc(it.name)}</span>
                      </div>
                    </td>
                    <td>${it.is_dir ? "—" : formatBytes(it.size)}</td>
                    <td class="muted">${formatDate(it.modified)}</td>
                    <td style="text-align:right;">
                      <div class="file-quick-actions">
                        ${archBtn}
                        ${dlBtn}
                        <button class="mini-btn" data-act="rename" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}">Rename</button>
                        <button class="mini-btn" data-act="delete" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}" title="Delete">✕</button>
                      </div>
                    </td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>`;
    } else {
      container.className = "file-grid";
      container.innerHTML = items
        .map((it) => {
          const checked = state.selected.has(it.rel_path) ? "checked" : "";
          const selCls = checked ? "selected" : "";
          const thumb = it.category === "image"
            ? `<img loading="lazy" src="${esc(directStreamUrl(state.activeRootId, it.rel_path, false))}" alt="${esc(it.name)}" />`
            : iconForCategory(it.category, it.is_dir);
          const archBtn = it.is_archive
            ? `<button class="mini-btn" data-act="extract" data-rel="${esc(it.rel_path)}" title="Extract Archive">Extract</button>`
            : "";
          return `
            <div class="file-card ${selCls}" data-open="${esc(it.rel_path)}">
              <input type="checkbox" class="file-check row-check" data-rel="${esc(it.rel_path)}" ${checked} />
              <div class="file-thumb">${thumb}</div>
              <div class="file-name" title="${esc(it.name)}">${esc(it.name)}</div>
              <div class="file-meta-row">
                <span>${it.is_dir ? "Folder" : formatBytes(it.size)}</span>
                <div class="file-quick-actions">
                  ${archBtn}
                  <button class="mini-btn" data-act="rename" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}" title="Rename">✎</button>
                  <button class="mini-btn" data-act="delete" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}" title="Delete">✕</button>
                </div>
              </div>
            </div>`;
        })
        .join("");
    }

    container.querySelectorAll(".sortable-th").forEach((th) => {
      th.addEventListener("click", () => setSort(th.dataset.sortCol));
    });

    container.querySelectorAll(".row-check").forEach((cb) => {
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", () => {
        if (cb.checked) state.selected.add(cb.dataset.rel);
        else state.selected.delete(cb.dataset.rel);
        updateSelectionBar();
        const card = cb.closest(".file-card, tr");
        if (card) card.classList.toggle("selected", cb.checked);
      });
    });

    container.querySelectorAll("[data-open]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("button, a, input")) return;
        const rel = el.dataset.open;
        const item = state.items.find((x) => x.rel_path === rel);
        if (!item) return;
        if (item.is_dir) {
          loadDirectory(state.activeRootId, item.rel_path);
        } else {
          openPreview(item, sortedItems().filter((x) => !x.is_dir));
        }
      });
    });

    container.querySelectorAll("[data-act='rename']").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        promptRename(btn.dataset.rel, btn.dataset.name);
      });
    });

    container.querySelectorAll("[data-act='extract']").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openExtractDialog(btn.dataset.rel);
      });
    });

    container.querySelectorAll("[data-act='delete']").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        promptDeleteItems([btn.dataset.rel], btn.dataset.name);
      });
    });
  }

  function updateSelectionBar() {
    const count = state.selected.size;
    $("#selCount").textContent = String(count);
    $("#selectionBar").style.display = count > 0 ? "flex" : "none";

    const pasteBtn = $("#btnPaste");
    if (state.clipboard && state.clipboard.items.length > 0) {
      $("#clipboardCount").textContent = String(state.clipboard.items.length);
      pasteBtn.classList.remove("hidden");
    } else {
      pasteBtn.classList.add("hidden");
    }
  }

  // ==================== Rich Previewer & Archive Inspector ====================
  async function openPreview(item, galleryList = []) {
    state.previewGallery = galleryList;
    state.previewIndex = galleryList.findIndex((x) => (item.id && x.id === item.id) || x.rel_path === item.rel_path);
    state.editingTextTarget = null;
    state.activeComicNav = null;
    state.audioModalOpen = false;

    const modal = $("#previewModal");
    const body = $("#previewBody");
    const url = item.stream_url || directStreamUrl(state.activeRootId, item.rel_path, false);
    const dlUrl = item.stream_url || directStreamUrl(state.activeRootId, item.rel_path, true);

    $("#previewTitle").textContent = item.title || item.name;
    $("#previewMeta").textContent = `${formatBytes(item.size)} • ${item.category.toUpperCase()}`;
    $("#btnPreviewDownload").href = dlUrl;
    $("#btnPreviewSaveText").classList.add("hidden");
    const lowName = (item.name || "").toLowerCase();
    const isRunnable = !item.stream_url && [".py", ".bat", ".cmd", ".ps1", ".sh"].some((ext) => lowName.endsWith(ext));
    const runBtn = $("#btnPreviewRunPy");
    runBtn.classList.toggle("hidden", !isRunnable);
    runBtn.textContent = lowName.endsWith(".py") ? "▶ Run Python" : "▶ Run Script";
    state.runPyTarget = isRunnable ? { root_id: state.activeRootId, rel_path: item.rel_path, name: item.name } : null;

    const hasGallery = galleryList.length > 1 && state.previewIndex >= 0;
    $("#btnPreviewPrev").classList.toggle("hidden", !hasGallery);
    $("#btnPreviewNext").classList.toggle("hidden", !hasGallery);

    modal.classList.remove("hidden");

    if (item.category === "image") {
      body.innerHTML = `<img src="${esc(url)}" alt="${esc(item.title || item.name)}" />`;
    } else if (item.category === "video") {
      const bgAudio = $("#globalAudio");
      if (bgAudio && !bgAudio.paused) bgAudio.pause();
      body.innerHTML = `
        <video controls autoplay playsinline src="${esc(url)}"></video>
        <div class="muted" style="margin-top:10px;">
          Streaming via HTTP Byte-Range • <a href="${esc(url)}" target="_blank">Open raw stream (VLC / Infuse)</a>
        </div>`;
    } else if (item.category === "audio") {
      // Build full audio track playlist from current gallery/folder so Prev & Next always work
      const audioOnly = (galleryList.length ? galleryList : state.items).filter(
        (x) => !x.is_dir && x.category === "audio"
      );
      const queue = audioOnly.length ? audioOnly : [item];
      let idx = queue.findIndex((x) => (item.id && x.id === item.id) || x.rel_path === item.rel_path);
      if (idx < 0) {
        queue.unshift(item);
        idx = 0;
      }
      state.audioQueue = queue;
      state.audioIndex = idx;
      state.audioRootId = state.activeRootId;
      state.audioNodeId = state.activeNodeId;
      state.audioModalOpen = true;
      $("#btnPreviewPrev").classList.toggle("hidden", queue.length <= 1);
      $("#btnPreviewNext").classList.toggle("hidden", queue.length <= 1);
      $("#audioBar")?.classList.add("hidden");
      renderAudioModalPlayer();
      loadAudioTrack(idx, true);
    } else if (item.category === "pdf") {
      body.innerHTML = `<iframe src="${esc(url)}"></iframe>`;
    } else if (item.category === "comic") {
      body.innerHTML = `<div class="muted">Opening comic book…</div>`;
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path });
        const info = await apiFetch(`/comic/info?${params.toString()}`);
        if (!info.page_count) {
          body.innerHTML = `<div class="empty-state">No image pages found inside this comic archive.</div>`;
          return;
        }
        let curPage = 0;
        let fitMode = "fit-height"; // fit-height | fit-width | double-page
        const pageUrl = (idx) => `${apiBase()}/comic/page?${new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path, page: String(idx) }).toString()}`;

        body.innerHTML = `
          <div class="reader-shell">
            <div class="reader-bar">
              <div class="action-group">
                <button type="button" id="comicPrev" class="btn btn-ghost btn-sm">◀ Prev Page</button>
                <span id="comicCounter" style="font-size:0.84rem; font-weight:600;">Page 1 / ${info.page_count}</span>
                <button type="button" id="comicNext" class="btn btn-ghost btn-sm">Next Page ▶</button>
              </div>
              <div class="action-group">
                <input id="comicSlider" type="range" min="1" max="${info.page_count}" value="1" style="width:140px;" />
                <div class="seg-group">
                  <button type="button" class="seg-btn comic-fit active" data-fit="fit-height">Fit Height</button>
                  <button type="button" class="seg-btn comic-fit" data-fit="fit-width">Fit Width</button>
                  <button type="button" class="seg-btn comic-fit" data-fit="double-page">2-Page</button>
                </div>
              </div>
            </div>
            <div id="comicStage" class="comic-stage fit-height"></div>
          </div>`;

        const renderComicPage = () => {
          const step = fitMode === "double-page" ? 2 : 1;
          curPage = Math.max(0, Math.min(info.page_count - 1, curPage));
          const stage = $("#comicStage");
          if (!stage) return;
          stage.className = `comic-stage ${fitMode}`;
          let imgs = `<img src="${esc(pageUrl(curPage))}" alt="Page ${curPage + 1}" />`;
          if (fitMode === "double-page" && curPage + 1 < info.page_count) {
            imgs += `<img src="${esc(pageUrl(curPage + 1))}" alt="Page ${curPage + 2}" />`;
          }
          stage.innerHTML = imgs;
          stage.scrollTop = 0;
          const endPage = fitMode === "double-page" && curPage + 1 < info.page_count ? `–${curPage + 2}` : "";
          $("#comicCounter").textContent = `Page ${curPage + 1}${endPage} / ${info.page_count}`;
          $("#comicSlider").value = String(curPage + 1);
          $("#comicPrev").disabled = curPage <= 0;
          $("#comicNext").disabled = curPage + step >= info.page_count;

          // Preload next page for instant page turns
          if (curPage + step < info.page_count) {
            const pre = new Image();
            pre.src = pageUrl(curPage + step);
          }
        };

        const goDelta = (dir) => {
          const step = fitMode === "double-page" ? 2 : 1;
          curPage = Math.max(0, Math.min(info.page_count - 1, curPage + dir * step));
          renderComicPage();
        };

        state.activeComicNav = goDelta;
        $("#comicPrev").addEventListener("click", () => goDelta(-1));
        $("#comicNext").addEventListener("click", () => goDelta(1));
        $("#comicSlider").addEventListener("input", (e) => {
          curPage = Number(e.target.value) - 1;
          renderComicPage();
        });
        $("#comicStage").addEventListener("click", (e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          if (e.clientX - rect.left < rect.width * 0.35) goDelta(-1);
          else goDelta(1);
        });
        body.querySelectorAll(".comic-fit").forEach((b) => {
          b.addEventListener("click", () => {
            fitMode = b.dataset.fit;
            body.querySelectorAll(".comic-fit").forEach((x) => x.classList.toggle("active", x === b));
            renderComicPage();
          });
        });
        renderComicPage();
      } catch (err) {
        body.innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
      }
    } else if (item.category === "ebook") {
      body.innerHTML = `<div class="muted">Opening e-book…</div>`;
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path });
        const book = await apiFetch(`/ebook/read?${params.toString()}`);
        const chapters = book.chapters || [];
        if (!chapters.length) {
          body.innerHTML = `<div class="empty-state">No readable chapters found in this EPUB.</div>`;
          return;
        }
        let chIdx = 0;
        body.innerHTML = `
          <div class="reader-shell">
            <div class="reader-bar">
              <div class="action-group">
                <button type="button" id="epubPrev" class="btn btn-ghost btn-sm">◀ Prev Chapter</button>
                <select id="epubSelect" class="select-ctrl" style="max-width:280px;">
                  ${chapters.map((c, i) => `<option value="${i}">${i + 1}. ${esc(c.title)}</option>`).join("")}
                </select>
                <button type="button" id="epubNext" class="btn btn-ghost btn-sm">Next Chapter ▶</button>
              </div>
              <span class="muted">${esc(book.title)} • ${chapters.length} sections</span>
            </div>
            <div class="doc-reader-page"><div id="epubContent" class="doc-reader-inner"></div></div>
          </div>`;

        const renderCh = () => {
          chIdx = Math.max(0, Math.min(chapters.length - 1, chIdx));
          $("#epubContent").innerHTML = chapters[chIdx].html;
          $("#epubSelect").value = String(chIdx);
          $("#epubPrev").disabled = chIdx <= 0;
          $("#epubNext").disabled = chIdx >= chapters.length - 1;
          body.querySelector(".doc-reader-page").scrollTop = 0;
        };
        $("#epubPrev").addEventListener("click", () => { chIdx--; renderCh(); });
        $("#epubNext").addEventListener("click", () => { chIdx++; renderCh(); });
        $("#epubSelect").addEventListener("change", (e) => { chIdx = Number(e.target.value); renderCh(); });
        renderCh();
      } catch (err) {
        body.innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
      }
    } else if (item.category === "office") {
      body.innerHTML = `<div class="muted">Rendering document…</div>`;
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path });
        const doc = await apiFetch(`/office/read?${params.toString()}`);
        if (doc.kind === "html") {
          body.innerHTML = `<div class="reader-shell"><div class="doc-reader-page"><div class="doc-reader-inner">${doc.html}</div></div></div>`;
        } else if (doc.kind === "sheets") {
          const sheets = doc.sheets || [];
          let sIdx = 0;
          body.innerHTML = `
            <div class="reader-shell">
              <div class="reader-bar">
                <div class="action-group" id="sheetTabs">
                  ${sheets.map((s, i) => `<button type="button" class="btn ${i === 0 ? "btn-primary" : "btn-ghost"} btn-sm" data-sidx="${i}">${esc(s.name)}</button>`).join("")}
                </div>
                <span class="muted">${sheets.length} sheet(s)</span>
              </div>
              <div class="doc-reader-page" style="padding:12px;"><div id="sheetTableHost"></div></div>
            </div>`;
          const renderSheet = () => {
            const sh = sheets[sIdx];
            const rows = sh?.rows || [];
            $("#sheetTableHost").innerHTML = rows.length
              ? `<table class="doc-table">${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</table>`
              : `<div class="muted">Empty sheet</div>`;
            body.querySelectorAll("[data-sidx]").forEach((b) => {
              const active = Number(b.dataset.sidx) === sIdx;
              b.classList.toggle("btn-primary", active);
              b.classList.toggle("btn-ghost", !active);
            });
          };
          body.querySelectorAll("[data-sidx]").forEach((b) => {
            b.addEventListener("click", () => { sIdx = Number(b.dataset.sidx); renderSheet(); });
          });
          renderSheet();
        } else if (doc.kind === "slides") {
          const slides = doc.slides || [];
          body.innerHTML = `
            <div class="reader-shell">
              <div class="doc-reader-page">
                <div class="doc-reader-inner">
                  ${slides.map((sl) => `
                    <div class="slide-card">
                      <div class="slide-num">Slide ${sl.number}</div>
                      ${sl.lines.map((ln, idx) => idx === 0 ? `<h3>${esc(ln)}</h3>` : `<p>${esc(ln)}</p>`).join("") || `<p class="muted">(Visual slide)</p>`}
                    </div>`).join("") || `<div class="muted">No slides found</div>`}
                </div>
              </div>
            </div>`;
        }
      } catch (err) {
        body.innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
      }
    } else if (item.is_archive) {
      body.innerHTML = `<div class="muted">Inspecting archive contents…</div>`;
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path });
        const data = await apiFetch(`/archives/list?${params.toString()}`);
        const rows = (data.entries || [])
          .map((e) => `<tr><td>${e.is_dir ? "📁" : "📄"} ${esc(e.name)}</td><td>${e.is_dir ? "—" : formatBytes(e.size)}</td></tr>`)
          .join("");
        body.innerHTML = `
          <div class="archive-table-wrap">
            <div class="toolbar-row" style="margin-bottom:12px;">
              <strong>${data.count} item(s) inside archive</strong>
              <button id="btnExtractFromModal" class="btn btn-primary">📦 Extract Archive</button>
            </div>
            <table class="file-list-table">
              <thead><tr><th>Entry</th><th>Uncompressed Size</th></tr></thead>
              <tbody>${rows || '<tr><td colspan="2" class="muted">Empty archive</td></tr>'}</tbody>
            </table>
          </div>`;
        $("#btnExtractFromModal").addEventListener("click", () => {
          closeModal("previewModal");
          openExtractDialog(item.rel_path);
        });
      } catch (err) {
        body.innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
      }
    } else if (item.category === "text") {
      body.innerHTML = `<div class="muted">Loading text…</div>`;
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: item.rel_path });
        const data = await apiFetch(`/files/text?${params.toString()}`);
        body.innerHTML = `<textarea id="textEditorArea" class="code-editor">${esc(data.content)}</textarea>`;
        if (!data.truncated) {
          state.editingTextTarget = { root_id: state.activeRootId, rel_path: item.rel_path };
          $("#btnPreviewSaveText").classList.remove("hidden");
        }
      } catch (err) {
        body.innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
      }
    } else {
      body.innerHTML = `
        <div class="empty-state">
          <div style="font-size:3rem; margin-bottom:10px;">📄</div>
          <h3>${esc(item.name)}</h3>
          <p class="muted">Direct browser preview isn't available for this file type (${formatBytes(item.size)}).</p>
          <a class="btn btn-primary" href="${esc(dlUrl)}" download style="margin-top:12px;">⬇ Download File</a>
        </div>`;
    }
  }

  // ==================== Unified MP3 / Audio Player ====================
  function formatAudioTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const s = Math.floor(sec);
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(rem)}` : `${mins}:${pad(rem)}`;
  }

  function audioStreamUrlFor(nodeId, rootId, relPath, download = false, trackObj = null) {
    if (trackObj && trackObj.stream_url) {
      return trackObj.stream_url;
    }
    const base = nodeId === "local" ? "/api" : `/api/peer/${encodeURIComponent(nodeId)}`;
    const params = new URLSearchParams({ root_id: rootId, rel_path: relPath });
    if (download) params.set("download", "true");
    return `${base}/files/stream?${params.toString()}`;
  }

  function currentAudioTrack() {
    return state.audioQueue[state.audioIndex] || null;
  }

  function syncAudioUI() {
    const audio = $("#globalAudio");
    if (!audio) return;
    const track = currentAudioTrack();
    const isPlaying = !audio.paused && !audio.ended && !!audio.getAttribute("src");
    const cur = audio.currentTime || 0;
    const dur = Number.isFinite(audio.duration) ? audio.duration : 0;
    const pct = dur > 0 ? (cur / dur) * 100 : 0;
    const volPct = Math.round((audio.muted ? 0 : audio.volume) * 100);
    const volIcon = audio.muted || volPct === 0 ? "🔇" : volPct < 50 ? "🔉" : "🔊";
    const loopLabels = { next: "🔁 Auto-Next", one: "🔂 Loop Track", off: "➡ Loop Off" };
    const trackCountText = state.audioQueue.length > 1
      ? `Track ${state.audioIndex + 1} of ${state.audioQueue.length}`
      : "1 Track";

    const trackTitle = track ? (track.title || track.name) : "";
    const metaSub = track
      ? [track.artist, track.album, trackCountText, formatBytes(track.size)].filter(Boolean).join(" • ")
      : "";

    // Sync Bottom Audio Bar
    if (track) {
      $("#audioTitle").textContent = trackTitle;
      $("#audioSub").textContent = metaSub;
    }
    const barPlay = $("#btnBarPlayPause");
    if (barPlay) barPlay.textContent = isPlaying ? "⏸" : "▶";
    const barCur = $("#barTimeCur");
    const barDur = $("#barTimeDur");
    const barSeek = $("#barSeekSlider");
    if (barCur) barCur.textContent = formatAudioTime(cur);
    if (barDur) barDur.textContent = formatAudioTime(dur);
    if (barSeek && document.activeElement !== barSeek) barSeek.value = String(pct);
    const barMute = $("#btnBarMute");
    const barVol = $("#barVolSlider");
    if (barMute) barMute.textContent = volIcon;
    if (barVol && document.activeElement !== barVol) barVol.value = String(volPct);

    // Sync Modal Player (if open)
    if (state.audioModalOpen && $("#mp3PlayerBox")) {
      if (track) {
        $("#previewTitle").textContent = trackTitle;
        $("#previewMeta").textContent = `${formatBytes(track.size)} • AUDIO • ${trackCountText}`;
        $("#btnPreviewDownload").href = audioStreamUrlFor(state.audioNodeId, state.audioRootId, track.rel_path, true, track);
        $("#mp3TrackTitle").textContent = trackTitle;
        $("#mp3TrackSub").textContent = metaSub;
        const disc = $("#mp3DiscArt");
        if (disc) {
          const desiredArt = track.art_url || "";
          if (disc.dataset.artUrl !== desiredArt) {
            disc.dataset.artUrl = desiredArt;
            disc.innerHTML = desiredArt ? `<img src="${esc(desiredArt)}" alt="" />` : "🎵";
          }
        }
      }
      const mPlay = $("#btnMp3PlayPause");
      if (mPlay) mPlay.textContent = isPlaying ? "⏸ Pause" : "▶ Play";
      const mCur = $("#mp3TimeCur");
      const mDur = $("#mp3TimeDur");
      const mSeek = $("#mp3SeekSlider");
      if (mCur) mCur.textContent = formatAudioTime(cur);
      if (mDur) mDur.textContent = formatAudioTime(dur);
      if (mSeek && document.activeElement !== mSeek) mSeek.value = String(pct);
      const mMute = $("#btnMp3Mute");
      const mVol = $("#mp3VolSlider");
      const mVolPct = $("#mp3VolPct");
      if (mMute) mMute.textContent = volIcon;
      if (mVol && document.activeElement !== mVol) mVol.value = String(volPct);
      if (mVolPct) mVolPct.textContent = `${volPct}%`;
      const mLoop = $("#btnMp3Loop");
      if (mLoop) mLoop.textContent = loopLabels[state.audioLoop] || loopLabels.next;

      const qHost = $("#mp3QueueList");
      if (qHost) {
        qHost.querySelectorAll(".mp3-queue-item").forEach((btn) => {
          btn.classList.toggle("active", Number(btn.dataset.trackIdx) === state.audioIndex);
        });
      }
    }
  }

  function loadAudioTrack(index, autoPlay = true) {
    if (!state.audioQueue.length) return;
    const len = state.audioQueue.length;
    state.audioIndex = ((index % len) + len) % len;
    const track = state.audioQueue[state.audioIndex];
    const audio = $("#globalAudio");
    if (!audio || !track) return;

    audio.volume = Math.max(0, Math.min(1, state.audioVolume / 100));
    audio.muted = !!state.audioMuted;
    audio.src = audioStreamUrlFor(state.audioNodeId, state.audioRootId, track.rel_path, false, track);
    audio.currentTime = 0;

    if (autoPlay) {
      audio.play().catch(() => {});
    }
    syncAudioUI();
  }

  function audioTogglePlay() {
    const audio = $("#globalAudio");
    if (!audio) return;
    if (!audio.getAttribute("src") && state.audioQueue.length) {
      loadAudioTrack(Math.max(0, state.audioIndex), true);
      return;
    }
    if (audio.paused || audio.ended) {
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
    syncAudioUI();
  }

  function audioStop(clearSrc = false) {
    const audio = $("#globalAudio");
    if (!audio) return;
    audio.pause();
    try { audio.currentTime = 0; } catch (_) {}
    if (clearSrc) {
      audio.removeAttribute("src");
      audio.load();
    }
    syncAudioUI();
  }

  function audioPrevTrack() {
    const audio = $("#globalAudio");
    if (!state.audioQueue.length) return;
    if (state.audioQueue.length === 1) {
      if (audio) {
        try { audio.currentTime = 0; } catch (_) {}
        audio.play().catch(() => {});
      }
      syncAudioUI();
      return;
    }
    loadAudioTrack(state.audioIndex - 1, true);
  }

  function audioNextTrack() {
    if (!state.audioQueue.length) return;
    if (state.audioQueue.length === 1) {
      const audio = $("#globalAudio");
      if (audio) {
        try { audio.currentTime = 0; } catch (_) {}
        audio.play().catch(() => {});
      }
      syncAudioUI();
      return;
    }
    loadAudioTrack(state.audioIndex + 1, true);
  }

  function audioSetVolume(valPct) {
    const audio = $("#globalAudio");
    const clamped = Math.max(0, Math.min(100, Number(valPct) || 0));
    state.audioVolume = clamped;
    state.audioMuted = clamped === 0;
    localStorage.setItem("hl_audio_vol", String(clamped));
    if (audio) {
      audio.volume = clamped / 100;
      audio.muted = state.audioMuted;
    }
    syncAudioUI();
  }

  function audioToggleMute() {
    const audio = $("#globalAudio");
    state.audioMuted = !state.audioMuted;
    if (!state.audioMuted && state.audioVolume === 0) {
      state.audioVolume = 70;
      localStorage.setItem("hl_audio_vol", "70");
    }
    if (audio) {
      audio.volume = state.audioVolume / 100;
      audio.muted = state.audioMuted;
    }
    syncAudioUI();
  }

  function audioSeekPercent(pct) {
    const audio = $("#globalAudio");
    if (!audio || !Number.isFinite(audio.duration) || audio.duration <= 0) return;
    audio.currentTime = (Math.max(0, Math.min(100, Number(pct) || 0)) / 100) * audio.duration;
    syncAudioUI();
  }

  function renderAudioModalPlayer() {
    const body = $("#previewBody");
    const track = currentAudioTrack();
    if (!body || !track) return;

    const queueHtml = state.audioQueue.length > 1
      ? `<div class="mp3-queue" id="mp3QueueList">
          ${state.audioQueue.map((t, i) => `
            <button type="button" class="mp3-queue-item ${i === state.audioIndex ? "active" : ""}" data-track-idx="${i}">
              <span class="mp3-queue-name">${i + 1}. ${esc(t.title || t.name)}</span>
              <span class="muted">${formatBytes(t.size)}</span>
            </button>`).join("")}
        </div>`
      : "";

    const artHtml = track.art_url ? `<img src="${esc(track.art_url)}" alt="" />` : "🎵";
    body.innerHTML = `
      <div id="mp3PlayerBox" class="mp3-player">
        <div class="mp3-header">
          <div class="mp3-disc" id="mp3DiscArt" data-art-url="${esc(track.art_url || "")}">${artHtml}</div>
          <h3 id="mp3TrackTitle" class="mp3-title">${esc(track.title || track.name)}</h3>
          <div id="mp3TrackSub" class="muted"></div>
        </div>

        <div class="mp3-seek-row">
          <span id="mp3TimeCur" class="audio-time">0:00</span>
          <input id="mp3SeekSlider" type="range" min="0" max="100" value="0" step="0.1" aria-label="Seek Track" />
          <span id="mp3TimeDur" class="audio-time">0:00</span>
        </div>

        <div class="mp3-transport">
          <button type="button" id="btnMp3Prev" class="btn btn-ghost btn-sm" title="Previous Track">⏮ Prev</button>
          <button type="button" id="btnMp3PlayPause" class="btn btn-primary" title="Play / Pause">⏸ Pause</button>
          <button type="button" id="btnMp3Stop" class="btn btn-ghost btn-sm" title="Stop">⏹ Stop</button>
          <button type="button" id="btnMp3Next" class="btn btn-ghost btn-sm" title="Next Track">Next ⏭</button>
        </div>

        <div class="mp3-vol-row">
          <button type="button" id="btnMp3Mute" class="mini-btn" title="Mute / Unmute">🔊</button>
          <input id="mp3VolSlider" type="range" min="0" max="100" value="${state.audioVolume}" step="1" aria-label="Volume" />
          <span id="mp3VolPct" class="mp3-vol-pct">${state.audioVolume}%</span>
        </div>

        <div class="card-actions" style="justify-content:center;">
          <button type="button" id="btnMp3Loop" class="btn btn-ghost btn-sm">🔁 Auto-Next</button>
          <button type="button" id="btnAudioMinimize" class="btn btn-ghost btn-sm">Minimize to Bottom Bar</button>
        </div>

        ${queueHtml}
      </div>`;

    $("#btnMp3Prev").addEventListener("click", () => audioPrevTrack());
    $("#btnMp3PlayPause").addEventListener("click", () => audioTogglePlay());
    $("#btnMp3Stop").addEventListener("click", () => audioStop(false));
    $("#btnMp3Next").addEventListener("click", () => audioNextTrack());
    $("#btnMp3Mute").addEventListener("click", () => audioToggleMute());
    $("#mp3VolSlider").addEventListener("input", (e) => audioSetVolume(e.target.value));
    $("#mp3SeekSlider").addEventListener("input", (e) => audioSeekPercent(e.target.value));
    $("#btnMp3Loop").addEventListener("click", () => {
      const order = ["next", "one", "off"];
      state.audioLoop = order[(order.indexOf(state.audioLoop) + 1) % order.length];
      syncAudioUI();
    });
    $("#btnAudioMinimize").addEventListener("click", () => {
      state.audioMinimizing = true;
      state.audioModalOpen = false;
      closeModal("previewModal");
      state.audioMinimizing = false;
      $("#audioBar")?.classList.remove("hidden");
      syncAudioUI();
    });
    body.querySelectorAll(".mp3-queue-item").forEach((btn) => {
      btn.addEventListener("click", () => loadAudioTrack(Number(btn.dataset.trackIdx), true));
    });

    syncAudioUI();
  }

  // ==================== File Uploads (High-Speed Streaming XHR) ====================
  function uploadFileList(fileList) {
    if (!fileList || !fileList.length || !state.activeRootId) return;
    const files = Array.from(fileList);
    const form = new FormData();
    form.append("root_id", state.activeRootId);
    form.append("rel_path", state.currentRelPath);
    files.forEach((f) => {
      form.append("files", f, f.name);
      form.append("relative_paths", f.webkitRelativePath || f.name);
    });

    const widget = $("#transferWidget");
    const fill = $("#transferFill");
    const title = $("#transferTitle");
    const stats = $("#transferStats");
    widget.classList.remove("hidden");
    title.textContent = `Uploading ${files.length} file(s)…`;
    fill.style.width = "0%";
    stats.textContent = "0%";

    const startMs = performance.now();
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${apiBase()}/files/upload`);

    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable) return;
      const pct = Math.round((ev.loaded / ev.total) * 100);
      const elapsedSec = Math.max(0.1, (performance.now() - startMs) / 1000);
      const speed = formatBytes(ev.loaded / elapsedSec) + "/s";
      fill.style.width = `${pct}%`;
      stats.textContent = `${pct}% • ${speed}`;
    };

    xhr.onload = async () => {
      widget.classList.add("hidden");
      if (xhr.status >= 200 && xhr.status < 300) {
        toast(`Uploaded ${files.length} item(s) successfully!`, "success");
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } else {
        toast(`Upload failed (HTTP ${xhr.status})`, "error");
      }
    };

    xhr.onerror = () => {
      widget.classList.add("hidden");
      toast("Network error during upload", "error");
    };

    xhr.send(form);
  }

  // ==================== File Operations & Dialogs ====================
  function openDialog(title, html) {
    $("#dialogTitle").textContent = title;
    $("#dialogBody").innerHTML = html;
    $("#dialogModal").classList.remove("hidden");
  }

  function closeModal(id) {
    const m = $("#" + id);
    if (!m) return;
    m.classList.add("hidden");
    if (id === "previewModal") {
      if (state.audioModalOpen && !state.audioMinimizing) {
        audioStop(true);
        $("#audioBar")?.classList.add("hidden");
      }
      state.audioModalOpen = false;
      const pBody = $("#previewBody");
      pBody.querySelectorAll("audio, video").forEach((el) => {
        try {
          el.pause();
          el.removeAttribute("src");
          el.load();
        } catch (_) {}
      });
      pBody.innerHTML = "";
      state.activeComicNav = null;
      m.classList.remove("is-fullscreen");
      const expBtn = $("#btnPreviewExpand");
      if (expBtn) expBtn.textContent = "⛶ Fullscreen";
    }
  }

  function openFolderTerminalDialog() {
    if (!state.activeRootId) return;
    const savedPin = sessionStorage.getItem("hl_pin") || "";
    const drive = state.drives.find((d) => d.id === state.activeRootId);
    const folderLabel = `${drive ? drive.name : state.activeRootId}${state.currentRelPath ? "/" + state.currentRelPath : ""}`;

    openDialog("Terminal — Current Folder", `
      <div class="form-stack">
        <div class="muted">Folder: <code>${esc(folderLabel)}</code></div>

        <label>Security PIN (default: 1234)
          <input id="termPinInput" type="password" inputmode="numeric" value="${esc(savedPin)}" placeholder="Enter PIN" />
        </label>

        <div class="info-box">
          <strong>Option 1 — Open Native Window on Host PC</strong>
          <div class="card-actions" style="margin-top:8px;">
            <button type="button" class="btn btn-primary btn-sm" data-open-native-term="powershell">Open PowerShell Window</button>
            <button type="button" class="btn btn-ghost btn-sm" data-open-native-term="cmd">Open CMD Window</button>
            <button type="button" class="btn btn-ghost btn-sm" data-open-native-term="wt">Open Windows Terminal</button>
          </div>
        </div>

        <form id="formTermExec" class="form-stack">
          <label><strong>Option 2 — Run Command Directly in Browser</strong> (works from iPad / Android / Laptops too)
            <div style="display:flex; gap:6px; margin-top:4px;">
              <input id="termCmdInput" type="text" placeholder="e.g., dir, python --version, git status, ls -la" style="flex:1;" required />
              <button type="submit" id="btnTermExecGo" class="btn btn-primary">Run</button>
            </div>
          </label>
        </form>

        <div id="termOutWrap" class="form-stack hidden">
          <div class="panel-header-row">
            <strong id="termOutStatus">Output</strong>
            <span id="termOutBadge" class="badge"></span>
          </div>
          <pre id="termStdout" class="terminal-output"></pre>
          <pre id="termStderr" class="terminal-output terminal-stderr hidden"></pre>
        </div>
      </div>`);

    $$("[data-open-native-term]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pin = $("#termPinInput").value.trim();
        if (!pin) {
          toast("Enter your Security PIN (default: 1234)", "error");
          $("#termPinInput").focus();
          return;
        }
        try {
          const res = await apiFetch("/terminal/open", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              root_id: state.activeRootId,
              rel_path: state.currentRelPath,
              shell: btn.dataset.openNativeTerm,
              pin,
            }),
          });
          sessionStorage.setItem("hl_pin", pin);
          toast(res.message || "Terminal window opened on PC!", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    $("#formTermExec").addEventListener("submit", async (e) => {
      e.preventDefault();
      const pin = $("#termPinInput").value.trim();
      const command = $("#termCmdInput").value.trim();
      if (!pin) {
        toast("Enter your Security PIN (default: 1234)", "error");
        $("#termPinInput").focus();
        return;
      }
      const goBtn = $("#btnTermExecGo");
      goBtn.disabled = true;
      goBtn.textContent = "…";
      try {
        const res = await apiFetch("/terminal/exec", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: state.activeRootId,
            rel_path: state.currentRelPath,
            command,
            pin,
          }),
        });
        sessionStorage.setItem("hl_pin", pin);
        $("#termOutWrap").classList.remove("hidden");
        $("#termOutStatus").textContent = res.cwd || "Output";
        const badge = $("#termOutBadge");
        badge.textContent = `Exit ${res.returncode} • ${(res.duration_ms / 1000).toFixed(2)}s`;
        badge.className = `badge ${res.returncode === 0 ? "badge-online" : "badge-usb"}`;
        $("#termStdout").textContent = res.stdout || "(no stdout)";
        const errEl = $("#termStderr");
        if (res.stderr) {
          errEl.textContent = res.stderr;
          errEl.classList.remove("hidden");
        } else {
          errEl.classList.add("hidden");
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        goBtn.disabled = false;
        goBtn.textContent = "Run";
      }
    });
  }

  function openRunPythonDialog(target) {
    if (!target) return;
    const savedPin = sessionStorage.getItem("hl_pin") || "";
    const isPy = target.name.toLowerCase().endsWith(".py");
    const defaultTerminal = !isPy;
    openDialog(`Run Script — ${target.name}`, `
      <form id="formRunPy" class="form-stack">
        <div class="muted">File: <code>${esc(target.rel_path)}</code></div>
        <div class="form-row">
          <label>Run Mode
            <select id="runPyMode">
              <option value="capture" ${!defaultTerminal ? "selected" : ""}>Run &amp; Show Output Here</option>
              <option value="terminal" ${defaultTerminal ? "selected" : ""}>Launch in Terminal Window (for start.bat / servers)</option>
            </select>
          </label>
          <label>Arguments (optional)
            <input id="runPyArgs" type="text" placeholder="e.g., --port 3000" />
          </label>
        </div>
        <div class="form-row">
          <label class="${!isPy ? "hidden" : ""}">Python Environment
            <select id="runPyEnv">
              <option value="system">System Python (installed packages)</option>
              <option value="venv">HomeLAN .venv Python</option>
            </select>
          </label>
          <label>Security PIN (default: 1234)
            <input id="runPyPin" type="password" inputmode="numeric" value="${esc(savedPin)}" placeholder="Enter PIN" required />
          </label>
          <label class="${isPy ? "hidden" : ""}">Timeout (if capturing output)
            <input id="runPyTimeout" type="number" value="60" min="5" max="300" />
          </label>
        </div>
        <button type="submit" id="btnRunPyGo" class="btn btn-primary">▶ Execute Script</button>
        <div id="runPyResultBox" class="form-stack hidden" style="margin-top:6px;">
          <div class="panel-header-row">
            <strong id="runPyStatusLabel">Output</strong>
            <span id="runPyMeta" class="badge"></span>
          </div>
          <pre id="runPyStdout" class="terminal-output"></pre>
          <pre id="runPyStderr" class="terminal-output terminal-stderr hidden"></pre>
        </div>
      </form>`);

    $("#formRunPy").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#btnRunPyGo");
      const pin = $("#runPyPin").value.trim();
      const launchTerminal = $("#runPyMode").value === "terminal";
      btn.disabled = true;
      btn.textContent = launchTerminal ? "Launching…" : "Running…";
      try {
        const res = await apiFetch("/scripts/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: target.root_id,
            rel_path: target.rel_path,
            args: $("#runPyArgs").value,
            interpreter: $("#runPyEnv")?.value || "system",
            timeout: Number($("#runPyTimeout")?.value || 60),
            launch_terminal: launchTerminal,
            pin,
          }),
        });
        sessionStorage.setItem("hl_pin", pin);
        const box = $("#runPyResultBox");
        box.classList.remove("hidden");
        $("#runPyStatusLabel").textContent = res.launched
          ? "Launched in Terminal Window"
          : (res.returncode === 0 ? "Completed Successfully" : `Exited with code ${res.returncode}`);
        const metaEl = $("#runPyMeta");
        metaEl.textContent = res.launched ? `PID ${res.pid}` : `Exit ${res.returncode} • ${(res.duration_ms / 1000).toFixed(2)}s`;
        metaEl.className = `badge ${res.returncode === 0 ? "badge-online" : "badge-usb"}`;
        $("#runPyStdout").textContent = res.stdout || "(no stdout output)";
        const errEl = $("#runPyStderr");
        if (res.stderr) {
          errEl.textContent = res.stderr;
          errEl.classList.remove("hidden");
        } else {
          errEl.classList.add("hidden");
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "▶ Execute Script";
      }
    });
  }

  function promptDeleteItems(relPaths, singleLabel = "") {
    if (!relPaths || !relPaths.length) return;
    const summary = relPaths.length === 1
      ? `<strong>${esc(singleLabel || relPaths[0])}</strong>`
      : `<strong>${relPaths.length} selected items</strong>`;
    openDialog("Confirm Permanent Delete", `
      <form id="formConfirmDelete" class="form-stack">
        <p class="muted">Permanently delete ${summary}? This cannot be undone.</p>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
          <button type="submit" id="btnConfirmDeleteSubmit" class="btn btn-danger">Delete Permanently</button>
        </div>
      </form>`);
    $("#dialogBody [data-close='dialogModal']").addEventListener("click", () => closeModal("dialogModal"));
    $("#formConfirmDelete").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = $("#btnConfirmDeleteSubmit");
      submitBtn.disabled = true;
      submitBtn.textContent = "Deleting…";
      try {
        const res = await apiFetch("/files/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ root_id: state.activeRootId, rel_paths: relPaths }),
        });
        closeModal("dialogModal");
        const delCount = Number(res.deleted || 0);
        const failList = res.failed || [];
        if (delCount > 0 && !failList.length) {
          toast(`Deleted ${delCount} item(s)`, "success");
        } else if (delCount > 0 && failList.length) {
          toast(`Deleted ${delCount}, but ${failList.length} failed: ${failList[0].error}`, "error");
        } else {
          toast(failList[0]?.error || "Nothing was deleted", "error");
        }
      } catch (err) {
        closeModal("dialogModal");
        toast(`Delete failed: ${err.message}`, "error");
      } finally {
        state.selected.clear();
        updateSelectionBar();
        if (state.searchMode && state.searchQuery) {
          await runSearch(state.searchQuery);
        } else {
          await loadDirectory(state.activeRootId, state.currentRelPath);
        }
      }
    });
  }

  function promptRename(relPath, currentName) {
    openDialog("Rename Item", `
      <form id="formRename" class="form-stack">
        <label>New Name
          <input id="renameInput" type="text" value="${esc(currentName)}" required />
        </label>
        <button type="submit" class="btn btn-primary">Rename</button>
      </form>`);
    $("#renameInput").select();
    $("#formRename").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/files/rename", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ root_id: state.activeRootId, rel_path: relPath, new_name: $("#renameInput").value }),
        });
        closeModal("dialogModal");
        toast("Renamed successfully", "success");
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openExtractDialog(relPath) {
    openDialog("Extract Archive", `
      <form id="formExtract" class="form-stack">
        <div class="muted">Archive: <strong>${esc(relPath)}</strong></div>
        <label>
          <span style="display:flex; align-items:center; gap:8px;">
            <input id="extSubfolder" type="checkbox" checked style="width:auto;" />
            Extract into a new subfolder
          </span>
        </label>
        <label>Password (leave empty if none)
          <input id="extPassword" type="password" placeholder="Optional archive password" />
        </label>
        <button type="submit" class="btn btn-primary">📦 Extract Now</button>
      </form>`);
    $("#formExtract").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        toast("Extracting archive…", "info");
        const res = await apiFetch("/archives/extract", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: state.activeRootId,
            rel_path: relPath,
            dest_rel_path: state.currentRelPath,
            into_subfolder: $("#extSubfolder").checked,
            password: $("#extPassword").value,
          }),
        });
        closeModal("dialogModal");
        toast(`Extracted using ${res.engine}!`, "success");
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openCompressDialog() {
    const selected = Array.from(state.selected);
    if (!selected.length) return;
    const formats = state.localInfo?.archives?.compress_formats || ["zip", "tar.gz", "tar.xz"];
    openDialog("Compress Selected Items", `
      <form id="formCompress" class="form-stack">
        <div class="muted">Packing ${selected.length} item(s) in current folder</div>
        <label>Archive Name
          <input id="compName" type="text" value="archive" required />
        </label>
        <label>Format
          <select id="compFmt">
            ${formats.map((f) => `<option value="${esc(f)}">.${esc(f)}</option>`).join("")}
          </select>
        </label>
        <button type="submit" class="btn btn-primary">🗜 Create Archive</button>
      </form>`);
    $("#formCompress").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        toast("Creating archive…", "info");
        const res = await apiFetch("/archives/compress", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: state.activeRootId,
            rel_paths: selected,
            dest_rel_path: state.currentRelPath,
            archive_name: $("#compName").value,
            format: $("#compFmt").value,
          }),
        });
        closeModal("dialogModal");
        toast(`Archive created (${formatBytes(res.size)})!`, "success");
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function pasteClipboard() {
    const clip = state.clipboard;
    if (!clip || !clip.items.length) return;

    try {
      if (clip.nodeId === state.activeNodeId) {
        await apiFetch("/files/transfer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            src_root_id: clip.rootId,
            src_rel_paths: clip.items,
            dst_root_id: state.activeRootId,
            dst_rel_path: state.currentRelPath,
            mode: clip.mode,
          }),
        });
        toast(`${clip.mode === "move" ? "Moved" : "Copied"} ${clip.items.length} item(s)`, "success");
      } else {
        // Cross-machine LAN transfer (works in ALL directions: Peer->Local, Local->Peer, Peer->Peer; files & folders!)
        const verb = clip.mode === "move" ? "Moving" : "Copying";
        const widget = $("#transferWidget");
        const fill = $("#transferFill");
        const title = $("#transferTitle");
        const stats = $("#transferStats");
        if (widget) {
          widget.classList.remove("hidden");
          title.textContent = `${verb} ${clip.items.length} item(s) across LAN…`;
          fill.style.width = "50%";
          stats.textContent = "Streaming files & folders…";
        }
        try {
          const res = await apiFetch("/files/peer-transfer", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              src_node_id: clip.nodeId,
              src_root_id: clip.rootId,
              src_rel_paths: clip.items,
              dst_node_id: state.activeNodeId,
              dst_root_id: state.activeRootId,
              dst_rel_path: state.currentRelPath,
              mode: clip.mode,
            }),
          }, "local");
          toast(
            `LAN ${clip.mode === "move" ? "move" : "copy"} complete (${res.files ?? clip.items.length} file(s), ${formatBytes(res.size || 0)})!`,
            "success"
          );
        } finally {
          if (widget) widget.classList.add("hidden");
        }
      }

      if (clip.mode === "move") state.clipboard = null;
      updateSelectionBar();
      await loadDirectory(state.activeRootId, state.currentRelPath);
    } catch (err) {
      toast(`Paste failed: ${err.message}`, "error");
    }
  }

  // ==================== Media Hub, DLNA Server & Cross-Drive Consolidator ====================
  const MEDIA_MODE_ROOTS = {
    folders: "lib",
    albums: "music:albums",
    artists: "music:artists",
    genres: "music:genres",
    all: "music:all",
  };

  async function loadMediaHub() {
    await loadDlnaStatus();
    if (state.mediaMode === "drive") {
      await loadDriveMediaScan();
    } else if (state.mediaMode === "consolidate") {
      await loadConsolidatorDefaults();
    } else {
      await loadMediaLibraryBrowse(state.mediaContainerId || MEDIA_MODE_ROOTS[state.mediaMode] || "lib");
    }
  }

  function setMediaMode(mode) {
    state.mediaMode = mode;
    $$(".media-mode").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    const isDrive = mode === "drive";
    const isCons = mode === "consolidate";
    $("#mediaLibraryControls")?.classList.toggle("hidden", isDrive || isCons);
    $("#mediaDriveScanControls")?.classList.toggle("hidden", !isDrive);
    $("#mediaConsolidatorPanel")?.classList.toggle("hidden", !isCons);
    $("#mediaBreadcrumbs")?.classList.toggle("hidden", isDrive || isCons);
    $("#mediaGrid")?.classList.toggle("hidden", isCons);

    if (isCons) {
      loadConsolidatorDefaults();
    } else if (isDrive) {
      loadDriveMediaScan();
    } else {
      state.mediaContainerId = MEDIA_MODE_ROOTS[mode] || "lib";
      state.mediaSearch = "";
      const si = $("#mediaSearchInput");
      if (si) si.value = "";
      loadMediaLibraryBrowse(state.mediaContainerId);
    }
  }

  async function loadDlnaStatus() {
    try {
      const data = await apiFetch("/media/server/status");
      state.dlnaStatus = data;
      renderDlnaPanel(data);
    } catch (e) {
      const badge = $("#dlnaStatusBadge");
      if (badge) badge.textContent = "Unavailable";
      const statsLine = $("#dlnaStatsLine");
      if (statsLine) statsLine.textContent = `Could not load media server status: ${e.message}`;
    }
  }

  function renderDlnaPanel(data) {
    if (!data) return;
    const badge = $("#dlnaStatusBadge");
    const ssdp = data.ssdp || {};
    const stats = data.stats || {};
    const urls = data.urls || {};

    if (badge) {
      if (!data.enabled) {
        badge.textContent = "Disabled";
        badge.className = "badge";
      } else if (ssdp.running) {
        badge.textContent = "UPnP / DLNA Live";
        badge.className = "badge online";
      } else {
        badge.textContent = "Playlist Mode (UDP 1900 busy)";
        badge.className = "badge warn";
      }
    }

    const statsLine = $("#dlnaStatsLine");
    if (statsLine) {
      statsLine.textContent =
        `${stats.audio || 0} audio • ${stats.video || 0} videos • ${stats.albums || 0} albums • ` +
        `${stats.artists || 0} artists • ${stats.with_art || 0} with album art` +
        (stats.scanning ? " (scanning…)" : "");
    }

    const enToggle = $("#dlnaEnabledToggle");
    if (enToggle) enToggle.checked = !!data.enabled;
    const pinToggle = $("#dlnaIncludePinnedToggle");
    if (pinToggle) pinToggle.checked = !!data.include_pinned_shares;
    const friendlyLbl = $("#dlnaFriendlyLabel");
    if (friendlyLbl) friendlyLbl.textContent = data.effective_friendly_name || "HomeLAN Media";

    const xspfIn = $("#dlnaXspfUrl");
    const m3uIn = $("#dlnaM3uUrl");
    if (xspfIn) xspfIn.value = urls.xspf_playlist || "";
    if (m3uIn) m3uIn.value = urls.m3u_playlist || "";

    const dlXspf = $("#btnDownloadXspf");
    const dlM3u = $("#btnDownloadM3u");
    if (dlXspf) dlXspf.href = `${apiBase()}/media/playlist.xspf?download=true`;
    if (dlM3u) dlM3u.href = `${apiBase()}/media/playlist.m3u8?download=true`;

    const ssdpInfo = $("#dlnaSsdpInfo");
    if (ssdpInfo) {
      if (ssdp.error) {
        ssdpInfo.textContent = `⚠ ${ssdp.error}`;
      } else if (ssdp.running) {
        const ifCount = (ssdp.bound_interfaces || []).length;
        const hits = ssdp.msearch_hits || 0;
        ssdpInfo.textContent = `UDP 1900 on ${ifCount} interface(s)` + (hits ? ` • ${hits} VLC/DLNA probe(s)` : "");
      } else {
        ssdpInfo.textContent = "SSDP paused";
      }
    }

    const fwHint = $("#dlnaFirewallHint");
    if (fwHint) {
      const port = state.nodeInfo?.port || 8095;
      fwHint.innerHTML =
        `Windows Firewall tip for VLC on other devices: allow <code>UDP 1900</code> &amp; <code>TCP ${port}</code> ` +
        `(or run <code>scripts\\setup-windows.ps1</code> as Admin). Device XML: ` +
        `<a href="${esc(urls.device_xml || "/dlna/device.xml")}" target="_blank" rel="noopener">${esc(urls.device_xml || "/dlna/device.xml")}</a>`;
    }

    const listEl = $("#dlnaLibrariesList");
    if (!listEl) return;
    const libs = data.libraries || [];
    if (!libs.length) {
      listEl.innerHTML = `<div class="muted" style="font-size:0.8rem;">No media folders added yet. Add <code>D:\\music</code> or <code>D:\\movies</code> above so VLC can browse them.</div>`;
      return;
    }

    listEl.innerHTML = libs
      .map((lib) => {
        const cid = `lib:${lib.id}`;
        const xspf = `${apiBase()}/media/playlist.xspf?container_id=${encodeURIComponent(cid)}&download=true`;
        const srcBadge = lib.source === "pinned"
          ? `<span class="badge">Pinned Folder</span>`
          : `<span class="badge">${esc((lib.media_type || "all").toUpperCase())}</span>`;
        const rmBtn = lib.source === "library"
          ? `<button type="button" class="btn btn-danger btn-sm" data-rm-mlib="${esc(lib.id)}" title="Remove from Media Server">✕</button>`
          : "";
        return `
          <div class="dlna-lib-row">
            <div class="dlna-lib-meta">
              <div class="dlna-lib-name">${esc(lib.name)} ${srcBadge}</div>
              <div class="dlna-lib-path" title="${esc(lib.path)}">${esc(lib.path)}</div>
            </div>
            <div class="action-group">
              <button type="button" class="btn btn-ghost btn-sm" data-open-mlib="${esc(cid)}">Browse</button>
              <a class="btn btn-ghost btn-sm" href="${esc(xspf)}" title="Download VLC XSPF playlist with album art">VLC .xspf</a>
              ${rmBtn}
            </div>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("[data-open-mlib]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mediaMode = "folders";
        $$(".media-mode").forEach((b) => b.classList.toggle("active", b.dataset.mode === "folders"));
        $("#mediaLibraryControls")?.classList.remove("hidden");
        $("#mediaDriveScanControls")?.classList.add("hidden");
        $("#mediaConsolidatorPanel")?.classList.add("hidden");
        $("#mediaBreadcrumbs")?.classList.remove("hidden");
        $("#mediaGrid")?.classList.remove("hidden");
        loadMediaLibraryBrowse(btn.dataset.openMlib);
      });
    });

    listEl.querySelectorAll("[data-rm-mlib]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch(`/media/server/libraries/${encodeURIComponent(btn.dataset.rmMlib)}`, { method: "DELETE" });
          toast("Removed folder from Media Server", "success");
          await loadMediaHub();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  async function loadMediaLibraryBrowse(containerId = "lib") {
    state.mediaContainerId = containerId || "lib";
    const grid = $("#mediaGrid");
    if (!grid) return;
    grid.innerHTML = `<div class="empty-state">Loading media library…</div>`;
    try {
      const params = new URLSearchParams({
        container_id: state.mediaContainerId,
        q: state.mediaSearch || "",
        limit: "300",
      });
      const data = await apiFetch(`/media/library/browse?${params.toString()}`);
      state.mediaContainers = data.containers || [];
      state.mediaItems = data.items || [];

      // Update current container VLC playlist links
      const xspfBtn = $("#btnCurrentContainerXspf");
      if (xspfBtn) {
        xspfBtn.href = `${apiBase()}/media/playlist.xspf?container_id=${encodeURIComponent(state.mediaContainerId)}&download=true`;
      }
      const copyM3uBtn = $("#btnCopyContainerM3u");
      if (copyM3uBtn) {
        const lanBase = state.dlnaStatus?.urls?.lan_base || window.location.origin;
        copyM3uBtn.dataset.vlcUrl = `${lanBase}/api/media/playlist.xspf?container_id=${encodeURIComponent(state.mediaContainerId)}`;
      }

      renderMediaBreadcrumbs(data.breadcrumbs || []);
      renderLibraryMediaGrid();
    } catch (e) {
      grid.innerHTML = `<div class="empty-state">⚠️ ${esc(e.message)}</div>`;
    }
  }

  function renderMediaBreadcrumbs(crumbs) {
    const host = $("#mediaBreadcrumbs");
    if (!host) return;
    if (!crumbs.length) {
      host.innerHTML = "";
      return;
    }
    host.innerHTML = crumbs
      .map((c, idx) => {
        const isLast = idx === crumbs.length - 1;
        return `
          ${idx > 0 ? '<span class="media-crumb-sep">›</span>' : ""}
          <button type="button" class="media-crumb ${isLast ? "active" : ""}" data-mcid="${esc(c.id)}">${esc(c.title)}</button>`;
      })
      .join("");
    host.querySelectorAll(".media-crumb").forEach((btn) => {
      btn.addEventListener("click", () => loadMediaLibraryBrowse(btn.dataset.mcid));
    });
  }

  function renderLibraryMediaGrid() {
    const grid = $("#mediaGrid");
    if (!grid) return;
    if (!state.mediaContainers.length && !state.mediaItems.length) {
      const hasLibs = (state.dlnaStatus?.libraries || []).length > 0;
      grid.innerHTML = hasLibs
        ? `<div class="empty-state">No media items matched here. Try clicking <strong>↻ Rescan Libraries</strong> or switching category tabs.</div>`
        : `<div class="empty-state">Add your music/movie folder (e.g., <code>D:\\music</code>) in the <strong>Media Server Folders</strong> panel above, or use <strong>📦 Consolidate Drives</strong> to gather media across all drives.</div>`;
      return;
    }

    const folderCards = state.mediaContainers
      .map((c) => {
        const iconChar = c.upnp_class?.includes("musicAlbum")
          ? "💿"
          : c.upnp_class?.includes("musicArtist")
            ? "🎤"
            : c.upnp_class?.includes("musicGenre")
              ? "🏷"
              : "📁";
        const poster = c.art_url
          ? `<img loading="lazy" src="${esc(c.art_url)}" alt="${esc(c.title)}" />`
          : `<span style="font-size:2.4rem;">${iconChar}</span>`;
        const sub = c.subtitle || `${c.child_count} item(s)`;
        const dlXspf = `${apiBase()}/media/playlist.xspf?container_id=${encodeURIComponent(c.id)}&download=true`;
        return `
          <div class="media-card is-folder" data-cid="${esc(c.id)}">
            <div class="media-poster">
              ${poster}
              <span class="media-tag">${c.child_count}</span>
              <a class="media-vlc-mini" href="${esc(dlXspf)}" title="Open this folder in VLC with album art" onclick="event.stopPropagation()">▶ VLC</a>
            </div>
            <div class="media-info">
              <div class="media-title" title="${esc(c.title)}">${esc(c.title)}</div>
              <div class="media-sub" title="${esc(sub)}">${esc(sub)}</div>
            </div>
          </div>`;
      })
      .join("");

    const itemCards = state.mediaItems
      .map((m, idx) => {
        const poster = m.art_url
          ? `<img loading="lazy" src="${esc(m.art_url)}" alt="${esc(m.title || m.name)}" />`
          : iconForCategory(m.category, false, 38);
        const title = m.title || m.name;
        const subParts = [];
        if (m.artist && m.artist !== "Unknown Artist") subParts.push(m.artist);
        if (m.album) subParts.push(m.album);
        if (!subParts.length) subParts.push(formatBytes(m.size));
        return `
          <div class="media-card" data-midx="${idx}">
            <div class="media-poster">
              ${poster}
              <span class="media-tag">${esc((m.ext || "").replace(".", "") || m.category)}</span>
            </div>
            <div class="media-info">
              <div class="media-title" title="${esc(title)}">${esc(title)}</div>
              <div class="media-sub" title="${esc(subParts.join(" • "))}">${esc(subParts.join(" • "))}</div>
            </div>
          </div>`;
      })
      .join("");

    grid.innerHTML = folderCards + itemCards;

    grid.querySelectorAll(".media-card[data-cid]").forEach((card) => {
      card.addEventListener("click", () => loadMediaLibraryBrowse(card.dataset.cid));
    });
    grid.querySelectorAll(".media-card[data-midx]").forEach((card) => {
      card.addEventListener("click", () => {
        const idx = Number(card.dataset.midx);
        const item = state.mediaItems[idx];
        if (item) openPreview(item, state.mediaItems);
      });
    });
  }

  async function loadDriveMediaScan() {
    if (!state.activeRootId) {
      $("#mediaGrid").innerHTML = `<div class="empty-state">Select a drive in the sidebar to scan media.</div>`;
      return;
    }
    $("#mediaGrid").innerHTML = `<div class="empty-state">Scanning media on selected drive…</div>`;
    try {
      const params = new URLSearchParams({
        root_id: state.activeRootId,
        rel_path: state.currentRelPath,
        media_type: state.mediaFilter,
      });
      const data = await apiFetch(`/media/scan?${params.toString()}`);
      state.mediaItems = data.items || [];
      renderMediaGrid();
    } catch (e) {
      $("#mediaGrid").innerHTML = `<div class="empty-state">⚠️ ${esc(e.message)}</div>`;
    }
  }

  function renderMediaGrid() {
    const grid = $("#mediaGrid");
    if (!state.mediaItems.length) {
      grid.innerHTML = `<div class="empty-state">No videos, music, or photos found in this drive/folder.</div>`;
      return;
    }
    grid.innerHTML = state.mediaItems
      .map((m, idx) => {
        const poster = m.category === "image"
          ? `<img loading="lazy" src="${esc(directStreamUrl(state.activeRootId, m.rel_path, false))}" alt="${esc(m.name)}" />`
          : iconForCategory(m.category, false, 38);
        return `
          <div class="media-card" data-midx="${idx}">
            <div class="media-poster">
              ${poster}
              <span class="media-tag">${esc(m.ext.replace(".", "") || m.category)}</span>
            </div>
            <div class="media-info">
              <div class="media-title" title="${esc(m.name)}">${esc(m.name)}</div>
              <div class="muted">${formatBytes(m.size)} • ${esc(m.folder || "Root")}</div>
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll(".media-card").forEach((card) => {
      card.addEventListener("click", () => {
        const idx = Number(card.dataset.midx);
        const item = state.mediaItems[idx];
        if (item) openPreview(item, state.mediaItems);
      });
    });
  }

  // ---- Cross-Drive Media Consolidator (Move All Drives -> D:\music & D:\movies) ----
  async function loadConsolidatorDefaults() {
    try {
      const data = await apiFetch("/media/consolidate/defaults");
      state.consDefaults = data;
      const musicIn = $("#consMusicDest");
      const moviesIn = $("#consMoviesDest");
      if (musicIn && !musicIn.value.trim()) musicIn.value = data.music_dest || "D:\\music";
      if (moviesIn && !moviesIn.value.trim()) moviesIn.value = data.movies_dest || "D:\\movies";
      const pinIn = $("#consPinInput");
      if (pinIn && !pinIn.value) pinIn.value = sessionStorage.getItem("hl_pin") || "";

      const spaceNote = $("#consDestSpaceNote");
      if (spaceNote) {
        const freeTxt = data.dest_free_bytes ? `${formatBytes(data.dest_free_bytes)} free on destination drive` : "";
        const movTxt = data.movies_exists ? "movies folder exists" : "movies folder will be created automatically";
        spaceNote.textContent = [freeTxt, movTxt].filter(Boolean).join(" • ");
      }

      const host = $("#consDrivesChecks");
      if (host) {
        const drives = data.drives || [];
        if (!drives.length) {
          host.innerHTML = `<strong style="font-size:0.82rem;">Source Drives:</strong> <span class="muted">No local drives detected</span>`;
        } else {
          host.innerHTML =
            `<strong style="font-size:0.82rem;">Source Drives:</strong>` +
            drives
              .map(
                (d) => `
                  <label class="toggle-chip">
                    <input type="checkbox" class="cons-drive-chk" value="${esc(d.id)}" checked />
                    <span>${esc(d.name)}</span>
                  </label>`
              )
              .join("");
        }
      }
    } catch (err) {
      toast(`Could not load consolidator defaults: ${err.message}`, "error");
    }
  }

  async function runConsolidateScan() {
    const btn = $("#btnRunConsScan");
    const srcIds = $$(".cons-drive-chk:checked").map((el) => el.value);
    if (!srcIds.length) {
      toast("Select at least one source drive to scan.", "error");
      return;
    }
    const incAudio = $("#consIncAudio")?.checked ?? true;
    const incVideo = $("#consIncVideo")?.checked ?? true;
    if (!incAudio && !incVideo) {
      toast("Enable Music and/or Movies to scan.", "error");
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Scanning drives…";
    }
    $("#consResultBanner")?.classList.add("hidden");

    try {
      const payload = {
        source_root_ids: srcIds,
        music_dest: $("#consMusicDest").value.trim(),
        movies_dest: $("#consMoviesDest").value.trim(),
        include_audio: incAudio,
        include_video: incVideo,
        min_audio_kb: Number($("#consMinAudioKb").value || 0),
        min_video_mb: Number($("#consMinVideoMb").value || 0),
        name_filter: $("#consNameFilter").value.trim(),
        organize_mode: $("#consOrganizeMode").value,
      };
      const data = await apiFetch("/media/consolidate/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.consScanResult = data;
      state.consSelectedIds = new Set((data.items || []).map((x) => x.id));
      renderConsolidatePreview();
      toast(`Found ${data.count} media file(s) (${data.audio_count} music, ${data.video_count} movies)`, "success");
    } catch (err) {
      toast(`Scan failed: ${err.message}`, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "🔍 Scan & Preview Matching Files";
      }
    }
  }

  function updateConsolidateSummary() {
    const res = state.consScanResult;
    if (!res) return;
    const all = res.items || [];
    const chosen = all.filter((x) => state.consSelectedIds.has(x.id));
    const chosenBytes = chosen.reduce((acc, x) => acc + (x.size || 0), 0);
    const chosenAudio = chosen.filter((x) => x.category === "audio").length;
    const chosenVideo = chosen.filter((x) => x.category === "video").length;
    const spaceWarn = res.dest_free_bytes && chosenBytes > res.dest_free_bytes
      ? ` <strong style="color:var(--danger);">⚠ Exceeds free space (${formatBytes(res.dest_free_bytes)})!</strong>`
      : res.dest_free_bytes
        ? ` • Dest free: ${formatBytes(res.dest_free_bytes)}`
        : "";
    const truncNote = res.truncated ? " (capped at 2500 — narrow filter or run in batches)" : "";
    const sumEl = $("#consSummaryText");
    if (sumEl) {
      sumEl.innerHTML =
        `Selected <strong>${chosen.length}</strong> of ${all.length} file(s) ` +
        `(🎵 ${chosenAudio} music, 🎬 ${chosenVideo} movies • <strong>${formatBytes(chosenBytes)}</strong>)` +
        spaceWarn + esc(truncNote);
    }
    const execBtn = $("#btnExecuteConsolidate");
    if (execBtn) {
      const mode = $("#consExecMode")?.value || "move";
      execBtn.textContent = `${mode === "copy" ? "📋 Copy" : "🚚 Move"} ${chosen.length} Selected File(s)`;
      execBtn.disabled = chosen.length === 0;
    }
    const hdrChk = $("#consHeaderCheck");
    if (hdrChk) hdrChk.checked = all.length > 0 && chosen.length === all.length;
  }

  function renderConsolidatePreview() {
    const sec = $("#consPreviewSection");
    const tbody = $("#consTableBody");
    const res = state.consScanResult;
    if (!sec || !tbody || !res) return;
    sec.classList.remove("hidden");

    const items = res.items || [];
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center; padding:18px;">No matching media files found outside ${esc(res.music_dest)} and ${esc(res.movies_dest)}.</td></tr>`;
      updateConsolidateSummary();
      return;
    }

    tbody.innerHTML = items
      .map((it) => {
        const checked = state.consSelectedIds.has(it.id) ? "checked" : "";
        const typeBadge = it.category === "audio"
          ? `<span class="badge">🎵 Music</span>`
          : `<span class="badge online">🎬 Movie</span>`;
        const statusBadge = it.conflict === "same_size"
          ? `<span class="badge warn">Duplicate</span>`
          : it.conflict === "name_exists"
            ? `<span class="badge warn">Name Exists</span>`
            : `<span class="badge">Ready</span>`;
        return `
          <tr>
            <td><input type="checkbox" class="cons-row-chk" data-id="${esc(it.id)}" ${checked} /></td>
            <td>${typeBadge}</td>
            <td>
              <div><strong>${esc(it.name)}</strong></div>
              <div class="cons-path-sub">${esc(it.src_path)}</div>
            </td>
            <td><div class="cons-path-sub">${esc(it.dst_path)}</div></td>
            <td>${formatBytes(it.size)}</td>
            <td>${statusBadge}</td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".cons-row-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        if (chk.checked) state.consSelectedIds.add(chk.dataset.id);
        else state.consSelectedIds.delete(chk.dataset.id);
        updateConsolidateSummary();
      });
    });

    updateConsolidateSummary();
  }

  async function executeConsolidation() {
    const res = state.consScanResult;
    if (!res) return;
    const chosen = (res.items || []).filter((x) => state.consSelectedIds.has(x.id));
    if (!chosen.length) {
      toast("Select at least one file to transfer.", "error");
      return;
    }
    const pin = ($("#consPinInput")?.value || "").trim();
    if (!pin) {
      toast("Enter your Security PIN (default: 1234) to execute move/copy.", "error");
      $("#consPinInput")?.focus();
      return;
    }
    const mode = $("#consExecMode")?.value || "move";
    const btn = $("#btnExecuteConsolidate");
    if (btn) {
      btn.disabled = true;
      btn.textContent = mode === "move" ? "⏳ Moving files…" : "⏳ Copying files…";
    }

    try {
      const out = await apiFetch("/media/consolidate/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: chosen,
          music_dest: res.music_dest,
          movies_dest: res.movies_dest,
          mode,
          conflict_policy: $("#consConflictPolicy")?.value || "skip_same",
          include_companions: $("#consIncludeCompanions")?.checked ?? true,
          register_dlna_libraries: $("#consRegisterDlna")?.checked ?? true,
          pin,
        }),
      });
      sessionStorage.setItem("hl_pin", pin);

      const banner = $("#consResultBanner");
      if (banner) {
        const errHtml = out.error_count
          ? `<div style="margin-top:6px; color:var(--danger);">Errors (${out.error_count}): ${esc(out.errors.slice(0, 5).map((e) => `${e.file}: ${e.error}`).join(" | "))}</div>`
          : "";
        banner.innerHTML =
          `<strong>✅ Completed (${esc(out.mode.toUpperCase())})!</strong> ` +
          `Transferred <strong>${out.transferred_count}</strong> file(s) (${formatBytes(out.transferred_bytes)}), ` +
          `skipped <strong>${out.skipped_count}</strong>, companion art/subtitles <strong>${out.companion_count}</strong>. ` +
          `Music &amp; Movies folders are ready in <code>${esc(out.music_dest)}</code> and <code>${esc(out.movies_dest)}</code> and indexed for VLC/DLNA!` +
          errHtml;
        banner.classList.remove("hidden");
      }
      toast(`Transferred ${out.transferred_count} media file(s) and updated DLNA Media Server!`, "success");
      await loadDlnaStatus();
      // Remove successfully transferred items from current preview list
      if (mode === "move" && out.transferred_count > 0) {
        const movedSrcs = new Set((out.details_sample || []).filter((d) => d.status === "moved").map((d) => d.src));
        if (movedSrcs.size) {
          res.items = res.items.filter((x) => !movedSrcs.has(x.src_path));
          state.consSelectedIds = new Set(res.items.map((x) => x.id));
          renderConsolidatePreview();
        }
      }
    } catch (err) {
      toast(`Consolidation failed: ${err.message}`, "error");
    } finally {
      updateConsolidateSummary();
    }
  }

  // ==================== Drives & Mounter Page ====================
  function renderDrivesPage() {
    const grid = $("#drivesCardGrid");
    grid.innerHTML = state.drives
      .filter((d) => d.kind !== "cloud")
      .map((d) => {
        const kindBadge = d.kind === "android"
          ? "badge-android"
          : d.kind === "pinned" ? "badge-pin" : d.kind === "removable" ? "badge-usb" : d.kind === "network" ? "badge-net" : "";
        const fillCls = d.percent > 90 ? "crit" : d.percent > 75 ? "warn" : "";
        const unpinBtn = d.pinned
          ? `<button class="btn btn-danger btn-sm" data-unpin="${esc(d.id)}">Unpin</button>`
          : "";
        const unpairBtn = d.android
          ? `<button class="btn btn-danger btn-sm" data-unpair-android="${esc(d.id)}">Unpair</button>`
          : "";
        const unmountBtn = d.kind === "network"
          ? `<button class="btn btn-warn btn-sm" data-unmount="${esc(d.path)}">Disconnect</button>`
          : "";
        const capBlock = d.android
          ? `<div class="muted">Mounted over Wi-Fi/USB for direct File Manager browsing &amp; PC↔Phone copy.</div>`
          : d.is_cloud_virtual
            ? `<div class="muted">Virtual cloud drive (Windows reports local cache size; connect via Cloud Drives → rclone to view real 5 TB+ cloud quota).</div>`
            : `<div class="cap-bar"><div class="cap-fill ${fillCls}" style="width:${Math.min(100, d.percent || 0)}%"></div></div>
               <div class="drive-meta">
                 <span>Used: ${formatBytes(d.used)} (${Math.round(d.percent || 0)}%)</span>
                 <span>Free: ${formatBytes(d.free)} / ${formatBytes(d.total)}</span>
               </div>`;
        return `
          <div class="panel-card">
            <div class="panel-header-row">
              <strong>${esc(d.name)}</strong>
              <span class="badge ${kindBadge}">${esc(d.fstype)}</span>
            </div>
            <div class="muted">${esc(d.path)}</div>
            ${capBlock}
            <div class="card-actions">
              <button class="btn btn-primary btn-sm" data-browse-drive="${esc(d.id)}">Browse</button>
              ${unpinBtn}
              ${unpairBtn}
              ${unmountBtn}
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll("[data-browse-drive]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        switchView("files");
        await loadDirectory(btn.dataset.browseDrive, "");
      });
    });
    grid.querySelectorAll("[data-unpin]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/shares/pin/${encodeURIComponent(btn.dataset.unpin)}`, { method: "DELETE" });
        toast("Folder unpinned", "success");
        await loadDrives(true);
      });
    });
    grid.querySelectorAll("[data-unpair-android]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/android/${encodeURIComponent(btn.dataset.unpairAndroid)}`, { method: "DELETE" });
        toast("Android device unpaired", "info");
        await loadDrives(true);
      });
    });
    grid.querySelectorAll("[data-unmount]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch("/drives/unmount", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ target: btn.dataset.unmount }),
          });
          toast("Network drive disconnected", "success");
          await loadDrives(true);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  async function openAndroidPairingModal() {
    let status = { capabilities: { has_adb: false, adb_connected: [] }, paired: [] };
    try {
      status = await apiFetch("/android/status");
    } catch {
      // fallback
    }
    const caps = status.capabilities || {};
    const lanUrl = state.localInfo ? `http://${state.localInfo.node.ip}:${state.localInfo.node.port}` : window.location.origin;
    const adbConnectedHtml = (caps.adb_connected || []).length
      ? `<div class="info-box"><strong>Detected ADB Devices:</strong><br/>${caps.adb_connected
          .map((d) => `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-top:6px;">
              <span>${esc(d.model)} (<code>${esc(d.serial)}</code>)</span>
              <button type="button" class="btn btn-primary btn-sm" data-mount-adb="${esc(d.serial)}" data-adb-model="${esc(d.model)}">Mount</button>
            </div>`)
          .join("")}</div>`
      : "";

    const adbNotice = caps.has_adb
      ? `<div class="muted">ADB detected at <code>${esc(caps.adb_path)}</code></div>`
      : `<div class="info-box"><strong>ADB not installed on this PC yet.</strong><br/>
         Use the <strong>Wi-Fi FTP</strong> tab (works immediately with zero PC install), or install ADB via:<br/>
         Windows: <code>winget install Google.PlatformTools</code><br/>
         Linux: <code>sudo apt install adb</code></div>`;

    openDialog("Pair Android Phone to File Manager", `
      <div class="pair-tabs">
        <button type="button" class="btn btn-primary btn-sm pair-tab-btn" data-ptab="ftp">Wi-Fi FTP (Easiest)</button>
        <button type="button" class="btn btn-ghost btn-sm pair-tab-btn" data-ptab="adb">Android 11+ Wireless ADB</button>
        <button type="button" class="btn btn-ghost btn-sm pair-tab-btn" data-ptab="qr">Scan QR Code</button>
      </div>

      <div id="ptab-ftp" class="pair-tab-pane active">
        <div class="info-box">
          <strong>2-Step Wireless Setup (No Root, No USB):</strong><br/>
          1. On Android, open <em>CX File Explorer</em>, <em>Material Files</em>, <em>Solid Explorer</em>, or <em>Mi File Manager</em> and tap <strong>Start FTP Server</strong>.<br/>
          2. Enter the address shown on your phone (e.g. <code>ftp://192.168.1.42:2121</code>) below.
        </div>
        <form id="formPairAndroidFtp" class="form-stack">
          <label>Phone Name
            <input id="andFtpName" type="text" placeholder="e.g., Pixel Phone, Galaxy S24" required />
          </label>
          <div class="form-row">
            <label>Phone IP or ftp:// Address
              <input id="andFtpHost" type="text" placeholder="192.168.1.42 or ftp://192.168.1.42:2121" required />
            </label>
            <label>Port
              <input id="andFtpPort" type="number" value="2121" />
            </label>
          </div>
          <div class="form-row">
            <label>Username (blank = anonymous)
              <input id="andFtpUser" type="text" placeholder="anonymous" />
            </label>
            <label>Password (optional)
              <input id="andFtpPass" type="password" />
            </label>
          </div>
          <button type="submit" class="btn btn-primary">Test Connection &amp; Mount Phone</button>
        </form>
      </div>

      <div id="ptab-adb" class="pair-tab-pane">
        ${adbNotice}
        ${adbConnectedHtml}
        <div class="info-box">
          On Android 11+: <strong>Settings → Developer Options → Wireless Debugging → Pair device with pairing code</strong>.
        </div>
        <form id="formPairAndroidAdb" class="form-stack">
          <label>Phone Name
            <input id="andAdbName" type="text" placeholder="e.g., My Android Phone" />
          </label>
          <div class="form-row">
            <label>Pairing IP:Port
              <input id="andAdbPairAddr" type="text" placeholder="192.168.1.42:37421" required />
            </label>
            <label>6-Digit Pairing Code
              <input id="andAdbCode" type="text" placeholder="123456" required />
            </label>
          </div>
          <label>Connect IP:Port (shown on main Wireless Debugging screen)
            <input id="andAdbConnAddr" type="text" placeholder="192.168.1.42:41893" />
          </label>
          <button type="submit" class="btn btn-primary">Pair &amp; Mount via ADB</button>
        </form>
      </div>

      <div id="ptab-qr" class="pair-tab-pane">
        <div class="qr-wrap">
          <img src="${esc(apiBase())}/qr.svg?t=${Date.now()}" alt="HomeLAN QR Code" />
          <strong>Scan from Android Camera or iPad</strong>
          <code>${esc(lanUrl)}</code>
          <div class="muted" style="text-align:center;">Opens HomeLAN Suite directly on your phone to upload camera photos or stream media over Wi-Fi.</div>
        </div>
      </div>
    `);

    $$(".pair-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.ptab;
        $$(".pair-tab-btn").forEach((b) => {
          b.classList.toggle("btn-primary", b === btn);
          b.classList.toggle("btn-ghost", b !== btn);
        });
        $$(".pair-tab-pane").forEach((p) => p.classList.toggle("active", p.id === `ptab-${target}`));
      });
    });

    $("#formPairAndroidFtp").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        toast("Connecting to Android FTP server…", "info");
        const res = await apiFetch("/android/pair-ftp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#andFtpName").value,
            host: $("#andFtpHost").value,
            port: Number($("#andFtpPort").value || 2121),
            username: $("#andFtpUser").value,
            password: $("#andFtpPass").value,
          }),
        });
        closeModal("dialogModal");
        toast(`Paired ${res.device.name}! Opening phone storage…`, "success");
        await loadDrives(true);
        switchView("files");
        await loadDirectory(res.device.id, "");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#formPairAndroidAdb").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        toast("Pairing Android via Wireless ADB…", "info");
        const res = await apiFetch("/android/pair-adb", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#andAdbName").value,
            pair_address: $("#andAdbPairAddr").value,
            pair_code: $("#andAdbCode").value,
            connect_address: $("#andAdbConnAddr").value,
          }),
        });
        closeModal("dialogModal");
        toast(res.message || "Android paired via ADB!", "success");
        await loadDrives(true);
        if (res.device?.id) {
          switchView("files");
          await loadDirectory(res.device.id, "");
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $$("[data-mount-adb]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await apiFetch("/android/connect-adb", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              connect_address: btn.dataset.mountAdb,
              name: btn.dataset.adbModel,
            }),
          });
          closeModal("dialogModal");
          toast(`Mounted ${res.device.name}!`, "success");
          await loadDrives(true);
          switchView("files");
          await loadDirectory(res.device.id, "");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function renderArchiveCapabilities() {
    const info = state.localInfo;
    if (!info) return;
    const arch = info.archives;
    const n = info.node;
    $("#archiveCapabilitiesInfo").innerHTML = `
      <div><strong>7-Zip CLI:</strong> ${arch.has_7z ? `✅ Detected (${esc(arch.seven_z_path)})` : "⚠️ Not detected yet (ZIP & TAR work natively; run setup script to install 7-Zip for .7z/.rar/.iso)"}</div>
      <div style="margin-top:4px;"><strong>Extract formats:</strong> ${arch.extract_formats.map((f) => `<code>${esc(f)}</code>`).join(" ")}</div>`;

    $("#smbQuickGuide").innerHTML = `
      <strong>Native LAN Access from iPad, Android &amp; PCs:</strong><br/>
      • <strong>Web Portal (Any device):</strong> <code>http://${esc(n.ip)}:${esc(n.port)}</code><br/>
      • <strong>iPad Files App / macOS / Linux SMB:</strong> <code>smb://${esc(n.ip)}</code><br/>
      • <strong>Windows Explorer SMB:</strong> <code>\\\\${esc(n.ip)}</code>`;
  }

  // ==================== Devices & WOL Page ====================
  function renderDevicesPage() {
    const grid = $("#devicesGrid");
    grid.innerHTML = state.devices
      .map((d) => {
        const statusBadge = d.online
          ? (d.is_homelan
              ? `<span class="badge badge-online">● Online (HomeLAN)</span>`
              : `<span class="badge badge-online">● Online${d.has_smb ? " (SMB)" : " (LAN)"}</span>`)
          : `<span class="badge badge-offline">○ Offline / Sleeping</span>`;
        const browseBtn = d.online && d.is_homelan
          ? `<button class="btn btn-primary btn-sm" data-dev-browse="${esc(d.id)}">Browse Drives</button>`
          : (d.online && d.has_smb && d.ip
              ? `<button class="btn btn-accent btn-sm" data-dev-smb="\\\\${esc(d.ip)}\\" title="Mount Windows/Samba SMB Share">Mount SMB Share</button>`
              : "");
        const wakeBtn = !d.is_self && d.mac
          ? `<button class="btn btn-success btn-sm" data-dev-wake="${esc(d.mac)}" data-dev-ip="${esc(d.ip)}">⚡ Wake (WOL)</button>`
          : "";
        const powerBtns = d.online && d.is_homelan
          ? `
            <button class="btn btn-warn btn-sm" data-dev-power="sleep" data-dev-id="${esc(d.id)}" data-dev-name="${esc(d.name)}">🌙 Sleep</button>
            <button class="btn btn-danger btn-sm" data-dev-power="shutdown" data-dev-id="${esc(d.id)}" data-dev-name="${esc(d.name)}">⏻ Shutdown</button>`
          : "";
        const removeBtn = !d.is_self
          ? `<button class="btn btn-ghost btn-sm" data-dev-del="${esc(d.id)}" title="Remove">🗑</button>`
          : "";
        return `
          <div class="panel-card">
            <div class="panel-header-row">
              <strong>${esc(d.name)}${d.is_self ? " (This PC)" : ""}</strong>
              ${statusBadge}
            </div>
            <div class="muted">OS: ${esc(d.os || "Unknown")} • IP: <code>${esc(d.ip || "—")}</code></div>
            <div class="muted">MAC: <code>${esc(d.mac || "—")}</code> • Last seen: ${formatDate(d.last_seen)}</div>
            <div class="card-actions">
              ${browseBtn}
              ${wakeBtn}
              ${powerBtns}
              ${removeBtn}
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll("[data-dev-browse]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.activeNodeId = btn.dataset.devBrowse;
        renderSidebarNodes();
        switchView("files");
        await loadDrives(false);
      });
    });

    grid.querySelectorAll("[data-dev-smb]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchView("drives");
        const input = $("#mountNetPath");
        input.value = btn.dataset.devSmb;
        input.focus();
        toast(`Pre-filled ${btn.dataset.devSmb} — add share name (or use Scan Home Network to list shares).`, "info");
      });
    });

    grid.querySelectorAll("[data-dev-wake]").forEach((btn) => {
      btn.addEventListener("click", () => triggerWol(btn.dataset.devWake, btn.dataset.devIp));
    });

    grid.querySelectorAll("[data-dev-power]").forEach((btn) => {
      btn.addEventListener("click", () => promptPowerAction(btn.dataset.devId, btn.dataset.devName, btn.dataset.devPower));
    });

    grid.querySelectorAll("[data-dev-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/devices/${encodeURIComponent(btn.dataset.devDel)}`, { method: "DELETE" }, "local");
        toast("Device removed from registry", "info");
        await loadDevices();
      });
    });
  }

  async function triggerWol(mac, ip = "") {
    try {
      const res = await apiFetch("/wol", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mac, ip }),
      }, "local");
      toast(res.message || `WOL sent to ${mac}`, "success");
      setTimeout(loadDevices, 5000);
      setTimeout(loadDevices, 12000);
      setTimeout(loadDevices, 20000);
    } catch (err) {
      toast(`WOL failed: ${err.message}`, "error");
    }
  }

  function promptPowerAction(nodeId, name, action) {
    openDialog(`${action.toUpperCase()} — ${name}`, `
      <form id="formPowerPin" class="form-stack">
        <p class="muted">Enter the Power PIN for <strong>${esc(name)}</strong> to confirm <strong>${esc(action)}</strong> (default PIN is <code>1234</code>).</p>
        <label>Power PIN
          <input id="powerPinInput" type="password" inputmode="numeric" required placeholder="Enter PIN" />
        </label>
        <button type="submit" class="btn btn-danger">Confirm ${esc(action.toUpperCase())}</button>
      </form>`);
    $("#powerPinInput").focus();
    $("#formPowerPin").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/power", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, pin: $("#powerPinInput").value }),
        }, nodeId);
        closeModal("dialogModal");
        toast(res.message || `Sent ${action} command to ${name}`, "success");
        setTimeout(loadDevices, 4000);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openAddDeviceModal(prefillIp = "", prefillMac = "") {
    openDialog("Register LAN Device for Wake-on-LAN", `
      <form id="formAddDevice" class="form-stack">
        <label>Device Name
          <input id="devName" type="text" placeholder="e.g., Bedroom Desktop, Living Room PC" required />
        </label>
        <label>MAC Address (required for WOL)
          <input id="devMac" type="text" value="${esc(prefillMac)}" placeholder="AA:BB:CC:DD:EE:FF" required />
        </label>
        <div class="form-row">
          <label>LAN IP Address (optional)
            <input id="devIp" type="text" value="${esc(prefillIp)}" placeholder="192.168.1.50" />
          </label>
          <label>OS
            <select id="devOs">
              <option value="Windows">Windows</option>
              <option value="Linux">Linux</option>
              <option value="Other">Other</option>
            </select>
          </label>
        </div>
        <button type="submit" class="btn btn-primary">Save Device</button>
      </form>`);
    $("#formAddDevice").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/devices", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#devName").value,
            mac: $("#devMac").value,
            ip: $("#devIp").value,
            os: $("#devOs").value,
          }),
        }, "local");
        closeModal("dialogModal");
        toast("Device registered for WOL!", "success");
        await loadDevices();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openSettingsModal() {
    const n = state.localInfo?.node || {};
    openDialog("HomeLAN Node Settings", `
      <form id="formSettings" class="form-stack">
        <label>This Machine Display Name
          <input id="setNodeName" type="text" value="${esc(n.node_name || "")}" required />
        </label>
        <label>Remote Power PIN (for Sleep / Shutdown)
          <input id="setPin" type="password" placeholder="Leave blank to keep current PIN" />
        </label>
        <label>Jellyfin Media Server URL (optional)
          <input id="setJellyfin" type="url" value="${esc(n.jellyfin_url || "")}" placeholder="http://192.168.1.50:8096" />
        </label>
        <label>
          <span style="display:flex; align-items:center; gap:8px;">
            <input id="setHidden" type="checkbox" ${n.allow_hidden_files ? "checked" : ""} style="width:auto;" />
            Show hidden/dot files in File Manager
          </span>
        </label>
        <button type="submit" class="btn btn-primary">Save Settings</button>
      </form>`);

    $("#formSettings").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {
        node_name: $("#setNodeName").value.trim(),
        jellyfin_url: $("#setJellyfin").value.trim(),
        allow_hidden_files: $("#setHidden").checked,
      };
      if ($("#setPin").value.trim()) {
        body.power_pin = $("#setPin").value.trim();
      }
      try {
        await apiFetch("/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }, "local");
        closeModal("dialogModal");
        toast("Settings saved", "success");
        await loadLocalInfo();
        await loadDevices();
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // ==================== Cloud Drives View ====================
  async function loadCloudView() {
    const mountedEl = $("#cloudMountedGrid");
    const detectedEl = $("#cloudDetectedList");
    try {
      const data = await apiFetch("/cloud/status");
      const mounted = data.mounted || [];
      const detected = data.detected_local || [];
      const remotes = data.rclone_remotes || [];

      // 1. Mounted Cloud Drives
      if (!mounted.length) {
        mountedEl.innerHTML = `<div class="panel-card" style="grid-column:1/-1;"><div class="muted">No cloud drives mounted yet. Mount a detected local cloud folder below, connect via WebDAV, or connect Google Drive / MEGA / Yandex / Dropbox via rclone.</div></div>`;
      } else {
        mountedEl.innerHTML = mounted
          .map((c) => {
            const loc = c.path || c.url || c.remote || "";
            const modeLabel = c.mode === "local" ? "Local Sync" : c.mode === "webdav" ? "WebDAV" : "rclone Cloud";
            const q = c.quota || {};
            const fillCls = q.percent > 90 ? "crit" : q.percent > 75 ? "warn" : "";
            const quotaHtml = q.total > 0
              ? `<div class="cap-bar"><div class="cap-fill ${fillCls}" style="width:${Math.min(100, q.percent || 0)}%"></div></div>
                 <div class="drive-meta">
                   <span>Used: ${formatBytes(q.used)} (${Math.round(q.percent || 0)}%)</span>
                   <span>Free: ${formatBytes(q.free)} / ${formatBytes(q.total)}</span>
                 </div>`
              : `<div class="muted" style="font-size:0.78rem;">${c.mode === "local" ? "Local Sync folder — use Direct Cloud Login (rclone) below to show real cloud quota (e.g. 5 TB)." : "Connected cloud storage"}</div>`;
            return `
              <div class="panel-card">
                <div class="panel-header-row">
                  <strong>${esc(c.name)}</strong>
                  <span class="badge badge-net">${esc((c.provider || "cloud").toUpperCase())} • ${modeLabel}</span>
                </div>
                <div class="muted">${esc(loc)}</div>
                ${quotaHtml}
                <div class="card-actions">
                  <button class="btn btn-primary btn-sm" data-cloud-browse="${esc(c.id)}">Browse Files</button>
                  <button class="btn btn-danger btn-sm" data-cloud-unmount="${esc(c.id)}">Unmount</button>
                </div>
              </div>`;
          })
          .join("");
      }

      mountedEl.querySelectorAll("[data-cloud-browse]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          switchView("files");
          await loadDirectory(btn.dataset.cloudBrowse, "");
        });
      });
      mountedEl.querySelectorAll("[data-cloud-unmount]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await apiFetch(`/cloud/${encodeURIComponent(btn.dataset.cloudUnmount)}`, { method: "DELETE" });
          toast("Cloud drive unmounted", "info");
          await loadDrives(true);
          await loadCloudView();
        });
      });

      // 2. Auto-detected Local Cloud Sync Folders
      if (!detected.length) {
        detectedEl.innerHTML = `<div class="muted">No local OneDrive / Google Drive / Dropbox / MEGA sync folders detected on this machine.</div>`;
      } else {
        detectedEl.innerHTML = detected
          .map((d) => {
            const already = mounted.some((m) => m.mode === "local" && m.path.toLowerCase() === d.path.toLowerCase());
            return `
              <div class="arp-row">
                <div style="min-width:0;">
                  <div><strong>${esc(d.name)}</strong> <span class="badge">${esc(d.provider.toUpperCase())}</span></div>
                  <div class="muted" style="overflow:hidden; text-overflow:ellipsis;">${esc(d.path)}</div>
                </div>
                <button class="btn ${already ? "btn-ghost" : "btn-primary"} btn-sm" data-mount-local-cloud="${esc(d.path)}" data-cloud-name="${esc(d.name)}" data-cloud-prov="${esc(d.provider)}">${already ? "Mounted" : "Mount"}</button>
              </div>`;
          })
          .join("");
        detectedEl.querySelectorAll("[data-mount-local-cloud]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              const res = await apiFetch("/cloud/mount-local", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  name: btn.dataset.cloudName,
                  provider: btn.dataset.cloudProv,
                  path: btn.dataset.mountLocalCloud,
                }),
              });
              toast(`Mounted ${res.drive.name} in Cloud Drives!`, "success");
              await loadDrives(true);
              await loadCloudView();
            } catch (err) {
              toast(err.message, "error");
            }
          });
        });
      }

      // 3. rclone status + existing remotes
      const installBtn = $("#btnInstallRclone");
      const statusTxt = $("#rcloneStatusText");
      const existingBox = $("#rcloneExistingBox");
      if (data.has_rclone) {
        installBtn.classList.add("hidden");
        statusTxt.innerHTML = `rclone engine ready (<code>${esc(data.rclone_path)}</code>). Connect Google Drive, MEGA, Yandex, Dropbox, OneDrive, pCloud, or Box directly.`;
      } else {
        installBtn.classList.remove("hidden");
        statusTxt.innerHTML = `rclone engine not installed yet. Click <strong>Install rclone Engine</strong> above (or use the WebDAV panel on the right right away).`;
      }

      if (remotes.length) {
        existingBox.classList.remove("hidden");
        existingBox.innerHTML = `<div class="info-box"><strong>Existing rclone Remotes Detected:</strong>${remotes
          .map((r) => `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-top:6px;">
              <span><strong>${esc(r.name)}</strong> (<code>${esc(r.type)}</code>)</span>
              <button type="button" class="btn btn-primary btn-sm" data-import-rc="${esc(r.remote)}" data-rc-name="${esc(r.name)}" data-rc-type="${esc(r.type)}">Mount</button>
            </div>`)
          .join("")}</div>`;
        existingBox.querySelectorAll("[data-import-rc]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              const res = await apiFetch("/cloud/mount-rclone-existing", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  name: btn.dataset.rcName,
                  provider: btn.dataset.rcType,
                  remote: btn.dataset.importRc,
                }),
              });
              toast(`Mounted ${res.drive.name}!`, "success");
              await loadDrives(true);
              await loadCloudView();
            } catch (err) {
              toast(err.message, "error");
            }
          });
        });
      } else {
        existingBox.classList.add("hidden");
      }
    } catch (err) {
      toast(`Failed to load cloud status: ${err.message}`, "error");
    }
  }

  function renderSimpleMarkdown(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    let html = "";
    let inCode = false;
    let codeBuf = [];
    let inList = false;

    const inlineFmt = (s) => esc(s)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");

    const closeList = () => {
      if (inList) { html += "</ul>"; inList = false; }
    };

    for (const raw of lines) {
      if (raw.trim().startsWith("```")) {
        closeList();
        if (!inCode) {
          inCode = true;
          codeBuf = [];
        } else {
          html += `<pre class="terminal-output" style="margin:8px 0 12px;">${esc(codeBuf.join("\n"))}</pre>`;
          inCode = false;
        }
        continue;
      }
      if (inCode) {
        codeBuf.push(raw);
        continue;
      }
      const trimmed = raw.trim();
      if (!trimmed) {
        closeList();
        continue;
      }
      if (trimmed === "---") {
        closeList();
        html += `<hr style="border:none; border-top:1px solid var(--border); margin:16px 0;" />`;
      } else if (trimmed.startsWith("### ")) {
        closeList();
        html += `<h3>${inlineFmt(trimmed.slice(4))}</h3>`;
      } else if (trimmed.startsWith("## ")) {
        closeList();
        html += `<h2 style="margin-top:20px;">${inlineFmt(trimmed.slice(3))}</h2>`;
      } else if (trimmed.startsWith("# ")) {
        closeList();
        html += `<h1 style="margin-top:0;">${inlineFmt(trimmed.slice(2))}</h1>`;
      } else if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
        if (!inList) { html += `<ul style="padding-left:20px; margin:6px 0 12px;">`; inList = true; }
        html += `<li style="margin:4px 0;">${inlineFmt(trimmed.replace(/^([-*]|\d+\.)\s+/, ""))}</li>`;
      } else {
        closeList();
        html += `<p style="margin:6px 0 10px;">${inlineFmt(trimmed)}</p>`;
      }
    }
    closeList();
    return html;
  }

  async function openUserManualModal() {
    state.activeComicNav = null;
    state.runPyTarget = null;
    state.editingTextTarget = null;
    $("#previewTitle").textContent = "HomeLAN Suite — Complete User Manual";
    $("#previewMeta").textContent = "Reference Guide · Windows, Linux, Android, iPad, Cloud & GitHub Sync";
    $("#btnPreviewPrev").classList.add("hidden");
    $("#btnPreviewNext").classList.add("hidden");
    $("#btnPreviewRunPy").classList.add("hidden");
    $("#btnPreviewSaveText").classList.add("hidden");
    $("#btnPreviewDownload").href = `${apiBase("local")}/setup/download/user-manual`;
    $("#btnPreviewDownload").setAttribute("download", "HomeLAN-User-Manual.md");
    $("#previewBody").innerHTML = `<div class="muted">Loading User Manual…</div>`;
    $("#previewModal").classList.remove("hidden");
    try {
      const data = await apiFetch("/setup/manual", {}, "local");
      $("#previewBody").innerHTML = `
        <div class="reader-shell">
          <div class="doc-reader-page">
            <div class="doc-reader-inner">${renderSimpleMarkdown(data.markdown)}</div>
          </div>
        </div>`;
    } catch (err) {
      $("#previewBody").innerHTML = `<div class="empty-state">⚠️ ${esc(err.message)}</div>`;
    }
  }

  // ==================== Install & Setup Hub ====================
  async function loadSetupView() {
    const savedPin = sessionStorage.getItem("hl_pin") || "";
    const pinInput = $("#setupPinInput");
    if (pinInput && !pinInput.value && savedPin) pinInput.value = savedPin;

    try {
      const data = await apiFetch("/setup/status");
      const auto = data.autostart || {};
      const badge = $("#autostartBadge");
      const info = $("#autostartInfo");
      if (badge) {
        badge.textContent = auto.installed ? `Installed (${auto.os})` : `Not Installed (${auto.os || "PC"})`;
        badge.className = `badge ${auto.installed ? "badge-online" : "badge-offline"}`;
      }
      if (info) {
        info.innerHTML = auto.installed
          ? `Auto-start is active on <strong>${esc(data.node?.node_name || "this PC")}</strong> (<code>${esc(auto.path || "")}</code>).`
          : `Install automatic background startup on <strong>${esc(data.node?.node_name || "this PC")}</strong> (<code>${esc(auto.os || "")}</code> — works without Admin/root).`;
      }
      const git = data.git || {};
      const gitBadge = $("#setupGitBadge");
      const gitInfo = $("#setupGitInfo");
      if (gitBadge) {
        if (git.is_git_repo && git.commit) {
          gitBadge.textContent = `${git.branch || "main"} @ ${git.commit}${git.dirty ? " (modified)" : ""}`;
          gitBadge.className = "badge badge-online";
        } else if (git.is_git_repo) {
          gitBadge.textContent = "Git Repo";
          gitBadge.className = "badge";
        } else {
          gitBadge.textContent = "ZIP Install (no .git)";
          gitBadge.className = "badge badge-offline";
        }
      }
      if (gitInfo) {
        const pcName = data.node?.node_name || "this PC";
        gitInfo.innerHTML = git.is_git_repo
          ? `Selected machine: <strong>${esc(pcName)}</strong>${git.commit_subject ? ` • Latest commit: <em>${esc(git.commit_subject)}</em>` : ""}. Uses your Security PIN below (default: <code>1234</code>).`
          : `<strong>${esc(pcName)}</strong> was installed from a ZIP (not Git). Clone with <code>git clone</code> to enable 1-click <code>git pull</code> updates, or use <strong>Restart Server</strong>.`;
      }
      const lanUrl = data.lan_url || window.location.origin;
      const urlEl = $("#setupLanUrl");
      if (urlEl) urlEl.textContent = lanUrl;
      const qrImg = $("#setupQrImg");
      if (qrImg) qrImg.src = `${apiBase()}/qr.svg?t=${Date.now()}`;

      const apk = data.android_apk || {};
      const apkBox = $("#androidApkBox");
      const apkBtn = $("#btnDownloadApk");
      if (apk.available && apkBox && apkBtn) {
        apkBtn.classList.remove("hidden");
        apkBtn.href = `${apiBase()}/setup/download-apk`;
        apkBox.classList.remove("hidden");
        const apkQrUrl = `${apiBase()}/qr.svg?text=${encodeURIComponent(data.apk_download_url || (lanUrl + "/api/setup/download-apk"))}`;
        apkBox.innerHTML = `
          <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap;">
            <div>
              <strong>Native Android APK Ready</strong> (<code>${esc(apk.filename)}</code> • ${formatBytes(apk.size)})<br/>
              <span class="muted">Scan the QR on your Android phone or tap <strong>Install Android APK</strong> to download &amp; install directly over Wi-Fi.</span>
            </div>
            <img src="${esc(apkQrUrl)}" alt="APK QR" style="width:92px; height:92px; border-radius:6px; background:#fff; padding:4px; border:1px solid var(--border);" />
          </div>`;
      } else if (apkBox && apkBtn) {
        apkBtn.classList.add("hidden");
        apkBox.classList.add("hidden");
      }
    } catch (err) {
      toast(`Failed to load setup status: ${err.message}`, "error");
    }

    // Populate quick-copy MAC table for mobile WOL apps
    const macBox = $("#setupMacTable");
    if (macBox) {
      const withMac = (state.devices || []).filter((d) => d.mac);
      macBox.innerHTML = withMac.length
        ? `<table class="file-list-table">
             <thead><tr><th>Device</th><th>OS</th><th>IP</th><th>MAC Address</th></tr></thead>
             <tbody>${withMac.map((d) => `
               <tr>
                 <td><strong>${esc(d.name)}${d.is_self ? " (This PC)" : ""}</strong></td>
                 <td>${esc(d.os || "—")}</td>
                 <td><code>${esc(d.ip || "—")}</code></td>
                 <td><code>${esc(d.mac)}</code></td>
               </tr>`).join("")}
             </tbody>
           </table>`
        : `<div class="muted">No device MAC addresses recorded yet.</div>`;
    }
  }

  // ==================== Navigation & Event Wiring ====================
  function switchView(viewName) {
    state.view = viewName;
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
    $$(".nav-pill, .mnav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
    if (viewName === "media") loadMediaHub();
    if (viewName === "devices") loadDevices();
    if (viewName === "drives") renderDrivesPage();
    if (viewName === "cloud") loadCloudView();
    if (viewName === "setup") loadSetupView();
  }

  function wireEvents() {
    $$(".nav-pill, .mnav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("#btnMobileMenu").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
    $("#btnThemeToggle").addEventListener("click", () => {
      const curr = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(curr === "light" ? "dark" : "light");
    });
    $("#btnOpenManual").addEventListener("click", openUserManualModal);
    $("#btnSetupReadManual").addEventListener("click", openUserManualModal);
    $("#btnCopyWinCloneCmd").addEventListener("click", async () => {
      const cmd = "powershell -ExecutionPolicy Bypass -File .\\clone-all-windows.ps1";
      try { await navigator.clipboard.writeText(cmd); toast("Copied Windows clone command!", "success"); } catch { toast(cmd, "info"); }
    });
    $("#btnCopyLinCloneCmd").addEventListener("click", async () => {
      const cmd = "chmod +x clone-all-linux.sh && ./clone-all-linux.sh";
      try { await navigator.clipboard.writeText(cmd); toast("Copied Linux clone command!", "success"); } catch { toast(cmd, "info"); }
    });
    $("#btnSettings").addEventListener("click", openSettingsModal);
    $("#btnRefreshDevices").addEventListener("click", loadDevices);
    $("#btnSidebarPairAndroid").addEventListener("click", openAndroidPairingModal);
    $("#btnOpenAndroidPair").addEventListener("click", openAndroidPairingModal);
    $("#btnSidebarAddCloud").addEventListener("click", () => switchView("cloud"));
    $("#btnRefreshCloud").addEventListener("click", loadCloudView);
    $("#btnRefreshSetup").addEventListener("click", loadSetupView);
    $("#btnSetupPairAndroid").addEventListener("click", openAndroidPairingModal);
    $("#btnSetupGoScan").addEventListener("click", () => {
      switchView("devices");
      $("#btnArpScan").click();
    });

    const handleAutostart = async (action) => {
      const pin = ($("#setupPinInput")?.value || "").trim();
      if (!pin) {
        toast("Enter your Security PIN (default: 1234)", "error");
        $("#setupPinInput")?.focus();
        return;
      }
      try {
        const res = await apiFetch("/setup/autostart", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, pin }),
        });
        sessionStorage.setItem("hl_pin", pin);
        toast(res.message || `Auto-start ${action} complete`, "success");
        await loadSetupView();
      } catch (err) {
        toast(err.message, "error");
      }
    };
    $("#btnInstallAutostart").addEventListener("click", () => handleAutostart("install"));
    $("#btnRemoveAutostart").addEventListener("click", () => handleAutostart("remove"));

    const handleUpdateRestart = async (pull, restart, triggerBtn) => {
      const pin = ($("#setupPinInput")?.value || "").trim() || sessionStorage.getItem("hl_pin") || "";
      if (!pin) {
        toast("Enter your Security PIN below (default: 1234)", "error");
        $("#setupPinInput")?.focus();
        return;
      }
      const installDeps = !!$("#setupUpdateInstallDeps")?.checked;
      const outEl = $("#setupUpdateOut");
      const origLabel = triggerBtn ? triggerBtn.textContent : "";
      if (triggerBtn) {
        triggerBtn.disabled = true;
        triggerBtn.textContent = pull && restart ? "⏳ Pulling & Restarting…" : pull ? "⏳ Pulling…" : "⏳ Restarting…";
      }
      if (outEl) {
        outEl.classList.remove("hidden");
        outEl.textContent = pull ? "Running git pull on selected machine…" : "Scheduling server restart…";
      }
      try {
        const res = await apiFetch("/setup/update-restart", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pin, pull, restart, install_deps: installDeps }),
        });
        sessionStorage.setItem("hl_pin", pin);
        const lines = [];
        if (res.pull) {
          lines.push(`[git pull] ${res.pull.status} (${res.pull.before_commit || "?"} -> ${res.pull.after_commit || "?"})`);
          if (res.pull.output) lines.push(res.pull.output);
          if (res.pull.deps_note) lines.push(res.pull.deps_note);
        }
        if (res.restart) {
          lines.push(`[restart] ${res.restart.message || "Restarting…"} Waiting for server to come back online…`);
        }
        if (outEl) outEl.textContent = lines.join("\n");

        if (restart) {
          toast("Server is restarting… waiting for reconnect", "info");
          const targetBase = apiBase();
          const isLocalNode = state.activeNodeId === "local";
          let reconnected = false;
          for (let attempt = 0; attempt < 25; attempt++) {
            await new Promise((r) => setTimeout(r, 1200));
            try {
              const probe = await fetch(`${targetBase}/setup/status`, { cache: "no-store" });
              if (probe.ok) {
                reconnected = true;
                break;
              }
            } catch (_) {
              // Still restarting
            }
          }
          if (reconnected) {
            if (outEl) outEl.textContent += "\n✅ Back online!";
            toast("HomeLAN Suite is back online!", "success");
            if (isLocalNode) {
              window.location.reload();
            } else {
              await loadSetupView();
            }
          } else {
            if (outEl) outEl.textContent += "\n⚠ Still starting up — click Refresh in a few seconds.";
          }
        } else {
          toast(res.pull?.updated ? "Pulled latest updates from GitHub!" : "Already up to date!", "success");
          await loadSetupView();
        }
      } catch (err) {
        if (outEl) outEl.textContent = `Error: ${err.message}`;
        toast(err.message, "error");
      } finally {
        if (triggerBtn) {
          triggerBtn.disabled = false;
          triggerBtn.textContent = origLabel;
        }
      }
    };
    $("#btnSetupPullRestart")?.addEventListener("click", (e) => handleUpdateRestart(true, true, e.currentTarget));
    $("#btnSetupPullOnly")?.addEventListener("click", (e) => handleUpdateRestart(true, false, e.currentTarget));
    $("#btnSetupRestartOnly")?.addEventListener("click", (e) => handleUpdateRestart(false, true, e.currentTarget));

    $("#btnSetupCopyUrl").addEventListener("click", async () => {
      const txt = $("#setupLanUrl")?.textContent || window.location.origin;
      try {
        await navigator.clipboard.writeText(txt);
        toast(`Copied ${txt}`, "success");
      } catch {
        toast(txt, "info");
      }
    });

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredPwaPrompt = e;
    });
    $("#btnInstallPwa").addEventListener("click", async () => {
      if (state.deferredPwaPrompt) {
        state.deferredPwaPrompt.prompt();
        await state.deferredPwaPrompt.userChoice;
        state.deferredPwaPrompt = null;
      } else {
        toast("On Android Chrome tap Menu (⋮) → Install app / Add to Home screen. On iPad Safari tap Share → Add to Home Screen.", "info");
      }
    });

    $("#btnRefreshDrives").addEventListener("click", () => loadDrives(true));
    $("#btnRefreshDrivesPage").addEventListener("click", () => loadDrives(true));

    // Cloud Drives forms & controls
    const syncCloudProviderUi = () => {
      const prov = $("#cloudProviderSelect").value;
      const isMega = prov === "mega";
      $("#cloudMegaFields").classList.toggle("hidden", !isMega);
      $("#cloudOauthHint").classList.toggle("hidden", isMega);
    };
    $("#cloudProviderSelect").addEventListener("change", syncCloudProviderUi);
    syncCloudProviderUi();

    $("#btnInstallRclone").addEventListener("click", async () => {
      const btn = $("#btnInstallRclone");
      btn.disabled = true;
      btn.textContent = "Installing rclone…";
      toast("Installing rclone via winget (may take ~20 seconds)…", "info");
      try {
        const res = await apiFetch("/cloud/install-rclone", { method: "POST" });
        toast(res.message || "rclone installed!", "success");
        await loadCloudView();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Install rclone Engine";
      }
    });

    $("#formCloudRclone").addEventListener("submit", async (e) => {
      e.preventDefault();
      const prov = $("#cloudProviderSelect").value;
      const displayName = $("#cloudRcDisplayName").value.trim();
      const autoRemote = (displayName.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || prov) + "_" + Math.floor(100 + Math.random() * 900);
      const params = {};
      if (prov === "mega") {
        params.user = $("#cloudMegaUser").value.trim();
        params.pass = $("#cloudMegaPass").value;
        if (!params.user || !params.pass) {
          toast("Enter your MEGA email and password", "error");
          return;
        }
      }
      const btn = $("#btnCloudRcloneSubmit");
      btn.disabled = true;
      btn.textContent = prov === "mega" ? "Connecting MEGA…" : "Waiting for Browser Sign-in…";
      try {
        const res = await apiFetch("/cloud/create-rclone", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: displayName,
            remote_name: autoRemote,
            provider: prov,
            params,
          }),
        });
        toast(`Mounted ${res.drive.name} in Cloud Drives!`, "success");
        $("#formCloudRclone").reset();
        syncCloudProviderUi();
        await loadDrives(true);
        await loadCloudView();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "3. Sign In & Mount Cloud";
      }
    });

    $("#cloudWebdavPreset").addEventListener("change", (e) => {
      if (!e.target.value) return;
      const [prov, url] = e.target.value.split("|");
      $("#cloudDavUrl").value = url;
      if (!$("#cloudDavName").value) {
        $("#cloudDavName").value = prov.charAt(0).toUpperCase() + prov.slice(1);
      }
    });

    $("#formCloudWebdav").addEventListener("submit", async (e) => {
      e.preventDefault();
      const presetVal = $("#cloudWebdavPreset").value;
      const prov = presetVal ? presetVal.split("|")[0] : "webdav";
      try {
        toast("Testing WebDAV connection…", "info");
        const res = await apiFetch("/cloud/mount-webdav", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#cloudDavName").value,
            provider: prov,
            url: $("#cloudDavUrl").value,
            username: $("#cloudDavUser").value,
            password: $("#cloudDavPass").value,
          }),
        });
        toast(`Mounted ${res.drive.name}!`, "success");
        $("#formCloudWebdav").reset();
        await loadDrives(true);
        await loadCloudView();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#btnCopyLanUrl").addEventListener("click", async () => {
      const txt = $("#lanUrlText").textContent;
      try {
        await navigator.clipboard.writeText(txt);
        toast(`Copied ${txt}`, "success");
      } catch {
        toast(txt, "info");
      }
    });

    // View mode & sorting
    const syncViewBtns = () => {
      $("#btnViewGrid").classList.toggle("active", state.viewMode === "grid");
      $("#btnViewList").classList.toggle("active", state.viewMode === "list");
    };
    syncViewBtns();
    $("#btnViewGrid").addEventListener("click", () => {
      state.viewMode = "grid";
      localStorage.setItem("hl_viewMode", "grid");
      syncViewBtns();
      renderFileList();
    });
    $("#btnViewList").addEventListener("click", () => {
      state.viewMode = "list";
      localStorage.setItem("hl_viewMode", "list");
      syncViewBtns();
      renderFileList();
    });
    $("#sortSelect").addEventListener("change", (e) => {
      state.sortBy = e.target.value;
      renderFileList();
    });
    $("#btnSortDir").addEventListener("click", () => {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      $("#btnSortDir").textContent = state.sortDir === "asc" ? "▲" : "▼";
      renderFileList();
    });

    // Explorer Navigation Arrows (Back / Forward / Up / Refresh / Subfolder strip scroll)
    $("#btnNavBack").addEventListener("click", () => navigateHistory(-1));
    $("#btnNavForward").addEventListener("click", () => navigateHistory(1));
    $("#btnNavUp").addEventListener("click", navigateUp);
    $("#btnStripUp").addEventListener("click", navigateUp);
    $("#btnNavRefresh").addEventListener("click", () => {
      if (state.searchMode && state.searchQuery) runSearch(state.searchQuery);
      else loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
    });
    $("#btnSubScrollLeft").addEventListener("click", () => {
      $("#subfolderPills").scrollBy({ left: -240, behavior: "smooth" });
    });
    $("#btnSubScrollRight").addEventListener("click", () => {
      $("#subfolderPills").scrollBy({ left: 240, behavior: "smooth" });
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".crumb-dropdown, .crumb-drop-btn")) closeCrumbDropdown();
    });

    // Search
    $("#fileSearchInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") runSearch(e.target.value);
    });
    $("#fileSearchInput").addEventListener("input", (e) => {
      if (!e.target.value && state.searchMode) {
        loadDirectory(state.activeRootId, state.currentRelPath);
      }
    });

    // Upload buttons & drag-drop
    $("#btnUploadFiles").addEventListener("click", () => $("#fileUploadInput").click());
    $("#btnUploadFolder").addEventListener("click", () => $("#folderUploadInput").click());
    $("#fileUploadInput").addEventListener("change", (e) => {
      uploadFileList(e.target.files);
      e.target.value = "";
    });
    $("#folderUploadInput").addEventListener("change", (e) => {
      uploadFileList(e.target.files);
      e.target.value = "";
    });

    const dz = $("#fileDropZone");
    let dragDepth = 0;
    dz.addEventListener("dragenter", (e) => {
      e.preventDefault();
      dragDepth++;
      $("#dropOverlay").classList.remove("hidden");
    });
    dz.addEventListener("dragover", (e) => e.preventDefault());
    dz.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) $("#dropOverlay").classList.add("hidden");
    });
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dragDepth = 0;
      $("#dropOverlay").classList.add("hidden");
      if (e.dataTransfer?.files?.length) uploadFileList(e.dataTransfer.files);
    });

    // New folder & Folder Terminal
    $("#btnOpenTerminal").addEventListener("click", openFolderTerminalDialog);
    $("#btnNewFolder").addEventListener("click", () => {
      openDialog("Create New Folder", `
        <form id="formMkdir" class="form-stack">
          <label>Folder Name
            <input id="mkdirInput" type="text" placeholder="New Folder" required />
          </label>
          <button type="submit" class="btn btn-primary">Create</button>
        </form>`);
      $("#mkdirInput").focus();
      $("#formMkdir").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await apiFetch("/files/mkdir", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ root_id: state.activeRootId, rel_path: state.currentRelPath, name: $("#mkdirInput").value }),
          });
          closeModal("dialogModal");
          toast("Folder created", "success");
          await loadDirectory(state.activeRootId, state.currentRelPath);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    // Selection controls
    $("#btnSelectAll").addEventListener("click", () => {
      if (state.selected.size === state.items.length) state.selected.clear();
      else state.items.forEach((it) => state.selected.add(it.rel_path));
      updateSelectionBar();
      renderFileList();
    });
    $("#btnSelClear").addEventListener("click", () => {
      state.selected.clear();
      updateSelectionBar();
      renderFileList();
    });
    $("#btnSelCopy").addEventListener("click", () => {
      state.clipboard = { nodeId: state.activeNodeId, rootId: state.activeRootId, items: Array.from(state.selected), mode: "copy" };
      updateSelectionBar();
      toast(`Copied ${state.clipboard.items.length} item(s) to clipboard`, "info");
    });
    $("#btnSelCut").addEventListener("click", () => {
      state.clipboard = { nodeId: state.activeNodeId, rootId: state.activeRootId, items: Array.from(state.selected), mode: "move" };
      updateSelectionBar();
      toast(`Ready to move ${state.clipboard.items.length} item(s)`, "info");
    });
    $("#btnPaste").addEventListener("click", pasteClipboard);
    $("#btnSelCompress").addEventListener("click", openCompressDialog);
    $("#btnSelDelete").addEventListener("click", () => {
      promptDeleteItems(Array.from(state.selected));
    });
    $("#btnSelDownload").addEventListener("click", async () => {
      const items = Array.from(state.selected);
      if (!items.length) return;
      if (items.length === 1) {
        const it = state.items.find((x) => x.rel_path === items[0]);
        if (it && !it.is_dir) {
          window.location.href = directStreamUrl(state.activeRootId, it.rel_path, true);
          return;
        }
      }
      toast("Bundling selected items into ZIP…", "info");
      try {
        const res = await fetch(`${apiBase()}/files/batch-download`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ root_id: state.activeRootId, rel_paths: items }),
        });
        if (!res.ok) throw new Error("Batch download failed");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "homelan-download.zip";
        a.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Media Hub: DLNA Media Server, Categorized Browser & Consolidator events
    $$(".media-mode").forEach((btn) => {
      btn.addEventListener("click", () => setMediaMode(btn.dataset.mode));
    });
    $("#btnOpenConsolidator")?.addEventListener("click", () => setMediaMode("consolidate"));

    $$(".media-filter").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mediaFilter = btn.dataset.type;
        $$(".media-filter").forEach((b) => b.classList.toggle("active", b === btn));
        loadDriveMediaScan();
      });
    });
    $("#btnScanMedia")?.addEventListener("click", loadDriveMediaScan);

    $("#btnRescanMediaServer")?.addEventListener("click", async () => {
      const btn = $("#btnRescanMediaServer");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ Rescanning…"; }
      try {
        const res = await apiFetch("/media/server/rescan", { method: "POST" });
        const st = res.stats || {};
        toast(`Media Server rescanned: ${st.audio || 0} audio, ${st.video || 0} videos, ${st.with_art || 0} with album art`, "success");
        await loadMediaHub();
      } catch (err) {
        toast(`Rescan failed: ${err.message}`, "error");
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "↻ Rescan Libraries"; }
      }
    });

    $("#dlnaEnabledToggle")?.addEventListener("change", async (e) => {
      try {
        const data = await apiFetch("/media/server/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: e.target.checked }),
        });
        state.dlnaStatus = data;
        renderDlnaPanel(data);
        toast(e.target.checked ? "UPnP / DLNA Media Server enabled for VLC" : "UPnP / DLNA auto-discovery paused", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#dlnaIncludePinnedToggle")?.addEventListener("change", async (e) => {
      try {
        const data = await apiFetch("/media/server/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ include_pinned_shares: e.target.checked }),
        });
        state.dlnaStatus = data;
        renderDlnaPanel(data);
        if (state.mediaMode !== "drive" && state.mediaMode !== "consolidate") {
          await loadMediaLibraryBrowse(state.mediaContainerId);
        }
        toast(e.target.checked ? "Pinned folders are now served over DLNA" : "Serving explicit Media Server folders only", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#formAddMediaLib")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/media/server/libraries", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#mediaLibName").value.trim(),
            path: $("#mediaLibPath").value.trim(),
            media_type: $("#mediaLibType").value,
          }),
        });
        $("#mediaLibName").value = "";
        $("#mediaLibPath").value = "";
        toast("Folder added & indexed for VLC / DLNA!", "success");
        await loadMediaHub();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $$("[data-copy-input]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const inp = $("#" + btn.dataset.copyInput);
        const val = inp?.value || "";
        if (!val) return;
        try {
          await navigator.clipboard.writeText(val);
          toast("Copied VLC stream URL to clipboard!", "success");
        } catch (_) {
          inp.select();
          document.execCommand("copy");
          toast("Copied VLC stream URL!", "success");
        }
      });
    });

    $("#btnCopyContainerM3u")?.addEventListener("click", async (e) => {
      const url = e.currentTarget.dataset.vlcUrl || $("#dlnaXspfUrl")?.value || "";
      if (!url) return;
      try {
        await navigator.clipboard.writeText(url);
        toast("Copied folder VLC XSPF stream URL!", "success");
      } catch (_) {
        toast(url, "info");
      }
    });

    let mediaSearchTimer = null;
    $("#mediaSearchInput")?.addEventListener("input", (e) => {
      clearTimeout(mediaSearchTimer);
      mediaSearchTimer = setTimeout(() => {
        state.mediaSearch = e.target.value.trim();
        loadMediaLibraryBrowse(state.mediaContainerId);
      }, 240);
    });

    // Cross-Drive Media Consolidator events
    $("#formConsolidateScan")?.addEventListener("submit", (e) => {
      e.preventDefault();
      runConsolidateScan();
    });
    $("#consHeaderCheck")?.addEventListener("change", (e) => {
      const items = state.consScanResult?.items || [];
      if (e.target.checked) state.consSelectedIds = new Set(items.map((x) => x.id));
      else state.consSelectedIds.clear();
      renderConsolidatePreview();
    });
    $("#btnConsSelectAll")?.addEventListener("click", () => {
      const items = state.consScanResult?.items || [];
      state.consSelectedIds = new Set(items.map((x) => x.id));
      renderConsolidatePreview();
    });
    $("#btnConsSelectAudio")?.addEventListener("click", () => {
      const items = state.consScanResult?.items || [];
      state.consSelectedIds = new Set(items.filter((x) => x.category === "audio").map((x) => x.id));
      renderConsolidatePreview();
    });
    $("#btnConsSelectVideo")?.addEventListener("click", () => {
      const items = state.consScanResult?.items || [];
      state.consSelectedIds = new Set(items.filter((x) => x.category === "video").map((x) => x.id));
      renderConsolidatePreview();
    });
    $("#btnConsSelectNone")?.addEventListener("click", () => {
      state.consSelectedIds.clear();
      renderConsolidatePreview();
    });
    $("#consExecMode")?.addEventListener("change", updateConsolidateSummary);
    $("#btnExecuteConsolidate")?.addEventListener("click", executeConsolidation);

    // Pin & Mount forms
    $("#formPinShare").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/shares/pin", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: $("#pinName").value, path: $("#pinPath").value }),
        });
        $("#pinName").value = "";
        $("#pinPath").value = "";
        toast("Folder pinned to Storage Pool!", "success");
        await loadDrives(true);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#formMountShare").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/drives/mount", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            network_path: $("#mountNetPath").value,
            drive_letter: $("#mountDriveLetter").value,
            mount_point: $("#mountPointLinux").value,
            username: $("#mountUser").value,
            password: $("#mountPass").value,
          }),
        });
        toast(res.message || "Network share mounted!", "success");
        await loadDrives(true);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Devices & Active Home Network Scanner (SMB + Android FTP + HomeLAN + WOL)
    $("#btnAddDeviceModal").addEventListener("click", () => openAddDeviceModal());
    $("#btnCloseArp").addEventListener("click", () => $("#arpResultsPanel").classList.add("hidden"));
    $("#btnArpScan").addEventListener("click", async () => {
      const panel = $("#arpResultsPanel");
      const listEl = $("#arpList");
      panel.classList.remove("hidden");
      $("#lanScanHeading").textContent = "Scanning Home Network…";
      listEl.innerHTML = `<div class="muted">Probing your LAN subnet for Windows/Linux SMB shares, Android FTP servers, Jellyfin, and WOL devices (~2 seconds)…</div>`;
      try {
        const data = await apiFetch("/network/discover", {}, "local");
        const hosts = data.hosts || [];
        $("#lanScanHeading").textContent = `Discovered on ${data.subnet || "LAN"} (${hosts.length} device${hosts.length === 1 ? "" : "s"})`;
        if (!hosts.length) {
          listEl.innerHTML = `<div class="muted">No other devices responded. Make sure your Archer C64 and DIR-825 routers are in AP Mode on the same subnet.</div>`;
          return;
        }
        listEl.innerHTML = hosts
          .map((h) => {
            const badges = [];
            if (h.has_homelan) badges.push(`<span class="badge badge-online">HomeLAN</span>`);
            if (h.has_smb) badges.push(`<span class="badge badge-net">SMB Shares</span>`);
            if (h.has_ftp) badges.push(`<span class="badge badge-android">Android / FTP</span>`);
            if (h.has_jellyfin) badges.push(`<span class="badge badge-pin">Jellyfin</span>`);
            if (!badges.length) badges.push(`<span class="badge">LAN Device</span>`);

            const shareBtns = (h.smb_shares || [])
              .map((sh) => `<button class="btn btn-primary btn-sm" data-quick-smb="\\\\${esc(h.ip)}\\${esc(sh)}">Mount \\\\${esc(h.ip)}\\${esc(sh)}</button>`)
              .join("");
            const customSmbBtn = h.has_smb
              ? `<button class="btn btn-ghost btn-sm" data-quick-smb="\\\\${esc(h.ip)}\\">Mount SMB…</button>`
              : "";
            const ftpBtn = h.has_ftp
              ? `<button class="btn btn-success btn-sm" data-quick-ftp-ip="${esc(h.ip)}" data-quick-ftp-port="${esc(h.ftp_port)}" data-quick-ftp-name="${esc(h.hostname)}">Pair FTP</button>`
              : "";
            const wolBtn = h.mac
              ? `<button class="btn btn-ghost btn-sm" data-save-arp-ip="${esc(h.ip)}" data-save-arp-mac="${esc(h.mac)}">Save WOL</button>`
              : "";
            const jfBtn = h.has_jellyfin
              ? `<button class="btn btn-accent btn-sm" data-link-jf="http://${esc(h.ip)}:8096">Link Jellyfin</button>`
              : "";

            return `
              <div class="panel-card">
                <div class="panel-header-row">
                  <strong>${esc(h.hostname)}</strong>
                  <div style="display:flex; gap:4px; flex-wrap:wrap;">${badges.join("")}</div>
                </div>
                <div class="muted">IP: <code>${esc(h.ip)}</code>${h.mac ? ` • MAC: <code>${esc(h.mac)}</code>` : ""}</div>
                <div class="card-actions">
                  ${shareBtns}
                  ${customSmbBtn}
                  ${ftpBtn}
                  ${jfBtn}
                  ${wolBtn}
                </div>
              </div>`;
          })
          .join("");

        listEl.querySelectorAll("[data-save-arp-mac]").forEach((btn) => {
          btn.addEventListener("click", () => openAddDeviceModal(btn.dataset.saveArpIp, btn.dataset.saveArpMac));
        });
        listEl.querySelectorAll("[data-quick-smb]").forEach((btn) => {
          btn.addEventListener("click", () => {
            switchView("drives");
            const input = $("#mountNetPath");
            input.value = btn.dataset.quickSmb;
            input.focus();
            toast(`Pre-filled ${btn.dataset.quickSmb} — click Mount Share (add credentials if needed).`, "info");
          });
        });
        listEl.querySelectorAll("[data-quick-ftp-ip]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await openAndroidPairingModal();
            $("#andFtpName").value = btn.dataset.quickFtpName || `Android (${btn.dataset.quickFtpIp})`;
            $("#andFtpHost").value = btn.dataset.quickFtpIp;
            $("#andFtpPort").value = btn.dataset.quickFtpPort || "2121";
          });
        });
        listEl.querySelectorAll("[data-link-jf]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await apiFetch("/settings", {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ jellyfin_url: btn.dataset.linkJf }),
            }, "local");
            toast(`Linked Jellyfin at ${btn.dataset.linkJf}`, "success");
            await loadLocalInfo();
          });
        });
      } catch (err) {
        listEl.innerHTML = `<div class="muted">Scan failed: ${esc(err.message)}</div>`;
      }
    });

    // Modal closing & preview controls
    document.querySelectorAll("[data-close]").forEach((el) => {
      el.addEventListener("click", () => closeModal(el.dataset.close));
    });
    $("#btnPreviewPrev").addEventListener("click", () => {
      if (state.audioModalOpen) { audioPrevTrack(); return; }
      if (state.previewGallery.length < 2) return;
      const nextIdx = (state.previewIndex - 1 + state.previewGallery.length) % state.previewGallery.length;
      openPreview(state.previewGallery[nextIdx], state.previewGallery);
    });
    $("#btnPreviewNext").addEventListener("click", () => {
      if (state.audioModalOpen) { audioNextTrack(); return; }
      if (state.previewGallery.length < 2) return;
      const nextIdx = (state.previewIndex + 1) % state.previewGallery.length;
      openPreview(state.previewGallery[nextIdx], state.previewGallery);
    });
    $("#btnPreviewRunPy").addEventListener("click", () => {
      if (state.runPyTarget) openRunPythonDialog(state.runPyTarget);
    });
    $("#btnPreviewExpand").addEventListener("click", () => {
      const m = $("#previewModal");
      const full = m.classList.toggle("is-fullscreen");
      $("#btnPreviewExpand").textContent = full ? "🗗 Restore" : "⛶ Fullscreen";
    });
    $("#btnPreviewSaveText").addEventListener("click", async () => {
      if (!state.editingTextTarget) return;
      try {
        await apiFetch("/files/text", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: state.editingTextTarget.root_id,
            rel_path: state.editingTextTarget.rel_path,
            content: $("#textEditorArea").value,
          }),
        });
        toast("File saved!", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });
    // Persistent Audio Engine & Bottom Bar Controls
    const gAudio = $("#globalAudio");
    if (gAudio) {
      gAudio.volume = Math.max(0, Math.min(1, state.audioVolume / 100));
      ["timeupdate", "loadedmetadata", "durationchange", "play", "pause", "volumechange"].forEach((ev) => {
        gAudio.addEventListener(ev, syncAudioUI);
      });
      gAudio.addEventListener("ended", () => {
        if (state.audioLoop === "one") {
          gAudio.currentTime = 0;
          gAudio.play().catch(() => {});
        } else if (state.audioLoop === "next" && state.audioQueue.length > 1) {
          audioNextTrack();
        } else {
          syncAudioUI();
        }
      });
    }
    $("#btnBarPrev")?.addEventListener("click", () => audioPrevTrack());
    $("#btnBarPlayPause")?.addEventListener("click", () => audioTogglePlay());
    $("#btnBarStop")?.addEventListener("click", () => audioStop(false));
    $("#btnBarNext")?.addEventListener("click", () => audioNextTrack());
    $("#btnBarMute")?.addEventListener("click", () => audioToggleMute());
    $("#barVolSlider")?.addEventListener("input", (e) => audioSetVolume(e.target.value));
    $("#barSeekSlider")?.addEventListener("input", (e) => audioSeekPercent(e.target.value));
    $("#btnExpandAudio")?.addEventListener("click", () => {
      if (!currentAudioTrack()) return;
      state.audioModalOpen = true;
      $("#audioBar")?.classList.add("hidden");
      $("#previewModal")?.classList.remove("hidden");
      $("#btnPreviewPrev")?.classList.toggle("hidden", state.audioQueue.length <= 1);
      $("#btnPreviewNext")?.classList.toggle("hidden", state.audioQueue.length <= 1);
      $("#btnPreviewSaveText")?.classList.add("hidden");
      $("#btnPreviewRunPy")?.classList.add("hidden");
      renderAudioModalPlayer();
    });
    $("#btnCloseAudio")?.addEventListener("click", () => {
      audioStop(true);
      $("#audioBar")?.classList.add("hidden");
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeCrumbDropdown();
        closeModal("previewModal");
        closeModal("dialogModal");
      } else if (e.altKey && state.view === "files" && !e.target.closest("input, textarea, select")) {
        if (e.key === "ArrowLeft") { e.preventDefault(); navigateHistory(-1); }
        else if (e.key === "ArrowRight") { e.preventDefault(); navigateHistory(1); }
        else if (e.key === "ArrowUp") { e.preventDefault(); navigateUp(); }
      } else if (!$("#previewModal").classList.contains("hidden")) {
        if (state.audioModalOpen && !e.target.closest("input, textarea, select")) {
          if (e.key === " ") { e.preventDefault(); audioTogglePlay(); return; }
          if (e.key === "ArrowLeft") { e.preventDefault(); audioPrevTrack(); return; }
          if (e.key === "ArrowRight") { e.preventDefault(); audioNextTrack(); return; }
        }
        if (state.activeComicNav) {
          if (e.key === "ArrowLeft") { e.preventDefault(); state.activeComicNav(-1); return; }
          if (e.key === "ArrowRight") { e.preventDefault(); state.activeComicNav(1); return; }
        }
        if (e.key === "ArrowLeft" && !$("#btnPreviewPrev").classList.contains("hidden")) $("#btnPreviewPrev").click();
        if (e.key === "ArrowRight" && !$("#btnPreviewNext").classList.contains("hidden")) $("#btnPreviewNext").click();
      }
    });
  }

  // ==================== Init ====================
  async function init() {
    applyTheme(localStorage.getItem("hl_theme") || "light");
    wireEvents();
    await loadLocalInfo();
    await loadDevices();
    await loadDrives(false);

    // Periodic lightweight refresh of live peers & system stats
    setInterval(loadDevices, 8000);
    setInterval(loadLocalInfo, 20000);
  }

  init();
})();
