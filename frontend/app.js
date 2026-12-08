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
    currentRootPath: "",
    currentFullPath: "",
    lastSelectedRel: null,
    breadcrumbs: [],
    items: [],
    searchMode: false,
    searchQuery: "",
    viewMode: localStorage.getItem("hl_viewMode") || "grid",
    showTree: localStorage.getItem("hl_showTree") === "1",
    showRightTree: localStorage.getItem("hl_showRightTree") === "1",
    twinPane: localStorage.getItem("hl_twinPane") === "1",
    ncStyle: localStorage.getItem("hl_ncStyle") || "classic",
    activePane: "left",
    leftCursor: 0,
    treeRootId: "",
    treeExpanded: new Set([""]),
    treeChildren: new Map(),
    rightTreeRootId: "",
    rightTreeExpanded: new Set([""]),
    rightTreeChildren: new Map(),
    rightPane: {
      rootId: "",
      relPath: "",
      breadcrumbs: [],
      items: [],
      selected: new Set(),
      cursor: 0,
    },
    previewCurrentItem: null,
    sortBy: "name",
    sortDir: "asc",
    navHistory: [], // [{ nodeId, rootId, relPath }]
    navIndex: -1,
    selected: new Set(),
    clipboard: null, // { nodeId, rootId, items: [rel_path], mode: 'copy'|'move' }
    mediaFilter: "albums",
    mediaMode: "player", // player | folders | albums | artists | genres | all | consolidate | drive
    mediaContainerId: "lib",
    mediaSearch: "",
    mediaItems: [],
    mediaContainers: [],
    dlnaStatus: null,
    consDefaults: null,
    consScanResult: null,
    consSelectedIds: new Set(),
    mediaAlbums: [],
    mediaAlbumCategories: [],
    mediaArtists: [],
    mediaMissingArtCount: 0,
    mediaBrowseMode: "albums", // "albums" | "artists" | "songs" | "playlists"
    mediaAlbumCategory: "all",
    mediaAlbumSearch: "",
    activeAlbumId: null,
    activeArtistName: null,
    activeArtistAlbumKey: null,
    activePlaylistId: null,
    playlists: [],
    favorites: [],
    favoritesPlaylist: null,
    favoritesSet: new Set(),
    mediaAlbumsAutoSelected: false,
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
    audioLargeCover: false,
    audioEqOpen: false,
    audioEqPreset: localStorage.getItem("hl_eq_preset") || "flat",
    audioEqGains: (() => {
      try {
        const parsed = JSON.parse(localStorage.getItem("hl_eq_gains") || "null");
        if (Array.isArray(parsed) && parsed.length === 5) return parsed.map(Number);
      } catch (_) {}
      return [0, 0, 0, 0, 0];
    })(),
    sleepTimerEnd: 0,
    sleepEndOfTrack: false,
    audioVolume: Number(localStorage.getItem("hl_audio_vol") ?? "100"),
    audioMuted: false,
    audioSinkId: localStorage.getItem("hl_audio_sink") || "",
    projects: [],
    projectRoots: [],
    projectSuggestedRoots: [],
    projectCaps: null,
    projectFilter: "all",
    projectSearch: "",
    projectLogTimer: null,
    castDevices: [],
    castSession: null,
    castPollTimer: null,
    castSeeking: false,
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
    const t = theme === "light" ? "light" : theme === "dark" ? "dark" : "nc";
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem("hl_theme_v2", t);
    localStorage.setItem("hl_theme", t);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", t === "nc" ? "#0a1e42" : t === "dark" ? "#1c2028" : "#4e6b88");
    }
    const ncIco = $("#themeIconNc");
    const sun = $("#themeIconSun");
    const moon = $("#themeIconMoon");
    const btn = $("#btnThemeToggle");
    if (ncIco && sun && moon) {
      ncIco.classList.toggle("hidden", t !== "nc");
      moon.classList.toggle("hidden", t !== "dark");
      sun.classList.toggle("hidden", t !== "light");
    }
    if (btn) {
      const label = t === "nc" ? "NC Blue" : t === "dark" ? "Soft Dark" : "Light";
      btn.title = `Theme: ${label} (click to switch NC / Dark / Light)`;
    }
    applyNcStyle();
  }

  function cycleTheme() {
    const curr = document.documentElement.getAttribute("data-theme") || "nc";
    const next = curr === "nc" ? "dark" : curr === "dark" ? "light" : "nc";
    applyTheme(next);
  }

  function iconForCategory(cat, isDir, size = 34, ext = "") {
    const lowExt = String(ext || "").toLowerCase();
    const isCode = !isDir && [".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".json", ".yaml", ".yml", ".xml", ".sql", ".sh", ".ps1", ".bat", ".cmd", ".java", ".kt", ".c", ".cpp", ".h", ".rs", ".go"].includes(lowExt);
    const isExec = !isDir && [".exe", ".msi", ".apk", ".appimage", ".deb", ".dmg"].includes(lowExt);
    const visualCat = isDir ? "folder" : (isCode ? "code" : isExec ? "exec" : (cat || "other"));
    const cls = `ico-${visualCat}`;
    const base = `viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" class="${cls}"`;
    if (isDir) {
      return `<svg ${base}><path d="M3 7a2 2 0 0 1 2-2h4.2l2 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" fill="currentColor" fill-opacity="0.16"/><path d="M3 10h18" stroke-opacity="0.45"/></svg>`;
    }
    switch (visualCat) {
      case "image":
        return `<svg ${base}><rect x="3" y="4" width="18" height="16" rx="2.2" fill="currentColor" fill-opacity="0.13"/><circle cx="8.5" cy="9.5" r="1.6" fill="currentColor"/><path d="M21 15.5l-5-5L5.5 20"/></svg>`;
      case "video":
        return `<svg ${base}><rect x="2.5" y="4" width="19" height="16" rx="2.5" fill="currentColor" fill-opacity="0.13"/><polygon points="10 8.8 16 12 10 15.2 10 8.8" fill="currentColor"/></svg>`;
      case "audio":
        return `<svg ${base}><path d="M9 17.5V5.5l11-2v12"/><circle cx="6.5" cy="17.5" r="2.7" fill="currentColor" fill-opacity="0.22"/><circle cx="17.5" cy="15.5" r="2.7" fill="currentColor" fill-opacity="0.22"/></svg>`;
      case "pdf":
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" fill="currentColor" fill-opacity="0.13"/><polyline points="14 2 14 8 20 8"/><path d="M8 13h8M8 17h5"/></svg>`;
      case "code":
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" fill="currentColor" fill-opacity="0.12"/><polyline points="14 2 14 8 20 8"/><polyline points="9.5 13 7.5 15 9.5 17"/><polyline points="14.5 13 16.5 15 14.5 17"/></svg>`;
      case "comic":
      case "ebook":
        return `<svg ${base}><path d="M2 4h7a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H2z" fill="currentColor" fill-opacity="0.14"/><path d="M22 4h-7a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h8z" fill="currentColor" fill-opacity="0.10"/></svg>`;
      case "office":
        return `<svg ${base}><rect x="3" y="3" width="18" height="18" rx="2.2" fill="currentColor" fill-opacity="0.13"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="9" y1="9" x2="9" y2="21"/><line x1="9" y1="15" x2="21" y2="15"/></svg>`;
      case "archive":
        return `<svg ${base}><path d="M21 8v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8" fill="currentColor" fill-opacity="0.13"/><rect x="2" y="3" width="20" height="5" rx="1.4" fill="currentColor" fill-opacity="0.2"/><path d="M10 12h4M12 8v8" stroke-dasharray="2 2"/></svg>`;
      case "exec":
        return `<svg ${base}><rect x="3" y="4" width="18" height="16" rx="2.2" fill="currentColor" fill-opacity="0.12"/><line x1="3" y1="9" x2="21" y2="9"/><circle cx="6.5" cy="6.5" r="0.8" fill="currentColor"/><circle cx="9.5" cy="6.5" r="0.8" fill="currentColor"/><path d="M9 14l2 2 4-4"/></svg>`;
      case "text":
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" fill="currentColor" fill-opacity="0.10"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/></svg>`;
      default:
        return `<svg ${base}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" fill="currentColor" fill-opacity="0.09"/><polyline points="14 2 14 8 20 8"/></svg>`;
    }
  }

  function iconForDrive(kind) {
    const base = `viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"`;
    if (kind === "cloud") return `<svg ${base} class="ico-image"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" fill="currentColor" fill-opacity="0.16"/></svg>`;
    if (kind === "android") return `<svg ${base} class="ico-audio"><rect x="6" y="2" width="12" height="20" rx="2.2" fill="currentColor" fill-opacity="0.15"/><line x1="11" y1="18" x2="13" y2="18"/></svg>`;
    if (kind === "pinned") return `<svg ${base} class="ico-folder"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" fill="currentColor" fill-opacity="0.18"/></svg>`;
    if (kind === "removable") return `<svg ${base} class="ico-archive"><rect x="6" y="3" width="12" height="14" rx="2" fill="currentColor" fill-opacity="0.18"/><path d="M9 17v4h6v-4"/><line x1="10" y1="7" x2="10" y2="9"/><line x1="14" y1="7" x2="14" y2="9"/></svg>`;
    if (kind === "network") return `<svg ${base} class="ico-office"><circle cx="12" cy="12" r="9" fill="currentColor" fill-opacity="0.14"/><path d="M2 12h20M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>`;
    return `<svg ${base} class="ico-office"><rect x="3" y="5" width="18" height="14" rx="2.2" fill="currentColor" fill-opacity="0.14"/><line x1="3" y1="14" x2="21" y2="14"/><circle cx="7" cy="16.5" r="0.9" fill="currentColor"/></svg>`;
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

      const isMounted = (d) => !d.unmounted && d.mounted !== false;
      if (!preserveSelection || !state.drives.some((d) => d.id === state.activeRootId && isMounted(d))) {
        const firstMounted = state.drives.find(isMounted) || state.drives[0];
        state.activeRootId = firstMounted?.id || "";
        state.currentRelPath = "";
      }
      renderSidebarDrives();
      renderDrivesPage();
      populateLeftDriveSelect();
      populateRightDriveSelect();
      if (state.activeRootId) {
        await loadDirectory(state.activeRootId, state.currentRelPath);
      } else {
        $("#fileListContainer").innerHTML = `<div class="empty-state">No drives detected on this machine.</div>`;
      }
      if (state.twinPane) {
        await ensureRightPaneLoaded();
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
      state.currentRootPath = data.root_path || "";
      state.currentFullPath = data.full_path || "";
      state.lastSelectedRel = null;
      state.leftCursor = 0;
      state.breadcrumbs = data.breadcrumbs || [];
      state.items = data.items || [];
      renderBreadcrumbs();
      renderDirNavStrip();
      renderFileList();
      updateLeftPaneHeader();
      if (state.showTree) syncTreeForActiveDrive();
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
      populateLeftDriveSelect();
      populateRightDriveSelect();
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
      renderLeftBreadcrumbs();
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
        if (state.view === "projects") loadProjectsView();
        if (state.view === "setup") loadSetupView();
        window.__homelanCheckUpdateBanner?.(false, false);
        setMobileSidebar(false);
      });
    });
  }

  function renderSidebarDrives() {
    const el = $("#sidebarDrives");
    const cloudEl = $("#sidebarClouds");
    const localDrives = state.drives.filter((d) => d.kind !== "cloud");
    const cloudDrives = state.drives.filter((d) => d.kind === "cloud");

    const buildItem = (d) => {
      const isUnmounted = Boolean(d.unmounted || d.mounted === false);
      const active = !isUnmounted && d.id === state.activeRootId ? "active" : "";
      const unmountedCls = isUnmounted ? "unmounted" : "";
      const fillCls = d.percent > 90 ? "crit" : d.percent > 75 ? "warn" : "";
      const icon = iconForDrive(d.kind);
      const badgeCls = isUnmounted
        ? "badge-offline"
        : d.kind === "android" ? "badge-android" : d.kind === "cloud" ? "badge-net" : d.kind === "removable" ? "badge-usb" : "";
      const badgeText = isUnmounted ? "Unmounted" : d.fstype;
      const capHtml = isUnmounted
        ? `<div class="drive-meta"><span>${d.total ? `${formatBytes(d.total)} • ${esc(d.fstype || "USB")}` : "Removable USB"}</span><span>Right-click to Mount</span></div>`
        : d.kind === "android"
          ? `<div class="drive-meta"><span>${esc(d.path)}</span><span>Phone</span></div>`
          : (d.kind === "cloud" || d.is_cloud_virtual) && !d.total
            ? `<div class="drive-meta"><span>${esc(d.path)}</span><span>Cloud Storage</span></div>`
            : `<div class="drive-meta"><span>${formatBytes(d.free)} free</span><span>${formatBytes(d.total)}</span></div>
               <div class="cap-bar"><div class="cap-fill ${fillCls}" style="width:${Math.min(100, d.percent || 0)}%"></div></div>`;
      return `
        <div class="drive-item ${active} ${unmountedCls}" data-root-id="${esc(d.id)}">
          <div class="drive-title-row">
            <span class="drive-title-left">${icon} <span>${esc(d.name)}</span></span>
            <span class="badge ${badgeCls}">${esc(badgeText)}</span>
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
        const drv = state.drives.find((d) => d.id === rid);
        if (drv && (drv.unmounted || drv.mounted === false) && drv.kind === "removable") {
          await mountRemovableDriveAction(drv, "");
          return;
        }
        if (state.view === "media") {
          state.activeRootId = rid;
          state.currentRelPath = "";
          renderSidebarDrives();
          await loadMediaHub();
        } else {
          switchView("files");
          if (state.twinPane && state.activePane === "right") {
            await loadRightPane(rid, "");
          } else {
            await loadDirectory(rid, "");
          }
        }
        setMobileSidebar(false);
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
    if (state.twinPane) renderRightPaneFiles();
  }

  function renderFileList() {
    if (state.twinPane) {
      renderNcPane("left");
      return;
    }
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
                  <tr class="${selCls}" data-rel="${esc(it.rel_path)}" data-is-dir="${it.is_dir ? "true" : "false"}" draggable="true">
                    <td><input type="checkbox" class="row-check" data-rel="${esc(it.rel_path)}" ${checked} /></td>
                    <td>
                      <div class="name-cell" data-open="${esc(it.rel_path)}">
                        <span>${iconForCategory(it.category, it.is_dir, 18, it.ext)}</span>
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
                        <button class="mini-btn" data-act="more" data-rel="${esc(it.rel_path)}" title="More actions">⋮</button>
                      </div>
                    </td>
                  </tr>`;
              })
              .join("")}
          </tbody>
        </table>`;
    } else {
      const isThumbs = state.viewMode === "thumbs";
      container.className = isThumbs ? "file-grid view-thumbs" : "file-grid";
      container.innerHTML = items
        .map((it) => {
          const checked = state.selected.has(it.rel_path) ? "checked" : "";
          const selCls = checked ? "selected" : "";
          const extLabel = !it.is_dir && it.ext ? it.ext.replace(/^\./, "").toUpperCase() : "";
          const extPill = extLabel ? `<span class="thumb-ext-pill">${esc(extLabel)}</span>` : "";
          let thumb = "";
          if (it.category === "image") {
            thumb = `<img loading="lazy" src="${esc(directStreamUrl(state.activeRootId, it.rel_path, false))}" alt="${esc(it.name)}" />${isThumbs ? extPill : ""}`;
          } else if (isThumbs && it.category === "video") {
            thumb = `<video preload="metadata" muted playsinline src="${esc(directStreamUrl(state.activeRootId, it.rel_path, false))}#t=0.5"></video><span class="thumb-play-badge">▶</span>${extPill}`;
          } else {
            thumb = `${iconForCategory(it.category, it.is_dir, isThumbs ? 48 : 36, it.ext)}${isThumbs ? extPill : ""}`;
          }
          const archBtn = it.is_archive
            ? `<button class="mini-btn" data-act="extract" data-rel="${esc(it.rel_path)}" title="Extract Archive">Extract</button>`
            : "";
          return `
            <div class="file-card ${selCls}" data-open="${esc(it.rel_path)}" data-rel="${esc(it.rel_path)}" data-is-dir="${it.is_dir ? "true" : "false"}" draggable="true">
              <input type="checkbox" class="file-check row-check" data-rel="${esc(it.rel_path)}" ${checked} />
              <div class="file-thumb">${thumb}</div>
              <div class="file-name" title="${esc(it.name)}">${esc(it.name)}</div>
              <div class="file-meta-row">
                <span>${it.is_dir ? "Folder" : formatBytes(it.size)}</span>
                <div class="file-quick-actions">
                  ${archBtn}
                  <button class="mini-btn" data-act="rename" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}" title="Rename">✎</button>
                  <button class="mini-btn" data-act="delete" data-rel="${esc(it.rel_path)}" data-name="${esc(it.name)}" title="Delete">✕</button>
                  <button class="mini-btn" data-act="more" data-rel="${esc(it.rel_path)}" title="More actions">⋮</button>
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
        if (cb.checked) {
          state.selected.add(cb.dataset.rel);
          state.lastSelectedRel = cb.dataset.rel;
        } else {
          state.selected.delete(cb.dataset.rel);
        }
        updateSelectionBar();
        const card = cb.closest(".file-card, tr");
        if (card) card.classList.toggle("selected", cb.checked);
      });
    });

    container.querySelectorAll("[data-open]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("button, a, input")) return;
        const rel = el.dataset.open;
        if (e.ctrlKey || e.metaKey) {
          e.preventDefault();
          if (state.selected.has(rel)) state.selected.delete(rel);
          else {
            state.selected.add(rel);
            state.lastSelectedRel = rel;
          }
          updateSelectionBar();
          syncSelectionClasses();
          return;
        }
        if (e.shiftKey && state.lastSelectedRel) {
          e.preventDefault();
          const ordered = sortedItems().map((x) => x.rel_path);
          const a = ordered.indexOf(state.lastSelectedRel);
          const b = ordered.indexOf(rel);
          if (a !== -1 && b !== -1) {
            const [lo, hi] = a < b ? [a, b] : [b, a];
            for (let i = lo; i <= hi; i++) state.selected.add(ordered[i]);
            updateSelectionBar();
            syncSelectionClasses();
            return;
          }
        }
        const item = state.items.find((x) => x.rel_path === rel);
        if (!item) return;
        if (item.is_dir) {
          loadDirectory(state.activeRootId, item.rel_path);
        } else {
          openPreview(item, sortedItems().filter((x) => !x.is_dir));
        }
      });
    });

    container.querySelectorAll("[data-act='more']").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const item = state.items.find((x) => x.rel_path === btn.dataset.rel);
        if (!item) return;
        const rect = btn.getBoundingClientRect();
        openFileContextMenu(rect.right, rect.bottom + 4, item);
      });
    });

    // Internal drag-and-drop: drag item(s) onto a folder card/row or opposite Twin Pane to move them
    container.querySelectorAll("[draggable='true'][data-rel]").forEach((el) => {
      el.addEventListener("dragstart", (e) => {
        const rel = el.dataset.rel;
        const moving = state.selected.has(rel) ? Array.from(state.selected) : [rel];
        e.dataTransfer.setData("application/x-homelan-rel", JSON.stringify(moving));
        e.dataTransfer.setData("application/x-homelan-src-pane", "left");
        e.dataTransfer.effectAllowed = "move";
      });
      if (el.dataset.isDir === "true") {
        el.addEventListener("dragover", (e) => {
          if (!e.dataTransfer.types.includes("application/x-homelan-rel")) return;
          e.preventDefault();
          e.stopPropagation();
          e.dataTransfer.dropEffect = "move";
          el.classList.add("drag-over-folder");
        });
        el.addEventListener("dragleave", () => el.classList.remove("drag-over-folder"));
        el.addEventListener("drop", async (e) => {
          if (!e.dataTransfer.types.includes("application/x-homelan-rel")) return;
          e.preventDefault();
          e.stopPropagation();
          el.classList.remove("drag-over-folder");
          const dstRel = el.dataset.rel;
          let srcPaths = [];
          try { srcPaths = JSON.parse(e.dataTransfer.getData("application/x-homelan-rel") || "[]"); } catch { return; }
          srcPaths = srcPaths.filter((p) => p && p !== dstRel);
          if (!srcPaths.length) return;
          try {
            await apiFetch("/files/transfer", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                src_root_id: state.activeRootId,
                src_rel_paths: srcPaths,
                dst_root_id: state.activeRootId,
                dst_rel_path: dstRel,
                mode: "move",
              }),
            });
            state.selected.clear();
            updateSelectionBar();
            toast(`Moved ${srcPaths.length} item(s) into ${dstRel.split("/").pop()}`, "success");
            await loadDirectory(state.activeRootId, state.currentRelPath);
          } catch (err) {
            toast(`Move failed: ${err.message}`, "error");
          }
        });
      }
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
    state.previewCurrentItem = { item, rootId: state.activeRootId };
    $("#btnPreviewOpenWith")?.classList.remove("hidden");
    $("#btnPreviewSaveText").classList.add("hidden");
    const lowName = (item.name || "").toLowerCase();
    const isRunnable = !item.stream_url && [".py", ".js", ".mjs", ".cjs", ".bat", ".cmd", ".ps1", ".sh"].some((ext) => lowName.endsWith(ext));
    const runBtn = $("#btnPreviewRunPy");
    runBtn.classList.toggle("hidden", !isRunnable);
    runBtn.textContent = lowName.endsWith(".py")
      ? "▶ Run Python"
      : [".js", ".mjs", ".cjs"].some((e) => lowName.endsWith(e))
        ? "▶ Run Node.js"
        : "▶ Run Script";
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
      renderCinemaVideoPlayer(body, item, url);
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

  function mediaArtUrlFor(nodeId, rootId, relPath, cacheFile = "") {
    if (!relPath && !cacheFile) return "";
    const base = nodeId === "local" ? "/api" : `/api/peer/${encodeURIComponent(nodeId)}`;
    const params = new URLSearchParams();
    if (rootId) params.set("root_id", rootId);
    if (relPath) params.set("rel_path", relPath);
    if (cacheFile) params.set("cache_file", cacheFile);
    return `${base}/media/art?${params.toString()}`;
  }

  const ALBUM_PALETTES = [
    "linear-gradient(135deg, #3b5998 0%, #1d2b4f 100%)",
    "linear-gradient(135deg, #6d3b8e 0%, #2a1842 100%)",
    "linear-gradient(135deg, #1f7a8c 0%, #103744 100%)",
    "linear-gradient(135deg, #b85c38 0%, #4e2214 100%)",
    "linear-gradient(135deg, #2e7d67 0%, #133c32 100%)",
    "linear-gradient(135deg, #8f3d56 0%, #3c1624 100%)",
    "linear-gradient(135deg, #5c6b9c 0%, #242b47 100%)",
    "linear-gradient(135deg, #9a6b2f 0%, #422b10 100%)",
  ];

  function albumFallbackGradient(seed) {
    let h = 0;
    const s = String(seed || "Music");
    for (let i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0;
    return ALBUM_PALETTES[Math.abs(h) % ALBUM_PALETTES.length];
  }

  function albumInitials(title) {
    const words = String(title || "M").replace(/[^a-zA-Z0-9\s]/g, " ").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return "♪";
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0][0] + words[1][0]).toUpperCase();
  }

  function albumArtMarkup(nodeId, rootId, artRelPath, title, subLabel = "ALBUM", cacheFile = "") {
    const grad = albumFallbackGradient(title);
    const initials = esc(albumInitials(title));
    const hasSrc = Boolean(cacheFile || artRelPath);
    const fallbackHtml = `<div class="album-art-fallback" style="background:${grad};${hasSrc ? "display:none;" : ""}"><span class="album-art-initials">${initials}</span><span class="album-art-subicon">${esc(subLabel)}</span></div>`;
    if (!hasSrc) return fallbackHtml;
    const url = mediaArtUrlFor(nodeId, rootId, artRelPath || "", cacheFile || "");
    return `<img loading="lazy" src="${esc(url)}" alt="${esc(title)}" onerror="this.style.display='none';if(this.nextElementSibling)this.nextElementSibling.style.display='flex';" />${fallbackHtml}`;
  }

  function albumCardArtMarkup(nodeId, rootId, alb) {
    const collage = alb.collage_arts || [];
    if (alb.is_compilation && collage.length >= 2) {
      const cells = [];
      for (let i = 0; i < 4; i++) {
        const c = collage[i % collage.length];
        const url = mediaArtUrlFor(nodeId, rootId, c.rel_path || "", c.cache_file || "");
        cells.push(`<img loading="lazy" src="${esc(url)}" alt="${esc(alb.title)}" />`);
      }
      return `<div class="album-collage-2x2">${cells.join("")}</div>`;
    }
    return albumArtMarkup(nodeId, rootId, alb.art_rel_path || "", alb.title, alb.category_label || "ALBUM", alb.art_cache_file || "");
  }

  function trackArtSpec(track) {
    if (!track) return { relPath: "", cacheFile: "" };
    return {
      relPath: track.art_rel_path || (!track.art_cache_file ? (track.rel_path || "") : ""),
      cacheFile: track.art_cache_file || "",
    };
  }

  function trackDisplayName(track) {
    if (!track) return "";
    if (track.title) return track.title;
    return String(track.name || "").replace(/\.[^.]+$/, "");
  }

  function trackAlbumLabel(track) {
    if (!track) return "";
    if (track.album) return track.album;
    if (track.folder_album) return track.folder_album;
    if (track.folder) {
      const parts = String(track.folder).split("/").filter(Boolean);
      return parts[parts.length - 1] || "";
    }
    return "";
  }

  function trackMetaLine(track) {
    if (!track) return "";
    const bits = [];
    if (track.artist) bits.push(track.artist);
    const alb = trackAlbumLabel(track);
    if (alb) bits.push(track.year ? `${alb} (${track.year})` : alb);
    return bits.join(" • ");
  }

  let _mediaSessionBound = false;
  function updateMediaSessionMetadata(track) {
    if (!track || !("mediaSession" in navigator) || typeof MediaMetadata === "undefined") return;
    try {
      const spec = trackArtSpec(track);
      const tRoot = track.root_id || state.audioRootId;
      const artUrl = (spec.relPath || spec.cacheFile)
        ? mediaArtUrlFor(state.audioNodeId, tRoot, spec.relPath, spec.cacheFile)
        : "";
      const absArt = artUrl ? new URL(artUrl, window.location.origin).href : "";
      navigator.mediaSession.metadata = new MediaMetadata({
        title: trackDisplayName(track),
        artist: track.artist || "",
        album: trackAlbumLabel(track) || "HomeLAN Music",
        artwork: absArt
          ? [
              { src: absArt, sizes: "256x256", type: "image/jpeg" },
              { src: absArt, sizes: "512x512", type: "image/jpeg" },
            ]
          : [],
      });
      if (!_mediaSessionBound) {
        _mediaSessionBound = true;
        const bind = (act, fn) => { try { navigator.mediaSession.setActionHandler(act, fn); } catch (_) {} };
        bind("play", () => audioTogglePlay());
        bind("pause", () => audioTogglePlay());
        bind("previoustrack", () => audioPrevTrack());
        bind("nexttrack", () => audioNextTrack());
        bind("stop", () => audioStop(false));
        bind("seekto", (d) => {
          const a = $("#globalAudio");
          if (a && Number.isFinite(d?.seekTime)) {
            a.currentTime = d.seekTime;
            syncAudioUI();
          }
        });
      }
    } catch (_) {}
  }

  // -------------------- 5-Band Web Audio Equalizer & Sleep Timer --------------------
  const EQ_FREQS = [60, 230, 910, 3600, 14000];
  const EQ_LABELS = ["60Hz", "230Hz", "910Hz", "3.6kHz", "14kHz"];
  const EQ_PRESETS = {
    flat:      { label: "Flat",       gains: [0, 0, 0, 0, 0] },
    bass:      { label: "Bass Boost", gains: [6, 4, 0, 0, 1] },
    vocal:     { label: "Vocal",      gains: [-2, 1, 4, 3, 0] },
    classical: { label: "Classical",  gains: [3, 2, -1, 2, 4] },
    acoustic:  { label: "Acoustic",   gains: [3, 2, 1, 2, 2] },
    rock:      { label: "Rock",       gains: [5, 2, -1, 3, 5] },
  };
  let _eqCtx = null;
  let _eqFilters = null;

  function ensureAudioEQ() {
    const audio = $("#globalAudio");
    if (!audio || typeof (window.AudioContext || window.webkitAudioContext) === "undefined") return false;
    try {
      if (!_eqCtx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        _eqCtx = new AC();
        const src = _eqCtx.createMediaElementSource(audio);
        _eqFilters = EQ_FREQS.map((freq, idx) => {
          const f = _eqCtx.createBiquadFilter();
          f.type = idx === 0 ? "lowshelf" : idx === EQ_FREQS.length - 1 ? "highshelf" : "peaking";
          f.frequency.value = freq;
          f.Q.value = 1.1;
          f.gain.value = state.audioEqGains[idx] || 0;
          return f;
        });
        let node = src;
        for (const f of _eqFilters) {
          node.connect(f);
          node = f;
        }
        node.connect(_eqCtx.destination);
      }
      if (_eqCtx.state === "suspended") _eqCtx.resume().catch(() => {});
      return true;
    } catch (_) {
      return false;
    }
  }

  function applyAudioEQGains(gains, presetName = "custom") {
    state.audioEqGains = gains.map((g) => Math.max(-12, Math.min(12, Number(g) || 0)));
    state.audioEqPreset = presetName;
    localStorage.setItem("hl_eq_preset", presetName);
    localStorage.setItem("hl_eq_gains", JSON.stringify(state.audioEqGains));
    const hasNonZero = state.audioEqGains.some((g) => Math.abs(g) > 0.01);
    if (hasNonZero || _eqFilters) {
      if (ensureAudioEQ() && _eqFilters) {
        _eqFilters.forEach((f, i) => { f.gain.value = state.audioEqGains[i]; });
      }
    }
  }

  let _sleepInterval = null;
  function clearSleepTimer() {
    state.sleepTimerEnd = 0;
    state.sleepEndOfTrack = false;
    if (_sleepInterval) {
      clearInterval(_sleepInterval);
      _sleepInterval = null;
    }
    syncAudioUI();
  }

  function setSleepTimer(mode) {
    clearSleepTimer();
    if (!mode || mode === "off") {
      toast("Sleep timer turned off", "info");
      return;
    }
    if (mode === "eot") {
      state.sleepEndOfTrack = true;
      toast("Sleep timer: pause at end of track", "info");
      syncAudioUI();
      return;
    }
    const mins = Number(mode);
    if (mins > 0) {
      state.sleepTimerEnd = Date.now() + mins * 60 * 1000;
      _sleepInterval = setInterval(() => {
        if (!state.sleepTimerEnd) return;
        if (Date.now() >= state.sleepTimerEnd) {
          audioStop(false);
          clearSleepTimer();
          toast("Sleep timer finished — playback paused", "info");
        } else {
          syncAudioUI();
        }
      }, 1000);
      toast(`Sleep timer set for ${mins} minutes`, "info");
      syncAudioUI();
    }
  }

  function sleepTimerLabel() {
    if (state.sleepEndOfTrack) return "⏱ End of track";
    if (state.sleepTimerEnd > Date.now()) {
      const sec = Math.max(0, Math.ceil((state.sleepTimerEnd - Date.now()) / 1000));
      const m = Math.floor(sec / 60);
      const s = sec % 60;
      return `⏱ ${m}:${String(s).padStart(2, "0")}`;
    }
    return "";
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
    const sleepLbl = sleepTimerLabel();
    if (track) {
      const meta = trackMetaLine(track);
      const disp = trackDisplayName(track);
      const spec = trackArtSpec(track);
      const tRoot = track.root_id || state.audioRootId;
      $("#audioTitle").textContent = disp;
      $("#audioSub").textContent = `${meta ? meta + " • " : ""}${trackCountText}${sleepLbl ? " • " + sleepLbl : ""}`;
      const barArt = $("#audioBarArt");
      const artKey = track.rel_path || track.art_url || disp;
      if (barArt && barArt.dataset.trackRel !== artKey) {
        barArt.dataset.trackRel = artKey;
        barArt.innerHTML = track.art_url && !spec.cacheFile && !spec.relPath
          ? `<img src="${esc(track.art_url)}" alt="" />`
          : albumArtMarkup(state.audioNodeId, tRoot, spec.relPath, trackAlbumLabel(track) || disp, "", spec.cacheFile);
      }
      if ("mediaSession" in navigator && typeof navigator.mediaSession.setPositionState === "function" && dur > 0) {
        try {
          navigator.mediaSession.playbackState = isPlaying ? "playing" : "paused";
          navigator.mediaSession.setPositionState({ duration: dur, playbackRate: audio.playbackRate || 1, position: Math.min(cur, dur) });
        } catch (_) {}
      }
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

    // Sync active row highlight in Album Detail Playlist & Songs view if visible
    const syncTrackRows = (container) => {
      if (!container || container.classList.contains("hidden") || !track) return;
      container.querySelectorAll(".album-track-row").forEach((row) => {
        const isCurr = row.dataset.relPath === track.rel_path && state.audioRootId === state.activeRootId;
        row.classList.toggle("playing", isCurr);
        const numEl = row.querySelector(".album-track-num");
        if (numEl) numEl.textContent = isCurr ? (isPlaying ? "▶" : "⏸") : row.dataset.trackNum;
      });
    };
    syncTrackRows($("#mediaAlbumDetail"));
    if (state.mediaBrowseMode === "songs") syncTrackRows($("#mediaGrid"));

    // Sync Modal Player (if open)
    if (state.audioModalOpen && $("#mp3PlayerBox")) {
      if (track) {
        const meta = trackMetaLine(track);
        const disp = trackDisplayName(track);
        const spec = trackArtSpec(track);
        const tRoot = track.root_id || state.audioRootId;
        $("#previewTitle").textContent = disp;
        $("#previewMeta").textContent = `${meta ? meta + " • " : ""}${formatBytes(track.size)} • ${trackCountText}`;
        $("#btnPreviewDownload").href = audioStreamUrlFor(state.audioNodeId, tRoot, track.rel_path, true, track);
        $("#mp3TrackTitle").textContent = disp;
        $("#mp3TrackSub").textContent = `${meta ? meta + " • " : ""}${trackCountText}`;
        const coverEl = $("#mp3CoverArt");
        const artKey = track.rel_path || track.art_url || disp;
        if (coverEl && coverEl.dataset.trackRel !== artKey) {
          coverEl.dataset.trackRel = artKey;
          coverEl.innerHTML = track.art_url && !spec.cacheFile && !spec.relPath
            ? `<img src="${esc(track.art_url)}" alt="" />`
            : albumArtMarkup(state.audioNodeId, tRoot, spec.relPath, trackAlbumLabel(track) || disp, "ALBUM", spec.cacheFile);
        }
        const mFav = $("#btnMp3Fav");
        if (mFav) {
          const fav = isTrackFavorited(track, tRoot);
          mFav.textContent = fav ? "♥ Liked" : "♡ Like";
          mFav.classList.toggle("is-fav", fav);
        }
      }
      const mSleepBadge = $("#mp3SleepBadge");
      if (mSleepBadge) {
        mSleepBadge.textContent = sleepLbl;
        mSleepBadge.classList.toggle("hidden", !sleepLbl);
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

    const tRoot = track.root_id || state.audioRootId;
    audio.volume = Math.max(0, Math.min(1, state.audioVolume / 100));
    audio.muted = !!state.audioMuted;
    audio.src = audioStreamUrlFor(state.audioNodeId, tRoot, track.rel_path, false, track);
    audio.currentTime = 0;

    if (state.audioEqGains.some((g) => Math.abs(g) > 0.01)) {
      ensureAudioEQ();
    }
    if (autoPlay) {
      audio.play().catch(() => {});
    }
    updateMediaSessionMetadata(track);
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

    const albLabel = trackAlbumLabel(track) || trackDisplayName(track);
    const curSpec = trackArtSpec(track);
    const curRoot = track.root_id || state.audioRootId;
    const isFav = isTrackFavorited(track, curRoot);
    const sleepLbl = sleepTimerLabel();

    const eqPresetsHtml = Object.entries(EQ_PRESETS)
      .map(([k, p]) => `<button type="button" class="mp3-eq-preset ${state.audioEqPreset === k ? "active" : ""}" data-eq-preset="${k}">${p.label}</button>`)
      .join("");
    const eqBandsHtml = EQ_LABELS.map(
      (lbl, idx) => `
      <div class="mp3-eq-band">
        <span class="mp3-eq-val" id="eqVal${idx}">${state.audioEqGains[idx] > 0 ? "+" : ""}${state.audioEqGains[idx]} dB</span>
        <input type="range" min="-12" max="12" step="1" value="${state.audioEqGains[idx]}" data-eq-band="${idx}" aria-label="${lbl} EQ" />
        <span>${lbl}</span>
      </div>`
    ).join("");

    const queueHtml = state.audioQueue.length
      ? `
        <div class="mp3-queue-toolbar">
          <span>Up Next (${state.audioQueue.length} ${state.audioQueue.length === 1 ? "track" : "tracks"})</span>
          <div style="display:flex;gap:6px;">
            <button type="button" id="btnQueueShuffle" class="btn btn-ghost btn-sm" title="Shuffle remaining queue">🔀 Shuffle</button>
            <button type="button" id="btnQueueSavePl" class="btn btn-ghost btn-sm" title="Save current queue as a playlist">💾 Save Playlist</button>
          </div>
        </div>
        <div class="mp3-queue" id="mp3QueueList">
          ${state.audioQueue.map((t, i) => {
            const tAlb = trackAlbumLabel(t) || trackDisplayName(t);
            const tSpec = trackArtSpec(t);
            const tSub = trackMetaLine(t);
            const tRoot = t.root_id || state.audioRootId;
            return `
            <div class="mp3-queue-item-wrap">
              <button type="button" class="mp3-queue-item ${i === state.audioIndex ? "active" : ""}" data-track-idx="${i}">
                <span class="mp3-queue-left">
                  <span class="mp3-queue-thumb">${t.art_url && !tSpec.cacheFile && !tSpec.relPath ? `<img src="${esc(t.art_url)}" alt="" />` : albumArtMarkup(state.audioNodeId, tRoot, tSpec.relPath, tAlb, "", tSpec.cacheFile)}</span>
                  <span style="min-width:0;display:flex;flex-direction:column;">
                    <span class="mp3-queue-name">${i + 1}. ${esc(trackDisplayName(t))}</span>
                    ${tSub ? `<span class="muted" style="font-size:0.72rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(tSub)}</span>` : ""}
                  </span>
                </span>
                <span class="muted">${formatBytes(t.size)}</span>
              </button>
              <button type="button" class="track-act-btn danger" data-q-remove="${i}" title="Remove from queue">✕</button>
            </div>`;
          }).join("")}
        </div>`
      : "";

    const artHtml = track.art_url ? `<img src="${esc(track.art_url)}" alt="" />` : "🎵";
    body.innerHTML = `
      <div id="mp3PlayerBox" class="mp3-player ${state.audioLargeCover ? "large-cover" : ""}">
        <div class="mp3-header">
          <div id="mp3CoverArt" class="mp3-cover" data-track-rel="${esc(track.rel_path || track.art_url || "")}" title="Click to toggle large cover view" style="cursor:pointer;">
            ${track.art_url && !curSpec.cacheFile && !curSpec.relPath ? `<img src="${esc(track.art_url)}" alt="" />` : albumArtMarkup(state.audioNodeId, curRoot, curSpec.relPath, albLabel, "ALBUM", curSpec.cacheFile)}
          </div>
          <h3 id="mp3TrackTitle" class="mp3-title">${esc(trackDisplayName(track))}</h3>
          <div id="mp3TrackSub" class="muted"></div>
          <span id="mp3SleepBadge" class="sleep-badge ${sleepLbl ? "" : "hidden"}">${esc(sleepLbl)}</span>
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

        <div class="mp3-tools-row">
          <button type="button" id="btnMp3Fav" class="btn btn-ghost btn-sm ${isFav ? "is-fav" : ""}">${isFav ? "♥ Liked" : "♡ Like"}</button>
          <button type="button" id="btnMp3AddPl" class="btn btn-ghost btn-sm">➕ Playlist</button>
          <button type="button" id="btnMp3Loop" class="btn btn-ghost btn-sm">🔁 Auto-Next</button>
          <button type="button" id="btnMp3EqToggle" class="btn btn-ghost btn-sm">🎚 EQ</button>
          <button type="button" id="btnMp3Cast" class="btn btn-accent btn-sm" title="Cast this track to a Smart TV / DLNA Speaker">📺 Cast</button>
          <button type="button" id="btnMp3Output" class="btn btn-ghost btn-sm" title="Switch Bluetooth / Audio Output Device">🎧 Output</button>
          <select id="mp3SleepSelect" class="select-ctrl" style="padding:4px 8px;font-size:0.78rem;" title="Sleep Timer">
            <option value="off" ${!state.sleepTimerEnd && !state.sleepEndOfTrack ? "selected" : ""}>⏱ Sleep: Off</option>
            <option value="eot" ${state.sleepEndOfTrack ? "selected" : ""}>⏱ End of Track</option>
            <option value="15">⏱ 15 min</option>
            <option value="30">⏱ 30 min</option>
            <option value="45">⏱ 45 min</option>
            <option value="60">⏱ 60 min</option>
          </select>
          <button type="button" id="btnMp3LargeCover" class="btn btn-ghost btn-sm" title="Toggle large album cover">${state.audioLargeCover ? "🗗 Compact" : "⛶ Large Cover"}</button>
          <button type="button" id="btnAudioMinimize" class="btn btn-ghost btn-sm">Minimize</button>
        </div>

        <div id="mp3EqPanel" class="mp3-eq-panel ${state.audioEqOpen ? "" : "hidden"}">
          <div class="mp3-eq-presets">${eqPresetsHtml}</div>
          <div class="mp3-eq-bands">${eqBandsHtml}</div>
        </div>

        ${queueHtml}
      </div>`;

    $("#mp3CoverArt")?.addEventListener("click", () => {
      state.audioLargeCover = !state.audioLargeCover;
      renderAudioModalPlayer();
    });
    $("#btnMp3LargeCover")?.addEventListener("click", () => {
      state.audioLargeCover = !state.audioLargeCover;
      renderAudioModalPlayer();
    });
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
    $("#btnMp3Fav")?.addEventListener("click", async () => {
      const t = currentAudioTrack();
      if (t) await toggleTrackFavorite(t, t.root_id || state.audioRootId);
      syncAudioUI();
    });
    $("#btnMp3AddPl")?.addEventListener("click", () => {
      const t = currentAudioTrack();
      if (t) openAddToPlaylistModal([t], trackDisplayName(t), t.root_id || state.audioRootId);
    });
    $("#btnMp3EqToggle")?.addEventListener("click", () => {
      state.audioEqOpen = !state.audioEqOpen;
      $("#mp3EqPanel")?.classList.toggle("hidden", !state.audioEqOpen);
      if (state.audioEqOpen) ensureAudioEQ();
    });
    $("#mp3SleepSelect")?.addEventListener("change", (e) => setSleepTimer(e.target.value));
    body.querySelectorAll("[data-eq-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.eqPreset;
        const p = EQ_PRESETS[key];
        if (!p) return;
        applyAudioEQGains(p.gains, key);
        renderAudioModalPlayer();
      });
    });
    body.querySelectorAll("[data-eq-band]").forEach((rng) => {
      rng.addEventListener("input", (e) => {
        const idx = Number(rng.dataset.eqBand);
        const next = state.audioEqGains.slice();
        next[idx] = Number(e.target.value);
        applyAudioEQGains(next, "custom");
        const valEl = $(`#eqVal${idx}`);
        if (valEl) valEl.textContent = `${next[idx] > 0 ? "+" : ""}${next[idx]} dB`;
        body.querySelectorAll("[data-eq-preset]").forEach((b) => b.classList.remove("active"));
      });
    });
    $("#btnQueueShuffle")?.addEventListener("click", () => {
      if (state.audioQueue.length <= 2) return;
      const cur = state.audioQueue[state.audioIndex];
      const rest = state.audioQueue.filter((_, idx) => idx !== state.audioIndex);
      state.audioQueue = [cur, ...shuffleArray(rest)];
      state.audioIndex = 0;
      renderAudioModalPlayer();
      toast("Queue shuffled", "info");
    });
    $("#btnQueueSavePl")?.addEventListener("click", () => {
      if (!state.audioQueue.length) return;
      openAddToPlaylistModal(state.audioQueue, "Now Playing Queue", state.audioRootId);
    });
    $("#btnMp3Cast")?.addEventListener("click", () => {
      const t = currentAudioTrack();
      if (t) openCastAndBluetoothModal(buildCastPayloadForItem(t, state.audioRootId), $("#globalAudio"));
    });
    $("#btnMp3Output")?.addEventListener("click", () => {
      selectBrowserAudioOutput($("#globalAudio"));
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
    body.querySelectorAll("[data-q-remove]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.qRemove);
        if (idx < 0 || idx >= state.audioQueue.length) return;
        if (state.audioQueue.length === 1) {
          audioStop(true);
          state.audioQueue = [];
          state.audioIndex = -1;
          closeModal("previewModal");
          $("#audioBar")?.classList.add("hidden");
          return;
        }
        state.audioQueue.splice(idx, 1);
        if (idx < state.audioIndex) state.audioIndex -= 1;
        else if (idx === state.audioIndex) loadAudioTrack(Math.min(idx, state.audioQueue.length - 1), true);
        renderAudioModalPlayer();
      });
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
    if (id === "dialogModal" && state.projectLogTimer) {
      clearInterval(state.projectLogTimer);
      state.projectLogTimer = null;
    }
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

  function promptDeleteItems(relPaths, singleLabel = "", pane = "left") {
    if (!relPaths || !relPaths.length) return;
    const isRight = pane === "right";
    const targetRootId = isRight ? state.rightPane.rootId : state.activeRootId;
    const summary = relPaths.length === 1
      ? `<strong>${esc(singleLabel || relPaths[0])}</strong>`
      : `<strong>${relPaths.length} selected items</strong>`;
    const paneTag = state.twinPane ? ` from ${isRight ? "Right" : "Left"} Pane` : "";
    openDialog("Confirm Permanent Delete", `
      <form id="formConfirmDelete" class="form-stack">
        <p class="muted">Permanently delete ${summary}${paneTag}? This cannot be undone.</p>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
          <button type="submit" id="btnConfirmDeleteSubmit" class="btn btn-danger">Delete Permanently</button>
        </div>
      </form>`);
    $("#dialogBody [data-close='dialogModal']").addEventListener("click", () => closeModal("dialogModal"));
    $("#btnConfirmDeleteSubmit")?.focus();
    $("#formConfirmDelete").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = $("#btnConfirmDeleteSubmit");
      submitBtn.disabled = true;
      submitBtn.textContent = "Deleting…";
      try {
        const res = await apiFetch("/files/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ root_id: targetRootId, rel_paths: relPaths }),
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
        if (isRight) {
          state.rightPane.selected.clear();
          await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          if (state.rightPane.rootId === state.activeRootId) {
            await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          }
        } else {
          state.selected.clear();
          updateSelectionBar();
          if (state.searchMode && state.searchQuery) {
            await runSearch(state.searchQuery);
          } else {
            await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          }
          if (state.twinPane && state.rightPane.rootId === state.activeRootId) {
            await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          }
        }
      }
    });
  }

  function promptRename(relPath, currentName, pane = "left") {
    const isRight = pane === "right";
    const targetRootId = isRight ? state.rightPane.rootId : state.activeRootId;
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
          body: JSON.stringify({ root_id: targetRootId, rel_path: relPath, new_name: $("#renameInput").value }),
        });
        closeModal("dialogModal");
        toast("Renamed successfully", "success");
        if (isRight) {
          await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          if (state.rightPane.rootId === state.activeRootId) {
            await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          }
        } else {
          await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          if (state.twinPane && state.rightPane.rootId === state.activeRootId) {
            await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          }
        }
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

  function syncSelectionClasses() {
    document.querySelectorAll("#fileListContainer .file-card, #fileListContainer tbody tr").forEach((el) => {
      const rel = el.dataset.rel;
      if (!rel || rel === "__parent__") return;
      const isSel = state.selected.has(rel);
      el.classList.toggle("selected", isSel);
      el.classList.toggle("nc-marked", isSel);
      const cb = el.querySelector(".row-check, .nc-check");
      if (cb) cb.checked = isSel;
    });
    if (state.twinPane) updateNcFooter("left");
  }

  function buildItemFullPath(relPath) {
    const root = state.currentRootPath || state.drives.find((d) => d.id === state.activeRootId)?.path || "";
    if (!relPath) return root || state.currentFullPath || "";
    const isWin = root.includes("\\") || /^[A-Za-z]:/.test(root);
    const sep = isWin ? "\\" : "/";
    const cleanRoot = root.replace(/[\\/]+$/, "");
    const cleanRel = relPath.replace(/^[\\/]+/, "").replace(/[\\/]+/g, sep);
    return cleanRoot ? `${cleanRoot}${sep}${cleanRel}` : cleanRel;
  }

  async function copyToClipboardText(text, label = "Copied to clipboard") {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        toast(label, "success");
        return;
      }
    } catch {
      // fall back to execCommand below for HTTP LAN origins
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast(label, "success");
    } catch {
      toast(text, "info");
    }
  }

  async function downloadItems(relPaths) {
    const items = Array.from(relPaths || []);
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
      a.download = items.length === 1 ? `${items[0].split("/").pop() || "folder"}.zip` : "homelan-download.zip";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function copyItemsToClip(relPaths, mode = "copy") {
    const items = Array.from(relPaths || []);
    if (!items.length) return;
    state.clipboard = { nodeId: state.activeNodeId, rootId: state.activeRootId, items, mode };
    updateSelectionBar();
    toast(
      mode === "move"
        ? `Ready to move ${items.length} item(s) — press Ctrl+V or Right-Click → Paste`
        : `Copied ${items.length} item(s) — press Ctrl+V or Right-Click → Paste`,
      "info"
    );
  }

  async function duplicateItems(relPaths) {
    const items = Array.from(relPaths || []);
    if (!items.length) return;
    try {
      await apiFetch("/files/transfer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          src_root_id: state.activeRootId,
          src_rel_paths: items,
          dst_root_id: state.activeRootId,
          dst_rel_path: state.currentRelPath,
          mode: "copy",
        }),
      });
      toast(`Duplicated ${items.length} item(s)`, "success");
      await loadDirectory(state.activeRootId, state.currentRelPath);
    } catch (err) {
      toast(`Duplicate failed: ${err.message}`, "error");
    }
  }

  function openNewFolderDialog(pane = null) {
    const activePane = pane || (state.twinPane ? state.activePane : "left");
    const isRight = activePane === "right";
    const targetRootId = isRight ? state.rightPane.rootId : state.activeRootId;
    const targetRelPath = isRight ? state.rightPane.relPath : state.currentRelPath;
    const title = state.twinPane ? `Create Folder (${isRight ? "Right" : "Left"} Pane)` : "Create New Folder";
    openDialog(title, `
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
          body: JSON.stringify({ root_id: targetRootId, rel_path: targetRelPath, name: $("#mkdirInput").value }),
        });
        closeModal("dialogModal");
        toast("Folder created", "success");
        if (isRight) {
          await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          if (state.rightPane.rootId === state.activeRootId && state.rightPane.relPath === state.currentRelPath) {
            await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          }
        } else {
          await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          if (state.twinPane && state.rightPane.rootId === state.activeRootId && state.rightPane.relPath === state.currentRelPath) {
            await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          }
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openNewTextFileDialog() {
    openDialog("Create New Text File", `
      <form id="formNewTextFile" class="form-stack">
        <label>File Name
          <input id="newFileNameInput" type="text" placeholder="notes.txt" required />
        </label>
        <label>Initial Content (optional)
          <textarea id="newFileContentInput" rows="4" placeholder="Type initial text or leave empty…"></textarea>
        </label>
        <button type="submit" class="btn btn-primary">Create &amp; Open</button>
      </form>`);
    $("#newFileNameInput").focus();
    $("#formNewTextFile").addEventListener("submit", async (e) => {
      e.preventDefault();
      const rawName = $("#newFileNameInput").value.trim().replace(/[\\/]+/g, "");
      if (!rawName) return;
      const targetRel = state.currentRelPath ? `${state.currentRelPath}/${rawName}` : rawName;
      try {
        await apiFetch("/files/text", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            root_id: state.activeRootId,
            rel_path: targetRel,
            content: $("#newFileContentInput").value || "",
          }),
        });
        closeModal("dialogModal");
        toast(`Created ${rawName}`, "success");
        await loadDirectory(state.activeRootId, state.currentRelPath);
        const created = state.items.find((x) => x.rel_path === targetRel);
        if (created) openPreview(created, sortedItems().filter((x) => !x.is_dir));
      } catch (err) {
        toast(`Create failed: ${err.message}`, "error");
      }
    });
  }

  async function pinFolderToPool(item) {
    const fullPath = item ? buildItemFullPath(item.rel_path) : (state.currentFullPath || buildItemFullPath(state.currentRelPath));
    const name = item ? item.name : (state.breadcrumbs[state.breadcrumbs.length - 1]?.name || "Pinned Folder");
    try {
      await apiFetch("/shares/pin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, path: fullPath }),
      });
      toast(`Pinned "${name}" to Storage Pool!`, "success");
      await loadDrives(true);
    } catch (err) {
      toast(`Pin failed: ${err.message}`, "error");
    }
  }

  async function openPrintFileDialog(item) {
    if (!item || item.is_dir) return;
    openDialog(`Print — ${item.name}`, `<div class="muted">Loading available printers…</div>`);
    try {
      const data = await apiFetch("/printers");
      const printers = data.printers || [];
      const opts = printers.length
        ? printers.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}${p.is_default ? " (Default)" : ""}</option>`).join("")
        : `<option value="">System Default Printer</option>`;
      $("#dialogBody").innerHTML = `
        <form id="formPrintFile" class="form-stack">
          <div class="muted">File: <strong>${esc(item.name)}</strong></div>
          <label>Printer
            <select id="printTargetSelect">${opts}</select>
          </label>
          <div class="card-actions" style="justify-content:flex-end;">
            <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
            <button type="submit" class="btn btn-primary">🖨 Send to Printer</button>
          </div>
        </form>`;
      $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
      $("#formPrintFile").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const res = await apiFetch("/printers/print-file", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              root_id: state.activeRootId,
              rel_path: item.rel_path,
              printer_name: $("#printTargetSelect").value || "",
            }),
          });
          closeModal("dialogModal");
          toast(res.message || `Sent ${item.name} to printer`, "success");
        } catch (err) {
          toast(`Print failed: ${err.message}`, "error");
        }
      });
    } catch (err) {
      $("#dialogBody").innerHTML = `<div class="muted">Could not load printers: ${esc(err.message)}</div>`;
    }
  }

  function openPropertiesDialog(item) {
    const drive = state.drives.find((d) => d.id === state.activeRootId);
    const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
    const machineName = activeDev ? activeDev.name : (state.localInfo?.node?.node_name || "This PC");

    if (!item) {
      const dirs = state.items.filter((x) => x.is_dir).length;
      const files = state.items.filter((x) => !x.is_dir);
      const totalBytes = files.reduce((a, f) => a + (f.size || 0), 0);
      const fullPath = state.currentFullPath || buildItemFullPath(state.currentRelPath);
      const title = state.breadcrumbs[state.breadcrumbs.length - 1]?.name || drive?.name || "Folder";
      openDialog(`Properties — ${title}`, `
        <table class="prop-table">
          <tr><th>Name</th><td>${esc(title)}</td></tr>
          <tr><th>Type</th><td>Folder</td></tr>
          <tr><th>Machine</th><td>${esc(machineName)}</td></tr>
          <tr><th>Drive</th><td>${esc(drive?.name || state.activeRootId)} (${esc(drive?.fstype || "—")})</td></tr>
          <tr><th>Full Path</th><td><code>${esc(fullPath)}</code></td></tr>
          <tr><th>Contains</th><td>${dirs} folder(s), ${files.length} file(s) (${formatBytes(totalBytes)})</td></tr>
        </table>
        <div class="card-actions" style="justify-content:flex-end; margin-top:14px;">
          <button type="button" class="btn btn-ghost" id="btnPropCopyPath">Copy Path</button>
          <button type="button" class="btn btn-primary" data-close="dialogModal">Close</button>
        </div>`);
      $("#btnPropCopyPath")?.addEventListener("click", () => copyToClipboardText(fullPath, "Copied folder path"));
      $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
      return;
    }

    const fullPath = buildItemFullPath(item.rel_path);
    const absStreamUrl = !item.is_dir
      ? new URL(directStreamUrl(state.activeRootId, item.rel_path, false), window.location.origin).href
      : "";
    openDialog(`Properties — ${item.name}`, `
      <table class="prop-table">
        <tr><th>Name</th><td>${esc(item.name)}</td></tr>
        <tr><th>Type</th><td>${item.is_dir ? "Folder" : esc((item.ext || item.category || "File").toUpperCase())}</td></tr>
        ${!item.is_dir ? `<tr><th>MIME Type</th><td><code>${esc(item.mime || "application/octet-stream")}</code></td></tr>` : ""}
        <tr><th>Size</th><td>${item.is_dir ? "—" : `${formatBytes(item.size)} (${Number(item.size || 0).toLocaleString()} bytes)`}</td></tr>
        <tr><th>Modified</th><td>${esc(formatDate(item.modified))}</td></tr>
        <tr><th>Machine</th><td>${esc(machineName)}</td></tr>
        <tr><th>Drive</th><td>${esc(drive?.name || state.activeRootId)}</td></tr>
        <tr><th>Full Path</th><td><code>${esc(fullPath)}</code></td></tr>
        ${absStreamUrl ? `<tr><th>LAN Stream URL</th><td><code>${esc(absStreamUrl)}</code></td></tr>` : ""}
      </table>
      <div class="card-actions" style="justify-content:flex-end; margin-top:14px;">
        <button type="button" class="btn btn-ghost" id="btnPropCopyPath">Copy Path</button>
        ${absStreamUrl ? `<button type="button" class="btn btn-ghost" id="btnPropCopyUrl">Copy Stream URL</button>` : ""}
        <button type="button" class="btn btn-primary" data-close="dialogModal">Close</button>
      </div>`);
    $("#btnPropCopyPath")?.addEventListener("click", () => copyToClipboardText(fullPath, "Copied full path"));
    $("#btnPropCopyUrl")?.addEventListener("click", () => copyToClipboardText(absStreamUrl, "Copied LAN stream URL"));
    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
  }

  async function openWithAppDialog(item, rootId = state.activeRootId) {
    if (!item || item.is_dir) return;
    const savedPin = sessionStorage.getItem("hl_pin") || "";
    openDialog(`Open With Installed App — ${item.name}`, `<div class="muted">Detecting installed applications on this PC…</div>`);
    try {
      const params = new URLSearchParams({ rel_path: item.rel_path || item.name });
      const data = await apiFetch(`/files/open-with/apps?${params.toString()}`);
      const apps = data.apps || [];
      let selectedAppId = apps[0]?.id || "default";

      $("#dialogBody").innerHTML = `
        <form id="formOpenWith" class="form-stack">
          <div class="muted">File: <strong>${esc(item.name)}</strong></div>
          <div class="app-picker-list" id="openWithAppList">
            ${apps
              .map(
                (a, idx) => `
                  <button type="button" class="app-pick-btn ${idx === 0 ? "selected" : ""}" data-app-id="${esc(a.id)}">
                    <span class="app-pick-title">
                      <span>${esc(a.name)}</span>
                      ${a.recommended && a.id !== "default" ? `<span class="badge badge-online">Recommended</span>` : ""}
                    </span>
                    <span class="app-pick-sub">${esc(a.desc || a.path || "")}</span>
                  </button>`
              )
              .join("")}
          </div>
          <label>Or Custom App Executable Path (optional)
            <input id="openWithCustomPath" type="text" placeholder="e.g., C:\\Program Files\\VideoLAN\\VLC\\vlc.exe" />
          </label>
          <label>Security PIN (default: 1234)
            <input id="openWithPin" type="password" inputmode="numeric" value="${esc(savedPin)}" placeholder="Enter PIN" required />
          </label>
          <div class="card-actions" style="justify-content:flex-end;">
            <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
            <button type="submit" id="btnOpenWithSubmit" class="btn btn-primary">↗ Open File</button>
          </div>
        </form>`;

      $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
      const btns = Array.from(document.querySelectorAll("#openWithAppList .app-pick-btn"));
      btns.forEach((b) => {
        b.addEventListener("click", () => {
          selectedAppId = b.dataset.appId;
          btns.forEach((x) => x.classList.toggle("selected", x === b));
          const customInput = $("#openWithCustomPath");
          if (customInput) customInput.value = "";
        });
      });

      $("#formOpenWith").addEventListener("submit", async (e) => {
        e.preventDefault();
        const pin = ($("#openWithPin").value || "").trim();
        const customPath = ($("#openWithCustomPath").value || "").trim();
        const btn = $("#btnOpenWithSubmit");
        btn.disabled = true;
        btn.textContent = "Launching…";
        try {
          const res = await apiFetch("/files/open-with", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              root_id: rootId,
              rel_path: item.rel_path,
              app_id: selectedAppId,
              custom_path: customPath,
              pin,
            }),
          });
          sessionStorage.setItem("hl_pin", pin);
          closeModal("dialogModal");
          toast(res.message || `Opened ${item.name}`, "success");
        } catch (err) {
          toast(`Open With failed: ${err.message}`, "error");
        } finally {
          btn.disabled = false;
          btn.textContent = "↗ Open File";
        }
      });
    } catch (err) {
      $("#dialogBody").innerHTML = `<div class="muted">Could not load installed apps: ${esc(err.message)}<br/>If you just updated HomeLAN Suite, restart the background service once so the new Open With API loads.</div>`;
    }
  }

  // ==================== Independent Collapsible Folder Trees (Left & Right) ====================
  function updateLeftPaneHeader() {
    populateLeftDriveSelect();
    renderLeftBreadcrumbs();
  }

  function getTreeState(pane) {
    const isRight = pane === "right";
    return {
      isRight,
      pane: isRight ? "right" : "left",
      visible: isRight ? state.showRightTree : state.showTree,
      rootId: isRight ? state.rightPane.rootId : state.activeRootId,
      relPath: isRight ? state.rightPane.relPath : state.currentRelPath,
      getTreeRoot: () => (isRight ? state.rightTreeRootId : state.treeRootId),
      setTreeRoot: (v) => { if (isRight) state.rightTreeRootId = v; else state.treeRootId = v; },
      getExpanded: () => (isRight ? state.rightTreeExpanded : state.treeExpanded),
      setExpanded: (s) => { if (isRight) state.rightTreeExpanded = s; else state.treeExpanded = s; },
      childrenMap: isRight ? state.rightTreeChildren : state.treeChildren,
      paneEl: isRight ? $("#rightFolderTreePane") : $("#folderTreePane"),
      contentEl: isRight ? $("#rightFolderTreeContent") : $("#folderTreeContent"),
      driveSelectEl: isRight ? $("#rightTreeDriveSelect") : $("#leftTreeDriveSelect"),
      toggleBtnEl: isRight ? $("#btnRightTree") : $("#btnLeftTree"),
    };
  }

  async function loadTreeChildren(pane, rootId, relPath) {
    const ts = getTreeState(pane);
    const key = `${rootId}::${relPath}`;
    try {
      const params = new URLSearchParams({ root_id: rootId, rel_path: relPath });
      const data = await apiFetch(`/files/list?${params.toString()}`);
      const dirs = (data.items || [])
        .filter((x) => x.is_dir)
        .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
      ts.childrenMap.set(key, dirs);
    } catch {
      ts.childrenMap.set(key, []);
    }
  }

  async function syncPaneTree(pane = "left", forceRefresh = false) {
    const ts = getTreeState(pane);
    if (!ts.visible || !ts.rootId) return;
    const rootId = ts.rootId;
    const curPath = ts.relPath;

    if (forceRefresh || ts.getTreeRoot() !== rootId) {
      ts.setTreeRoot(rootId);
      ts.setExpanded(new Set([""]));
      ts.childrenMap.clear();
    }

    const expanded = ts.getExpanded();
    const ancestors = [""];
    if (curPath) {
      let acc = "";
      for (const seg of curPath.split("/").filter(Boolean)) {
        acc = acc ? `${acc}/${seg}` : seg;
        ancestors.push(acc);
      }
    }
    for (const anc of ancestors) {
      expanded.add(anc);
      const key = `${rootId}::${anc}`;
      if (!ts.childrenMap.has(key)) {
        await loadTreeChildren(pane, rootId, anc);
      }
    }
    renderPaneTree(pane);
  }

  async function syncTreeForActiveDrive(forceRefresh = false) {
    if (state.showTree) await syncPaneTree("left", forceRefresh);
    if (state.twinPane && state.showRightTree) await syncPaneTree("right", forceRefresh);
  }

  function renderPaneTree(pane = "left") {
    const ts = getTreeState(pane);
    const content = ts.contentEl;
    if (!content) return;
    const rootId = ts.getTreeRoot() || ts.rootId;
    if (ts.driveSelectEl && rootId && ts.driveSelectEl.value !== rootId) {
      ts.driveSelectEl.value = rootId;
    }
    if (!rootId) {
      content.innerHTML = `<div class="muted" style="padding:8px;">No drive selected</div>`;
      return;
    }
    const drive = state.drives.find((d) => d.id === rootId);
    const activePath = ts.rootId === rootId ? ts.relPath : "__none__";
    const expandedSet = ts.getExpanded();

    const renderBranch = (relPath, depth) => {
      const key = `${rootId}::${relPath}`;
      const children = ts.childrenMap.get(key) || [];
      if (!children.length) return "";
      return children
        .map((dir) => {
          const expanded = expandedSet.has(dir.rel_path);
          const isAct = activePath === dir.rel_path;
          const padLeft = 4 + depth * 12;
          const subHtml = expanded ? renderBranch(dir.rel_path, depth + 1) : "";
          return `
            <div class="tree-node">
              <div class="tree-row ${isAct ? "active" : ""}" style="padding-left:${padLeft}px;" data-tree-open="${esc(dir.rel_path)}">
                <button type="button" class="tree-toggle" data-tree-toggle="${esc(dir.rel_path)}" title="${expanded ? "Collapse" : "Expand"}">${expanded ? "▾" : "▸"}</button>
                ${iconForCategory("folder", true, 14)}
                <span class="tree-label" title="${esc(dir.name)}">${esc(dir.name)}</span>
              </div>
              ${subHtml ? `<div class="tree-children">${subHtml}</div>` : ""}
            </div>`;
        })
        .join("");
    };

    const rootActive = activePath === "";
    content.innerHTML = `
      <div class="tree-node">
        <div class="tree-row ${rootActive ? "active" : ""}" data-tree-open="">
          <button type="button" class="tree-toggle" data-tree-toggle="">▾</button>
          ${iconForDrive(drive?.kind || "fixed")}
          <span class="tree-label"><strong>${esc(drive?.name || rootId)}</strong></span>
        </div>
        <div class="tree-children">${renderBranch("", 1)}</div>
      </div>`;

    content.querySelectorAll("[data-tree-toggle]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        setActivePane(pane);
        const rp = btn.dataset.treeToggle;
        if (expandedSet.has(rp)) {
          expandedSet.delete(rp);
        } else {
          expandedSet.add(rp);
          const key = `${rootId}::${rp}`;
          if (!ts.childrenMap.has(key)) {
            await loadTreeChildren(pane, rootId, rp);
          }
        }
        renderPaneTree(pane);
      });
    });

    content.querySelectorAll("[data-tree-open]").forEach((row) => {
      row.addEventListener("click", async () => {
        setActivePane(pane);
        const rp = row.dataset.treeOpen;
        if (ts.isRight) {
          await loadRightPane(rootId, rp);
        } else {
          await loadDirectory(rootId, rp);
        }
        if (!expandedSet.has(rp)) {
          expandedSet.add(rp);
          const key = `${rootId}::${rp}`;
          if (!ts.childrenMap.has(key)) {
            await loadTreeChildren(pane, rootId, rp);
          }
        }
        renderPaneTree(pane);
      });
    });
  }

  function syncToolbarTreeBtn() {
    const anyOpen = state.twinPane ? (state.showTree || state.showRightTree) : state.showTree;
    $("#btnToggleTree")?.classList.toggle("active", anyOpen);
    $("#btnLeftTree")?.classList.toggle("active", state.showTree);
    $("#btnRightTree")?.classList.toggle("active", state.showRightTree);
  }

  function setPaneTreeVisible(pane, show) {
    const isRight = pane === "right";
    if (isRight) {
      state.showRightTree = !!show;
      localStorage.setItem("hl_showRightTree", state.showRightTree ? "1" : "0");
      $("#rightFolderTreePane")?.classList.toggle("hidden", !state.showRightTree);
      if (state.showRightTree) syncPaneTree("right");
    } else {
      state.showTree = !!show;
      localStorage.setItem("hl_showTree", state.showTree ? "1" : "0");
      $("#folderTreePane")?.classList.toggle("hidden", !state.showTree);
      if (state.showTree) syncPaneTree("left");
    }
    syncToolbarTreeBtn();
  }

  function setTreeVisible(show) {
    setPaneTreeVisible("left", show);
  }

  // ==================== Twin Pane (Norton Commander Dual-Pane Explorer) ====================
  function formatNcDate(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      const mon = String(d.getMonth() + 1).padStart(2, "0");
      const day = String(d.getDate()).padStart(2, "0");
      const hh = String(d.getHours()).padStart(2, "0");
      const mm = String(d.getMinutes()).padStart(2, "0");
      return `${mon}-${day} ${hh}:${mm}`;
    } catch {
      return "";
    }
  }

  function formatDriveOptionLabel(d) {
    if (!d) return "";
    if (d.total && d.free != null && d.kind !== "android") {
      return `${d.name} • ${formatBytes(d.free)} free`;
    }
    return d.name;
  }

  function applyNcStyle() {
    const theme = document.documentElement.getAttribute("data-theme") || "nc";
    const viewFiles = $("#view-files");
    if (viewFiles) {
      viewFiles.classList.toggle("is-nc-twin", state.twinPane);
      viewFiles.classList.toggle("nc-app-theme", theme !== "nc");
    }
    const lbl = $("#ncStyleToggleLbl");
    if (lbl) lbl.textContent = theme === "nc" ? "NC Blue" : theme === "dark" ? "Soft Dark" : "Light";
  }

  function setActivePane(pane) {
    state.activePane = pane === "right" ? "right" : "left";
    $("#paneLeft")?.classList.toggle("active-pane", state.activePane === "left");
    $("#paneRight")?.classList.toggle("active-pane", state.activePane === "right");
    if (state.showTree) syncTreeForActiveDrive();
  }

  function populateLeftDriveSelect() {
    const mountedDrives = state.drives.filter((d) => !d.unmounted && d.mounted !== false);
    const html = mountedDrives
      .map((d) => `<option value="${esc(d.id)}" ${d.id === state.activeRootId ? "selected" : ""}>${esc(formatDriveOptionLabel(d))}</option>`)
      .join("");
    const treeHtml = mountedDrives
      .map((d) => `<option value="${esc(d.id)}" ${d.id === state.activeRootId ? "selected" : ""}>${esc(d.name)}</option>`)
      .join("");
    const sel = $("#leftDriveSelect");
    if (sel) {
      sel.innerHTML = html;
      if (state.activeRootId && sel.value !== state.activeRootId) sel.value = state.activeRootId;
    }
    const tsel = $("#leftTreeDriveSelect");
    if (tsel) {
      tsel.innerHTML = treeHtml;
      if (state.activeRootId && tsel.value !== state.activeRootId) tsel.value = state.activeRootId;
    }
  }

  function populateRightDriveSelect() {
    const mountedDrives = state.drives.filter((d) => !d.unmounted && d.mounted !== false);
    const html = mountedDrives
      .map((d) => `<option value="${esc(d.id)}" ${d.id === state.rightPane.rootId ? "selected" : ""}>${esc(formatDriveOptionLabel(d))}</option>`)
      .join("");
    const treeHtml = mountedDrives
      .map((d) => `<option value="${esc(d.id)}" ${d.id === state.rightPane.rootId ? "selected" : ""}>${esc(d.name)}</option>`)
      .join("");
    const sel = $("#rightDriveSelect");
    if (sel) {
      sel.innerHTML = html;
      if (state.rightPane.rootId && sel.value !== state.rightPane.rootId) sel.value = state.rightPane.rootId;
    }
    const tsel = $("#rightTreeDriveSelect");
    if (tsel) {
      tsel.innerHTML = treeHtml;
      if (state.rightPane.rootId && tsel.value !== state.rightPane.rootId) tsel.value = state.rightPane.rootId;
    }
  }

  function renderLeftBreadcrumbs() {
    const el = $("#leftBreadcrumbs");
    if (!el) return;
    const drv = state.drives.find((d) => d.id === state.activeRootId);
    const rootLabel = drv ? drv.name : state.activeRootId || "—";
    let html = `<button class="crumb ${!state.currentRelPath ? "current" : ""}" data-lpath="">${esc(rootLabel)}</button>`;
    state.breadcrumbs.forEach((b, idx) => {
      const isLast = idx === state.breadcrumbs.length - 1 && !state.searchMode;
      html += `<span class="nc-crumb-sep">\\</span><button class="crumb ${isLast ? "current" : ""}" data-lpath="${esc(b.rel_path)}">${esc(b.name)}</button>`;
    });
    if (state.searchMode) {
      html += `<span class="nc-crumb-sep">\\</span><span class="crumb current">Search: "${esc(state.searchQuery)}" (${state.items.length})</span>`;
    }
    el.innerHTML = html;
    el.querySelectorAll("[data-lpath]").forEach((b) => {
      b.addEventListener("click", () => {
        setActivePane("left");
        $("#fileSearchInput").value = "";
        loadDirectory(state.activeRootId, b.dataset.lpath);
      });
    });
  }

  function renderRightBreadcrumbs() {
    const el = $("#rightBreadcrumbs");
    if (!el) return;
    const drv = state.drives.find((d) => d.id === state.rightPane.rootId);
    const rootLabel = drv ? drv.name : state.rightPane.rootId || "—";
    let html = `<button class="crumb ${!state.rightPane.relPath ? "current" : ""}" data-rpath="">${esc(rootLabel)}</button>`;
    state.rightPane.breadcrumbs.forEach((b, idx) => {
      const isLast = idx === state.rightPane.breadcrumbs.length - 1;
      html += `<span class="nc-crumb-sep">\\</span><button class="crumb ${isLast ? "current" : ""}" data-rpath="${esc(b.rel_path)}">${esc(b.name)}</button>`;
    });
    el.innerHTML = html;
    el.querySelectorAll("[data-rpath]").forEach((b) => {
      b.addEventListener("click", () => {
        setActivePane("right");
        loadRightPane(state.rightPane.rootId, b.dataset.rpath);
      });
    });
  }

  function getNcPaneContext(pane) {
    const isRight = pane === "right";
    return {
      pane: isRight ? "right" : "left",
      isRight,
      rootId: isRight ? state.rightPane.rootId : state.activeRootId,
      relPath: isRight ? state.rightPane.relPath : state.currentRelPath,
      items: isRight ? state.rightPane.items : state.items,
      selected: isRight ? state.rightPane.selected : state.selected,
      cursor: isRight ? state.rightPane.cursor : state.leftCursor,
      setCursor: (idx) => {
        if (isRight) state.rightPane.cursor = idx;
        else state.leftCursor = idx;
      },
      container: isRight ? $("#rightFileListContainer") : $("#fileListContainer"),
      footer: isRight ? $("#paneRightFooter") : $("#paneLeftFooter"),
      navigate: (rootId, relPath) => isRight
        ? loadRightPane(rootId, relPath)
        : loadDirectory(rootId, relPath),
    };
  }

  function getNcSortedRows(pane) {
    const ctx = getNcPaneContext(pane);
    const arr = [...ctx.items];
    const mult = state.sortDir === "desc" ? -1 : 1;
    arr.sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
      let cmp = 0;
      if (state.sortBy === "size") cmp = (a.size || 0) - (b.size || 0);
      else if (state.sortBy === "date") cmp = (a.mtime || 0) - (b.mtime || 0);
      else if (state.sortBy === "type") cmp = (a.ext || a.category || "").localeCompare(b.ext || b.category || "");
      else cmp = a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
      return cmp * mult;
    });
    if (ctx.relPath) {
      arr.unshift({ isParent: true, is_dir: true, name: "..", rel_path: "__parent__", size: 0, modified: "" });
    }
    return arr;
  }

  function navigatePaneUp(pane) {
    const ctx = getNcPaneContext(pane);
    if (!ctx.relPath) return;
    const parts = ctx.relPath.split("/").filter(Boolean);
    parts.pop();
    ctx.navigate(ctx.rootId, parts.join("/"));
  }

  function updateNcFooter(pane) {
    const ctx = getNcPaneContext(pane);
    if (!ctx.footer) return;
    const rows = getNcSortedRows(pane);
    const focusEl = ctx.footer.querySelector(".nc-foot-focus");
    const sumEl = ctx.footer.querySelector(".nc-foot-summary");
    if (!focusEl || !sumEl) return;

    const selCount = ctx.selected.size;
    if (selCount > 0) {
      let selBytes = 0;
      ctx.items.forEach((it) => {
        if (ctx.selected.has(it.rel_path) && !it.is_dir) selBytes += it.size || 0;
      });
      focusEl.textContent = `★ ${selCount} marked${selBytes ? ` (${formatBytes(selBytes)})` : ""}`;
      focusEl.classList.add("has-sel");
    } else {
      focusEl.classList.remove("has-sel");
      const cur = rows[ctx.cursor];
      if (!cur) {
        focusEl.textContent = "Empty directory";
      } else if (cur.isParent) {
        focusEl.textContent = "[..] UP-DIR";
      } else if (cur.is_dir) {
        focusEl.textContent = `[${cur.name}]  <DIR>`;
      } else {
        focusEl.textContent = `${cur.name}  •  ${formatBytes(cur.size)}`;
      }
    }

    const dirs = ctx.items.filter((x) => x.is_dir).length;
    const files = ctx.items.length - dirs;
    const totalBytes = ctx.items.reduce((acc, f) => acc + (f.is_dir ? 0 : (f.size || 0)), 0);
    const drv = state.drives.find((d) => d.id === ctx.rootId);
    const freeStr = drv && drv.total && drv.free != null ? ` • ${formatBytes(drv.free)} free` : "";
    sumEl.textContent = `${dirs}d ${files}f (${formatBytes(totalBytes)})${freeStr}`;
  }

  function updateNcCursorDom(pane, scrollIntoView = false) {
    const ctx = getNcPaneContext(pane);
    if (!ctx.container) return;
    const trs = Array.from(ctx.container.querySelectorAll("tbody tr[data-nc-idx]"));
    trs.forEach((tr) => {
      const idx = Number(tr.dataset.ncIdx);
      const isCur = idx === ctx.cursor;
      tr.classList.toggle("nc-cursor", isCur);
      if (isCur && scrollIntoView) {
        tr.scrollIntoView({ block: "nearest" });
      }
    });
    updateNcFooter(pane);
  }

  function openNcItem(pane, item, rows) {
    if (!item) return;
    const ctx = getNcPaneContext(pane);
    if (item.isParent) {
      navigatePaneUp(pane);
      return;
    }
    if (item.is_dir) {
      ctx.navigate(ctx.rootId, item.rel_path);
      return;
    }
    const gallery = rows.filter((x) => !x.is_dir && !x.isParent);
    if (ctx.isRight) {
      const prevRoot = state.activeRootId;
      state.activeRootId = ctx.rootId;
      openPreview(item, gallery);
      state.activeRootId = prevRoot;
      state.previewCurrentItem = { item, rootId: ctx.rootId };
    } else {
      openPreview(item, gallery);
    }
  }

  function openRightItemContextMenu(x, y, item, rows) {
    if (!item || item.isParent) return;
    const rid = state.rightPane.rootId;
    const sel = state.rightPane.selected.has(item.rel_path) ? Array.from(state.rightPane.selected) : [item.rel_path];
    const entries = [
      { header: sel.length > 1 ? `${sel.length} items (Right Pane)` : item.name },
      {
        icon: item.is_dir ? "📂" : "👁",
        label: item.is_dir ? "Open Folder" : "View / Preview (F3)",
        action: () => openNcItem("right", item, rows),
      },
      ...(!item.is_dir ? [{ icon: "↗", label: "Open With App…", action: () => openWithAppDialog(item, rid) }] : []),
      { sep: true },
      { icon: "←", label: `Copy ${sel.length} to Left Pane (F5)`, action: () => promptNcTransfer("right", "left", "copy", sel) },
      { icon: "←", label: `Move ${sel.length} to Left Pane (F6)`, action: () => promptNcTransfer("right", "left", "move", sel) },
      { sep: true },
      ...(sel.length === 1 ? [{ icon: "✎", label: "Rename (Shift+F6)", action: () => promptRename(item.rel_path, item.name, "right") }] : []),
      {
        icon: "🗑",
        label: `Delete ${sel.length} Item(s) (F8)`,
        danger: true,
        action: () => promptDeleteItems(sel, sel.length === 1 ? item.name : "", "right"),
      },
    ];
    renderContextMenu(x, y, entries);
  }

  function renderNcPane(pane) {
    const ctx = getNcPaneContext(pane);
    const container = ctx.container;
    if (!container) return;

    const rows = getNcSortedRows(pane);
    if (rows.length === 0) {
      ctx.setCursor(0);
    } else if (ctx.cursor >= rows.length) {
      ctx.setCursor(rows.length - 1);
    } else if (ctx.cursor < 0) {
      ctx.setCursor(0);
    }

    const arrow = (col) => (state.sortBy === col ? (state.sortDir === "asc" ? " ▲" : " ▼") : "");
    const selectableCount = ctx.items.length;
    const allMarked = selectableCount > 0 && ctx.selected.size === selectableCount;

    container.className = "";
    if (!rows.length) {
      container.innerHTML = `<div class="empty-state">Empty directory — press F7 to create a folder or F5 from the opposite pane to copy files here.</div>`;
      updateNcFooter(pane);
      return;
    }

    const execExts = [".exe", ".msi", ".bat", ".cmd", ".ps1", ".sh", ".py", ".apk"];
    container.innerHTML = `
      <table class="nc-table">
        <thead>
          <tr>
            <th class="nc-col-check"><input type="checkbox" class="nc-check nc-check-all" ${allMarked ? "checked" : ""} title="Mark / Unmark all" /></th>
            <th class="nc-sort-th" data-sort-col="name">Name${arrow("name")}</th>
            <th class="nc-sort-th nc-col-size" data-sort-col="size">Size${arrow("size")}</th>
            <th class="nc-sort-th nc-col-date" data-sort-col="date">Modified${arrow("date")}</th>
            <th class="nc-col-act"></th>
          </tr>
        </thead>
        <tbody>
          ${rows.map((it, idx) => {
            const isParent = Boolean(it.isParent);
            const isMarked = !isParent && ctx.selected.has(it.rel_path);
            const isCur = idx === ctx.cursor;
            const lowExt = String(it.ext || "").toLowerCase();
            const rowClasses = [
              it.is_dir ? "nc-row-dir" : "",
              !it.is_dir && execExts.includes(lowExt) ? "nc-row-exec" : "",
              it.is_archive ? "nc-row-arch" : "",
              isMarked ? "nc-marked" : "",
              isCur ? "nc-cursor" : "",
            ].filter(Boolean).join(" ");
            const sizeCell = isParent ? "&lt;UP-DIR&gt;" : (it.is_dir ? "&lt;DIR&gt;" : formatBytes(it.size));
            const dateCell = isParent ? "" : formatNcDate(it.modified);
            const displayName = isParent ? "[..]" : (it.is_dir ? `[${it.name}]` : it.name);
            const relAttr = ctx.isRight ? `data-rrel="${esc(it.rel_path)}"` : `data-rel="${esc(it.rel_path)}"`;
            return `
              <tr class="${rowClasses}" data-nc-idx="${idx}" ${relAttr} data-is-dir="${it.is_dir ? "true" : "false"}" data-is-parent="${isParent ? "true" : "false"}" draggable="${isParent ? "false" : "true"}">
                <td class="nc-col-check">${isParent ? "" : `<input type="checkbox" class="nc-check" data-nc-mark="${esc(it.rel_path)}" ${isMarked ? "checked" : ""} />`}</td>
                <td title="${esc(it.name)}">
                  <div class="nc-name-wrap">
                    ${isParent ? `<span style="opacity:0.85;">↰</span>` : iconForCategory(it.category, it.is_dir, 14, it.ext)}
                    <span class="nc-name-text">${esc(displayName)}</span>
                  </div>
                </td>
                <td class="nc-col-size">${sizeCell}</td>
                <td class="nc-col-date">${esc(dateCell)}</td>
                <td class="nc-col-act">${isParent ? "" : `<button type="button" class="nc-more-btn" data-nc-more="${esc(it.rel_path)}" title="More actions">⋮</button>`}</td>
              </tr>`;
          }).join("")}
        </tbody>
      </table>`;

    container.querySelectorAll(".nc-sort-th").forEach((th) => {
      th.addEventListener("click", () => {
        setActivePane(pane);
        setSort(th.dataset.sortCol);
      });
    });

    const checkAll = container.querySelector(".nc-check-all");
    if (checkAll) {
      checkAll.addEventListener("change", () => {
        setActivePane(pane);
        if (checkAll.checked) {
          ctx.items.forEach((it) => ctx.selected.add(it.rel_path));
        } else {
          ctx.selected.clear();
        }
        if (!ctx.isRight) updateSelectionBar();
        renderNcPane(pane);
      });
    }

    container.querySelectorAll(".nc-check[data-nc-mark]").forEach((cb) => {
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", () => {
        setActivePane(pane);
        const rel = cb.dataset.ncMark;
        if (cb.checked) ctx.selected.add(rel);
        else ctx.selected.delete(rel);
        const tr = cb.closest("tr");
        if (tr) {
          tr.classList.toggle("nc-marked", cb.checked);
          tr.classList.toggle("selected", cb.checked);
        }
        if (!ctx.isRight) updateSelectionBar();
        updateNcFooter(pane);
      });
    });

    container.querySelectorAll("tbody tr[data-nc-idx]").forEach((tr) => {
      const idx = Number(tr.dataset.ncIdx);
      const item = rows[idx];

      tr.addEventListener("click", (e) => {
        if (e.target.closest("button, a, input")) return;
        setActivePane(pane);
        const prevIdx = ctx.cursor;
        ctx.setCursor(idx);
        const isTouchDevice = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
        if (isTouchDevice && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
          openNcItem(pane, item, rows);
          return;
        }
        if (!item.isParent && (e.ctrlKey || e.metaKey)) {
          e.preventDefault();
          if (ctx.selected.has(item.rel_path)) ctx.selected.delete(item.rel_path);
          else ctx.selected.add(item.rel_path);
          tr.classList.toggle("nc-marked", ctx.selected.has(item.rel_path));
          const cb = tr.querySelector(".nc-check");
          if (cb) cb.checked = ctx.selected.has(item.rel_path);
          if (!ctx.isRight) updateSelectionBar();
        } else if (!item.isParent && e.shiftKey) {
          e.preventDefault();
          const [lo, hi] = prevIdx < idx ? [prevIdx, idx] : [idx, prevIdx];
          for (let i = lo; i <= hi; i++) {
            const r = rows[i];
            if (r && !r.isParent) ctx.selected.add(r.rel_path);
          }
          container.querySelectorAll("tbody tr[data-nc-idx]").forEach((rowEl) => {
            const rIdx = Number(rowEl.dataset.ncIdx);
            const rItem = rows[rIdx];
            if (!rItem || rItem.isParent) return;
            const marked = ctx.selected.has(rItem.rel_path);
            rowEl.classList.toggle("nc-marked", marked);
            const cb = rowEl.querySelector(".nc-check");
            if (cb) cb.checked = marked;
          });
          if (!ctx.isRight) updateSelectionBar();
        }
        updateNcCursorDom(pane, false);
      });

      tr.addEventListener("dblclick", (e) => {
        if (e.target.closest("button, a, input")) return;
        setActivePane(pane);
        ctx.setCursor(idx);
        openNcItem(pane, item, rows);
      });

      if (!item.isParent) {
        tr.addEventListener("dragstart", (e) => {
          const moving = ctx.selected.has(item.rel_path) ? Array.from(ctx.selected) : [item.rel_path];
          e.dataTransfer.setData("application/x-homelan-rel", JSON.stringify(moving));
          e.dataTransfer.setData("application/x-homelan-src-pane", pane);
          e.dataTransfer.effectAllowed = "copyMove";
        });
      }

      if (item.is_dir && !item.isParent) {
        tr.addEventListener("dragover", (e) => {
          if (!e.dataTransfer?.types?.includes("application/x-homelan-rel")) return;
          e.preventDefault();
          e.stopPropagation();
          e.dataTransfer.dropEffect = e.ctrlKey ? "copy" : "move";
          tr.classList.add("drag-over-folder");
        });
        tr.addEventListener("dragleave", () => tr.classList.remove("drag-over-folder"));
        tr.addEventListener("drop", async (e) => {
          if (!e.dataTransfer?.types?.includes("application/x-homelan-rel")) return;
          e.preventDefault();
          e.stopPropagation();
          tr.classList.remove("drag-over-folder");
          const srcPane = e.dataTransfer.getData("application/x-homelan-src-pane") || pane;
          const srcRoot = srcPane === "right" ? state.rightPane.rootId : state.activeRootId;
          let srcPaths = [];
          try { srcPaths = JSON.parse(e.dataTransfer.getData("application/x-homelan-rel") || "[]"); } catch { return; }
          srcPaths = srcPaths.filter((p) => p && (srcRoot !== ctx.rootId || p !== item.rel_path));
          if (!srcPaths.length) return;
          const mode = e.ctrlKey ? "copy" : "move";
          try {
            await apiFetch("/files/transfer", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                src_root_id: srcRoot,
                src_rel_paths: srcPaths,
                dst_root_id: ctx.rootId,
                dst_rel_path: item.rel_path,
                mode,
              }),
            });
            if (srcPane === "left") { state.selected.clear(); updateSelectionBar(); }
            else state.rightPane.selected.clear();
            toast(`${mode === "copy" ? "Copied" : "Moved"} ${srcPaths.length} item(s) into ${item.name}`, "success");
            await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
            if (state.twinPane) await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
          } catch (err) {
            toast(`Transfer failed: ${err.message}`, "error");
          }
        });
      }
    });

    container.querySelectorAll("[data-nc-more]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        setActivePane(pane);
        const item = ctx.items.find((x) => x.rel_path === btn.dataset.ncMore);
        if (!item) return;
        const r = btn.getBoundingClientRect();
        if (ctx.isRight) openRightItemContextMenu(r.right, r.bottom + 4, item, rows);
        else openFileContextMenu(r.right, r.bottom + 4, item);
      });
    });

    updateNcFooter(pane);
  }

  async function ensureRightPaneLoaded() {
    const mountedDrives = state.drives.filter((d) => !d.unmounted && d.mounted !== false);
    if (!mountedDrives.length) return;
    if (!state.rightPane.rootId || !mountedDrives.some((d) => d.id === state.rightPane.rootId)) {
      const alt = mountedDrives.find((d) => d.id !== state.activeRootId) || mountedDrives[0];
      state.rightPane.rootId = alt.id;
      state.rightPane.relPath = "";
    }
    populateLeftDriveSelect();
    populateRightDriveSelect();
    await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
  }

  async function loadRightPane(rootId, relPath = "") {
    if (!rootId) return;
    state.rightPane.rootId = rootId;
    state.rightPane.relPath = relPath;
    state.rightPane.selected.clear();
    state.rightPane.cursor = 0;
    populateRightDriveSelect();
    try {
      const params = new URLSearchParams({ root_id: rootId, rel_path: relPath });
      const data = await apiFetch(`/files/list?${params.toString()}`);
      state.rightPane.breadcrumbs = data.breadcrumbs || [];
      state.rightPane.items = data.items || [];
      renderRightBreadcrumbs();
      renderRightPaneFiles();
      if (state.showRightTree) syncPaneTree("right");
    } catch (err) {
      toast(`Right pane error: ${err.message}`, "error");
    }
  }

  function renderRightPaneFiles() {
    renderNcPane("right");
  }

  function getNcTargets(pane) {
    const ctx = getNcPaneContext(pane);
    if (ctx.selected.size > 0) return Array.from(ctx.selected);
    const rows = getNcSortedRows(pane);
    const cur = rows[ctx.cursor];
    if (cur && !cur.isParent) return [cur.rel_path];
    return [];
  }

  function getPaneDisplayPath(pane) {
    const ctx = getNcPaneContext(pane);
    const drv = state.drives.find((d) => d.id === ctx.rootId);
    const rootName = drv ? drv.name : ctx.rootId || "—";
    return ctx.relPath ? `${rootName}\\${ctx.relPath.replace(/\//g, "\\")}` : rootName;
  }

  function promptNcTransfer(fromPane, toPane, mode = "copy", explicitPaths = null) {
    const paths = explicitPaths || getNcTargets(fromPane);
    if (!paths.length) {
      toast(`Focus or mark item(s) in the ${fromPane === "left" ? "Left" : "Right"} Pane first.`, "info");
      return;
    }
    const verb = mode === "move" ? "Move" : "Copy";
    const srcLabel = paths.length === 1 ? paths[0].split("/").pop() : `${paths.length} items`;
    const dstPath = getPaneDisplayPath(toPane);
    openDialog(`${verb} (${mode === "move" ? "F6" : "F5"})`, `
      <form id="formNcTransfer" class="form-stack">
        <div>${verb} <strong>${esc(srcLabel)}</strong></div>
        <div class="muted">From: <code>${esc(getPaneDisplayPath(fromPane))}</code></div>
        <div class="muted">To: <code>${esc(dstPath)}</code></div>
        <div class="card-actions" style="justify-content:flex-end; margin-top:6px;">
          <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
          <button type="submit" id="btnNcTransferConfirm" class="btn btn-primary">${verb} Now</button>
        </div>
      </form>`);
    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
    $("#btnNcTransferConfirm")?.focus();
    $("#formNcTransfer")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      closeModal("dialogModal");
      await transferBetweenPanes(fromPane, toPane, mode, paths);
    });
  }

  async function swapTwinPanes() {
    if (!state.twinPane) return;
    const lRoot = state.activeRootId;
    const lPath = state.currentRelPath;
    const rRoot = state.rightPane.rootId;
    const rPath = state.rightPane.relPath;
    if (!lRoot || !rRoot) return;
    await Promise.all([
      loadDirectory(rRoot, rPath, { pushHistory: false }),
      loadRightPane(lRoot, lPath),
    ]);
    toast("Swapped Left & Right panes", "info");
  }

  async function syncPaneToOpposite(fromPane) {
    if (!state.twinPane) return;
    if (fromPane === "left") {
      await loadRightPane(state.activeRootId, state.currentRelPath);
      toast("Right pane synced to Left pane", "info");
    } else {
      await loadDirectory(state.rightPane.rootId, state.rightPane.relPath, { pushHistory: false });
      toast("Left pane synced to Right pane", "info");
    }
  }

  async function runNcFunctionKey(fnKey, shiftKey = false) {
    if (!state.twinPane) return;
    const pane = state.activePane;
    const otherPane = pane === "left" ? "right" : "left";
    const ctx = getNcPaneContext(pane);
    const rows = getNcSortedRows(pane);
    const cur = rows[ctx.cursor];

    switch (fnKey) {
      case "f3":
        if (!cur) return;
        openNcItem(pane, cur, rows);
        break;
      case "f4":
        if (!cur || cur.isParent || cur.is_dir) {
          toast("Focus a file to edit or open (F4).", "info");
          return;
        }
        if (cur.category === "text") {
          openNcItem(pane, cur, rows);
        } else {
          openWithAppDialog(cur, ctx.rootId);
        }
        break;
      case "f5":
        promptNcTransfer(pane, otherPane, "copy");
        break;
      case "f6":
        if (shiftKey) {
          if (!cur || cur.isParent) {
            toast("Focus a file or folder to rename (Shift+F6).", "info");
            return;
          }
          promptRename(cur.rel_path, cur.name, pane);
        } else {
          promptNcTransfer(pane, otherPane, "move");
        }
        break;
      case "f7":
        openNewFolderDialog(pane);
        break;
      case "f8": {
        const targets = getNcTargets(pane);
        if (!targets.length) {
          toast("Focus or mark item(s) to delete (F8).", "info");
          return;
        }
        const single = targets.length === 1 ? (ctx.items.find((x) => x.rel_path === targets[0])?.name || targets[0]) : "";
        promptDeleteItems(targets, single, pane);
        break;
      }
      case "f9":
        await swapTwinPanes();
        break;
      case "f10":
        await setTwinPane(false);
        break;
    }
  }

  async function transferBetweenPanes(fromPane, toPane, mode = "copy", explicitPaths = null) {
    const srcRoot = fromPane === "left" ? state.activeRootId : state.rightPane.rootId;
    const dstRoot = toPane === "left" ? state.activeRootId : state.rightPane.rootId;
    const dstRel = toPane === "left" ? state.currentRelPath : state.rightPane.relPath;
    const paths = explicitPaths || getNcTargets(fromPane);
    if (!paths.length) {
      toast(`Focus or select item(s) in the ${fromPane === "left" ? "Left" : "Right"} Pane first.`, "info");
      return;
    }
    if (!srcRoot || !dstRoot) return;
    try {
      await apiFetch("/files/transfer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          src_root_id: srcRoot,
          src_rel_paths: paths,
          dst_root_id: dstRoot,
          dst_rel_path: dstRel,
          mode,
        }),
      });
      toast(`${mode === "move" ? "Moved" : "Copied"} ${paths.length} item(s) to ${toPane === "left" ? "Left" : "Right"} Pane`, "success");
      if (fromPane === "left") { state.selected.clear(); updateSelectionBar(); }
      else state.rightPane.selected.clear();
      await loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
      if (state.twinPane) await loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
    } catch (err) {
      toast(`Transfer failed: ${err.message}`, "error");
    }
  }

  async function setTwinPane(enabled) {
    state.twinPane = !!enabled;
    localStorage.setItem("hl_twinPane", state.twinPane ? "1" : "0");
    $("#explorerPanes")?.classList.toggle("is-twin", state.twinPane);
    $("#paneRight")?.classList.toggle("hidden", !state.twinPane);
    $("#ncFnBar")?.classList.toggle("hidden", !state.twinPane);
    $("#btnToggleTwin")?.classList.toggle("active", state.twinPane);
    applyNcStyle();
    updateLeftPaneHeader();
    renderFileList();
    if (state.twinPane) {
      await ensureRightPaneLoaded();
    } else {
      setActivePane("left");
    }
  }

  function closeContextMenu() {
    const menu = $("#contextMenu");
    if (menu) {
      menu.classList.add("hidden");
      menu.innerHTML = "";
    }
  }

  function renderContextMenu(x, y, entries) {
    const menu = $("#contextMenu");
    if (!menu || !entries.length) return;
    closeCrumbDropdown();

    menu.innerHTML = entries
      .map((en, idx) => {
        if (en.header) return `<div class="ctx-header" title="${esc(en.header)}">${esc(en.header)}</div>`;
        if (en.sep) return `<div class="ctx-sep" role="separator"></div>`;
        const cls = `ctx-item${en.danger ? " danger" : ""}`;
        const dis = en.disabled ? " disabled" : "";
        return `
          <button type="button" class="${cls}" data-ctx-idx="${idx}" role="menuitem"${dis}>
            <span class="ctx-item-left"><span class="ctx-icon">${en.icon || ""}</span><span>${esc(en.label)}</span></span>
            ${en.kbd ? `<span class="ctx-kbd">${esc(en.kbd)}</span>` : ""}
          </button>`;
      })
      .join("");

    menu.querySelectorAll("[data-ctx-idx]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const idx = Number(btn.dataset.ctxIdx);
        const fn = entries[idx]?.action;
        closeContextMenu();
        if (typeof fn === "function") fn();
      });
    });

    menu.style.left = "0px";
    menu.style.top = "0px";
    menu.classList.remove("hidden");

    const mw = menu.offsetWidth || 230;
    const mh = menu.offsetHeight || 320;
    const left = Math.max(6, Math.min(x, window.innerWidth - mw - 6));
    const top = Math.max(6, Math.min(y, window.innerHeight - mh - 6));
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
  }

  function extractDriveTarget(drive) {
    if (!drive) return "";
    const p = String(drive.path || "").trim();
    const m = p.match(/^([A-Za-z]:)/);
    return m ? m[1].toUpperCase() : p;
  }

  async function openDiskHealthDialog(drive = null, nodeId = state.activeNodeId) {
    const title = drive ? `Disk Health — ${drive.name}` : "Disk Health & S.M.A.R.T. Status";
    openDialog(title, `<div class="muted">Inspecting physical disks and volume health…</div>`);
    try {
      const data = await apiFetch("/disks/health", {}, nodeId);
      const volumes = data.volumes || [];
      const disks = data.physical_disks || [];
      const target = drive ? extractDriveTarget(drive).toUpperCase() : "";
      const matchedVol = target
        ? volumes.find((v) => String(v.target || "").toUpperCase().replace(/[\\/]+$/, "") === target.replace(/[\\/]+$/, ""))
        : null;

      const healthBadge = (h, st) => {
        const low = `${h || ""} ${st || ""}`.toLowerCase();
        const cls = /fail|unhealthy|repair|error|crit|degrad/.test(low)
          ? "badge badge-usb"
          : "badge badge-online";
        return `<span class="${cls}">${esc(h || "OK")}${st && st !== h ? ` • ${esc(st)}` : ""}</span>`;
      };

      const matchedHtml = matchedVol
        ? `
          <div class="info-box" style="margin-bottom:12px;">
            <div class="panel-header-row" style="margin-bottom:6px;">
              <strong>Selected Volume: ${esc(matchedVol.label ? `${matchedVol.label} (${matchedVol.target})` : matchedVol.target)}</strong>
              ${healthBadge(matchedVol.health, matchedVol.status)}
            </div>
            <div class="muted">
              Filesystem: <strong>${esc(matchedVol.fstype || "—")}</strong> •
              Type: <strong>${esc(matchedVol.drive_type || "—")}</strong> •
              Free: <strong>${formatBytes(matchedVol.free_bytes)}</strong> / ${formatBytes(matchedVol.total_bytes)}
            </div>
          </div>`
        : "";

      const volRows = volumes.length
        ? volumes
            .map((v) => `
              <tr>
                <td><strong>${esc(v.target)}</strong> ${v.label ? `<span class="muted">(${esc(v.label)})</span>` : ""}</td>
                <td>${esc(v.fstype || "—")}</td>
                <td>${healthBadge(v.health, v.status)}</td>
                <td>${formatBytes(v.free_bytes)} / ${formatBytes(v.total_bytes)}</td>
              </tr>`)
            .join("")
        : `<tr><td colspan="4" class="muted">No volumes reported.</td></tr>`;

      const diskRows = disks.length
        ? disks
            .map((d) => `
              <tr>
                <td><strong>${esc(d.name || "Disk")}</strong></td>
                <td>${esc(d.media_type || "—")} ${d.bus_type ? `(${esc(d.bus_type)})` : ""}</td>
                <td>${healthBadge(d.health, d.status)}</td>
                <td>${formatBytes(d.size_bytes)}</td>
              </tr>`)
            .join("")
        : `<tr><td colspan="4" class="muted">No physical disk telemetry reported.</td></tr>`;

      const canScan = drive && (drive.kind === "fixed" || drive.kind === "removable") && extractDriveTarget(drive);

      $("#dialogBody").innerHTML = `
        <div class="form-stack">
          ${matchedHtml}
          <h4 style="margin:2px 0 4px; font-size:0.86rem;">Physical Drives (S.M.A.R.T. / OS Health)</h4>
          <table class="prop-table">
            <tr><th>Model</th><th>Type</th><th>Health</th><th>Size</th></tr>
            ${diskRows}
          </table>
          <h4 style="margin:10px 0 4px; font-size:0.86rem;">Mounted Volumes</h4>
          <table class="prop-table">
            <tr><th>Volume</th><th>FS</th><th>Status</th><th>Free / Total</th></tr>
            ${volRows}
          </table>
          <div class="card-actions" style="justify-content:flex-end; margin-top:10px;">
            ${canScan ? `<button type="button" class="btn btn-ghost" id="btnHealthRunScan">🩺 Run ScanDisk on ${esc(extractDriveTarget(drive))}</button>` : ""}
            <button type="button" class="btn btn-primary" data-close="dialogModal">Close</button>
          </div>
        </div>`;

      $("#btnHealthRunScan")?.addEventListener("click", () => openScanDiskDialog(drive));
      $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
    } catch (err) {
      $("#dialogBody").innerHTML = `<div class="muted">Could not read disk health: ${esc(err.message)}</div>`;
    }
  }

  function openScanDiskDialog(drive) {
    const target = extractDriveTarget(drive);
    if (!target) {
      toast("ScanDisk is only supported on local or removable drives.", "info");
      return;
    }
    const savedPin = sessionStorage.getItem("hl_pin") || "";
    openDialog(`ScanDisk / Check Drive — ${drive.name}`, `
      <form id="formScanDisk" class="form-stack">
        <div class="info-box">
          Non-destructive filesystem check on <strong>${esc(drive.name)}</strong> (<code>${esc(target)}</code>). Your files remain untouched.
        </div>
        <label>Scan Mode
          <select id="scanDiskMode">
            <option value="scan">Read-Only Verify (chkdsk ${esc(target)}) — Works on NTFS, FAT32 &amp; exFAT</option>
            <option value="online">Online NTFS Scan (chkdsk ${esc(target)} /scan)</option>
          </select>
        </label>
        <label>Security PIN (default: 1234)
          <input id="scanDiskPin" type="password" inputmode="numeric" value="${esc(savedPin)}" placeholder="Enter PIN" required />
        </label>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
          <button type="submit" id="btnRunScanDiskSubmit" class="btn btn-primary">🩺 Start Scan</button>
        </div>
        <div id="scanDiskOutWrap" class="form-stack hidden">
          <div class="panel-header-row">
            <strong id="scanDiskSummary">Result</strong>
            <span id="scanDiskBadge" class="badge"></span>
          </div>
          <pre id="scanDiskOutput" class="terminal-output"></pre>
        </div>
      </form>`);

    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
    $("#formScanDisk").addEventListener("submit", async (e) => {
      e.preventDefault();
      const pin = ($("#scanDiskPin").value || "").trim();
      const mode = $("#scanDiskMode").value;
      const btn = $("#btnRunScanDiskSubmit");
      btn.disabled = true;
      btn.textContent = "Scanning…";
      try {
        const res = await apiFetch("/disks/scandisk", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target, mode, pin }),
        });
        sessionStorage.setItem("hl_pin", pin);
        const wrap = $("#scanDiskOutWrap");
        wrap.classList.remove("hidden");
        $("#scanDiskSummary").textContent = res.summary || "Scan complete";
        const badge = $("#scanDiskBadge");
        badge.textContent = res.healthy ? "Healthy" : `Exit ${res.exit_code}`;
        badge.className = `badge ${res.healthy ? "badge-online" : "badge-usb"}`;
        $("#scanDiskOutput").textContent = res.output || "(no output)";
        toast(res.summary || `ScanDisk finished on ${target}`, res.healthy ? "success" : "info");
      } catch (err) {
        toast(`ScanDisk failed: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "🩺 Start Scan";
      }
    });
  }

  function openDrivePropertiesDialog(drive) {
    if (!drive) return;
    const isLocalDisk = drive.kind === "fixed" || drive.kind === "removable";
    const activeDev = state.devices.find((d) => d.id === state.activeNodeId);
    const machineName = activeDev ? activeDev.name : (state.localInfo?.node?.node_name || "This PC");
    const capRows = drive.total
      ? `
        <tr><th>Total Capacity</th><td>${formatBytes(drive.total)} (${Number(drive.total).toLocaleString()} bytes)</td></tr>
        <tr><th>Used Space</th><td>${formatBytes(drive.used)} (${Number(drive.percent || 0).toFixed(1)}%)</td></tr>
        <tr><th>Free Space</th><td>${formatBytes(drive.free)}</td></tr>`
      : `<tr><th>Capacity</th><td>${drive.is_cloud_virtual ? "Virtual Cloud Drive" : "Not reported"}</td></tr>`;

    openDialog(`Drive Properties — ${drive.name}`, `
      <table class="prop-table">
        <tr><th>Name</th><td>${esc(drive.name)}</td></tr>
        <tr><th>Machine</th><td>${esc(machineName)}</td></tr>
        <tr><th>Drive Type</th><td>${esc((drive.kind || "fixed").toUpperCase())}</td></tr>
        <tr><th>Filesystem</th><td>${esc(drive.fstype || "Unknown")}</td></tr>
        <tr><th>Mount Path</th><td><code>${esc(drive.path || "—")}</code></td></tr>
        <tr><th>Device</th><td><code>${esc(drive.device || "—")}</code></td></tr>
        ${capRows}
      </table>
      <div class="card-actions" style="justify-content:flex-end; margin-top:14px;">
        <button type="button" class="btn btn-ghost" id="btnDrivePropCopy">Copy Path</button>
        ${isLocalDisk ? `<button type="button" class="btn btn-ghost" id="btnDrivePropHealth">Disk Health</button>` : ""}
        ${isLocalDisk ? `<button type="button" class="btn btn-ghost" id="btnDrivePropScan">ScanDisk</button>` : ""}
        <button type="button" class="btn btn-primary" data-close="dialogModal">Close</button>
      </div>`);

    $("#btnDrivePropCopy")?.addEventListener("click", () => copyToClipboardText(drive.path || "", "Copied drive path"));
    $("#btnDrivePropHealth")?.addEventListener("click", () => openDiskHealthDialog(drive));
    $("#btnDrivePropScan")?.addEventListener("click", () => openScanDiskDialog(drive));
    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
  }

  function openMachinePropertiesDialog(dev) {
    if (!dev) return;
    openDialog(`Machine Properties — ${dev.name}`, `
      <table class="prop-table">
        <tr><th>Hostname</th><td>${esc(dev.name)}${dev.is_self ? " (This PC)" : ""}</td></tr>
        <tr><th>Status</th><td>${dev.online ? '<span class="badge badge-online">Online</span>' : '<span class="badge badge-offline">Offline</span>'}</td></tr>
        <tr><th>OS</th><td>${esc(dev.os || "Unknown")}</td></tr>
        <tr><th>LAN IP</th><td><code>${esc(dev.ip || "—")}</code></td></tr>
        <tr><th>MAC Address</th><td><code>${esc(dev.mac || "—")}</code></td></tr>
        <tr><th>HomeLAN Suite</th><td>${dev.is_homelan ? `Active (port ${esc(dev.port || 8095)})` : "Not detected"}</td></tr>
      </table>
      <div class="card-actions" style="justify-content:flex-end; margin-top:14px;">
        ${dev.ip ? `<button type="button" class="btn btn-ghost" id="btnNodePropCopyIp">Copy IP</button>` : ""}
        ${dev.mac ? `<button type="button" class="btn btn-ghost" id="btnNodePropCopyMac">Copy MAC</button>` : ""}
        ${dev.online && dev.is_homelan ? `<button type="button" class="btn btn-ghost" id="btnNodePropHealth">Disk Health</button>` : ""}
        <button type="button" class="btn btn-primary" data-close="dialogModal">Close</button>
      </div>`);

    $("#btnNodePropCopyIp")?.addEventListener("click", () => copyToClipboardText(dev.ip, "Copied IP address"));
    $("#btnNodePropCopyMac")?.addEventListener("click", () => copyToClipboardText(dev.mac, "Copied MAC address"));
    $("#btnNodePropHealth")?.addEventListener("click", () => openDiskHealthDialog(null, dev.id));
    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
  }

  async function mountRemovableDriveAction(drive, driveLetter = "") {
    if (!drive || drive.kind !== "removable") return;
    const target = drive.volume_guid || drive.path || drive.device;
    try {
      toast(`Mounting ${drive.name}…`, "info");
      const res = await apiFetch("/drives/removable/mount", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target, drive_letter: driveLetter }),
      });
      toast(res.message || "Removable drive mounted!", "success");
      await loadDrives(true);
      const mounted = state.drives.find(
        (d) => d.kind === "removable" && !d.unmounted && res.target && String(d.path || "").toUpperCase().startsWith(String(res.target).toUpperCase().slice(0, 2))
      );
      if (mounted) {
        setMobileSidebar(false);
        switchView("files");
        await loadDirectory(mounted.id, "");
      }
    } catch (err) {
      toast(`Mount failed: ${err.message}`, "error");
    }
  }

  function openMountRemovableWithLetterDialog(drive) {
    if (!drive || drive.kind !== "removable") return;
    openDialog(`Mount Removable Drive — ${drive.name}`, `
      <form id="formMountRemovable" class="form-stack">
        <div class="muted">Volume: <code>${esc(drive.volume_guid || drive.path)}</code></div>
        <label>Preferred Drive Letter (optional, D–Z; blank = auto)
          <input id="remMountLetter" type="text" maxlength="2" placeholder="e.g., I or U (blank for auto)" />
        </label>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" class="btn btn-ghost" data-close="dialogModal">Cancel</button>
          <button type="submit" class="btn btn-primary">🔌 Mount Drive</button>
        </div>
      </form>`);
    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => closeModal("dialogModal"));
    $("#remMountLetter")?.focus();
    $("#formMountRemovable").addEventListener("submit", async (e) => {
      e.preventDefault();
      const letter = ($("#remMountLetter").value || "").trim();
      closeModal("dialogModal");
      await mountRemovableDriveAction(drive, letter);
    });
  }

  async function unmountRemovableDriveAction(drive, eject = false) {
    if (!drive || drive.kind !== "removable") return;
    const target = extractDriveTarget(drive) || drive.path;
    try {
      toast(eject ? `Safely ejecting ${drive.name}…` : `Unmounting ${drive.name}…`, "info");
      const res = await apiFetch("/drives/removable/unmount", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target, eject }),
      });
      toast(res.message || (eject ? `Ejected ${drive.name}` : `Unmounted ${drive.name}`), "success");
      if (state.activeRootId === drive.id) {
        state.activeRootId = "";
        state.currentRelPath = "";
      }
      await loadDrives(true);
    } catch (err) {
      toast(`${eject ? "Eject" : "Unmount"} failed: ${err.message}`, "error");
    }
  }

  function openDriveContextMenu(x, y, drive) {
    if (!drive) return;
    const isRemovable = drive.kind === "removable";
    const isUnmounted = Boolean(drive.unmounted || drive.mounted === false);
    const isLocalDisk = (drive.kind === "fixed" || isRemovable) && !isUnmounted;
    const hasClip = Boolean(state.clipboard && state.clipboard.items.length);
    const clipCount = state.clipboard?.items?.length || 0;
    const clipVerb = state.clipboard?.mode === "move" ? "Move" : "Paste";

    const entries = [
      { header: `${drive.name} (${isUnmounted ? "Unmounted" : (drive.fstype || drive.kind)})` },
    ];

    if (isRemovable && isUnmounted) {
      entries.push({
        icon: "🔌",
        label: "Mount Removable Drive",
        action: () => mountRemovableDriveAction(drive, ""),
      });
      entries.push({
        icon: "🔤",
        label: "Mount with Drive Letter…",
        action: () => openMountRemovableWithLetterDialog(drive),
      });
      entries.push({ sep: true });
      entries.push({
        icon: "↻",
        label: "Refresh Drives List",
        action: () => loadDrives(true),
      });
      entries.push({
        icon: "📄",
        label: "Copy Volume Path",
        action: () => copyToClipboardText(drive.volume_guid || drive.path || "", "Copied volume path"),
      });
      entries.push({
        icon: "ℹ",
        label: "Drive Properties",
        action: () => openDrivePropertiesDialog(drive),
      });
      renderContextMenu(x, y, entries);
      return;
    }

    entries.push(
      {
        icon: "📂",
        label: "Open Drive in File Manager",
        action: async () => {
          setMobileSidebar(false);
          switchView("files");
          await loadDirectory(drive.id, "");
        },
      },
      {
        icon: "🎬",
        label: "Scan Media on This Drive",
        action: async () => {
          setMobileSidebar(false);
          state.activeRootId = drive.id;
          state.currentRelPath = "";
          renderSidebarDrives();
          switchView("media");
        },
      }
    );

    if (hasClip) {
      entries.push({
        icon: "📋",
        label: `${clipVerb} ${clipCount} Clipboard Item(s) Here`,
        action: () => pasteClipboard("", drive.id),
      });
    }

    if (isRemovable) {
      entries.push({ sep: true });
      entries.push({
        icon: "⏏",
        label: "Unmount Removable Drive",
        action: () => unmountRemovableDriveAction(drive, false),
      });
      entries.push({
        icon: "⏏",
        label: "Safely Eject USB",
        danger: true,
        action: () => unmountRemovableDriveAction(drive, true),
      });
    }

    if (isLocalDisk) {
      entries.push({ sep: true });
      entries.push({
        icon: "💚",
        label: "Disk Health & S.M.A.R.T. Status…",
        action: () => openDiskHealthDialog(drive),
      });
      entries.push({
        icon: "🩺",
        label: "Run ScanDisk / Check Drive…",
        action: () => openScanDiskDialog(drive),
      });
    }

    if (isLocalDisk || drive.kind === "pinned" || drive.kind === "network") {
      entries.push({
        icon: ">_",
        label: "Open Terminal at Drive Root",
        action: async () => {
          setMobileSidebar(false);
          state.activeRootId = drive.id;
          state.currentRelPath = "";
          renderSidebarDrives();
          openFolderTerminalDialog();
        },
      });
    }

    entries.push({ sep: true });
    if (drive.kind === "network") {
      entries.push({
        icon: "🔌",
        label: "Disconnect / Unmount Network Drive",
        danger: true,
        action: async () => {
          try {
            const res = await apiFetch("/drives/unmount", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ target: drive.path }),
            });
            toast(res.message || `Disconnected ${drive.name}`, "success");
            await loadDrives(true);
          } catch (err) {
            toast(`Unmount failed: ${err.message}`, "error");
          }
        },
      });
    } else if (drive.pinned || drive.kind === "pinned") {
      entries.push({
        icon: "📌",
        label: "Unpin Folder from Pool",
        danger: true,
        action: async () => {
          try {
            await apiFetch(`/shares/pin/${encodeURIComponent(drive.id)}`, { method: "DELETE" });
            toast(`Unpinned ${drive.name}`, "success");
            await loadDrives(true);
          } catch (err) {
            toast(`Unpin failed: ${err.message}`, "error");
          }
        },
      });
    } else if (drive.android || drive.kind === "android") {
      entries.push({
        icon: "📱",
        label: "Unpair Android Phone",
        danger: true,
        action: async () => {
          try {
            await apiFetch(`/android/${encodeURIComponent(drive.id)}`, { method: "DELETE" });
            toast(`Unpaired ${drive.name}`, "success");
            await loadDrives(true);
          } catch (err) {
            toast(`Unpair failed: ${err.message}`, "error");
          }
        },
      });
    } else if (drive.cloud || drive.kind === "cloud") {
      entries.push({
        icon: "☁",
        label: "Unmount Cloud Drive",
        danger: true,
        action: async () => {
          try {
            await apiFetch(`/cloud/${encodeURIComponent(drive.id)}`, { method: "DELETE" });
            toast(`Unmounted ${drive.name}`, "success");
            await loadDrives(true);
          } catch (err) {
            toast(`Unmount failed: ${err.message}`, "error");
          }
        },
      });
    }

    entries.push({
      icon: "↻",
      label: "Refresh Drives List",
      action: () => loadDrives(true),
    });
    entries.push({ sep: true });
    entries.push({
      icon: "📄",
      label: "Copy Drive Path",
      action: () => copyToClipboardText(drive.path || "", "Copied drive path"),
    });
    entries.push({
      icon: "ℹ",
      label: "Drive Properties",
      action: () => openDrivePropertiesDialog(drive),
    });

    renderContextMenu(x, y, entries);
  }

  function openNodeContextMenu(x, y, dev) {
    if (!dev) return;
    const canBrowse = Boolean(dev.online && dev.is_homelan);
    const entries = [
      { header: `${dev.name}${dev.is_self ? " (This PC)" : ""}` },
    ];

    if (canBrowse) {
      entries.push({
        icon: "📂",
        label: "Browse Machine Drives",
        action: async () => {
          state.activeNodeId = dev.id;
          renderSidebarNodes();
          await loadDrives(false);
          setMobileSidebar(false);
        },
      });
      entries.push({
        icon: "💚",
        label: "Disk Health & S.M.A.R.T.…",
        action: () => openDiskHealthDialog(null, dev.id),
      });
    } else if (dev.mac) {
      entries.push({
        icon: "⚡",
        label: `Wake ${dev.name} (WOL)`,
        action: () => triggerWol(dev.mac, dev.ip),
      });
    }

    if (canBrowse) {
      entries.push({ sep: true });
      entries.push({ icon: "🌙", label: "Sleep / Suspend…", action: () => promptPowerAction(dev.id, dev.name, "sleep") });
      entries.push({ icon: "🔄", label: "Restart PC…", action: () => promptPowerAction(dev.id, dev.name, "restart") });
      entries.push({ icon: "⏻", label: "Shutdown PC…", danger: true, action: () => promptPowerAction(dev.id, dev.name, "shutdown") });
    }

    entries.push({ sep: true });
    if (dev.ip) {
      entries.push({ icon: "📄", label: `Copy IP (${dev.ip})`, action: () => copyToClipboardText(dev.ip, "Copied IP address") });
    }
    if (dev.mac) {
      entries.push({ icon: "📄", label: "Copy MAC Address", action: () => copyToClipboardText(dev.mac, "Copied MAC address") });
    }
    entries.push({ icon: "ℹ", label: "Machine Properties", action: () => openMachinePropertiesDialog(dev) });

    renderContextMenu(x, y, entries);
  }

  function openSidebarBgContextMenu(x, y) {
    const entries = [
      { header: "Storage Pool & LAN" },
      { icon: "↻", label: "Refresh Drives", action: () => loadDrives(true) },
      { icon: "↻", label: "Refresh LAN Machines", action: () => loadDevices() },
      { sep: true },
      { icon: "💚", label: "All Disks Health & S.M.A.R.T.…", action: () => openDiskHealthDialog(null) },
      { icon: "💾", label: "Open Drives & Mounter", action: () => switchView("drives") },
      { icon: "📱", label: "Pair Android Phone…", action: () => { setMobileSidebar(false); openAndroidPairingModal(); } },
      { icon: "☁", label: "Mount Cloud Drive…", action: () => switchView("cloud") },
    ];
    renderContextMenu(x, y, entries);
  }

  function openFileContextMenu(x, y, item = null) {
    if (!state.activeRootId) return;

    let entries = [];
    const hasClip = Boolean(state.clipboard && state.clipboard.items.length);
    const clipCount = state.clipboard?.items?.length || 0;
    const clipVerb = state.clipboard?.mode === "move" ? "Move" : "Paste";

    if (item) {
      if (!state.selected.has(item.rel_path)) {
        state.selected.clear();
        state.selected.add(item.rel_path);
        state.lastSelectedRel = item.rel_path;
        updateSelectionBar();
        syncSelectionClasses();
      }
      const selList = Array.from(state.selected);
      const multi = selList.length > 1;
      const isPy = !item.is_dir && /\.py$/i.test(item.name);

      entries.push({ header: multi ? `${selList.length} items selected` : item.name });

      if (!multi) {
        entries.push({
          icon: item.is_dir ? "📂" : "👁",
          label: item.is_dir ? "Open Folder" : (item.category === "text" ? "Open / Edit" : "Open / Preview"),
          kbd: "Enter",
          action: () => {
            if (item.is_dir) loadDirectory(state.activeRootId, item.rel_path);
            else openPreview(item, sortedItems().filter((f) => !f.is_dir));
          },
        });
        if (!item.is_dir) {
          entries.push({
            icon: "↗",
            label: "Open With Installed App…",
            action: () => openWithAppDialog(item, state.activeRootId),
          });
          entries.push({
            icon: "🌐",
            label: "Open in New Browser Tab",
            action: () => window.open(directStreamUrl(state.activeRootId, item.rel_path, false), "_blank", "noopener"),
          });
        }
        if (isPy) {
          entries.push({
            icon: "▶",
            label: "Run Python Script",
            action: () => openRunPythonDialog({ root_id: state.activeRootId, rel_path: item.rel_path, name: item.name }),
          });
        }
      }

      entries.push({
        icon: "⬇",
        label: multi ? `Download ${selList.length} Items (.zip)` : (item.is_dir ? "Download Folder (.zip)" : "Download"),
        action: () => downloadItems(selList),
      });

      entries.push({ sep: true });
      entries.push({
        icon: "✂",
        label: multi ? `Cut (${selList.length})` : "Cut",
        kbd: "Ctrl+X",
        action: () => copyItemsToClip(selList, "move"),
      });
      entries.push({
        icon: "📋",
        label: multi ? `Copy (${selList.length})` : "Copy",
        kbd: "Ctrl+C",
        action: () => copyItemsToClip(selList, "copy"),
      });
      if (!multi && item.is_dir && hasClip) {
        entries.push({
          icon: "📌",
          label: `${clipVerb} ${clipCount} Item(s) Into Folder`,
          action: () => pasteClipboard(item.rel_path),
        });
      }
      entries.push({
        icon: "⧉",
        label: multi ? `Duplicate (${selList.length})` : "Duplicate Here",
        action: () => duplicateItems(selList),
      });

      entries.push({ sep: true });
      entries.push({
        icon: "🗜",
        label: "Compress to Zip / 7z…",
        action: () => openCompressDialog(),
      });
      if (!multi && item.is_archive) {
        entries.push({
          icon: "📦",
          label: "Extract Archive…",
          action: () => openExtractDialog(item.rel_path),
        });
      }
      if (!multi && item.is_dir) {
        entries.push({
          icon: "📌",
          label: "Pin Folder to Storage Pool",
          action: () => pinFolderToPool(item),
        });
      }
      if (!multi && !item.is_dir) {
        entries.push({
          icon: "🖨",
          label: "Print File…",
          action: () => openPrintFileDialog(item),
        });
      }

      entries.push({ sep: true });
      if (!multi) {
        entries.push({
          icon: "✎",
          label: "Rename",
          kbd: "F2",
          action: () => promptRename(item.rel_path, item.name),
        });
      }
      entries.push({
        icon: "🗑",
        label: multi ? `Delete ${selList.length} Items` : "Delete",
        kbd: "Del",
        danger: true,
        action: () => promptDeleteItems(selList, multi ? "" : item.name),
      });

      if (!multi) {
        entries.push({ sep: true });
        entries.push({
          icon: "📄",
          label: "Copy Full Path",
          action: () => copyToClipboardText(buildItemFullPath(item.rel_path), "Copied full path"),
        });
        if (!item.is_dir) {
          entries.push({
            icon: "🔗",
            label: "Copy LAN Stream URL",
            action: () => {
              const absUrl = new URL(directStreamUrl(state.activeRootId, item.rel_path, false), window.location.origin).href;
              copyToClipboardText(absUrl, "Copied stream URL (for VLC / Kodi)");
            },
          });
        }
        entries.push({
          icon: "ℹ",
          label: "Properties",
          action: () => openPropertiesDialog(item),
        });
      }
    } else {
      const folderName = state.breadcrumbs[state.breadcrumbs.length - 1]?.name
        || state.drives.find((d) => d.id === state.activeRootId)?.name
        || "Current Folder";
      entries = [
        { header: folderName },
        { icon: "↻", label: "Refresh Folder", kbd: "F5", action: () => loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false }) },
        { icon: "📋", label: hasClip ? `${clipVerb} (${clipCount} item${clipCount === 1 ? "" : "s"})` : "Paste", kbd: "Ctrl+V", disabled: !hasClip, action: () => pasteClipboard() },
        { sep: true },
        { icon: "📁", label: "New Folder…", kbd: "Ctrl+Shift+N", action: () => openNewFolderDialog() },
        { icon: "📝", label: "New Text File…", action: () => openNewTextFileDialog() },
        { icon: "⬆", label: "Upload Files…", action: () => $("#fileUploadInput")?.click() },
        { icon: "📤", label: "Upload Folder…", action: () => $("#folderUploadInput")?.click() },
        { sep: true },
        {
          icon: "⊞",
          label: `Grid View${state.viewMode === "grid" ? " ✓" : ""}`,
          action: () => $("#btnViewGrid")?.click(),
        },
        {
          icon: "🖼",
          label: `Thumbnail View${state.viewMode === "thumbs" ? " ✓" : ""}`,
          action: () => $("#btnViewThumbs")?.click(),
        },
        {
          icon: "☰",
          label: `List View${state.viewMode === "list" ? " ✓" : ""}`,
          action: () => $("#btnViewList")?.click(),
        },
        {
          icon: "🌳",
          label: `${state.showTree ? "Hide" : "Show"} Folder Tree`,
          action: () => setTreeVisible(!state.showTree),
        },
        {
          icon: "◫",
          label: `${state.twinPane ? "Disable" : "Enable"} Twin Pane View`,
          action: () => setTwinPane(!state.twinPane),
        },
        { sep: true },
        { icon: "↕", label: `Sort by Name${state.sortBy === "name" ? " ✓" : ""}`, action: () => setSort("name") },
        { icon: "↕", label: `Sort by Size${state.sortBy === "size" ? " ✓" : ""}`, action: () => setSort("size") },
        { icon: "↕", label: `Sort by Modified${state.sortBy === "date" ? " ✓" : ""}`, action: () => setSort("date") },
        {
          icon: "☑",
          label: "Select All",
          kbd: "Ctrl+A",
          action: () => {
            state.items.forEach((it) => state.selected.add(it.rel_path));
            updateSelectionBar();
            syncSelectionClasses();
          },
        },
        { sep: true },
        { icon: ">_", label: "Open Terminal Here", action: () => openFolderTerminalDialog() },
        { icon: "📌", label: "Pin Current Folder", action: () => pinFolderToPool(null) },
        { icon: "📄", label: "Copy Folder Path", action: () => copyToClipboardText(state.currentFullPath || buildItemFullPath(state.currentRelPath), "Copied folder path") },
        { icon: "ℹ", label: "Folder Properties", action: () => openPropertiesDialog(null) },
      ];
    }

    renderContextMenu(x, y, entries);
  }

  async function pasteClipboard(targetRelPath = state.currentRelPath, targetRootId = state.activeRootId) {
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
            dst_root_id: targetRootId,
            dst_rel_path: targetRelPath,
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
              dst_root_id: targetRootId,
              dst_rel_path: targetRelPath,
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

  // ==================== Media Hub, Music Playlists, DLNA Server & Consolidator ====================
  const MEDIA_MODE_ROOTS = {
    videos: "videos:all",
    folders: "lib",
    albums: "music:albums",
    artists: "music:artists",
    genres: "music:genres",
    all: "music:all",
  };

  function setMediaMode(mode) {
    state.mediaMode = mode;
    $$(".media-mode").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    const isPlayer = mode === "player";
    const isDrive = mode === "drive";
    const isCons = mode === "consolidate";
    const isDlnaBrowse = !isPlayer && !isDrive && !isCons;

    $("#mediaLibraryControls")?.classList.toggle("hidden", !isDlnaBrowse);
    $("#mediaDriveScanControls")?.classList.toggle("hidden", !isDrive);
    $("#mediaConsolidatorPanel")?.classList.toggle("hidden", !isCons);
    $("#mediaBreadcrumbs")?.classList.toggle("hidden", !isDlnaBrowse);
    $("#mediaAlbumsToolbar")?.classList.toggle("hidden", !isPlayer);
    if (!isPlayer) $("#mediaAlbumDetail")?.classList.add("hidden");
    $("#mediaGrid")?.classList.toggle("hidden", isCons);

    if (isPlayer) {
      state.mediaFilter = "albums";
      loadMusicPlayerHub(false);
    } else if (isCons) {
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
        `(or run <code>scripts\\install-autostart-windows.bat</code> as Admin). Device XML: ` +
        `<a href="${esc(urls.device_xml || "/upnp/device.xml")}" target="_blank" rel="noopener">${esc(urls.device_xml || "/upnp/device.xml")}</a>`;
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
        $("#mediaAlbumsToolbar")?.classList.add("hidden");
        $("#mediaAlbumDetail")?.classList.add("hidden");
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
    grid.classList.remove("albums-grid");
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

  function openCoverArtModal({
    title = "",
    artist = "",
    containerId = "",
    artUrl = "",
    folder = "",
    onOpenAlbum = null,
    onUpdated = null,
  } = {}) {
    let pendingFile = null;
    let pendingPreviewUrl = "";

    const renderPreviewHtml = (url) =>
      url
        ? `<img src="${esc(url)}" alt="${esc(title)}" />`
        : `<div class="cover-drop-hint"><div style="font-size:2.1rem;margin-bottom:4px;">💿</div>Drop image or click to browse</div>`;

    const bodyHtml = `
      <div class="form-stack">
        <div class="cover-editor-grid">
          <div id="coverDropBox" class="cover-editor-preview" title="Click or drag &amp; drop an image here (or press Ctrl+V to paste)">
            ${renderPreviewHtml(artUrl)}
          </div>
          <div class="cover-editor-section">
            <div>
              <strong style="font-size:0.98rem;">${esc(title || "Album Cover")}</strong>
              ${artist ? `<div class="muted" style="font-size:0.8rem;">${esc(artist)}</div>` : ""}
            </div>
            <input id="coverFileInput" type="file" accept="image/jpeg,image/png,image/webp,image/gif" hidden />
            <div class="cover-editor-actions">
              <button type="button" id="btnCoverChooseFile" class="btn btn-ghost btn-sm">📁 Choose Image…</button>
              <button type="button" id="btnCoverSaveFile" class="btn btn-primary btn-sm" disabled>💾 Save Imported Cover</button>
            </div>
            <div id="coverFileStatus" class="muted" style="font-size:0.76rem;">Tip: Click the preview box, drag &amp; drop an image file, or press <strong>Ctrl+V</strong> to paste a copied image.</div>

            <form id="formCoverUrl" class="form-stack" style="gap:6px; margin-top:4px;">
              <label style="font-size:0.78rem;">Or paste an Image URL
                <div style="display:flex; gap:6px; margin-top:3px;">
                  <input id="coverUrlInput" type="url" placeholder="https://example.com/album-cover.jpg" style="flex:1; min-width:0;" />
                  <button type="submit" id="btnCoverSaveUrl" class="btn btn-primary btn-sm">⬇ Save URL</button>
                </div>
              </label>
            </form>
          </div>
        </div>

        <div class="cover-editor-actions" style="justify-content:space-between; border-top:1px solid var(--border); padding-top:10px; margin-top:4px;">
          <div style="display:flex; gap:6px; flex-wrap:wrap;">
            ${title ? `<button type="button" id="btnCoverAutoFetch" class="btn btn-ghost btn-sm">🔍 Auto-Find Online</button>` : ""}
            <button type="button" id="btnCoverClear" class="btn btn-danger btn-sm">🗑 Clear Cover</button>
          </div>
          <div style="display:flex; gap:6px; flex-wrap:wrap;">
            ${onOpenAlbum ? `<button type="button" id="btnCoverOpenAlbum" class="btn btn-accent btn-sm">📂 Open Album</button>` : ""}
            <button type="button" class="btn btn-ghost btn-sm" data-close="dialogModal">Close</button>
          </div>
        </div>
      </div>`;

    openDialog(`Album Cover Art — ${title || "Import & Save"}`, bodyHtml);

    const dropBox = $("#coverDropBox");
    const fileInput = $("#coverFileInput");
    const saveFileBtn = $("#btnCoverSaveFile");
    const fileStatus = $("#coverFileStatus");

    const setSelectedFile = (file) => {
      if (!file || !file.type.startsWith("image/")) {
        toast("Please choose a JPG, PNG, WebP, or GIF image file.", "error");
        return;
      }
      pendingFile = file;
      if (pendingPreviewUrl) URL.revokeObjectURL(pendingPreviewUrl);
      pendingPreviewUrl = URL.createObjectURL(file);
      if (dropBox) dropBox.innerHTML = renderPreviewHtml(pendingPreviewUrl);
      if (saveFileBtn) saveFileBtn.disabled = false;
      if (fileStatus) {
        fileStatus.textContent = `Ready to save: ${file.name || "pasted image"} (${formatBytes(file.size)})`;
      }
    };

    const cleanupPaste = () => {
      document.removeEventListener("paste", onPasteImage);
      if (pendingPreviewUrl) {
        URL.revokeObjectURL(pendingPreviewUrl);
        pendingPreviewUrl = "";
      }
    };

    const onPasteImage = (e) => {
      if ($("#dialogModal")?.classList.contains("hidden")) {
        cleanupPaste();
        return;
      }
      const items = e.clipboardData?.items || [];
      for (const item of items) {
        if (item.type && item.type.startsWith("image/")) {
          const blob = item.getAsFile();
          if (blob) {
            e.preventDefault();
            setSelectedFile(blob);
            toast("Image pasted! Click 'Save Imported Cover' to apply.", "info");
            return;
          }
        }
      }
    };
    document.addEventListener("paste", onPasteImage);

    $("#dialogBody [data-close='dialogModal']")?.addEventListener("click", () => {
      cleanupPaste();
      closeModal("dialogModal");
    });

    $("#btnCoverChooseFile")?.addEventListener("click", () => fileInput?.click());
    dropBox?.addEventListener("click", () => fileInput?.click());
    fileInput?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) setSelectedFile(f);
      e.target.value = "";
    });

    dropBox?.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropBox.classList.add("drag-over");
    });
    dropBox?.addEventListener("dragleave", () => dropBox.classList.remove("drag-over"));
    dropBox?.addEventListener("drop", (e) => {
      e.preventDefault();
      dropBox.classList.remove("drag-over");
      const f = e.dataTransfer?.files?.[0];
      if (f) setSelectedFile(f);
    });

    saveFileBtn?.addEventListener("click", async () => {
      if (!pendingFile) return;
      saveFileBtn.disabled = true;
      saveFileBtn.textContent = "Saving…";
      try {
        const fd = new FormData();
        fd.append("file", pendingFile, pendingFile.name || "cover.jpg");
        fd.append("title", title);
        fd.append("container_id", containerId);
        fd.append("artist", artist);
        fd.append("folder", folder);
        const res = await apiFetch("/media/cover/upload", { method: "POST", body: fd });
        cleanupPaste();
        closeModal("dialogModal");
        toast(`Saved cover art for ${title || "album"}!`, "success");
        if (typeof onUpdated === "function") onUpdated(res);
      } catch (err) {
        toast(`Cover upload failed: ${err.message}`, "error");
        saveFileBtn.disabled = false;
        saveFileBtn.textContent = "💾 Save Imported Cover";
      }
    });

    $("#formCoverUrl")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const url = $("#coverUrlInput")?.value.trim() || "";
      if (!url) return;
      const btn = $("#btnCoverSaveUrl");
      if (btn) { btn.disabled = true; btn.textContent = "Importing…"; }
      try {
        const res = await apiFetch("/media/cover/url", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url, title, container_id: containerId, artist, folder }),
        });
        cleanupPaste();
        closeModal("dialogModal");
        toast(`Imported & saved cover for ${title || "album"}!`, "success");
        if (typeof onUpdated === "function") onUpdated(res);
      } catch (err) {
        toast(err.message, "error");
        if (btn) { btn.disabled = false; btn.textContent = "⬇ Save URL"; }
      }
    });

    $("#btnCoverAutoFetch")?.addEventListener("click", async () => {
      const btn = $("#btnCoverAutoFetch");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ Searching…"; }
      try {
        const res = await apiFetch("/media/cover/fetch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, container_id: containerId, artist, folder }),
        });
        cleanupPaste();
        closeModal("dialogModal");
        toast(`Updated cover art for ${title}${res.matched ? ` (${res.matched})` : ""}!`, "success");
        if (typeof onUpdated === "function") onUpdated(res);
      } catch (err) {
        toast(err.message, "error");
        if (btn) { btn.disabled = false; btn.textContent = "🔍 Auto-Find Online"; }
      }
    });

    $("#btnCoverClear")?.addEventListener("click", async () => {
      const btn = $("#btnCoverClear");
      if (btn) { btn.disabled = true; btn.textContent = "Clearing…"; }
      try {
        const res = await apiFetch("/media/cover/clear", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, container_id: containerId, folder }),
        });
        cleanupPaste();
        closeModal("dialogModal");
        toast(`Cleared cover for ${title || "album"}`, "info");
        if (typeof onUpdated === "function") onUpdated(res);
      } catch (err) {
        toast(err.message, "error");
        if (btn) { btn.disabled = false; btn.textContent = "🗑 Clear Cover"; }
      }
    });

    $("#btnCoverOpenAlbum")?.addEventListener("click", () => {
      cleanupPaste();
      closeModal("dialogModal");
      if (typeof onOpenAlbum === "function") onOpenAlbum();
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
            <div class="media-poster" data-edit-cover-cid="${esc(c.id)}" title="Click cover image to import &amp; save cover art">
              ${poster}
              <span class="media-tag">${c.child_count}</span>
              <span class="cover-edit-hint">📷 Change Cover</span>
              <a class="media-vlc-mini" href="${esc(dlXspf)}" title="Open this folder in VLC with album art" onclick="event.stopPropagation()">▶ VLC</a>
            </div>
            <div class="media-info" title="Open ${esc(c.title)}">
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
        const castBtn = (m.category === "video" || m.category === "audio" || m.category === "image")
          ? `<button type="button" class="media-cast-mini" data-cast-midx="${idx}" title="Cast to Smart TV">📺 Cast</button>`
          : "";
        return `
          <div class="media-card" data-midx="${idx}">
            <div class="media-poster">
              ${poster}
              ${castBtn}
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

    grid.querySelectorAll("[data-edit-cover-cid]").forEach((posterEl) => {
      posterEl.addEventListener("click", (e) => {
        if (e.target.closest("a, button")) return;
        e.stopPropagation();
        const cid = posterEl.dataset.editCoverCid;
        const c = state.mediaContainers.find((x) => x.id === cid);
        if (!c) return;
        openCoverArtModal({
          title: c.title,
          artist: c.artist || c.subtitle || "",
          containerId: c.id,
          artUrl: c.art_url || "",
          onOpenAlbum: () => loadMediaLibraryBrowse(c.id),
          onUpdated: (res) => {
            const bust = res?.art_url ? `${res.art_url}${res.art_url.includes("?") ? "&" : "?"}t=${Date.now()}` : "";
            c.art_url = bust;
            renderLibraryMediaGrid();
          },
        });
      });
    });

    grid.querySelectorAll(".media-card[data-cid]").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-edit-cover-cid], a, button")) return;
        loadMediaLibraryBrowse(card.dataset.cid);
      });
    });
    grid.querySelectorAll("[data-cast-midx]").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const idx = Number(btn.dataset.castMidx);
        const item = state.mediaItems[idx];
        if (item) openCastAndBluetoothModal(buildCastPayloadForItem(item, state.activeRootId), null);
      });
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
    if (state.mediaFilter === "albums") {
      await loadMusicPlayerHub(false);
      return;
    }
    $("#mediaAlbumsToolbar")?.classList.add("hidden");
    $("#mediaAlbumDetail")?.classList.add("hidden");
    $("#mediaGrid")?.classList.remove("albums-grid");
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

  function findPinnedMusicShare() {
    return state.drives.find(
      (d) => d.pinned && (/music/i.test(d.name || "") || /\\music$|\/music$/i.test(d.path || ""))
    ) || null;
  }

  function startPlaylistQueue(tracks, startIdx = 0, openModal = false) {
    if (!tracks || !tracks.length) return;
    const queue = tracks.map((t) => ({ root_id: t.root_id || state.activeRootId, ...t }));
    const idx = Math.max(0, Math.min(queue.length - 1, startIdx));
    state.audioQueue = queue;
    state.audioIndex = idx;
    state.audioRootId = queue[idx].root_id || state.activeRootId;
    state.audioNodeId = state.activeNodeId;
    if (openModal) {
      openPreview(queue[idx], queue);
      return;
    }
    state.audioModalOpen = false;
    $("#audioBar")?.classList.remove("hidden");
    loadAudioTrack(idx, true);
  }

  // -------------------- Saved Playlists, Favorites, Queue & M3U --------------------
  function _favKey(track, fallbackRoot = "") {
    const r = (track?.root_id || fallbackRoot || state.activeRootId || "").toLowerCase();
    const p = (track?.rel_path || "").replace(/\\/g, "/").replace(/^\/+/, "").toLowerCase();
    return `${r}::${p}`;
  }

  function isTrackFavorited(track, fallbackRoot = "") {
    if (!track || !track.rel_path) return false;
    return state.favoritesSet.has(_favKey(track, fallbackRoot));
  }

  async function loadPlaylists() {
    try {
      const data = await apiFetch("/playlists");
      state.playlists = data.playlists || [];
      state.favorites = data.favorites || [];
      state.favoritesPlaylist = data.favorites_playlist || null;
      state.favoritesSet = new Set(state.favorites.map((t) => _favKey(t)));
    } catch (_) {
      state.playlists = state.playlists || [];
      state.favorites = state.favorites || [];
    }
  }

  async function toggleTrackFavorite(track, fallbackRoot = "") {
    if (!track || !track.rel_path) return;
    const rootId = track.root_id || fallbackRoot || state.activeRootId;
    try {
      const res = await apiFetch("/playlists/favorites/toggle", {
        method: "POST",
        body: JSON.stringify({ track: { ...track, root_id: rootId }, default_root: rootId }),
      });
      state.favorites = res.favorites || [];
      state.favoritesSet = new Set(state.favorites.map((t) => _favKey(t)));
      await loadPlaylists();
      toast(res.favorited ? `Liked "${trackDisplayName(track)}"` : `Removed from Favorites`, "success");
      renderAlbumsToolbar();
      if (state.mediaBrowseMode === "playlists") {
        renderAlbumDetail();
        renderPlaylistsGrid();
      } else {
        document.querySelectorAll(`[data-fav-key="${CSS.escape(_favKey(track, rootId))}"]`).forEach((btn) => {
          btn.classList.toggle("is-fav", !!res.favorited);
          btn.textContent = res.favorited ? "♥" : "♡";
        });
      }
      syncAudioUI();
    } catch (err) {
      toast(`Could not update favorite: ${err.message}`, "error");
    }
  }

  function enqueueTrack(track, playNext = true) {
    if (!track || !track.rel_path) return;
    const item = { root_id: track.root_id || state.activeRootId, ...track };
    if (!state.audioQueue.length) {
      startPlaylistQueue([item], 0, false);
      toast(`Playing "${trackDisplayName(item)}"`, "info");
      return;
    }
    if (playNext) {
      const insertAt = Math.min(state.audioQueue.length, Math.max(0, state.audioIndex + 1));
      state.audioQueue.splice(insertAt, 0, item);
      toast(`Queued next: "${trackDisplayName(item)}"`, "info");
    } else {
      state.audioQueue.push(item);
      toast(`Added to queue: "${trackDisplayName(item)}"`, "info");
    }
    syncAudioUI();
    if (state.audioModalOpen) renderAudioModalPlayer();
  }

  function openAddToPlaylistModal(tracks, suggestedName = "My Playlist", fallbackRoot = "") {
    const cleanTracks = (tracks || []).map((t) => ({ root_id: t.root_id || fallbackRoot || state.activeRootId, ...t }));
    if (!cleanTracks.length) return;
    const plItems = state.playlists.length
      ? state.playlists
          .map(
            (p) => `
          <button type="button" class="playlist-picker-item" data-pick-pl="${esc(p.id)}">
            <span><strong>${esc(p.name)}</strong></span>
            <span class="muted">${p.track_count} songs</span>
          </button>`
          )
          .join("")
      : `<div class="muted" style="font-size:0.82rem;">No saved playlists yet — create your first one below.</div>`;

    openDialog(
      `Add ${cleanTracks.length === 1 ? "Song" : `${cleanTracks.length} Songs`} to Playlist`,
      `
      <div class="form-stack">
        <div class="muted" style="font-size:0.82rem;">Choose an existing playlist:</div>
        <div class="playlist-picker-list">${plItems}</div>
        <div style="border-top:1px solid var(--border);padding-top:10px;margin-top:4px;display:flex;gap:8px;">
          <input id="newPlNameInput" type="text" placeholder="Or create new playlist name…" value="${esc(suggestedName)}" style="flex:1;" />
          <button type="button" id="btnCreateAndAddPl" class="btn btn-primary btn-sm">+ Create &amp; Add</button>
        </div>
      </div>`
    );

    $("#dialogBody")?.querySelectorAll("[data-pick-pl]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.pickPl;
        try {
          const r = await apiFetch(`/playlists/${encodeURIComponent(pid)}/tracks`, {
            method: "POST",
            body: JSON.stringify({ tracks: cleanTracks, default_root: fallbackRoot || state.activeRootId }),
          });
          await loadPlaylists();
          closeModal("dialogModal");
          toast(`Added ${r.playlist?.added ?? cleanTracks.length} song(s) to "${r.playlist?.name}"`, "success");
          renderAlbumsToolbar();
          if (state.mediaBrowseMode === "playlists") {
            renderAlbumDetail();
            renderPlaylistsGrid();
          }
        } catch (err) {
          toast(`Failed to add: ${err.message}`, "error");
        }
      });
    });

    $("#btnCreateAndAddPl")?.addEventListener("click", async () => {
      const name = ($("#newPlNameInput")?.value || "").trim();
      if (!name) return toast("Enter a playlist name", "error");
      try {
        const r = await apiFetch("/playlists", {
          method: "POST",
          body: JSON.stringify({ name, tracks: cleanTracks, default_root: fallbackRoot || state.activeRootId }),
        });
        await loadPlaylists();
        closeModal("dialogModal");
        toast(`Created playlist "${r.playlist?.name}" (${cleanTracks.length} songs)`, "success");
        renderAlbumsToolbar();
        if (state.mediaBrowseMode === "playlists") {
          state.activePlaylistId = r.playlist?.id || null;
          renderAlbumDetail();
          renderPlaylistsGrid();
        }
      } catch (err) {
        toast(`Create failed: ${err.message}`, "error");
      }
    });
  }

  function promptCreatePlaylist() {
    openDialog(
      "Create New Playlist",
      `
      <div class="form-stack">
        <label>Playlist Name
          <input id="createPlName" type="text" placeholder="e.g. Morning Ilaiyaraaja, ARR Classics…" autofocus />
        </label>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" id="btnCancelCreatePl" class="btn btn-ghost btn-sm">Cancel</button>
          <button type="button" id="btnConfirmCreatePl" class="btn btn-primary btn-sm">Create Playlist</button>
        </div>
      </div>`
    );
    $("#btnCancelCreatePl")?.addEventListener("click", () => closeModal("dialogModal"));
    $("#btnConfirmCreatePl")?.addEventListener("click", async () => {
      const name = ($("#createPlName")?.value || "").trim();
      if (!name) return toast("Enter a playlist name", "error");
      try {
        const r = await apiFetch("/playlists", { method: "POST", body: JSON.stringify({ name, tracks: [] }) });
        await loadPlaylists();
        closeModal("dialogModal");
        state.activePlaylistId = r.playlist?.id || null;
        renderAlbumsToolbar();
        renderAlbumDetail();
        renderPlaylistsGrid();
        toast(`Created "${name}"`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openImportM3UModal() {
    openDialog(
      "Import .m3u / .m3u8 Playlist",
      `
      <div class="form-stack">
        <label>Playlist Name
          <input id="m3uPlName" type="text" placeholder="Imported Playlist" />
        </label>
        <label>Choose .m3u / .m3u8 file from your device
          <input id="m3uFileInput" type="file" accept=".m3u,.m3u8,text/plain" />
        </label>
        <label>Or paste .m3u paths / URLs directly
          <textarea id="m3uTextInput" rows="6" placeholder="D:\\Music\\Movie Songs\\Roja\\01.mp3&#10;Movie Songs/Bombay/01.mp3"></textarea>
        </label>
        <div class="card-actions" style="justify-content:flex-end;">
          <button type="button" id="btnCancelM3U" class="btn btn-ghost btn-sm">Cancel</button>
          <button type="button" id="btnConfirmM3U" class="btn btn-primary btn-sm">📥 Import Playlist</button>
        </div>
      </div>`
    );
    $("#m3uFileInput")?.addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      if (!$("#m3uPlName").value.trim()) $("#m3uPlName").value = f.name.replace(/\.(m3u8?|txt)$/i, "");
      $("#m3uTextInput").value = await f.text();
    });
    $("#btnCancelM3U")?.addEventListener("click", () => closeModal("dialogModal"));
    $("#btnConfirmM3U")?.addEventListener("click", async () => {
      const name = ($("#m3uPlName")?.value || "").trim() || "Imported Playlist";
      const content = ($("#m3uTextInput")?.value || "").trim();
      if (!content) return toast("Select or paste an .m3u file first", "error");
      try {
        const r = await apiFetch("/playlists/import-m3u", {
          method: "POST",
          body: JSON.stringify({ name, content, default_root: state.activeRootId }),
        });
        await loadPlaylists();
        closeModal("dialogModal");
        state.activePlaylistId = r.playlist?.id || null;
        renderAlbumsToolbar();
        renderAlbumDetail();
        renderPlaylistsGrid();
        toast(`Imported "${r.playlist?.name}" (${r.playlist?.imported_count || 0} songs matched)`, "success");
      } catch (err) {
        toast(`Import failed: ${err.message}`, "error");
      }
    });
  }

  function shuffleArray(list) {
    const arr = list.slice();
    for (let i = arr.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    return arr;
  }

  async function loadMediaHub(forceRescan = false) {
    loadDlnaStatus();
    if (state.mediaMode === "player") {
      await loadMusicPlayerHub(forceRescan);
    } else if (state.mediaMode === "drive") {
      await loadDriveMediaScan();
    } else if (state.mediaMode === "consolidate") {
      await loadConsolidatorDefaults();
    } else {
      await loadMediaLibraryBrowse(state.mediaContainerId || MEDIA_MODE_ROOTS[state.mediaMode] || "lib");
    }
  }

  async function loadMusicPlayerHub(forceRescan = false) {
    const grid = $("#mediaGrid");
    const toolbar = $("#mediaAlbumsToolbar");
    const detail = $("#mediaAlbumDetail");

    if (state.mediaFilter === "albums") {
      // Auto-select pinned Music share on first visit to Albums if currently on another default drive
      const musicShare = findPinnedMusicShare();
      if (musicShare && (!state.activeRootId || (!state.mediaAlbumsAutoSelected && state.activeRootId !== musicShare.id && !state.currentRelPath))) {
        state.activeRootId = musicShare.id;
        state.currentRelPath = "";
        state.mediaAlbumsAutoSelected = true;
        renderSidebarDrives();
      }
      if (!state.activeRootId) {
        toolbar?.classList.add("hidden");
        detail?.classList.add("hidden");
        grid.classList.remove("albums-grid");
        grid.innerHTML = `<div class="empty-state">Select a Music share or drive in the sidebar to load albums.</div>`;
        return;
      }
      grid.classList.add("albums-grid");
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">Scanning music albums, tags &amp; cover art…</div>`;
      try {
        const params = new URLSearchParams({
          root_id: state.activeRootId,
          rel_path: state.currentRelPath,
        });
        if (forceRescan) params.set("rescan", "true");
        const [data] = await Promise.all([
          apiFetch(`/media/albums?${params.toString()}`),
          loadPlaylists(),
        ]);
        state.mediaAlbums = data.albums || [];
        state.mediaAlbumCategories = data.categories || [];
        state.mediaArtists = data.artists || [];
        state.mediaMissingArtCount = Number(data.missing_art_count || 0);
        if (state.activeAlbumId && !state.mediaAlbums.some((a) => a.id === state.activeAlbumId)) {
          state.activeAlbumId = null;
        }
        renderAlbumsToolbar();
        renderAlbumDetail();
        renderAlbumsContent();
      } catch (e) {
        toolbar?.classList.add("hidden");
        detail?.classList.add("hidden");
        const msg = /404|not found/i.test(String(e.message || ""))
          ? "Restart the HomeLAN Suite service (HomeLANSuite-Boot) once to activate the new Albums &amp; Cover Art API."
          : esc(e.message);
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">⚠️ ${msg}</div>`;
      }
      return;
    }

    toolbar?.classList.add("hidden");
    detail?.classList.add("hidden");
    grid.classList.remove("albums-grid");

    if (!state.activeRootId) {
      grid.innerHTML = `<div class="empty-state">Select a drive in the sidebar to scan media.</div>`;
      return;
    }
    grid.innerHTML = `<div class="empty-state">Scanning media on selected drive…</div>`;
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
      grid.innerHTML = `<div class="empty-state">⚠️ ${esc(e.message)}</div>`;
    }
  }

  function getFilteredAlbums() {
    const q = (state.mediaAlbumSearch || "").trim().toLowerCase();
    return state.mediaAlbums.filter((alb) => {
      if (state.mediaAlbumCategory !== "all" && alb.category_label !== state.mediaAlbumCategory) {
        return false;
      }
      if (!q) return true;
      if (
        (alb.title || "").toLowerCase().includes(q) ||
        (alb.artist || "").toLowerCase().includes(q) ||
        (alb.category_label || "").toLowerCase().includes(q) ||
        (alb.folder_name || "").toLowerCase().includes(q)
      ) return true;
      return (alb.tracks || []).some(
        (t) =>
          (t.title || t.name || "").toLowerCase().includes(q) ||
          (t.artist || "").toLowerCase().includes(q) ||
          (t.album || "").toLowerCase().includes(q)
      );
    });
  }

  function getFilteredSongs() {
    const q = (state.mediaAlbumSearch || "").trim().toLowerCase();
    const out = [];
    for (const alb of state.mediaAlbums) {
      if (state.mediaAlbumCategory !== "all" && alb.category_label !== state.mediaAlbumCategory) continue;
      for (const t of alb.tracks || []) {
        if (q) {
          const hay = `${t.title || t.name || ""} ${t.artist || ""} ${t.album || ""} ${t.year || ""} ${alb.title || ""}`.toLowerCase();
          if (!hay.includes(q)) continue;
        }
        out.push(t);
      }
    }
    return out;
  }

  function renderAlbumsToolbar() {
    const toolbar = $("#mediaAlbumsToolbar");
    if (!toolbar) return;
    toolbar.classList.remove("hidden");

    const totalTracks = state.mediaAlbums.reduce((sum, a) => sum + (a.track_count || 0), 0);
    const shareOpts = state.drives
      .filter((d) => !d.unmounted && d.mounted !== false && d.kind !== "cloud")
      .map((d) => `<option value="${esc(d.id)}" ${d.id === state.activeRootId ? "selected" : ""}>${esc(d.name)}${d.pinned ? " (Share)" : ""}</option>`)
      .join("");

    const catPills = [
      `<button type="button" class="album-group-pill ${state.mediaAlbumCategory === "all" ? "active" : ""}" data-acat="all">All (${state.mediaAlbums.length})</button>`,
      ...state.mediaAlbumCategories.map(
        (c) => `<button type="button" class="album-group-pill ${state.mediaAlbumCategory === c.name ? "active" : ""}" data-acat="${esc(c.name)}">${esc(c.name)} (${c.count})</button>`
      ),
    ].join("");

    const fetchBtnLabel = state.mediaMissingArtCount > 0
      ? `🎨 Fetch Missing Covers (${state.mediaMissingArtCount})`
      : "🎨 Refresh Covers";

    toolbar.innerHTML = `
      <div class="albums-toolbar-top">
        <div class="albums-source-row">
          <select id="albumsDriveSelect" class="select-ctrl" title="Music Folder / Share">${shareOpts}</select>
          <div class="albums-browse-tabs" role="tablist">
            <button type="button" class="albums-browse-tab ${state.mediaBrowseMode === "albums" ? "active" : ""}" data-bmode="albums">💿 Albums (${state.mediaAlbums.length})</button>
            <button type="button" class="albums-browse-tab ${state.mediaBrowseMode === "artists" ? "active" : ""}" data-bmode="artists">🎤 Artists (${state.mediaArtists.length})</button>
            <button type="button" class="albums-browse-tab ${state.mediaBrowseMode === "songs" ? "active" : ""}" data-bmode="songs">🎶 Songs (${totalTracks})</button>
            <button type="button" class="albums-browse-tab ${state.mediaBrowseMode === "playlists" ? "active" : ""}" data-bmode="playlists">🎵 Playlists (${state.playlists.length + (state.favorites.length ? 1 : 0)})</button>
          </div>
        </div>
        <div class="albums-source-row">
          <input id="albumsSearchInput" class="albums-search-input" type="search" value="${esc(state.mediaAlbumSearch)}" placeholder="Search albums, artists, songs…" />
          <button type="button" id="btnFetchCovers" class="btn btn-ghost btn-sm" title="Download high-resolution official cover art for albums">${fetchBtnLabel}</button>
          <button type="button" id="btnAlbumsPlayAll" class="btn btn-primary btn-sm">▶ Play All</button>
          <button type="button" id="btnAlbumsShuffleAll" class="btn btn-ghost btn-sm">🔀 Shuffle</button>
        </div>
      </div>
      ${state.mediaBrowseMode !== "artists" && state.mediaBrowseMode !== "playlists" && state.mediaAlbumCategories.length ? `<div class="albums-group-pills">${catPills}</div>` : ""}`;

    $("#albumsDriveSelect")?.addEventListener("change", (e) => {
      state.activeRootId = e.target.value;
      state.currentRelPath = "";
      state.mediaAlbumsAutoSelected = true;
      state.mediaAlbumCategory = "all";
      state.activeAlbumId = null;
      state.activeArtistName = null;
      renderSidebarDrives();
      loadMediaHub(false);
    });
    toolbar.querySelectorAll(".albums-browse-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.mediaBrowseMode = tab.dataset.bmode;
        if (state.mediaBrowseMode !== "albums") state.activeAlbumId = null;
        if (state.mediaBrowseMode !== "artists") {
          state.activeArtistName = null;
          state.activeArtistAlbumKey = null;
        }
        if (state.mediaBrowseMode !== "playlists") state.activePlaylistId = null;
        renderAlbumsToolbar();
        renderAlbumDetail();
        renderAlbumsContent();
      });
    });
    $("#albumsSearchInput")?.addEventListener("input", (e) => {
      state.mediaAlbumSearch = e.target.value;
      renderAlbumsContent();
    });
    $("#btnFetchCovers")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "⏳ Fetching covers…";
      try {
        const params = new URLSearchParams({ root_id: state.activeRootId, rel_path: state.currentRelPath });
        const r = await apiFetch(`/media/fetch-covers?${params.toString()}`, { method: "POST" });
        toast(`Fetched ${r.fetched || 0} new album covers (${r.cached || 0} cached)!`, "success");
        await loadMediaHub(true);
      } catch (err) {
        toast(`Cover fetch failed: ${err.message}`, "error");
        btn.disabled = false;
        btn.textContent = fetchBtnLabel;
      }
    });
    $("#btnAlbumsPlayAll")?.addEventListener("click", () => {
      const tracks = state.mediaBrowseMode === "songs"
        ? getFilteredSongs()
        : getFilteredAlbums().flatMap((a) => a.tracks || []);
      if (tracks.length) startPlaylistQueue(tracks, 0, true);
    });
    $("#btnAlbumsShuffleAll")?.addEventListener("click", () => {
      const tracks = state.mediaBrowseMode === "songs"
        ? getFilteredSongs()
        : getFilteredAlbums().flatMap((a) => a.tracks || []);
      if (tracks.length) startPlaylistQueue(shuffleArray(tracks), 0, true);
    });
    toolbar.querySelectorAll(".album-group-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.mediaAlbumCategory = pill.dataset.acat;
        toolbar.querySelectorAll(".album-group-pill").forEach((p) => p.classList.toggle("active", p === pill));
        renderAlbumsContent();
      });
    });
  }

  function renderPlaylistRowsHtml(tracks, fallbackTitle = "Music", fallbackArtRel = "", fallbackArtCache = "", opts = {}) {
    const currTrack = currentAudioTrack();
    const audio = $("#globalAudio");
    const isPlaying = audio && !audio.paused && !audio.ended && !!audio.getAttribute("src");
    const editablePlId = opts.playlistId || "";
    const canReorder = Boolean(editablePlId && editablePlId !== "favorites");
    return tracks.map((t, i) => {
      const tRoot = t.root_id || state.activeRootId;
      const isCurr = currTrack && currTrack.rel_path === t.rel_path && (currTrack.root_id || state.audioRootId) === tRoot;
      const spec = trackArtSpec(t);
      const artRel = spec.relPath || fallbackArtRel;
      const artCache = spec.cacheFile || fallbackArtCache;
      const sub = trackMetaLine(t) || fallbackTitle;
      const fav = isTrackFavorited(t, tRoot);
      const fkey = _favKey(t, tRoot);
      return `
        <div class="album-track-row-wrap">
          <button type="button" class="album-track-row ${isCurr ? "playing" : ""}" data-tidx="${i}" data-rel-path="${esc(t.rel_path)}" data-track-num="${i + 1}">
            <span class="album-track-num">${isCurr ? (isPlaying ? "▶" : "⏸") : i + 1}</span>
            <span class="album-track-thumb">${albumArtMarkup(state.activeNodeId, tRoot, artRel, t.album || fallbackTitle, "", artCache)}</span>
            <span class="album-track-main">
              <span class="album-track-name">${esc(trackDisplayName(t))}</span>
              <span class="muted" style="font-size:0.74rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(sub)}</span>
            </span>
            <span class="album-track-meta">${esc((t.ext || "").replace(".", "").toUpperCase())} • ${formatBytes(t.size)}</span>
          </button>
          <div class="track-row-actions">
            <button type="button" class="track-act-btn ${fav ? "is-fav" : ""}" data-act="fav" data-tidx="${i}" data-fav-key="${esc(fkey)}" title="${fav ? "Remove from Favorites" : "Add to Favorites"}">${fav ? "♥" : "♡"}</button>
            <button type="button" class="track-act-btn" data-act="next" data-tidx="${i}" title="Play Next in Queue">⏭</button>
            <button type="button" class="track-act-btn" data-act="addpl" data-tidx="${i}" title="Add to Playlist">➕</button>
            ${canReorder && i > 0 ? `<button type="button" class="track-act-btn" data-act="up" data-tidx="${i}" title="Move Up">▲</button>` : ""}
            ${canReorder && i < tracks.length - 1 ? `<button type="button" class="track-act-btn" data-act="down" data-tidx="${i}" title="Move Down">▼</button>` : ""}
            ${editablePlId ? `<button type="button" class="track-act-btn danger" data-act="rmpl" data-tidx="${i}" title="Remove from Playlist">✕</button>` : ""}
          </div>
        </div>`;
    }).join("");
  }

  function bindTrackRowEvents(container, tracks, opts = {}) {
    if (!container) return;
    const editablePlId = opts.playlistId || "";
    container.querySelectorAll(".album-track-row").forEach((row) => {
      row.addEventListener("click", () => startPlaylistQueue(tracks, Number(row.dataset.tidx), false));
    });
    container.querySelectorAll(".track-act-btn").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const idx = Number(btn.dataset.tidx);
        const t = tracks[idx];
        const act = btn.dataset.act;
        if (!t) return;
        if (act === "fav") {
          await toggleTrackFavorite(t, t.root_id || state.activeRootId);
        } else if (act === "next") {
          enqueueTrack(t, true);
        } else if (act === "addpl") {
          openAddToPlaylistModal([t], trackDisplayName(t), t.root_id || state.activeRootId);
        } else if (act === "rmpl" && editablePlId) {
          try {
            await apiFetch(`/playlists/${encodeURIComponent(editablePlId)}/tracks/${idx}`, { method: "DELETE" });
            await loadPlaylists();
            renderAlbumsToolbar();
            renderAlbumDetail();
            renderPlaylistsGrid();
            toast("Removed track from playlist", "info");
          } catch (err) {
            toast(err.message, "error");
          }
        } else if ((act === "up" || act === "down") && editablePlId) {
          const targetIdx = act === "up" ? idx - 1 : idx + 1;
          if (targetIdx < 0 || targetIdx >= tracks.length) return;
          const reordered = tracks.slice();
          [reordered[idx], reordered[targetIdx]] = [reordered[targetIdx], reordered[idx]];
          try {
            await apiFetch(`/playlists/${encodeURIComponent(editablePlId)}`, {
              method: "PUT",
              body: JSON.stringify({ tracks: reordered, default_root: state.activeRootId }),
            });
            await loadPlaylists();
            renderAlbumDetail();
            renderPlaylistsGrid();
          } catch (err) {
            toast(err.message, "error");
          }
        }
      });
    });
  }

  function renderAlbumDetail() {
    const detail = $("#mediaAlbumDetail");
    if (!detail) return;

    // Saved Playlist / Favorites detail mode
    if (state.mediaBrowseMode === "playlists" && state.activePlaylistId) {
      const pl = state.activePlaylistId === "favorites"
        ? state.favoritesPlaylist
        : state.playlists.find((p) => p.id === state.activePlaylistId);
      if (!pl) {
        detail.classList.add("hidden");
        detail.innerHTML = "";
        return;
      }
      const isFavPl = pl.id === "favorites";
      const fakeAlb = {
        title: pl.name,
        category_label: isFavPl ? "FAVORITES" : "PLAYLIST",
        is_compilation: true,
        art_rel_path: pl.art_rel_path || "",
        art_cache_file: pl.art_cache_file || "",
        collage_arts: pl.collage_arts || [],
      };
      const coverRoot = pl.art_root_id || state.activeRootId;
      detail.classList.remove("hidden");
      detail.innerHTML = `
        <div class="album-detail-hero">
          <div class="album-detail-cover">
            ${albumCardArtMarkup(state.activeNodeId, coverRoot, fakeAlb)}
          </div>
          <div class="album-detail-info">
            <div class="album-detail-kicker">${isFavPl ? "♥ Smart Playlist" : "🎵 Saved Custom Playlist"} • Synced with UPnP/DLNA</div>
            <h3 class="album-detail-title">${isFavPl ? "♥ " : ""}${esc(pl.name)}</h3>
            <div class="muted">${pl.track_count} ${pl.track_count === 1 ? "song" : "songs"} • ${formatBytes(pl.total_size)}</div>
            <div class="card-actions" style="margin-top:6px;">
              <button type="button" id="btnDetailPlayAlbum" class="btn btn-primary btn-sm" ${!pl.tracks.length ? "disabled" : ""}>▶ Play All</button>
              <button type="button" id="btnDetailShuffleAlbum" class="btn btn-ghost btn-sm" ${!pl.tracks.length ? "disabled" : ""}>🔀 Shuffle</button>
              <button type="button" id="btnDetailOpenModal" class="btn btn-ghost btn-sm" ${!pl.tracks.length ? "disabled" : ""}>🎵 Full Player</button>
              <a class="btn btn-ghost btn-sm" href="${state.activeNodeId === "local" ? "/api" : `/api/peer/${encodeURIComponent(state.activeNodeId)}`}/playlists/${encodeURIComponent(pl.id)}/m3u" download>📤 Export .m3u8</a>
              ${!isFavPl ? `<button type="button" id="btnRenamePl" class="btn btn-ghost btn-sm">✏ Rename</button>` : ""}
              ${!isFavPl ? `<button type="button" id="btnDeletePl" class="btn btn-danger btn-sm">🗑 Delete</button>` : ""}
              <button type="button" id="btnDetailCloseAlbum" class="btn btn-ghost btn-sm">✕ Close</button>
            </div>
          </div>
        </div>
        <div class="album-playlist-list">
          ${pl.tracks.length
            ? renderPlaylistRowsHtml(pl.tracks, pl.name, "", "", { playlistId: pl.id })
            : `<div class="empty-state">No songs yet. Click <strong>➕</strong> on any song, album, or artist to add it here.</div>`}
        </div>`;

      $("#btnDetailPlayAlbum")?.addEventListener("click", () => startPlaylistQueue(pl.tracks, 0, false));
      $("#btnDetailShuffleAlbum")?.addEventListener("click", () => startPlaylistQueue(shuffleArray(pl.tracks), 0, false));
      $("#btnDetailOpenModal")?.addEventListener("click", () => startPlaylistQueue(pl.tracks, 0, true));
      $("#btnDetailCloseAlbum")?.addEventListener("click", () => {
        state.activePlaylistId = null;
        renderAlbumDetail();
        renderPlaylistsGrid();
      });
      $("#btnRenamePl")?.addEventListener("click", async () => {
        const nextName = window.prompt("Rename playlist:", pl.name);
        if (!nextName || !nextName.trim() || nextName.trim() === pl.name) return;
        try {
          await apiFetch(`/playlists/${encodeURIComponent(pl.id)}`, {
            method: "PUT",
            body: JSON.stringify({ name: nextName.trim() }),
          });
          await loadPlaylists();
          renderAlbumDetail();
          renderPlaylistsGrid();
          toast(`Renamed to "${nextName.trim()}"`, "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
      $("#btnDeletePl")?.addEventListener("click", async () => {
        if (!window.confirm(`Delete playlist "${pl.name}"? (Your music files on disk are NOT deleted.)`)) return;
        try {
          await apiFetch(`/playlists/${encodeURIComponent(pl.id)}`, { method: "DELETE" });
          state.activePlaylistId = null;
          await loadPlaylists();
          renderAlbumsToolbar();
          renderAlbumDetail();
          renderPlaylistsGrid();
          toast(`Deleted playlist "${pl.name}"`, "info");
        } catch (err) {
          toast(err.message, "error");
        }
      });
      bindTrackRowEvents(detail, pl.tracks, { playlistId: pl.id });
      return;
    }

    // Artist detail mode -> shows artist portrait + individual album folders (or selected album tracks)
    if (state.mediaBrowseMode === "artists" && state.activeArtistName) {
      const artistObj = state.mediaArtists.find((a) => a.name === state.activeArtistName);
      const artistTracks = [];
      const albumGroups = new Map();
      const normKey = (s) =>
        String(s || "")
          .toLowerCase()
          .replace(/\b(ost|original motion picture soundtrack|soundtrack|tamil|hindi)\b/g, " ")
          .replace(/[^a-z0-9]+/g, " ")
          .trim();

      for (const alb of state.mediaAlbums) {
        for (const t of alb.tracks || []) {
          if (t.artist !== state.activeArtistName) continue;
          artistTracks.push(t);
          const rawTitle = (t.album || alb.title || "Unknown Album").trim();
          const key = normKey(rawTitle) || normKey(alb.title) || alb.id;
          if (!albumGroups.has(key)) {
            albumGroups.set(key, {
              key,
              title: alb.is_compilation ? rawTitle : alb.title,
              art_rel_path: t.art_rel_path || (!alb.is_compilation ? alb.art_rel_path || "" : ""),
              art_cache_file: t.art_cache_file || (!alb.is_compilation ? alb.art_cache_file || "" : ""),
              folder: alb.folder || "",
              tracks: [],
            });
          } else if (!alb.is_compilation) {
            const g = albumGroups.get(key);
            g.title = alb.title;
            if (alb.art_cache_file) {
              g.art_cache_file = alb.art_cache_file;
              g.art_rel_path = "";
            }
          }
          albumGroups.get(key).tracks.push(t);
        }
      }

      if (!artistTracks.length) {
        detail.classList.add("hidden");
        detail.innerHTML = "";
        return;
      }

      const artistAlbums = Array.from(albumGroups.values()).sort((a, b) => a.title.localeCompare(b.title));
      const selectedSub = state.activeArtistAlbumKey
        ? artistAlbums.find((g) => g.key === state.activeArtistAlbumKey)
        : null;

      detail.classList.remove("hidden");

      if (selectedSub) {
        detail.innerHTML = `
          <div class="album-detail-hero">
            <div class="album-detail-cover">
              ${albumArtMarkup(state.activeNodeId, state.activeRootId, selectedSub.art_rel_path || "", selectedSub.title, "ALBUM", selectedSub.art_cache_file || "")}
            </div>
            <div class="album-detail-info">
              <div class="album-detail-kicker">${esc(state.activeArtistName)} • Individual Album</div>
              <h3 class="album-detail-title">${esc(selectedSub.title)}</h3>
              <div class="muted">${selectedSub.tracks.length} ${selectedSub.tracks.length === 1 ? "song" : "songs"}</div>
              <div class="card-actions" style="margin-top:6px;">
                <button type="button" id="btnBackToArtistAlbums" class="btn btn-ghost btn-sm">← All ${esc(state.activeArtistName)} Albums</button>
                <button type="button" id="btnDetailPlayAlbum" class="btn btn-primary btn-sm">▶ Play Album</button>
                <button type="button" id="btnDetailShuffleAlbum" class="btn btn-ghost btn-sm">🔀 Shuffle</button>
                <button type="button" id="btnDetailAddToPl" class="btn btn-ghost btn-sm">➕ Playlist</button>
                <button type="button" id="btnDetailCloseAlbum" class="btn btn-ghost btn-sm">✕ Close</button>
              </div>
            </div>
          </div>
          <div class="album-playlist-list">${renderPlaylistRowsHtml(selectedSub.tracks, selectedSub.title, selectedSub.art_rel_path || "", selectedSub.art_cache_file || "")}</div>`;

        $("#btnBackToArtistAlbums")?.addEventListener("click", () => {
          state.activeArtistAlbumKey = null;
          renderAlbumDetail();
        });
        $("#btnDetailPlayAlbum")?.addEventListener("click", () => startPlaylistQueue(selectedSub.tracks, 0, false));
        $("#btnDetailShuffleAlbum")?.addEventListener("click", () => startPlaylistQueue(shuffleArray(selectedSub.tracks), 0, false));
        $("#btnDetailAddToPl")?.addEventListener("click", () => openAddToPlaylistModal(selectedSub.tracks, selectedSub.title, state.activeRootId));
        $("#btnDetailCloseAlbum")?.addEventListener("click", () => {
          state.activeArtistName = null;
          state.activeArtistAlbumKey = null;
          renderAlbumDetail();
          renderAlbumsContent();
        });
        bindTrackRowEvents(detail, selectedSub.tracks);
        return;
      }

      const albumCardsHtml = artistAlbums
        .map(
          (g) => `
          <div class="album-card artist-subalbum-card" data-subkey="${esc(g.key)}">
            <div class="album-art-box">
              ${albumArtMarkup(state.activeNodeId, state.activeRootId, g.art_rel_path || "", g.title, "ALBUM", g.art_cache_file || "")}
              <span class="album-track-badge">${g.tracks.length} ${g.tracks.length === 1 ? "song" : "songs"}</span>
              <button type="button" class="album-play-fab" data-play-subkey="${esc(g.key)}" title="Play ${esc(g.title)}">▶</button>
            </div>
            <div class="album-meta">
              <div class="album-title" title="${esc(g.title)}">${esc(g.title)}</div>
              <div class="album-sub">${g.tracks.length} ${g.tracks.length === 1 ? "song" : "songs"}</div>
            </div>
          </div>`
        )
        .join("");

      detail.innerHTML = `
        <div class="album-detail-hero">
          <div class="album-detail-cover" style="border-radius:50%;overflow:hidden;">
            ${albumArtMarkup(state.activeNodeId, state.activeRootId, artistObj?.art_rel_path || "", state.activeArtistName, "ARTIST", artistObj?.art_cache_file || "")}
          </div>
          <div class="album-detail-info">
            <div class="album-detail-kicker">Composer / Artist</div>
            <h3 class="album-detail-title">${esc(state.activeArtistName)}</h3>
            <div class="muted">${artistAlbums.length} ${artistAlbums.length === 1 ? "album" : "albums"} • ${artistTracks.length} songs</div>
            <div class="card-actions" style="margin-top:6px;">
              <button type="button" id="btnDetailPlayAlbum" class="btn btn-primary btn-sm">▶ Play All</button>
              <button type="button" id="btnDetailShuffleAlbum" class="btn btn-ghost btn-sm">🔀 Shuffle</button>
              <button type="button" id="btnDetailOpenModal" class="btn btn-ghost btn-sm">🎵 Full Player</button>
              <button type="button" id="btnDetailAddToPl" class="btn btn-ghost btn-sm">➕ Playlist</button>
              <button type="button" id="btnDetailCloseAlbum" class="btn btn-ghost btn-sm">✕ Close</button>
            </div>
          </div>
        </div>
        <div class="albums-grid" style="margin-top:12px;">${albumCardsHtml}</div>`;

      $("#btnDetailPlayAlbum")?.addEventListener("click", () => startPlaylistQueue(artistTracks, 0, false));
      $("#btnDetailShuffleAlbum")?.addEventListener("click", () => startPlaylistQueue(shuffleArray(artistTracks), 0, false));
      $("#btnDetailOpenModal")?.addEventListener("click", () => startPlaylistQueue(artistTracks, 0, true));
      $("#btnDetailAddToPl")?.addEventListener("click", () => openAddToPlaylistModal(artistTracks, state.activeArtistName, state.activeRootId));
      $("#btnDetailCloseAlbum")?.addEventListener("click", () => {
        state.activeArtistName = null;
        state.activeArtistAlbumKey = null;
        renderAlbumDetail();
        renderAlbumsContent();
      });
      detail.querySelectorAll(".artist-subalbum-card").forEach((card) => {
        card.addEventListener("click", (e) => {
          if (e.target.closest(".album-play-fab")) return;
          state.activeArtistAlbumKey = card.dataset.subkey;
          renderAlbumDetail();
        });
      });
      detail.querySelectorAll("[data-play-subkey]").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          const g = artistAlbums.find((x) => x.key === btn.dataset.playSubkey);
          if (g && g.tracks.length) startPlaylistQueue(g.tracks, 0, false);
        });
      });
      return;
    }

    const album = state.mediaAlbums.find((a) => a.id === state.activeAlbumId);
    if (!album) {
      detail.classList.add("hidden");
      detail.innerHTML = "";
      return;
    }

    const subtitleParts = [
      album.artist,
      album.year,
      `${album.track_count} ${album.track_count === 1 ? "song" : "songs"}`,
      formatBytes(album.total_size),
    ].filter(Boolean);

    detail.classList.remove("hidden");
    detail.innerHTML = `
      <div class="album-detail-hero">
        <div class="album-detail-cover">
          ${albumCardArtMarkup(state.activeNodeId, state.activeRootId, album)}
        </div>
        <div class="album-detail-info">
          <div class="album-detail-kicker">${esc(album.category_label || "Music Album")} • ${album.is_compilation ? "Collection Playlist" : "Album Playlist"}</div>
          <h3 class="album-detail-title">${esc(album.title)}</h3>
          <div class="muted">${esc(subtitleParts.join(" • "))}</div>
          <div class="card-actions" style="margin-top:6px;">
            <button type="button" id="btnDetailPlayAlbum" class="btn btn-primary btn-sm">▶ Play Album</button>
            <button type="button" id="btnDetailShuffleAlbum" class="btn btn-ghost btn-sm">🔀 Shuffle</button>
            <button type="button" id="btnDetailOpenModal" class="btn btn-ghost btn-sm">🎵 Full Player</button>
            <button type="button" id="btnDetailAddToPl" class="btn btn-ghost btn-sm">➕ Playlist</button>
            <button type="button" id="btnDetailCloseAlbum" class="btn btn-ghost btn-sm">✕ Close</button>
          </div>
        </div>
      </div>
      <div class="album-playlist-list">
        ${renderPlaylistRowsHtml(album.tracks || [], album.title, album.art_rel_path || "", album.art_cache_file || "")}
      </div>`;

    $("#btnDetailPlayAlbum")?.addEventListener("click", () => startPlaylistQueue(album.tracks, 0, false));
    $("#btnDetailShuffleAlbum")?.addEventListener("click", () => startPlaylistQueue(shuffleArray(album.tracks), 0, false));
    $("#btnDetailOpenModal")?.addEventListener("click", () => startPlaylistQueue(album.tracks, 0, true));
    $("#btnDetailAddToPl")?.addEventListener("click", () => openAddToPlaylistModal(album.tracks, album.title, state.activeRootId));
    $("#btnDetailCloseAlbum")?.addEventListener("click", () => {
      state.activeAlbumId = null;
      renderAlbumDetail();
      renderAlbumsContent();
    });
    bindTrackRowEvents(detail, album.tracks);
  }

  function renderAlbumsContent() {
    if (state.mediaBrowseMode === "artists") {
      renderArtistsGrid();
    } else if (state.mediaBrowseMode === "songs") {
      renderSongsList();
    } else if (state.mediaBrowseMode === "playlists") {
      renderPlaylistsGrid();
    } else {
      renderAlbumsGrid();
    }
  }

  function renderPlaylistsGrid() {
    const grid = $("#mediaGrid");
    grid.classList.add("albums-grid");
    const q = (state.mediaAlbumSearch || "").trim().toLowerCase();
    const cards = [];
    if (state.favoritesPlaylist) {
      cards.push({ ...state.favoritesPlaylist, _isFav: true });
    }
    for (const p of state.playlists) {
      if (!q || (p.name || "").toLowerCase().includes(q)) cards.push(p);
    }

    const headerHtml = `
      <div class="playlists-header-actions">
        <span class="muted" style="font-size:0.82rem;">Custom playlists &amp; favorites are saved locally and automatically shared via UPnP/DLNA.</span>
        <div style="display:flex;gap:8px;">
          <button type="button" id="btnImportM3U" class="btn btn-ghost btn-sm">📥 Import .m3u</button>
          <button type="button" id="btnNewPlaylist" class="btn btn-primary btn-sm">+ New Playlist</button>
        </div>
      </div>`;

    const cardsHtml = cards
      .map((pl) => {
        const fakeAlb = {
          title: pl.name,
          category_label: pl._isFav ? "FAVORITES" : "PLAYLIST",
          is_compilation: true,
          art_rel_path: pl.art_rel_path || "",
          art_cache_file: pl.art_cache_file || "",
          collage_arts: pl.collage_arts || [],
        };
        const coverRoot = pl.art_root_id || state.activeRootId;
        return `
          <div class="album-card ${pl.id === state.activePlaylistId ? "active-album" : ""}" data-pl-id="${esc(pl.id)}">
            <div class="album-art-box">
              ${albumCardArtMarkup(state.activeNodeId, coverRoot, fakeAlb)}
              <span class="album-track-badge">${pl.track_count} ${pl.track_count === 1 ? "song" : "songs"}</span>
              <span class="album-cat-pill">${pl._isFav ? "♥ Favorites" : "Playlist"}</span>
              <button type="button" class="album-play-fab" data-play-pl="${esc(pl.id)}" title="Play ${esc(pl.name)}">▶</button>
            </div>
            <div class="album-meta">
              <div class="album-title" title="${esc(pl.name)}">${pl._isFav ? "♥ " : ""}${esc(pl.name)}</div>
              <div class="album-sub">${pl.track_count} ${pl.track_count === 1 ? "song" : "songs"} • ${formatBytes(pl.total_size)}</div>
            </div>
          </div>`;
      })
      .join("");

    grid.innerHTML = headerHtml + (cardsHtml || `<div class="empty-state" style="grid-column:1/-1;">No playlists yet — click <strong>+ New Playlist</strong> or <strong>➕</strong> on any song/album.</div>`);

    $("#btnNewPlaylist")?.addEventListener("click", () => promptCreatePlaylist());
    $("#btnImportM3U")?.addEventListener("click", () => openImportM3UModal());
    grid.querySelectorAll("[data-pl-id]").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-play-pl]")) return;
        state.activePlaylistId = card.dataset.plId;
        renderAlbumDetail();
        renderPlaylistsGrid();
        $("#mediaAlbumDetail")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
    grid.querySelectorAll("[data-play-pl]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const pid = btn.dataset.playPl;
        const pl = pid === "favorites" ? state.favoritesPlaylist : state.playlists.find((p) => p.id === pid);
        if (pl && pl.tracks.length) startPlaylistQueue(pl.tracks, 0, false);
        else toast("Playlist is empty", "info");
      });
    });
  }

  function renderArtistsGrid() {
    const grid = $("#mediaGrid");
    grid.classList.add("albums-grid");
    const q = (state.mediaAlbumSearch || "").trim().toLowerCase();
    const list = state.mediaArtists.filter((a) => !q || a.name.toLowerCase().includes(q));
    if (!list.length) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No matching artists found.</div>`;
      return;
    }
    grid.innerHTML = list
      .map((a) => `
        <div class="artist-card ${a.name === state.activeArtistName ? "active-album" : ""}" data-artist="${esc(a.name)}">
          <div class="artist-avatar">
            ${albumArtMarkup(state.activeNodeId, state.activeRootId, a.art_rel_path || "", a.name, "ARTIST", a.art_cache_file || "")}
          </div>
          <div class="album-title" style="max-width:100%;" title="${esc(a.name)}">${esc(a.name)}</div>
          <div class="album-sub">${a.album_count ? `${a.album_count} ${a.album_count === 1 ? "album" : "albums"} • ` : ""}${a.track_count} songs</div>
        </div>`)
      .join("");

    grid.querySelectorAll(".artist-card").forEach((card) => {
      card.addEventListener("click", () => {
        state.activeArtistName = card.dataset.artist;
        state.activeArtistAlbumKey = null;
        renderAlbumDetail();
        renderArtistsGrid();
        $("#mediaAlbumDetail")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
  }

  function renderSongsList() {
    const grid = $("#mediaGrid");
    grid.classList.add("albums-grid");
    const songs = getFilteredSongs();
    if (!songs.length) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No matching songs found.</div>`;
      return;
    }
    const capped = songs.slice(0, 350);
    grid.innerHTML = `
      <div class="songs-table-wrap">
        <div class="muted" style="padding:4px 10px 8px;font-size:0.8rem;">
          Showing ${capped.length}${songs.length > capped.length ? ` of ${songs.length}` : ""} songs — click any song to play
        </div>
        ${renderPlaylistRowsHtml(capped, "Music")}
      </div>`;
    bindTrackRowEvents(grid, capped);
  }

  function renderAlbumsGrid() {
    const grid = $("#mediaGrid");
    const albums = getFilteredAlbums();
    grid.classList.add("albums-grid");
    if (!albums.length) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No music albums found in this share/folder. Pick your pinned <strong>Music</strong> share above.</div>`;
      return;
    }

    grid.innerHTML = albums
      .map((alb) => {
        const sub = [alb.artist || alb.category_label, alb.year].filter(Boolean).join(" • ");
        return `
        <div class="album-card ${alb.id === state.activeAlbumId ? "active-album" : ""}" data-album-id="${esc(alb.id)}">
          <div class="album-art-box" data-edit-album-cover="${esc(alb.id)}" title="Click cover image to import &amp; save cover art">
            ${albumCardArtMarkup(state.activeNodeId, state.activeRootId, alb)}
            <span class="album-track-badge">${alb.track_count} ${alb.track_count === 1 ? "song" : "songs"}</span>
            <span class="album-cat-pill">${esc(alb.category_label || "Album")}</span>
            <span class="cover-edit-hint">📷 Change Cover</span>
            <button type="button" class="album-play-fab" data-play-album="${esc(alb.id)}" title="Play ${esc(alb.title)}">▶</button>
          </div>
          <div class="album-meta">
            <div class="album-title" title="${esc(alb.title)}">${esc(alb.title)}</div>
            <div class="album-sub" title="${esc(sub)}">${esc(sub || formatBytes(alb.total_size))}</div>
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll("[data-edit-album-cover]").forEach((box) => {
      box.addEventListener("click", (e) => {
        if (e.target.closest("button, a")) return;
        e.stopPropagation();
        const alb = state.mediaAlbums.find((a) => a.id === box.dataset.editAlbumCover);
        if (!alb) return;
        const curArtUrl = alb.art_cache_file
          ? `${apiBase()}/media/art?cache_file=${encodeURIComponent(alb.art_cache_file)}`
          : (alb.art_rel_path ? `${apiBase()}/media/art?root_id=${encodeURIComponent(state.activeRootId)}&rel_path=${encodeURIComponent(alb.art_rel_path)}` : "");
        openCoverArtModal({
          title: alb.title,
          artist: alb.artist || "",
          folder: alb.folder || alb.folder_name || alb.title,
          artUrl: curArtUrl,
          onOpenAlbum: () => {
            state.activeAlbumId = alb.id;
            renderAlbumDetail();
            renderAlbumsGrid();
            $("#mediaAlbumDetail")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          },
          onUpdated: () => loadMusicPlayerHub(true),
        });
      });
    });

    grid.querySelectorAll(".album-play-fab").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const alb = state.mediaAlbums.find((a) => a.id === btn.dataset.playAlbum);
        if (!alb) return;
        state.activeAlbumId = alb.id;
        renderAlbumDetail();
        renderAlbumsGrid();
        startPlaylistQueue(alb.tracks, 0, true);
      });
    });

    grid.querySelectorAll(".album-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-edit-album-cover], button, a")) return;
        const alb = state.mediaAlbums.find((a) => a.id === card.dataset.albumId);
        if (!alb) return;
        state.activeAlbumId = alb.id;
        renderAlbumDetail();
        renderAlbumsGrid();
        $("#mediaAlbumDetail")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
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
          : m.category === "audio"
            ? albumArtMarkup(state.activeNodeId, state.activeRootId, m.rel_path, trackAlbumLabel(m) || m.name, "AUDIO")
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
        const isUnmounted = Boolean(d.unmounted || d.mounted === false);
        const kindBadge = isUnmounted
          ? "badge-offline"
          : d.kind === "android"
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
        const removableBtns = d.kind === "removable"
          ? (isUnmounted
            ? `<button class="btn btn-primary btn-sm" data-rem-mount="${esc(d.id)}">🔌 Mount</button>
               <button class="btn btn-ghost btn-sm" data-rem-mount-letter="${esc(d.id)}">Mount As…</button>`
            : `<button class="btn btn-warn btn-sm" data-rem-unmount="${esc(d.id)}">⏏ Unmount</button>
               <button class="btn btn-danger btn-sm" data-rem-eject="${esc(d.id)}">Safe Eject</button>`)
          : "";
        const browseBtn = isUnmounted
          ? ""
          : `<button class="btn btn-primary btn-sm" data-browse-drive="${esc(d.id)}">Browse</button>`;
        const albumsBtn = !isUnmounted && d.pinned
          ? `<button class="btn btn-ghost btn-sm" data-albums-drive="${esc(d.id)}">🎵 Albums</button>`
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
              <span class="badge ${kindBadge}">${esc(isUnmounted ? "Unmounted" : d.fstype)}</span>
            </div>
            <div class="muted">${esc(d.path)}</div>
            ${capBlock}
            <div class="card-actions">
              ${browseBtn}
              ${albumsBtn}
              ${removableBtns}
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
    grid.querySelectorAll("[data-albums-drive]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.activeRootId = btn.dataset.albumsDrive;
        state.currentRelPath = "";
        state.mediaFilter = "albums";
        state.mediaAlbumsAutoSelected = true;
        $$(".media-filter").forEach((b) => b.classList.toggle("active", b.dataset.type === "albums"));
        renderSidebarDrives();
        switchView("media");
      });
    });
    grid.querySelectorAll("[data-rem-mount]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const drv = state.drives.find((x) => x.id === btn.dataset.remMount);
        if (drv) mountRemovableDriveAction(drv, "");
      });
    });
    grid.querySelectorAll("[data-rem-mount-letter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const drv = state.drives.find((x) => x.id === btn.dataset.remMountLetter);
        if (drv) openMountRemovableWithLetterDialog(drv);
      });
    });
    grid.querySelectorAll("[data-rem-unmount]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const drv = state.drives.find((x) => x.id === btn.dataset.remUnmount);
        if (drv) unmountRemovableDriveAction(drv, false);
      });
    });
    grid.querySelectorAll("[data-rem-eject]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const drv = state.drives.find((x) => x.id === btn.dataset.remEject);
        if (drv) unmountRemovableDriveAction(drv, true);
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
    const updPinInput = $("#setupUpdatePin");
    if (updPinInput && !updPinInput.value && savedPin) updPinInput.value = savedPin;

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
        gitBadge.textContent = git.commit ? `Version ${git.commit}` : "Installed";
        gitBadge.className = "badge badge-online";
      }
      if (gitInfo) {
        const pcName = data.node?.node_name || "this PC";
        gitInfo.innerHTML =
          `<strong>${esc(pcName)}</strong> automatically checks for updates in the background and notifies you when a newer version is ready. Everything updates automatically in the backend.`;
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

  // ==================== PC Projects Hub (Python & Node.js Runner) ====================
  function getProjectPin() {
    const inp = ($("#projPinInput")?.value || "").trim();
    const pin = inp || sessionStorage.getItem("hl_pin") || "";
    if (!pin) {
      toast("Enter your Security PIN (default: 1234) in the Projects bar to run PC actions.", "error");
      $("#projPinInput")?.focus();
      return "";
    }
    sessionStorage.setItem("hl_pin", pin);
    return pin;
  }

  function formatUptime(sec) {
    const s = Math.max(0, Number(sec || 0));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ${s % 60}s`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m`;
  }

  function updateRunningProjectsBadge(count) {
    const badge = $("#navProjectsBadge");
    if (!badge) return;
    if (count > 0) {
      badge.textContent = String(count);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  async function loadProjectsView() {
    const grid = $("#projectsGrid");
    const pinIn = $("#projPinInput");
    if (pinIn && !pinIn.value) {
      const saved = sessionStorage.getItem("hl_pin") || "";
      if (saved) pinIn.value = saved;
    }
    if (grid && !state.projects.length) {
      grid.innerHTML = `<div class="empty-state">Scanning Python &amp; Node.js projects on this PC…</div>`;
    }
    try {
      const data = await apiFetch("/projects");
      state.projects = data.projects || [];
      state.projectRoots = data.roots || [];
      state.projectSuggestedRoots = data.suggested_roots || [];
      state.projectCaps = data.capabilities || {};
      updateRunningProjectsBadge(Number(data.running_count || 0));
      renderProjectsHeader();
      renderProjectsGrid();
    } catch (err) {
      if (grid) {
        grid.innerHTML = `<div class="empty-state">⚠️ Could not load Projects Hub: ${esc(err.message)}</div>`;
      }
    }
  }

  function renderProjectsHeader() {
    const caps = state.projectCaps || {};
    const badgesEl = $("#projRuntimeBadges");
    if (badgesEl) {
      const chips = [];
      chips.push(`<span class="badge ${caps.has_python ? "badge-online" : ""}">🐍 Python ${caps.has_python ? "Ready" : "Not Found"}</span>`);
      chips.push(`<span class="badge ${caps.has_node ? "badge-online" : ""}">⬢ Node.js ${caps.has_node ? "Ready" : "Not Found"}</span>`);
      chips.push(`<span class="badge ${caps.has_git ? "badge-online" : ""}">Git ${caps.has_git ? "Ready" : "Not Found"}</span>`);
      if (caps.lan_ip) chips.push(`<span class="badge">LAN: ${esc(caps.lan_ip)}</span>`);
      if (caps.tailscale_ip) chips.push(`<span class="badge badge-online">Tailscale: ${esc(caps.tailscale_ip)}</span>`);
      const runningCount = state.projects.filter((p) => p.status === "running").length;
      if (runningCount) chips.push(`<span class="badge badge-online">● ${runningCount} Running</span>`);
      badgesEl.innerHTML = chips.join("");
    }

    const rootsEl = $("#projRootsChips");
    if (rootsEl) {
      if (!state.projectRoots.length) {
        rootsEl.innerHTML = `<span class="muted" style="font-size:0.8rem;">No folders added yet — click a suggested folder below or <strong>+ Scan Folder</strong>.</span>`;
      } else {
        rootsEl.innerHTML = state.projectRoots
          .map(
            (r) => `
            <span class="proj-root-chip">
              <span>📁 ${esc(r)}</span>
              <button type="button" class="proj-root-rm" data-rm-proot="${esc(r)}" title="Remove folder from scan">✕</button>
            </span>`
          )
          .join("");
        rootsEl.querySelectorAll("[data-rm-proot]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await apiFetch(`/projects/roots?path=${encodeURIComponent(btn.dataset.rmProot)}`, { method: "DELETE" });
              toast("Removed project folder", "info");
              await loadProjectsView();
            } catch (err) {
              toast(err.message, "error");
            }
          });
        });
      }
    }

    const sugRow = $("#projSuggestedRootsRow");
    const sugEl = $("#projSuggestedRootsChips");
    if (sugRow && sugEl) {
      if (!state.projectSuggestedRoots.length) {
        sugRow.classList.add("hidden");
      } else {
        sugRow.classList.remove("hidden");
        sugEl.innerHTML = state.projectSuggestedRoots
          .map((r) => `<button type="button" class="proj-root-chip suggested" data-add-proot="${esc(r)}">+ ${esc(r)}</button>`)
          .join("");
        sugEl.querySelectorAll("[data-add-proot]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await apiFetch("/projects/roots", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ path: btn.dataset.addProot }),
              });
              toast(`Added ${btn.dataset.addProot}`, "success");
              await loadProjectsView();
            } catch (err) {
              toast(err.message, "error");
            }
          });
        });
      }
    }
  }

  function renderProjectsGrid() {
    const grid = $("#projectsGrid");
    if (!grid) return;

    const q = (state.projectSearch || "").trim().toLowerCase();
    const flt = state.projectFilter || "all";

    const list = state.projects.filter((p) => {
      if (flt === "running" && p.status !== "running") return false;
      if (flt === "python" && !p.has_python) return false;
      if (flt === "node" && !p.has_node) return false;
      if (flt === "git" && !p.is_git) return false;
      if (q) {
        const hay = `${p.name} ${p.path} ${p.git_branch || ""} ${(p.frameworks || []).join(" ")} ${p.command || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!list.length) {
      grid.innerHTML = state.projects.length
        ? `<div class="empty-state">No projects matched your current filter.</div>`
        : `<div class="empty-state">Add your PC's projects folder (e.g., <code>C:\\Projects</code> or <code>~/projects</code>) above, or click <strong>⬇ Clone Git Repo</strong> to pull a repo directly onto this PC.</div>`;
      return;
    }

    const connHost = window.location.hostname;
    const isPeer = state.activeNodeId && state.activeNodeId !== "local";

    grid.innerHTML = list
      .map((p) => {
        const running = p.status === "running";
        const isErr = p.status === "error";
        const port = p.active_port || p.port || 0;
        const statusLabel = running
          ? `● Running${port ? ` :${port}` : ""} (${formatUptime(p.uptime_sec)})`
          : isErr
            ? `✕ Exited (${p.returncode ?? "?"})`
            : p.status === "exited"
              ? "Stopped (0)"
              : "Stopped";

        const badges = [];
        if (p.has_python) badges.push(`<span class="badge">🐍 Python</span>`);
        if (p.has_node) badges.push(`<span class="badge">⬢ Node.js</span>`);
        (p.frameworks || []).forEach((fw) => {
          if (fw && fw !== "Python" && fw !== "Node.js") badges.push(`<span class="badge">${esc(fw)}</span>`);
        });
        if (p.is_git) badges.push(`<span class="badge">⎇ ${esc(p.git_branch || "git")}</span>`);

        const urlPath = (p.url_path || "/").startsWith("/") ? p.url_path || "/" : `/${p.url_path}`;
        const directUrl = port
          ? (isPeer ? (p.open_url || `http://${state.projectCaps?.lan_ip || connHost}:${port}${urlPath}`) : `http://${connHost}:${port}${urlPath}`)
          : "";
        const proxyHref = port ? `${apiBase()}/projects/${encodeURIComponent(p.id)}/proxy${urlPath}` : "";

        return `
          <div class="proj-card ${running ? "is-running" : ""}" data-proj-id="${esc(p.id)}">
            <div class="proj-card-head">
              <div style="min-width:0;">
                <div class="proj-card-title">${esc(p.name)}</div>
                <div class="proj-card-path" title="${esc(p.path)}">${esc(p.path)}</div>
              </div>
              <span class="proj-status-pill ${running ? "running" : isErr ? "error" : ""}">${esc(statusLabel)}</span>
            </div>

            <div class="proj-badges-group">${badges.join("")}</div>

            <div class="proj-cmd-box" title="${esc(p.command || "Not configured")}">${esc(p.command || "(Click ⚙ Configure to set start command)")}</div>

            <div class="proj-card-actions">
              ${running
                ? `<button type="button" class="btn btn-danger btn-sm" data-proj-stop="${esc(p.id)}">⏹ Stop</button>
                   <button type="button" class="btn btn-ghost btn-sm" data-proj-restart="${esc(p.id)}">↻ Restart</button>`
                : `<button type="button" class="btn btn-primary btn-sm" data-proj-start="${esc(p.id)}">▶ Start</button>`}
              ${running && directUrl
                ? `<a class="btn btn-accent btn-sm" href="${esc(directUrl)}" target="_blank" rel="noopener" title="Open directly on port ${port}">↗ Open :${port}</a>
                   <a class="btn btn-ghost btn-sm" href="${esc(proxyHref)}" target="_blank" rel="noopener" title="Open via HomeLAN Reverse Proxy (bypasses PC firewall)">🔀 Proxy</a>`
                : ""}
              <button type="button" class="btn btn-ghost btn-sm" data-proj-logs="${esc(p.id)}">📄 Logs</button>
              ${p.is_git ? `<button type="button" class="btn btn-ghost btn-sm" data-proj-pull="${esc(p.id)}">⬇ Pull</button>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" data-proj-cfg="${esc(p.id)}">⚙ Config</button>
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll("[data-proj-start]").forEach((btn) => {
      btn.addEventListener("click", () => projectLifecycleAction(btn.dataset.projStart, "start", btn));
    });
    grid.querySelectorAll("[data-proj-stop]").forEach((btn) => {
      btn.addEventListener("click", () => projectLifecycleAction(btn.dataset.projStop, "stop", btn));
    });
    grid.querySelectorAll("[data-proj-restart]").forEach((btn) => {
      btn.addEventListener("click", () => projectLifecycleAction(btn.dataset.projRestart, "restart", btn));
    });
    grid.querySelectorAll("[data-proj-logs]").forEach((btn) => {
      btn.addEventListener("click", () => openProjectLogsModal(btn.dataset.projLogs));
    });
    grid.querySelectorAll("[data-proj-pull]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pin = getProjectPin();
        if (!pin) return;
        const orig = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Pulling…";
        try {
          const res = await apiFetch(`/projects/${encodeURIComponent(btn.dataset.projPull)}/git-pull`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ pin }),
          });
          toast(res.output?.split("\n")[0] || "git pull complete", "success");
          await loadProjectsView();
        } catch (err) {
          toast(err.message, "error");
        } finally {
          btn.disabled = false;
          btn.textContent = orig;
        }
      });
    });
    grid.querySelectorAll("[data-proj-cfg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const proj = state.projects.find((x) => x.id === btn.dataset.projCfg);
        if (proj) openProjectConfigModal(proj);
      });
    });
  }

  async function projectLifecycleAction(projectId, action, btnEl = null) {
    const pin = getProjectPin();
    if (!pin) return;
    const orig = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = action === "start" ? "Starting…" : action === "stop" ? "Stopping…" : "Restarting…";
    }
    try {
      const res = await apiFetch(`/projects/${encodeURIComponent(projectId)}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin }),
      });
      toast(action === "start" ? `Started ${res.project?.name || "project"}` : action === "stop" ? "Project stopped" : "Project restarted", "success");
      await loadProjectsView();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = orig;
      }
    }
  }

  function openProjectLogsModal(projectId) {
    const proj = state.projects.find((x) => x.id === projectId);
    const title = proj ? `Logs — ${proj.name}` : "Project Logs";
    openDialog(
      title,
      `
      <div class="form-stack">
        <div class="proj-caps-row">
          <span id="projLogStatusPill" class="proj-status-pill">Loading…</span>
          <div class="action-group">
            <a id="projLogOpenDirect" class="btn btn-accent btn-sm hidden" target="_blank" rel="noopener">↗ Open</a>
            <a id="projLogOpenProxy" class="btn btn-ghost btn-sm hidden" target="_blank" rel="noopener">🔀 Proxy</a>
            <button type="button" id="btnProjLogRestart" class="btn btn-ghost btn-sm">↻ Restart</button>
            <button type="button" id="btnProjLogStop" class="btn btn-danger btn-sm">⏹ Stop</button>
            <button type="button" id="btnProjLogClear" class="btn btn-ghost btn-sm">Clear</button>
          </div>
        </div>
        <pre id="projLogOutput" class="proj-log-pre">Loading logs…</pre>
      </div>`
    );

    const refreshLogs = async () => {
      try {
        const data = await apiFetch(`/projects/${encodeURIComponent(projectId)}/logs?tail=500`);
        const p = data.project || {};
        const pre = $("#projLogOutput");
        if (pre) {
          const nearBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
          pre.textContent = data.text || "(No output yet)";
          if (nearBottom) pre.scrollTop = pre.scrollHeight;
        }
        const pill = $("#projLogStatusPill");
        if (pill) {
          const running = p.status === "running";
          const port = p.active_port || p.port || 0;
          pill.className = `proj-status-pill ${running ? "running" : p.status === "error" ? "error" : ""}`;
          pill.textContent = running ? `● Running${port ? ` :${port}` : ""} (PID ${p.pid || "?"})` : `Status: ${p.status || "stopped"}`;
          const openA = $("#projLogOpenDirect");
          const proxyA = $("#projLogOpenProxy");
          if (openA && proxyA) {
            if (running && port) {
              const urlPath = (p.url_path || "/").startsWith("/") ? p.url_path || "/" : `/${p.url_path}`;
              openA.href = `http://${window.location.hostname}:${port}${urlPath}`;
              openA.textContent = `↗ Open :${port}`;
              openA.classList.remove("hidden");
              proxyA.href = `${apiBase()}/projects/${encodeURIComponent(projectId)}/proxy${urlPath}`;
              proxyA.classList.remove("hidden");
            } else {
              openA.classList.add("hidden");
              proxyA.classList.add("hidden");
            }
          }
        }
      } catch (err) {
        const pre = $("#projLogOutput");
        if (pre) pre.textContent = `Error loading logs: ${err.message}`;
      }
    };

    $("#btnProjLogStop")?.addEventListener("click", async () => {
      await projectLifecycleAction(projectId, "stop");
      refreshLogs();
    });
    $("#btnProjLogRestart")?.addEventListener("click", async () => {
      await projectLifecycleAction(projectId, "restart");
      refreshLogs();
    });
    $("#btnProjLogClear")?.addEventListener("click", async () => {
      const pin = getProjectPin();
      if (!pin) return;
      try {
        await apiFetch(`/projects/${encodeURIComponent(projectId)}/logs/clear`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pin }),
        });
        refreshLogs();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    refreshLogs();
    if (state.projectLogTimer) clearInterval(state.projectLogTimer);
    state.projectLogTimer = setInterval(refreshLogs, 1800);
  }

  function openProjectConfigModal(proj = null) {
    const isNew = !proj;
    const suggested = proj?.suggested_commands || [];
    const envLines = Object.entries(proj?.env || {}).map(([k, v]) => `${k}=${v}`).join("\n");
    openDialog(
      isNew ? "Add Custom Project" : `Configure — ${proj.name}`,
      `
      <form id="formProjConfig" class="form-stack">
        <label>Project Name
          <input id="cfgProjName" type="text" value="${esc(proj?.name || "")}" placeholder="e.g., NSE-Scanner-Hub" required />
        </label>
        <label>Folder Path on PC
          <input id="cfgProjPath" type="text" value="${esc(proj?.path || "")}" placeholder="e.g., C:\\Projects\\my-app or /home/user/projects/my-app" required />
        </label>
        <label>Start Command (Python / Node.js)
          <input id="cfgProjCmd" type="text" value="${esc(proj?.command || "")}" placeholder="e.g., uvicorn main:app --host 0.0.0.0 --port 8000  or  npm run dev -- --host" />
        </label>
        ${suggested.length ? `
          <div>
            <div class="muted" style="font-size:0.76rem;">Quick-pick detected command:</div>
            <div class="proj-quick-chips">
              ${suggested.map((s) => `<button type="button" class="proj-quick-chip" data-pick-cmd="${esc(s.command)}">${esc(s.label)}</button>`).join("")}
            </div>
          </div>` : ""}
        <div class="form-row">
          <label>Port (optional, auto-detected)
            <input id="cfgProjPort" type="number" min="0" max="65535" value="${esc(proj?.port || "")}" placeholder="8000 or 5173" />
          </label>
          <label>URL Path
            <input id="cfgProjUrlPath" type="text" value="${esc(proj?.url_path || "/")}" placeholder="/" />
          </label>
        </div>
        <label>Dependency Install Command (optional)
          <input id="cfgProjInstall" type="text" value="${esc(proj?.install_command || "")}" placeholder="pip install -r requirements.txt  or  npm install" />
        </label>
        <label class="toggle-chip" style="width:fit-content;">
          <input id="cfgProjBind" type="checkbox" ${proj?.auto_host_bind !== false ? "checked" : ""} />
          <span>Auto-bind to 0.0.0.0 so Android / iPad / LAN devices can connect</span>
        </label>
        <label>Extra Environment Variables (optional, KEY=VALUE per line)
          <textarea id="cfgProjEnv" rows="3" placeholder="PORT=8000&#10;NODE_ENV=development">${esc(envLines)}</textarea>
        </label>
        <div class="action-group" style="justify-content:space-between;flex-wrap:wrap;">
          <div class="action-group">
            <button type="submit" class="btn btn-primary">Save Config</button>
            ${proj ? `<button type="button" id="btnCfgProjInstallDeps" class="btn btn-accent">📦 Install Deps</button>` : ""}
          </div>
          ${proj?.has_overrides ? `<button type="button" id="btnCfgProjDelete" class="btn btn-danger btn-sm">${proj.source === "manual" ? "Remove" : "Reset Overrides"}</button>` : ""}
        </div>
        <pre id="cfgProjInstallOut" class="proj-log-pre hidden" style="max-height:200px;"></pre>
      </form>`
    );

    $("#dialogBody").querySelectorAll("[data-pick-cmd]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const inp = $("#cfgProjCmd");
        if (inp) inp.value = chip.dataset.pickCmd;
      });
    });

    $("#formProjConfig")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const envObj = {};
      ($("#cfgProjEnv")?.value || "").split("\n").forEach((line) => {
        const t = line.trim();
        if (!t || t.startsWith("#") || !t.includes("=")) return;
        const idx = t.indexOf("=");
        envObj[t.slice(0, idx).trim()] = t.slice(idx + 1).trim();
      });
      try {
        await apiFetch("/projects/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            id: proj?.saved_id || proj?.id || "",
            name: $("#cfgProjName").value.trim(),
            path: $("#cfgProjPath").value.trim(),
            command: $("#cfgProjCmd").value.trim(),
            install_command: $("#cfgProjInstall").value.trim(),
            port: Number($("#cfgProjPort").value || 0),
            url_path: $("#cfgProjUrlPath").value.trim() || "/",
            auto_host_bind: Boolean($("#cfgProjBind").checked),
            env: envObj,
            manual: isNew ? true : proj.source === "manual",
          }),
        });
        toast("Project configuration saved!", "success");
        closeModal("dialogModal");
        await loadProjectsView();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#btnCfgProjInstallDeps")?.addEventListener("click", async () => {
      const pin = getProjectPin();
      if (!pin) return;
      const btn = $("#btnCfgProjInstallDeps");
      const out = $("#cfgProjInstallOut");
      btn.disabled = true;
      btn.textContent = "Installing…";
      out.classList.remove("hidden");
      out.textContent = "Running dependency install on PC (this may take a minute)…";
      try {
        const res = await apiFetch(`/projects/${encodeURIComponent(proj.id)}/install`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pin, command: $("#cfgProjInstall").value.trim() }),
        });
        out.textContent = res.output || "Installed successfully!";
        toast("Dependencies installed!", "success");
      } catch (err) {
        out.textContent = `Error:\n${err.message}`;
        toast("Install failed — see output", "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "📦 Install Deps";
      }
    });

    $("#btnCfgProjDelete")?.addEventListener("click", async () => {
      try {
        await apiFetch(`/projects/${encodeURIComponent(proj.saved_id || proj.id)}`, { method: "DELETE" });
        toast("Updated project list", "info");
        closeModal("dialogModal");
        await loadProjectsView();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openAddProjectRootModal() {
    openDialog(
      "Add Projects Scan Folder",
      `
      <form id="formAddProjRoot" class="form-stack">
        <p class="muted">HomeLAN will scan all Python &amp; Node.js folders inside this directory automatically.</p>
        <label>Folder Path on PC
          <input id="inpProjRootPath" type="text" placeholder="e.g., C:\\Projects or /home/vikram/projects" required />
        </label>
        <button type="submit" class="btn btn-primary">Add &amp; Scan Folder</button>
      </form>`
    );
    $("#formAddProjRoot")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/projects/roots", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: $("#inpProjRootPath").value.trim() }),
        });
        toast("Project folder added!", "success");
        closeModal("dialogModal");
        await loadProjectsView();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function openCloneRepoModal() {
    const defaultRoot = state.projectRoots[0] || state.projectSuggestedRoots[0] || "";
    openDialog(
      "Clone GitHub Repository onto PC",
      `
      <form id="formCloneRepo" class="form-stack">
        <p class="muted">Clones directly onto your PC (uses your PC's Git / GitHub CLI credentials for private repos).</p>
        <label>Repository (GitHub <code>owner/repo</code> or full Git URL)
          <input id="inpCloneRepoUrl" type="text" placeholder="e.g., vikrang/NSE-Scanner-Hub" required />
        </label>
        <label>Destination Projects Folder on PC (optional)
          <input id="inpCloneTargetRoot" type="text" value="${esc(defaultRoot)}" placeholder="Leave blank for default ~/projects" />
        </label>
        <button type="submit" id="btnCloneSubmit" class="btn btn-primary">⬇ Clone Repository</button>
        <pre id="cloneRepoOut" class="proj-log-pre hidden" style="max-height:180px;"></pre>
      </form>`
    );
    $("#formCloneRepo")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const pin = getProjectPin();
      if (!pin) return;
      const btn = $("#btnCloneSubmit");
      const out = $("#cloneRepoOut");
      btn.disabled = true;
      btn.textContent = "Cloning…";
      out.classList.remove("hidden");
      out.textContent = "Cloning repository on PC…";
      try {
        const res = await apiFetch("/projects/clone", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            repo_url: $("#inpCloneRepoUrl").value.trim(),
            target_root: $("#inpCloneTargetRoot").value.trim(),
            pin,
          }),
        });
        out.textContent = res.output || `Ready at ${res.path}`;
        toast(`Repository ${res.status}!`, "success");
        await loadProjectsView();
      } catch (err) {
        out.textContent = `Error:\n${err.message}`;
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "⬇ Clone Repository";
      }
    });
  }

  // ==================== Cinema Video Player, TV Casting & Bluetooth Audio ====================
  function buildCastPayloadForItem(item, fallbackRootId = state.activeRootId) {
    const title = item.title || item.name || "HomeLAN Media";
    const payload = {
      title,
      mime: item.mime || "",
      category: item.category || "video",
      artist: item.artist || "",
      album: item.album || "",
      art_url: item.art_url || "",
      media_url: item.stream_url || "",
      dlna_item_id: item.stream_url && item.id ? item.id : "",
      root_id: !item.stream_url ? (item.root_id || fallbackRootId || "") : "",
      rel_path: !item.stream_url ? (item.rel_path || "") : "",
    };
    return payload;
  }

  async function applySavedAudioSink(mediaEl) {
    if (!mediaEl || !state.audioSinkId || typeof mediaEl.setSinkId !== "function") return;
    try {
      await mediaEl.setSinkId(state.audioSinkId);
    } catch {
      // ignore if previously selected device is no longer connected
    }
  }

  async function selectBrowserAudioOutput(targetMediaEl = null) {
    const els = [targetMediaEl, $("#globalAudio"), $("#cinemaVideo")].filter(Boolean);
    // 1. Modern Chrome/Edge/Android selectAudioOutput() API (direct OS Bluetooth/Speaker picker)
    if (navigator.mediaDevices && typeof navigator.mediaDevices.selectAudioOutput === "function") {
      try {
        const dev = await navigator.mediaDevices.selectAudioOutput();
        if (dev && dev.deviceId) {
          state.audioSinkId = dev.deviceId;
          localStorage.setItem("hl_audio_sink", dev.deviceId);
          for (const el of els) {
            if (typeof el.setSinkId === "function") {
              try { await el.setSinkId(dev.deviceId); } catch {}
            }
          }
          toast(`Audio output switched to: ${dev.label || "Selected Device"}`, "success");
          return;
        }
      } catch (err) {
        if (err && err.name === "NotAllowedError") return;
      }
    }
    // 2. Fallback: open unified Cast & Bluetooth Output modal
    openCastAndBluetoothModal(null, targetMediaEl);
  }

  async function renderCinemaVideoPlayer(body, item, url) {
    const resumeKey = `hl_vid_pos_${item.id || `${state.activeRootId}:${item.rel_path}`}`;
    const savedPos = Number(localStorage.getItem(resumeKey) || 0);

    body.innerHTML = `
      <div class="cinema-player">
        <video id="cinemaVideo" controls autoplay playsinline crossorigin="anonymous" src="${esc(url)}"></video>
        <div class="cinema-toolbar">
          <div class="cinema-toolbar-group">
            <button type="button" id="btnVidBack10" class="btn btn-ghost btn-sm" title="Rewind 10s">⏪ 10s</button>
            <button type="button" id="btnVidFwd10" class="btn btn-ghost btn-sm" title="Forward 10s">10s ⏩</button>
            <select id="vidSpeedSelect" class="select-ctrl" style="padding:4px 8px;font-size:0.78rem;" title="Playback Speed">
              <option value="0.5">0.5×</option>
              <option value="0.75">0.75×</option>
              <option value="1" selected>1× Normal</option>
              <option value="1.25">1.25×</option>
              <option value="1.5">1.5×</option>
              <option value="2">2×</option>
            </select>
            <select id="vidSubtitleSelect" class="select-ctrl hidden" style="padding:4px 8px;font-size:0.78rem;" title="Subtitles">
              <option value="">CC: Off</option>
            </select>
          </div>
          <div class="cinema-toolbar-group">
            <button type="button" id="btnVidPip" class="btn btn-ghost btn-sm" title="Picture-in-Picture">⧉ PiP</button>
            <button type="button" id="btnVidOutput" class="btn btn-ghost btn-sm" title="Select Bluetooth / Audio Output">🎧 Bluetooth / Audio</button>
            <button type="button" id="btnVidCast" class="btn btn-accent btn-sm" title="Cast video to Smart TV (DLNA / AirPlay / Chromecast)">📺 Cast to TV</button>
            <a class="btn btn-ghost btn-sm" href="${esc(url)}" target="_blank" rel="noopener" title="Open raw stream in VLC / Infuse">▶ VLC Stream</a>
          </div>
        </div>
        <div id="vidResumeBar" class="muted hidden" style="font-size:0.8rem;"></div>
      </div>`;

    const vid = $("#cinemaVideo");
    if (!vid) return;
    applySavedAudioSink(vid);

    if (savedPos > 15) {
      const rb = $("#vidResumeBar");
      if (rb) {
        rb.classList.remove("hidden");
        rb.innerHTML = `Saved position at <strong>${formatDuration(savedPos)}</strong> — <button type="button" id="btnVidResumeNow" class="btn btn-primary btn-sm" style="padding:2px 8px;">Resume</button>`;
        $("#btnVidResumeNow")?.addEventListener("click", () => {
          vid.currentTime = savedPos;
          vid.play().catch(() => {});
          rb.classList.add("hidden");
        });
      }
    }

    let lastSavedAt = 0;
    vid.addEventListener("timeupdate", () => {
      const now = Date.now();
      if (now - lastSavedAt > 4000 && vid.duration > 30) {
        lastSavedAt = now;
        if (vid.currentTime > 10 && vid.currentTime < vid.duration - 15) {
          localStorage.setItem(resumeKey, String(Math.floor(vid.currentTime)));
        } else if (vid.currentTime >= vid.duration - 15) {
          localStorage.removeItem(resumeKey);
        }
      }
    });

    $("#btnVidBack10")?.addEventListener("click", () => { vid.currentTime = Math.max(0, vid.currentTime - 10); });
    $("#btnVidFwd10")?.addEventListener("click", () => { vid.currentTime = Math.min(vid.duration || vid.currentTime + 10, vid.currentTime + 10); });
    $("#vidSpeedSelect")?.addEventListener("change", (e) => { vid.playbackRate = Number(e.target.value || 1); });
    $("#btnVidPip")?.addEventListener("click", async () => {
      try {
        if (document.pictureInPictureElement) {
          await document.exitPictureInPicture();
        } else if (vid.requestPictureInPicture) {
          await vid.requestPictureInPicture();
        } else {
          toast("Picture-in-Picture is not supported in this browser.", "info");
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("#btnVidOutput")?.addEventListener("click", () => selectBrowserAudioOutput(vid));
    $("#btnVidCast")?.addEventListener("click", () => {
      openCastAndBluetoothModal(buildCastPayloadForItem(item, state.activeRootId), vid);
    });

    // Auto-discover sibling .srt / .vtt subtitles on PC and load as WebVTT tracks
    try {
      const subParams = new URLSearchParams();
      if (item.stream_url && item.id) {
        subParams.set("dlna_item_id", item.id);
      } else if (state.activeRootId && item.rel_path) {
        subParams.set("root_id", state.activeRootId);
        subParams.set("rel_path", item.rel_path);
      }
      if ([...subParams.keys()].length) {
        const subData = await apiFetch(`/media/subtitles?${subParams.toString()}`);
        const subs = subData.subtitles || [];
        const sel = $("#vidSubtitleSelect");
        if (subs.length && sel) {
          sel.classList.remove("hidden");
          subs.forEach((s, idx) => {
            const p = new URLSearchParams(subParams);
            p.set("sub_name", s.name);
            const track = document.createElement("track");
            track.kind = "subtitles";
            track.label = s.label || s.name;
            track.srclang = "en";
            track.src = `${apiBase()}/media/subtitle.vtt?${p.toString()}`;
            if (idx === 0) track.default = true;
            vid.appendChild(track);
            const opt = document.createElement("option");
            opt.value = String(idx);
            opt.textContent = `CC: ${s.label || s.name}`;
            if (idx === 0) opt.selected = true;
            sel.appendChild(opt);
          });
          sel.addEventListener("change", () => {
            const chosen = sel.value;
            Array.from(vid.textTracks || []).forEach((tr, i) => {
              tr.mode = chosen !== "" && String(i) === chosen ? "showing" : "disabled";
            });
          });
        }
      }
    } catch {
      // subtitles are optional
    }
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
  }

  async function openCastAndBluetoothModal(castPayload = null, activeMediaEl = null) {
    const hasNativeRemote = Boolean(
      activeMediaEl &&
      ((activeMediaEl.remote && typeof activeMediaEl.remote.prompt === "function") ||
        typeof activeMediaEl.webkitShowPlaybackTargetPicker === "function")
    );

    openDialog(
      castPayload ? `📺 Cast "${castPayload.title}" & Bluetooth Audio` : "📺 Smart TV Casting & Bluetooth Devices",
      `
      <div class="cast-section">
        <div class="cast-section-head">
          <strong>📺 Smart TVs &amp; DLNA Renderers (UPnP / AVTransport)</strong>
          <button type="button" id="btnRescanCastTvs" class="btn btn-primary btn-sm">↻ Scan TVs</button>
        </div>
        ${hasNativeRemote ? `
          <button type="button" id="btnBrowserNativeCast" class="btn btn-accent btn-sm" style="width:fit-content;">
            📡 Open Browser Cast / AirPlay Picker (Chromecast / Apple TV)
          </button>` : ""}
        <div id="castTvList" class="cast-device-list"><div class="muted">Scanning LAN for Smart TVs &amp; DLNA speakers…</div></div>
        <form id="formAddManualTv" class="form-row" style="margin-top:6px;">
          <input id="inpManualTvName" type="text" placeholder="TV Name (e.g., Living Room TV)" />
          <input id="inpManualTvLoc" type="url" placeholder="Renderer XML URL (if SSDP blocked)" required />
          <button type="submit" class="btn btn-ghost btn-sm">+ Add TV</button>
        </form>
      </div>

      <div class="cast-section" style="border-top:1px solid var(--border);padding-top:12px;">
        <div class="cast-section-head">
          <strong>🎧 This Device's Bluetooth / Audio Output</strong>
          <button type="button" id="btnPickBrowserSink" class="btn btn-ghost btn-sm">Switch Output</button>
        </div>
        <div id="browserAudioList" class="cast-device-list"><div class="muted">Checking audio outputs…</div></div>
      </div>

      <div class="cast-section" style="border-top:1px solid var(--border);padding-top:12px;margin-bottom:0;">
        <div class="cast-section-head">
          <strong>🔵 Host PC Bluetooth &amp; Audio Devices</strong>
          <button type="button" id="btnRefreshHostBt" class="btn btn-ghost btn-sm">↻ Refresh PC BT</button>
        </div>
        <div id="hostBtList" class="cast-device-list"><div class="muted">Checking PC Bluetooth devices…</div></div>
      </div>`
    );

    $("#btnBrowserNativeCast")?.addEventListener("click", async () => {
      try {
        if (activeMediaEl?.remote && typeof activeMediaEl.remote.prompt === "function") {
          await activeMediaEl.remote.prompt();
        } else if (typeof activeMediaEl?.webkitShowPlaybackTargetPicker === "function") {
          activeMediaEl.webkitShowPlaybackTargetPicker();
        }
      } catch (err) {
        toast(err.message || "Native cast cancelled", "info");
      }
    });

    const loadTvs = async (rescan = false) => {
      const box = $("#castTvList");
      if (box) box.innerHTML = `<div class="muted">${rescan ? "Scanning LAN for Smart TVs…" : "Loading TVs…"}</div>`;
      try {
        const data = await apiFetch(`/cast/devices?rescan=${rescan ? "true" : "false"}`);
        state.castDevices = data.devices || [];
        if (!box) return;
        if (!state.castDevices.length) {
          box.innerHTML = `<div class="info-box">No UPnP/DLNA Smart TVs responded yet. Make sure your TV (Samsung, LG, Sony, Android TV, Kodi, or BubbleUPnP) is powered on and on the same Wi-Fi, then click <strong>↻ Scan TVs</strong>.</div>`;
          return;
        }
        box.innerHTML = state.castDevices
          .map((d) => {
            const isCastingHere = state.castSession?.device_id === d.id;
            return `
              <div class="cast-device-row ${isCastingHere ? "active-dev" : ""}">
                <div class="cast-device-info">
                  <div class="cast-device-name">📺 ${esc(d.name)}</div>
                  <div class="muted" style="font-size:0.75rem;">${esc([d.manufacturer, d.model, d.ip].filter(Boolean).join(" • "))}</div>
                </div>
                <div class="action-group">
                  ${castPayload
                    ? `<button type="button" class="btn btn-primary btn-sm" data-cast-to="${esc(d.id)}">▶ Cast Now</button>`
                    : `<span class="badge ${isCastingHere ? "badge-online" : ""}">${isCastingHere ? "Active" : "Ready"}</span>`}
                  ${d.manual && d.manual_id ? `<button type="button" class="btn btn-danger btn-sm" data-rm-tv="${esc(d.manual_id)}">✕</button>` : ""}
                </div>
              </div>`;
          })
          .join("");

        box.querySelectorAll("[data-cast-to]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            btn.disabled = true;
            btn.textContent = "Casting…";
            try {
              const res = await apiFetch("/cast/play", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ device_id: btn.dataset.castTo, ...castPayload }),
              });
              state.castSession = res.session;
              toast(`Casting "${castPayload.title}" to ${res.device?.name || "TV"}!`, "success");
              if (activeMediaEl && !activeMediaEl.paused) activeMediaEl.pause();
              closeModal("dialogModal");
              startCastRemotePolling();
            } catch (err) {
              toast(err.message, "error");
              btn.disabled = false;
              btn.textContent = "▶ Cast Now";
            }
          });
        });

        box.querySelectorAll("[data-rm-tv]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await apiFetch(`/cast/devices/manual/${encodeURIComponent(btn.dataset.rmTv)}`, { method: "DELETE" });
            loadTvs(true);
          });
        });
      } catch (err) {
        if (box) box.innerHTML = `<div class="muted">⚠ ${esc(err.message)}</div>`;
      }
    };

    const loadBrowserSinks = async () => {
      const box = $("#browserAudioList");
      if (!box) return;
      const canSetSink = typeof HTMLMediaElement !== "undefined" && typeof HTMLMediaElement.prototype.setSinkId === "function";
      if (!canSetSink || !navigator.mediaDevices?.enumerateDevices) {
        box.innerHTML = `<div class="muted" style="font-size:0.8rem;">Your browser automatically uses your phone/device's active Bluetooth speaker or headphones from system Bluetooth settings.</div>`;
        return;
      }
      try {
        const all = await navigator.mediaDevices.enumerateDevices();
        const outs = all.filter((d) => d.kind === "audiooutput");
        if (!outs.length) {
          box.innerHTML = `<div class="muted" style="font-size:0.8rem;">Click <strong>Switch Output</strong> to pick a Bluetooth speaker or headphones.</div>`;
          return;
        }
        box.innerHTML = outs
          .map((d) => {
            const active = (state.audioSinkId || "default") === d.deviceId;
            return `
              <div class="cast-device-row ${active ? "active-dev" : ""}">
                <div class="cast-device-info">
                  <div class="cast-device-name">🎧 ${esc(d.label || (d.deviceId === "default" ? "System Default Output" : "Audio Output"))}</div>
                </div>
                <button type="button" class="btn ${active ? "btn-ghost" : "btn-primary"} btn-sm" data-use-sink="${esc(d.deviceId)}">${active ? "Active" : "Use"}</button>
              </div>`;
          })
          .join("");
        box.querySelectorAll("[data-use-sink]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const sid = btn.dataset.useSink;
            state.audioSinkId = sid;
            localStorage.setItem("hl_audio_sink", sid);
            for (const el of [activeMediaEl, $("#globalAudio"), $("#cinemaVideo")].filter(Boolean)) {
              if (typeof el.setSinkId === "function") {
                try { await el.setSinkId(sid); } catch {}
              }
            }
            toast("Switched browser audio output!", "success");
            loadBrowserSinks();
          });
        });
      } catch {
        box.innerHTML = `<div class="muted" style="font-size:0.8rem;">Click <strong>Switch Output</strong> to choose a Bluetooth audio output.</div>`;
      }
    };

    const loadHostBt = async () => {
      const box = $("#hostBtList");
      if (!box) return;
      try {
        const data = await apiFetch("/bluetooth/devices");
        const bt = data.bluetooth_devices || [];
        const aud = data.audio_outputs || [];
        if (!bt.length && !aud.length) {
          box.innerHTML = `<div class="muted" style="font-size:0.8rem;">No paired Bluetooth audio devices detected on this ${esc(data.os || "PC")}.</div>`;
          return;
        }
        const rows = [];
        bt.forEach((b) => {
          const ctrlBtn = data.can_control_bt && b.mac
            ? `<button type="button" class="btn btn-ghost btn-sm" data-bt-act="${b.connected ? "disconnect" : "connect"}" data-bt-id="${esc(b.mac)}">${b.connected ? "Disconnect" : "Connect"}</button>`
            : `<span class="badge ${b.connected ? "badge-online" : ""}">${b.connected ? "Connected" : "Paired"}</span>`;
          rows.push(`
            <div class="cast-device-row ${b.connected ? "active-dev" : ""}">
              <div class="cast-device-info">
                <div class="cast-device-name">🔵 ${esc(b.name)}</div>
                <div class="muted" style="font-size:0.74rem;">${esc(b.mac || "PC Bluetooth Device")}</div>
              </div>
              ${ctrlBtn}
            </div>`);
        });
        aud.forEach((a) => {
          const btn = data.os === "Linux"
            ? `<button type="button" class="btn ${a.is_default ? "btn-ghost" : "btn-primary"} btn-sm" data-bt-act="set_audio_output" data-bt-id="${esc(a.id)}">${a.is_default ? "Default" : "Use on PC"}</button>`
            : `<span class="badge">${a.is_bluetooth ? "Bluetooth Audio" : "PC Audio"}</span>`;
          rows.push(`
            <div class="cast-device-row ${a.is_default ? "active-dev" : ""}">
              <div class="cast-device-info">
                <div class="cast-device-name">${a.is_bluetooth ? "🎧" : "🔊"} ${esc(a.name)}</div>
              </div>
              ${btn}
            </div>`);
        });
        if (data.os === "Windows") {
          rows.push(`<button type="button" class="btn btn-ghost btn-sm" data-bt-act="open_settings" data-bt-id="settings">⚙ Open Windows Bluetooth Settings on PC</button>`);
        }
        box.innerHTML = rows.join("");
        box.querySelectorAll("[data-bt-act]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const pin = sessionStorage.getItem("hl_pin") || prompt("Enter Security PIN (default: 1234):") || "";
            if (!pin) return;
            sessionStorage.setItem("hl_pin", pin);
            try {
              const res = await apiFetch("/bluetooth/action", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action: btn.dataset.btAct, device_id: btn.dataset.btId, pin }),
              });
              toast(res.output || "Bluetooth action complete", "success");
              loadHostBt();
            } catch (err) {
              toast(err.message, "error");
            }
          });
        });
      } catch (err) {
        box.innerHTML = `<div class="muted">⚠ ${esc(err.message)}</div>`;
      }
    };

    $("#btnRescanCastTvs")?.addEventListener("click", () => loadTvs(true));
    $("#btnRefreshHostBt")?.addEventListener("click", loadHostBt);
    $("#btnPickBrowserSink")?.addEventListener("click", () => selectBrowserAudioOutput(activeMediaEl));
    $("#formAddManualTv")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/cast/devices/manual", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: $("#inpManualTvName").value.trim(),
            location: $("#inpManualTvLoc").value.trim(),
          }),
        });
        toast("Smart TV / DLNA Renderer added!", "success");
        loadTvs(false);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    loadTvs(false);
    loadBrowserSinks();
    loadHostBt();
  }

  function renderCastRemoteBar(statusData) {
    const bar = $("#castRemoteBar");
    if (!bar) return;
    if (!statusData || !statusData.session) {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    const sess = statusData.session;
    const playing = statusData.transport_state === "PLAYING" || statusData.transport_state === "TRANSITIONING";
    $("#castRemoteTitle").textContent = sess.title || "Casting to TV";
    $("#castRemoteSub").textContent = `📺 ${sess.device_name || "Smart TV"} • ${statusData.transport_state || "CONNECTED"}`;
    $("#btnCastPlayPause").textContent = playing ? "⏸" : "▶";
    $("#btnCastPlayPause").dataset.castState = playing ? "playing" : "paused";

    const dur = Number(statusData.duration_sec || 0);
    const pos = Number(statusData.position_sec || 0);
    $("#castTimeCur").textContent = formatDuration(pos);
    $("#castTimeDur").textContent = dur > 0 ? formatDuration(dur) : "--:--";
    const slider = $("#castSeekSlider");
    if (slider && !state.castSeeking) {
      slider.max = dur > 0 ? String(dur) : "100";
      slider.value = dur > 0 ? String(Math.min(pos, dur)) : "0";
    }
    if (typeof statusData.volume === "number") {
      const vs = $("#castVolSlider");
      if (vs) vs.value = String(statusData.volume);
    }
    if (typeof statusData.muted === "boolean") {
      $("#btnCastMute").textContent = statusData.muted ? "🔇" : "🔊";
      $("#btnCastMute").dataset.muted = statusData.muted ? "1" : "0";
    }
  }

  async function pollCastStatus() {
    if (!state.castSession?.device_id) return;
    try {
      const data = await apiFetch(`/cast/status?device_id=${encodeURIComponent(state.castSession.device_id)}`);
      if (!data.session && state.castSession) data.session = state.castSession;
      renderCastRemoteBar(data);
    } catch {
      // ignore transient poll errors
    }
  }

  function startCastRemotePolling() {
    if (state.castPollTimer) clearInterval(state.castPollTimer);
    renderCastRemoteBar({ session: state.castSession, transport_state: "PLAYING", position_sec: 0, duration_sec: 0 });
    pollCastStatus();
    state.castPollTimer = setInterval(pollCastStatus, 3000);
  }

  function stopCastRemotePolling() {
    if (state.castPollTimer) {
      clearInterval(state.castPollTimer);
      state.castPollTimer = null;
    }
    state.castSession = null;
    $("#castRemoteBar")?.classList.add("hidden");
  }

  // ==================== Navigation & Event Wiring ====================
  function setMobileSidebar(open) {
    const sb = $("#sidebar");
    const bd = $("#sidebarBackdrop");
    if (sb) sb.classList.toggle("open", !!open);
    if (bd) bd.classList.toggle("open", !!open);
  }

  function switchView(viewName) {
    setMobileSidebar(false);
    state.view = viewName;
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
    $$(".nav-pill, .mnav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
    if (viewName === "media") loadMediaHub();
    if (viewName === "projects") loadProjectsView();
    if (viewName === "devices") loadDevices();
    if (viewName === "drives") renderDrivesPage();
    if (viewName === "cloud") loadCloudView();
    if (viewName === "setup") loadSetupView();
  }

  function wireEvents() {
    $$(".nav-pill, .mnav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    // Projects Hub controls
    $("#btnProjRefresh")?.addEventListener("click", loadProjectsView);
    $("#btnProjAddFolder")?.addEventListener("click", openAddProjectRootModal);
    $("#btnProjAddManual")?.addEventListener("click", () => openProjectConfigModal(null));
    $("#btnProjCloneRepo")?.addEventListener("click", openCloneRepoModal);
    $("#btnProjSavePin")?.addEventListener("click", () => {
      const p = ($("#projPinInput")?.value || "").trim();
      if (!p) { toast("Enter PIN first", "error"); return; }
      sessionStorage.setItem("hl_pin", p);
      toast("PIN unlocked for this session", "success");
    });
    $$(".proj-filter").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.projectFilter = btn.dataset.pfilter || "all";
        $$(".proj-filter").forEach((b) => b.classList.toggle("active", b === btn));
        renderProjectsGrid();
      });
    });
    $("#projSearchInput")?.addEventListener("input", (e) => {
      state.projectSearch = e.target.value || "";
      renderProjectsGrid();
    });

    // Cast to TV & Bluetooth controls
    $("#btnOpenCastDevices")?.addEventListener("click", () => openCastAndBluetoothModal(null, $("#globalAudio")));
    $("#btnBarCast")?.addEventListener("click", () => {
      const t = currentAudioTrack();
      openCastAndBluetoothModal(t ? buildCastPayloadForItem(t, state.audioRootId) : null, $("#globalAudio"));
    });
    $("#btnCastPlayPause")?.addEventListener("click", async (e) => {
      if (!state.castSession?.device_id) return;
      const act = e.currentTarget.dataset.castState === "playing" ? "pause" : "play";
      try {
        await apiFetch("/cast/control", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: state.castSession.device_id, action: act }),
        });
        setTimeout(pollCastStatus, 400);
      } catch (err) { toast(err.message, "error"); }
    });
    $("#btnCastStop")?.addEventListener("click", async () => {
      if (!state.castSession?.device_id) return;
      try {
        await apiFetch("/cast/control", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: state.castSession.device_id, action: "stop" }),
        });
      } catch (err) { toast(err.message, "error"); }
      stopCastRemotePolling();
    });
    $("#btnCastClose")?.addEventListener("click", () => $("#castRemoteBar")?.classList.add("hidden"));
    $("#castSeekSlider")?.addEventListener("input", () => { state.castSeeking = true; });
    $("#castSeekSlider")?.addEventListener("change", async (e) => {
      state.castSeeking = false;
      if (!state.castSession?.device_id) return;
      try {
        await apiFetch("/cast/control", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: state.castSession.device_id, action: "seek", value: Number(e.target.value || 0) }),
        });
      } catch (err) { toast(err.message, "error"); }
    });
    $("#castVolSlider")?.addEventListener("change", async (e) => {
      if (!state.castSession?.device_id) return;
      try {
        await apiFetch("/cast/control", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: state.castSession.device_id, action: "volume", value: Number(e.target.value || 50) }),
        });
      } catch (err) { toast(err.message, "error"); }
    });
    $("#btnCastMute")?.addEventListener("click", async (e) => {
      if (!state.castSession?.device_id) return;
      const nextMute = e.currentTarget.dataset.muted !== "1";
      try {
        await apiFetch("/cast/control", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: state.castSession.device_id, action: "mute", value: nextMute }),
        });
        setTimeout(pollCastStatus, 300);
      } catch (err) { toast(err.message, "error"); }
    });

    $("#btnMobileMenu").addEventListener("click", () => {
      const isOpen = $("#sidebar")?.classList.contains("open");
      setMobileSidebar(!isOpen);
    });
    $("#btnCloseSidebar")?.addEventListener("click", () => setMobileSidebar(false));
    $("#sidebarBackdrop")?.addEventListener("click", () => setMobileSidebar(false));
    $("#btnThemeToggle").addEventListener("click", () => {
      cycleTheme();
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
    $("#btnSidebarPairAndroid").addEventListener("click", () => {
      setMobileSidebar(false);
      openAndroidPairingModal();
    });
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

    const waitForReconnect = async (probeBaseUrl, outEl, reloadPage) => {
      let reconnected = false;
      for (let attempt = 0; attempt < 25; attempt++) {
        await new Promise((r) => setTimeout(r, 1200));
        try {
          const probe = await fetch(`${probeBaseUrl}/setup/status`, { cache: "no-store" });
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
        toast("Updated & back online!", "success");
        if (reloadPage) {
          window.location.reload();
        } else {
          await loadSetupView();
        }
      } else if (outEl) {
        outEl.textContent += "\n⚠ Still starting up — click Refresh in a few seconds.";
      }
    };

    const dismissedUpdateKeys = new Set();
    let latestUpdateData = null;

    function openUpdateChangelogModal(data) {
      if (!data) return;
      const pc = data.node_name || "This PC";
      const changes = Array.isArray(data.changelog) && data.changelog.length
        ? data.changelog
        : (data.remote_subject ? [data.remote_subject] : ["Bug fixes and improvements"]);
      const listHtml = changes.map((c) => `<li style="margin:4px 0;">${esc(c)}</li>`).join("");

      openDialog("Update Available", `
        <div class="form-stack">
          <p style="margin:0;">A new version of <strong>HomeLAN Suite</strong> is available for <strong>${esc(pc)}</strong>.</p>
          <div class="info-box" style="margin:4px 0;">
            <strong>What's New</strong>
            <ul style="margin:8px 0 0 18px; padding:0;">${listHtml}</ul>
          </div>
          <div class="action-group" style="justify-content:flex-end; margin-top:6px;">
            <button type="button" id="btnModalUpdateLater" class="btn btn-ghost">Later</button>
            <button type="button" id="btnModalUpdateInstall" class="btn btn-primary">Install Update</button>
          </div>
        </div>`);

      $("#btnModalUpdateLater")?.addEventListener("click", () => closeModal("dialogModal"));
      $("#btnModalUpdateInstall")?.addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        closeModal("dialogModal");
        await runInstallLatestUpdate(btn);
      });
    }

    async function checkUpdateBanner(force = false, interactive = false) {
      const banner = $("#updateNotifyBanner");
      const msgEl = $("#updateBannerMsg");
      const dotEl = $("#topbarUpdateDot");
      const topBtn = $("#btnTopbarCheckUpdate");
      const targetNode = state.activeNodeId;
      if (interactive) toast("Checking for updates…", "info");
      try {
        const data = await apiFetch(`/setup/update-status?force=${force ? "true" : "false"}`);
        if (state.activeNodeId !== targetNode) return;
        latestUpdateData = data;
        const avail = !!data.update_available;
        if (dotEl) dotEl.classList.toggle("hidden", !avail);
        if (topBtn) {
          topBtn.title = avail
            ? `New version available for ${data.node_name || "this PC"} — Click to view what's new`
            : "Check for Updates";
        }
        const key = `${targetNode}:${data.remote_commit || ""}`;
        if (avail) {
          if (msgEl) {
            const pc = data.node_name || "This PC";
            const what = data.remote_subject ? ` — ${data.remote_subject}` : "";
            msgEl.innerHTML =
              `New version ready for <strong>${esc(pc)}</strong>${esc(what)}.`;
          }
          if (force) dismissedUpdateKeys.delete(key);
          if (banner && !dismissedUpdateKeys.has(key)) {
            banner.classList.remove("hidden");
            banner.dataset.updateKey = key;
          }
          if (interactive) {
            openUpdateChangelogModal(data);
          }
        } else {
          if (banner) banner.classList.add("hidden");
          if (interactive) {
            if (data.error) {
              toast(`Could not check updates on ${data.node_name || "this PC"}: ${data.error}`, "error");
            } else {
              toast(`✅ ${data.node_name || "This PC"} is on the latest version.`, "success");
            }
          }
        }
      } catch (err) {
        if (banner) banner.classList.add("hidden");
        if (dotEl) dotEl.classList.add("hidden");
        if (interactive) toast(`Could not check updates: ${err.message}`, "error");
      }
    }
    window.__homelanCheckUpdateBanner = checkUpdateBanner;

    const runInstallLatestUpdate = async (triggerBtn) => {
      const outEl = $("#setupUpdateOut");
      const banner = $("#updateNotifyBanner");
      const origHtml = triggerBtn ? triggerBtn.innerHTML : "";
      if (triggerBtn) {
        triggerBtn.disabled = true;
        triggerBtn.textContent = "⏳ Installing…";
      }
      if (outEl) {
        outEl.classList.remove("hidden");
        outEl.textContent = "Installing the latest HomeLAN Suite update…";
      }
      toast("Installing update…", "info");
      try {
        const res = await apiFetch("/setup/check-update", { method: "POST" });
        if (outEl) {
          outEl.classList.remove("hidden");
          outEl.textContent = res.updated
            ? "Update installed! Restarting HomeLAN Suite…"
            : "You are already on the latest version.";
        }
        if (res.updated && res.restarting) {
          if (banner) banner.classList.add("hidden");
          $("#topbarUpdateDot")?.classList.add("hidden");
          toast("Update installed! Restarting…", "success");
          await waitForReconnect(apiBase(), outEl, state.activeNodeId === "local");
          checkUpdateBanner(false, false);
        } else {
          if (banner) banner.classList.add("hidden");
          $("#topbarUpdateDot")?.classList.add("hidden");
          toast("✅ You are already on the latest version.", "success");
          if (state.view === "setup") await loadSetupView();
        }
      } catch (err) {
        if (outEl) {
          outEl.classList.remove("hidden");
          outEl.textContent = `Update failed: ${err.message}`;
        }
        toast(err.message, "error");
      } finally {
        if (triggerBtn) {
          triggerBtn.disabled = false;
          triggerBtn.innerHTML = origHtml;
        }
      }
    };

    const runRestartOnly = async (triggerBtn) => {
      const pin = ($("#setupPinInput")?.value || "").trim() || sessionStorage.getItem("hl_pin") || "";
      if (!pin) {
        toast("Enter your Security PIN below (default: 1234)", "error");
        $("#setupPinInput")?.focus();
        return;
      }
      const outEl = $("#setupUpdateOut");
      const origLabel = triggerBtn ? triggerBtn.textContent : "";
      if (triggerBtn) { triggerBtn.disabled = true; triggerBtn.textContent = "⏳ Restarting…"; }
      if (outEl) { outEl.classList.remove("hidden"); outEl.textContent = "Restarting HomeLAN Service…"; }
      try {
        await apiFetch("/setup/update-restart", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pin, pull: false, restart: true }),
        });
        sessionStorage.setItem("hl_pin", pin);
        toast("Restarting service… waiting to reconnect", "info");
        await waitForReconnect(apiBase(), outEl, state.activeNodeId === "local");
      } catch (err) {
        if (outEl) outEl.textContent = `Error: ${err.message}`;
        toast(err.message, "error");
      } finally {
        if (triggerBtn) { triggerBtn.disabled = false; triggerBtn.textContent = origLabel; }
      }
    };

    $("#btnTopbarCheckUpdate")?.addEventListener("click", () => checkUpdateBanner(true, true));
    $("#btnSetupCheckUpdate")?.addEventListener("click", () => checkUpdateBanner(true, true));
    $("#btnBannerChangelog")?.addEventListener("click", () => {
      if (latestUpdateData) openUpdateChangelogModal(latestUpdateData);
      else checkUpdateBanner(true, true);
    });
    $("#btnBannerInstallUpdate")?.addEventListener("click", (e) => runInstallLatestUpdate(e.currentTarget));
    $("#btnBannerDismissUpdate")?.addEventListener("click", () => {
      const banner = $("#updateNotifyBanner");
      if (banner) {
        if (banner.dataset.updateKey) dismissedUpdateKeys.add(banner.dataset.updateKey);
        banner.classList.add("hidden");
      }
    });
    $("#btnSetupRestartOnly")?.addEventListener("click", (e) => runRestartOnly(e.currentTarget));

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
      $("#btnViewGrid")?.classList.toggle("active", state.viewMode === "grid");
      $("#btnViewThumbs")?.classList.toggle("active", state.viewMode === "thumbs");
      $("#btnViewList")?.classList.toggle("active", state.viewMode === "list");
    };
    const setViewMode = (mode) => {
      state.viewMode = mode;
      localStorage.setItem("hl_viewMode", mode);
      syncViewBtns();
      renderFileList();
      if (state.twinPane) renderRightPaneFiles();
    };
    syncViewBtns();
    $("#btnViewGrid")?.addEventListener("click", () => setViewMode("grid"));
    $("#btnViewThumbs")?.addEventListener("click", () => setViewMode("thumbs"));
    $("#btnViewList")?.addEventListener("click", () => setViewMode("list"));

    // Tree View & Twin Pane (Norton Commander) Toggles & Controls
    $("#btnToggleTree")?.addEventListener("click", () => {
      if (state.twinPane) {
        const anyOpen = state.showTree || state.showRightTree;
        const nextShow = !anyOpen;
        setPaneTreeVisible("left", nextShow);
        setPaneTreeVisible("right", nextShow);
      } else {
        setPaneTreeVisible("left", !state.showTree);
      }
    });
    $("#btnLeftTree")?.addEventListener("click", () => {
      setActivePane("left");
      setPaneTreeVisible("left", !state.showTree);
    });
    $("#btnRightTree")?.addEventListener("click", () => {
      setActivePane("right");
      setPaneTreeVisible("right", !state.showRightTree);
    });
    $("#btnCloseLeftTree")?.addEventListener("click", () => setPaneTreeVisible("left", false));
    $("#btnCloseRightTree")?.addEventListener("click", () => setPaneTreeVisible("right", false));
    $("#btnRefreshTree")?.addEventListener("click", () => syncPaneTree("left", true));
    $("#btnRefreshRightTree")?.addEventListener("click", () => syncPaneTree("right", true));
    $("#leftTreeDriveSelect")?.addEventListener("change", (e) => {
      setActivePane("left");
      $("#fileSearchInput").value = "";
      loadDirectory(e.target.value, "");
    });
    $("#rightTreeDriveSelect")?.addEventListener("change", (e) => {
      setActivePane("right");
      loadRightPane(e.target.value, "");
    });
    $("#btnToggleTwin")?.addEventListener("click", () => setTwinPane(!state.twinPane));
    $("#paneLeft")?.addEventListener("mousedown", () => setActivePane("left"));
    $("#paneRight")?.addEventListener("mousedown", () => setActivePane("right"));

    $("#leftDriveSelect")?.addEventListener("change", (e) => {
      setActivePane("left");
      $("#fileSearchInput").value = "";
      loadDirectory(e.target.value, "");
    });
    $("#btnLeftRoot")?.addEventListener("click", () => {
      setActivePane("left");
      if (state.activeRootId) loadDirectory(state.activeRootId, "");
    });
    $("#btnLeftUp")?.addEventListener("click", () => {
      setActivePane("left");
      navigatePaneUp("left");
    });
    $("#btnLeftRefresh")?.addEventListener("click", () => {
      setActivePane("left");
      loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
    });
    $("#btnLeftSync")?.addEventListener("click", () => syncPaneToOpposite("left"));

    $("#rightDriveSelect")?.addEventListener("change", (e) => {
      setActivePane("right");
      loadRightPane(e.target.value, "");
    });
    $("#btnRightRoot")?.addEventListener("click", () => {
      setActivePane("right");
      if (state.rightPane.rootId) loadRightPane(state.rightPane.rootId, "");
    });
    $("#btnRightUp")?.addEventListener("click", () => {
      setActivePane("right");
      navigatePaneUp("right");
    });
    $("#btnRightRefresh")?.addEventListener("click", () => {
      setActivePane("right");
      loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
    });
    $("#btnRightSync")?.addEventListener("click", () => syncPaneToOpposite("right"));

    $("#btnCopyToRight")?.addEventListener("click", () => promptNcTransfer("left", "right", "copy"));
    $("#btnMoveToRight")?.addEventListener("click", () => promptNcTransfer("left", "right", "move"));
    $("#btnCopyToLeft")?.addEventListener("click", () => promptNcTransfer("right", "left", "copy"));
    $("#btnMoveToLeft")?.addEventListener("click", () => promptNcTransfer("right", "left", "move"));

    // Classic Norton Commander Function Key Bar buttons
    $$("#ncFnBar [data-nc-fn]").forEach((btn) => {
      btn.addEventListener("click", (e) => runNcFunctionKey(btn.dataset.ncFn, e.shiftKey));
    });
    $("#btnNcStyleToggle")?.addEventListener("click", () => {
      cycleTheme();
    });

    // Cross-pane drag-and-drop & right-click on Right Twin Pane
    const rCanvas = $("#rightFileCanvas");
    if (rCanvas) {
      rCanvas.addEventListener("dragover", (e) => {
        if (!e.dataTransfer?.types?.includes("application/x-homelan-rel")) return;
        e.preventDefault();
        rCanvas.classList.add("drag-over-pane");
      });
      rCanvas.addEventListener("dragleave", () => rCanvas.classList.remove("drag-over-pane"));
      rCanvas.addEventListener("drop", async (e) => {
        if (!e.dataTransfer?.types?.includes("application/x-homelan-rel")) return;
        e.preventDefault();
        rCanvas.classList.remove("drag-over-pane");
        const srcPane = e.dataTransfer.getData("application/x-homelan-src-pane");
        if (srcPane !== "left") return;
        let paths = [];
        try { paths = JSON.parse(e.dataTransfer.getData("application/x-homelan-rel") || "[]"); } catch { return; }
        await transferBetweenPanes("left", "right", e.ctrlKey ? "copy" : "move", paths);
      });
      rCanvas.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        setActivePane("right");
        const targetEl = e.target.closest("[data-rrel]");
        if (targetEl && targetEl.dataset.isParent !== "true") {
          const item = state.rightPane.items.find((x) => x.rel_path === targetEl.dataset.rrel);
          if (item) {
            openRightItemContextMenu(e.clientX, e.clientY, item, getNcSortedRows("right"));
            return;
          }
        }
        renderContextMenu(e.clientX, e.clientY, [
          { header: "Right Pane" },
          { icon: "+", label: "New Folder (F7)", action: () => openNewFolderDialog("right") },
          { icon: "↻", label: "Refresh Right Pane", action: () => loadRightPane(state.rightPane.rootId, state.rightPane.relPath) },
          { icon: "⇄", label: "Swap Left & Right Panes (F9)", action: () => swapTwinPanes() },
          { icon: "=", label: "Sync Left Pane Here", action: () => syncPaneToOpposite("right") },
          { sep: true },
          { icon: "←", label: "Copy to Left Pane (F5)", action: () => promptNcTransfer("right", "left", "copy") },
          { icon: "←", label: "Move to Left Pane (F6)", action: () => promptNcTransfer("right", "left", "move") },
          { sep: true },
          { icon: "◫", label: "Quit Twin Commander (F10)", action: () => setTwinPane(false) },
        ]);
      });
    }

    // Apply persisted Tree / Twin preferences cleanly on wide screens
    if (state.showTree && window.innerWidth > 640) setPaneTreeVisible("left", true);
    else if (state.showTree) state.showTree = false;
    if (state.showRightTree && window.innerWidth > 820) setPaneTreeVisible("right", true);
    else if (state.showRightTree) state.showRightTree = false;
    if (state.twinPane && window.innerWidth > 720) setTwinPane(true);
    else if (state.twinPane) state.twinPane = false;
    syncToolbarTreeBtn();
    $("#sortSelect").addEventListener("change", (e) => {
      state.sortBy = e.target.value;
      renderFileList();
      if (state.twinPane) renderRightPaneFiles();
    });
    $("#btnSortDir").addEventListener("click", () => {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      $("#btnSortDir").textContent = state.sortDir === "asc" ? "▲" : "▼";
      renderFileList();
      if (state.twinPane) renderRightPaneFiles();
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
      if (e.dataTransfer?.types?.includes("application/x-homelan-rel")) return;
      e.preventDefault();
      dragDepth++;
      $("#dropOverlay").classList.remove("hidden");
    });
    dz.addEventListener("dragover", (e) => {
      if (e.dataTransfer?.types?.includes("application/x-homelan-rel")) {
        e.preventDefault();
        dz.classList.add("drag-over-pane");
        return;
      }
      e.preventDefault();
    });
    dz.addEventListener("dragleave", (e) => {
      if (e.dataTransfer?.types?.includes("application/x-homelan-rel")) {
        dz.classList.remove("drag-over-pane");
        return;
      }
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) $("#dropOverlay").classList.add("hidden");
    });
    dz.addEventListener("drop", async (e) => {
      if (e.dataTransfer?.types?.includes("application/x-homelan-rel")) {
        dz.classList.remove("drag-over-pane");
        const srcPane = e.dataTransfer.getData("application/x-homelan-src-pane");
        if (srcPane === "right") {
          e.preventDefault();
          let paths = [];
          try { paths = JSON.parse(e.dataTransfer.getData("application/x-homelan-rel") || "[]"); } catch { return; }
          await transferBetweenPanes("right", "left", e.ctrlKey ? "copy" : "move", paths);
        }
        return;
      }
      e.preventDefault();
      dragDepth = 0;
      $("#dropOverlay").classList.add("hidden");
      if (e.dataTransfer?.files?.length) uploadFileList(e.dataTransfer.files);
    });

    // Native-style File Manager Right-Click Context Menu (replaces browser context menu in file canvas)
    dz.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const targetEl = e.target.closest(".file-card[data-rel], tbody tr[data-rel]");
      const item = targetEl ? state.items.find((x) => x.rel_path === targetEl.dataset.rel) : null;
      openFileContextMenu(e.clientX, e.clientY, item || null);
    });
    dz.addEventListener("scroll", closeContextMenu, { passive: true });

    // Left Sidebar Right-Click Context Menu (Drives, Cloud Drives, LAN Machines & Disk Tools)
    const sb = $("#sidebar");
    if (sb) {
      sb.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const driveEl = e.target.closest(".drive-item[data-root-id]");
        if (driveEl) {
          const drive = state.drives.find((d) => d.id === driveEl.dataset.rootId);
          if (drive) {
            openDriveContextMenu(e.clientX, e.clientY, drive);
            return;
          }
        }
        const nodeEl = e.target.closest(".node-item[data-node-id]");
        if (nodeEl) {
          const dev = state.devices.find((d) => d.id === nodeEl.dataset.nodeId);
          if (dev) {
            openNodeContextMenu(e.clientX, e.clientY, dev);
            return;
          }
        }
        openSidebarBgContextMenu(e.clientX, e.clientY);
      });
      sb.addEventListener("scroll", closeContextMenu, { passive: true });
    }

    document.addEventListener("click", (e) => {
      if (!e.target.closest("#contextMenu")) closeContextMenu();
    });
    window.addEventListener("resize", closeContextMenu);

    // New folder & Folder Terminal
    $("#btnOpenTerminal").addEventListener("click", openFolderTerminalDialog);
    $("#btnNewFolder").addEventListener("click", openNewFolderDialog);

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
    $("#btnSelCopy").addEventListener("click", () => copyItemsToClip(state.selected, "copy"));
    $("#btnSelCut").addEventListener("click", () => copyItemsToClip(state.selected, "move"));
    $("#btnPaste").addEventListener("click", () => pasteClipboard());
    $("#btnSelCompress").addEventListener("click", openCompressDialog);
    $("#btnSelDelete").addEventListener("click", () => {
      promptDeleteItems(Array.from(state.selected));
    });
    $("#btnSelDownload").addEventListener("click", () => downloadItems(state.selected));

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
    $("#btnScanMedia")?.addEventListener("click", () => {
      if (state.mediaMode === "player") loadMusicPlayerHub(true);
      else loadDriveMediaScan();
    });

    $("#btnRescanMediaServer")?.addEventListener("click", async () => {
      const btn = $("#btnRescanMediaServer");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ Rescanning…"; }
      try {
        const res = await apiFetch("/media/server/rescan", { method: "POST" });
        const st = res.stats || {};
        toast(`Media Server rescanned: ${st.audio || 0} audio, ${st.video || 0} videos, ${st.with_art || 0} with album art`, "success");
        await loadMediaHub(true);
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
        if (state.mediaMode !== "player" && state.mediaMode !== "drive" && state.mediaMode !== "consolidate") {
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
    $("#btnPreviewOpenWith")?.addEventListener("click", () => {
      if (state.previewCurrentItem?.item) {
        openWithAppDialog(state.previewCurrentItem.item, state.previewCurrentItem.rootId);
      }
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
        if (state.sleepEndOfTrack) {
          clearSleepTimer();
          toast("Sleep timer: paused at end of track", "info");
          syncAudioUI();
          return;
        }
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
      const inInput = Boolean(e.target.closest("input, textarea, select"));
      const modalOpen = !$("#previewModal").classList.contains("hidden") || !$("#dialogModal").classList.contains("hidden");

      if (e.key === "Escape") {
        const hadCtx = !$("#contextMenu")?.classList.contains("hidden");
        closeContextMenu();
        closeCrumbDropdown();
        setMobileSidebar(false);
        if (modalOpen) {
          closeModal("previewModal");
          closeModal("dialogModal");
        } else if (!hadCtx && state.twinPane && state.activePane === "right" && state.rightPane.selected.size) {
          state.rightPane.selected.clear();
          renderNcPane("right");
        } else if (!hadCtx && state.selected.size) {
          state.selected.clear();
          updateSelectionBar();
          syncSelectionClasses();
        }
        return;
      }

      if (state.view === "files" && !inInput && !modalOpen) {
        const mod = e.ctrlKey || e.metaKey;

        // Classic Norton Commander keyboard navigation & function keys in Twin Pane mode
        if (state.twinPane) {
          const pane = state.activePane;
          const ctx = getNcPaneContext(pane);
          const rows = getNcSortedRows(pane);
          if (e.key === "Tab") {
            e.preventDefault();
            setActivePane(pane === "left" ? "right" : "left");
            return;
          }
          if (e.altKey && e.key === "F1") {
            e.preventDefault();
            setActivePane("left");
            $("#leftDriveSelect")?.focus();
            return;
          }
          if (e.altKey && e.key === "F2") {
            e.preventDefault();
            setActivePane("right");
            $("#rightDriveSelect")?.focus();
            return;
          }
          if (mod && e.key.toLowerCase() === "u") {
            e.preventDefault();
            swapTwinPanes();
            return;
          }
          if (mod && e.key.toLowerCase() === "r") {
            e.preventDefault();
            if (pane === "right") loadRightPane(state.rightPane.rootId, state.rightPane.relPath);
            else loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
            return;
          }
          if (e.key === "ArrowDown" && rows.length) {
            e.preventDefault();
            ctx.setCursor(Math.min(rows.length - 1, ctx.cursor + 1));
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "ArrowUp" && rows.length) {
            e.preventDefault();
            ctx.setCursor(Math.max(0, ctx.cursor - 1));
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "Home" && rows.length) {
            e.preventDefault();
            ctx.setCursor(0);
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "End" && rows.length) {
            e.preventDefault();
            ctx.setCursor(rows.length - 1);
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "PageDown" && rows.length) {
            e.preventDefault();
            ctx.setCursor(Math.min(rows.length - 1, ctx.cursor + 12));
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "PageUp" && rows.length) {
            e.preventDefault();
            ctx.setCursor(Math.max(0, ctx.cursor - 12));
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "Enter" && rows[ctx.cursor]) {
            e.preventDefault();
            openNcItem(pane, rows[ctx.cursor], rows);
            return;
          }
          if ((e.key === "Insert" || e.key === " ") && rows[ctx.cursor]) {
            e.preventDefault();
            const cur = rows[ctx.cursor];
            if (!cur.isParent) {
              if (ctx.selected.has(cur.rel_path)) ctx.selected.delete(cur.rel_path);
              else ctx.selected.add(cur.rel_path);
              const tr = ctx.container?.querySelector(`tbody tr[data-nc-idx="${ctx.cursor}"]`);
              if (tr) {
                const marked = ctx.selected.has(cur.rel_path);
                tr.classList.toggle("nc-marked", marked);
                const cb = tr.querySelector(".nc-check");
                if (cb) cb.checked = marked;
              }
              if (!ctx.isRight) updateSelectionBar();
            }
            if (ctx.cursor < rows.length - 1) ctx.setCursor(ctx.cursor + 1);
            updateNcCursorDom(pane, true);
            return;
          }
          if (e.key === "Backspace") {
            e.preventDefault();
            navigatePaneUp(pane);
            return;
          }
          if (/^F([3-9]|10)$/.test(e.key)) {
            e.preventDefault();
            runNcFunctionKey(e.key.toLowerCase(), e.shiftKey);
            return;
          }
          if (e.key === "F2" && rows[ctx.cursor] && !rows[ctx.cursor].isParent) {
            e.preventDefault();
            promptRename(rows[ctx.cursor].rel_path, rows[ctx.cursor].name, pane);
            return;
          }
          if (e.key === "Delete") {
            e.preventDefault();
            runNcFunctionKey("f8", false);
            return;
          }
          if (mod && e.key.toLowerCase() === "a") {
            e.preventDefault();
            ctx.items.forEach((it) => ctx.selected.add(it.rel_path));
            if (!ctx.isRight) updateSelectionBar();
            renderNcPane(pane);
            return;
          }
        }

        if (e.altKey) {
          if (e.key === "ArrowLeft") { e.preventDefault(); navigateHistory(-1); return; }
          if (e.key === "ArrowRight") { e.preventDefault(); navigateHistory(1); return; }
          if (e.key === "ArrowUp") { e.preventDefault(); navigateUp(); return; }
        }
        if (mod && e.key.toLowerCase() === "a") {
          e.preventDefault();
          state.items.forEach((it) => state.selected.add(it.rel_path));
          updateSelectionBar();
          syncSelectionClasses();
          return;
        }
        if (mod && e.key.toLowerCase() === "c" && state.selected.size) {
          e.preventDefault();
          copyItemsToClip(state.selected, "copy");
          return;
        }
        if (mod && e.key.toLowerCase() === "x" && state.selected.size) {
          e.preventDefault();
          copyItemsToClip(state.selected, "move");
          return;
        }
        if (mod && e.key.toLowerCase() === "v" && state.clipboard?.items?.length) {
          e.preventDefault();
          pasteClipboard();
          return;
        }
        if (mod && e.shiftKey && e.key.toLowerCase() === "n") {
          e.preventDefault();
          openNewFolderDialog();
          return;
        }
        if (e.key === "F2" && state.selected.size === 1) {
          e.preventDefault();
          const rel = Array.from(state.selected)[0];
          const it = state.items.find((x) => x.rel_path === rel);
          if (it) promptRename(it.rel_path, it.name);
          return;
        }
        if (e.key === "Delete" && state.selected.size) {
          e.preventDefault();
          const sel = Array.from(state.selected);
          const single = sel.length === 1 ? state.items.find((x) => x.rel_path === sel[0])?.name || "" : "";
          promptDeleteItems(sel, single);
          return;
        }
        if (e.key === "Backspace" && state.currentRelPath) {
          e.preventDefault();
          navigateUp();
          return;
        }
        if (e.key === "F5") {
          e.preventDefault();
          loadDirectory(state.activeRootId, state.currentRelPath, { pushHistory: false });
          return;
        }
      }

      if (!$("#previewModal").classList.contains("hidden")) {
        if (state.audioModalOpen && !inInput) {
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
    applyTheme(localStorage.getItem("hl_theme_v2") || "nc");
    wireEvents();
    await loadLocalInfo();
    await loadDevices();
    await loadDrives(false);

    // Periodic lightweight refresh of live peers, system stats & update notifications
    setInterval(loadDevices, 8000);
    setInterval(loadLocalInfo, 20000);
    setTimeout(() => window.__homelanCheckUpdateBanner?.(false, false), 1500);
    setInterval(() => window.__homelanCheckUpdateBanner?.(false, false), 600000);
  }

  init();
})();
