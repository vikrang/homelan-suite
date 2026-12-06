package com.homelan.suite.ui

import android.app.Application
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.homelan.suite.data.DeviceRepository
import com.homelan.suite.model.AppSettings
import com.homelan.suite.model.DeviceKind
import com.homelan.suite.model.DeviceRuntimeState
import com.homelan.suite.model.DeviceStatus
import com.homelan.suite.model.NodeStats
import com.homelan.suite.model.DirectoryListing
import com.homelan.suite.model.DiskHealthReport
import com.homelan.suite.model.FileEntry
import com.homelan.suite.model.PhoneNetworkInfo
import com.homelan.suite.model.PowerAction
import com.homelan.suite.model.PrintersReport
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.ScanDiskResult
import com.homelan.suite.model.ScannedHost
import com.homelan.suite.model.StorageDrive
import com.homelan.suite.network.HomeLanApiClient
import com.homelan.suite.network.LanDiscoveryService
import com.homelan.suite.network.WolEngine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class NavTab(val label: String) {
    DASHBOARD("Home"),
    SCANNER("IP Scan"),
    FILES("Files"),
    DISKS("Disks"),
    PRINTERS("Printers"),
}

data class HomeLanUiState(
    val activeTab: NavTab = NavTab.DASHBOARD,
    val phoneNetwork: PhoneNetworkInfo = PhoneNetworkInfo("Detecting…", "", "255.255.255.255", false, false),
    val devices: List<SavedDevice> = emptyList(),
    val runtime: Map<String, DeviceRuntimeState> = emptyMap(),
    val selectedDeviceId: String? = null,
    val settings: AppSettings = AppSettings(),
    val snackbarMessage: String? = null,
    // Embedded full web portal mode
    val webSuiteDeviceId: String? = null,
    val webSuiteUrl: String? = null,
    // IP Scanner
    val isScanning: Boolean = false,
    val scanProgress: Float = 0f,
    val scannedHosts: List<ScannedHost> = emptyList(),
    // Files
    val drives: List<StorageDrive> = emptyList(),
    val drivesLoading: Boolean = false,
    val currentRootId: String = "",
    val currentRelPath: String = "",
    val listing: DirectoryListing? = null,
    val searchResults: List<FileEntry>? = null,
    val filesLoading: Boolean = false,
    val filesError: String? = null,
    val scriptOutput: String? = null,
    val isRunningScript: Boolean = false,
    // Disks & ScanDisk
    val diskHealth: DiskHealthReport? = null,
    val diskHealthLoading: Boolean = false,
    val isRunningScanDisk: Boolean = false,
    val scanDiskResult: ScanDiskResult? = null,
    // Printers
    val printersReport: PrintersReport? = null,
    val printersLoading: Boolean = false,
    val pendingPrintPrinterName: String = "",
) {
    val selectedDevice: SavedDevice?
        get() = devices.firstOrNull { it.id == selectedDeviceId && !it.isPrinter }
            ?: devices.firstOrNull { !it.isPrinter && runtime[it.id]?.isOnline == true }
            ?: devices.firstOrNull { !it.isPrinter }
            ?: devices.firstOrNull()

    val savedPrinters: List<SavedDevice>
        get() = devices.filter { it.isPrinter }

    val selectedRuntime: DeviceRuntimeState?
        get() = selectedDevice?.let { runtime[it.id] }

    val activeBaseUrl: String
        get() = selectedRuntime?.activeBaseUrl?.takeIf { it.isNotBlank() }
            ?: selectedDevice?.lanBaseUrl()?.takeIf { it.isNotBlank() }
            ?: selectedDevice?.remoteBaseUrl().orEmpty()
}

class HomeLanViewModel(application: Application) : AndroidViewModel(application) {
    private val appContext = application.applicationContext
    private val repository = DeviceRepository(appContext)
    val apiClient = HomeLanApiClient()

    private val _uiState = MutableStateFlow(HomeLanUiState())
    val uiState: StateFlow<HomeLanUiState> = _uiState.asStateFlow()

    private val bootJobs = mutableMapOf<String, Job>()
    private var scanJob: Job? = null

    init {
        val loadedDevices = repository.loadDevices()
        val loadedSettings = repository.loadSettings()
        val netInfo = LanDiscoveryService.getPhoneNetworkInfo(appContext)
        _uiState.update {
            it.copy(
                devices = loadedDevices,
                settings = loadedSettings,
                phoneNetwork = netInfo,
                selectedDeviceId = loadedDevices.firstOrNull()?.id,
            )
        }
        startUdpDiscoveryListener()
        startPeriodicHealthMonitor()
        refreshAllDevices()
    }

    fun selectTab(tab: NavTab) {
        _uiState.update { it.copy(activeTab = tab) }
        val activeUrl = _uiState.value.activeBaseUrl
        when (tab) {
            NavTab.FILES -> if (activeUrl.isNotBlank() && _uiState.value.drives.isEmpty()) loadDrivesAndFiles()
            NavTab.DISKS -> if (activeUrl.isNotBlank()) {
                loadDrives()
                loadDiskHealth()
            }
            NavTab.PRINTERS -> if (activeUrl.isNotBlank()) loadPrinters()
            else -> Unit
        }
    }

    fun selectDevice(deviceId: String) {
        _uiState.update {
            it.copy(
                selectedDeviceId = deviceId,
                drives = emptyList(),
                listing = null,
                searchResults = null,
                currentRootId = "",
                currentRelPath = "",
                diskHealth = null,
                scanDiskResult = null,
                printersReport = null,
            )
        }
        val state = _uiState.value
        val rt = state.runtime[deviceId]
        if (rt?.isOnline == true) {
            when (state.activeTab) {
                NavTab.FILES -> loadDrivesAndFiles()
                NavTab.DISKS -> {
                    loadDrives()
                    loadDiskHealth()
                }
                NavTab.PRINTERS -> loadPrinters()
                else -> Unit
            }
        }
    }

    fun showMessage(msg: String) {
        _uiState.update { it.copy(snackbarMessage = msg) }
    }

    fun consumeMessage() {
        _uiState.update { it.copy(snackbarMessage = null) }
    }

    fun openWebSuite(device: SavedDevice) {
        val rt = _uiState.value.runtime[device.id]
        val url = rt?.activeBaseUrl?.takeIf { it.isNotBlank() }
            ?: device.lanBaseUrl().takeIf { it.isNotBlank() }
            ?: device.remoteBaseUrl()
        if (url.isBlank()) {
            showMessage("No IP or Remote URL configured for ${device.name}")
            return
        }
        _uiState.update {
            it.copy(
                selectedDeviceId = device.id,
                webSuiteDeviceId = device.id,
                webSuiteUrl = url,
            )
        }
    }

    fun closeWebSuite() {
        _uiState.update { it.copy(webSuiteDeviceId = null, webSuiteUrl = null) }
    }

    // -------------------- UDP Discovery & Auto-Sync --------------------

    private fun startUdpDiscoveryListener() {
        viewModelScope.launch {
            LanDiscoveryService.listenForUdpBeacons(
                context = appContext,
                discoveryPort = _uiState.value.settings.discoveryPort,
            ) { discovered ->
                var updated = _uiState.value.devices
                for (d in discovered) {
                    updated = repository.upsertDiscovered(updated, d)
                }
                val firstOnline = discovered.firstOrNull { it.isHomeLan && it.lanIp.isNotBlank() }
                _uiState.update { state ->
                    state.copy(
                        devices = updated,
                        selectedDeviceId = state.selectedDeviceId ?: updated.firstOrNull()?.id,
                    )
                }
                if (firstOnline != null) {
                    val match = updated.firstOrNull { it.id == firstOnline.id || it.mac.equals(firstOnline.mac, true) }
                    if (match != null) {
                        probeSingleDevice(match, syncPeers = true)
                    }
                }
            }
        }
    }

    private fun startPeriodicHealthMonitor() {
        viewModelScope.launch {
            while (isActive) {
                delay(12_000)
                val netInfo = LanDiscoveryService.getPhoneNetworkInfo(appContext)
                _uiState.update { it.copy(phoneNetwork = netInfo) }
                refreshAllDevices(silent = true)
            }
        }
    }

    fun refreshAllDevices(silent: Boolean = false) {
        val netInfo = LanDiscoveryService.getPhoneNetworkInfo(appContext)
        _uiState.update { it.copy(phoneNetwork = netInfo) }
        val devs = _uiState.value.devices
        for (dev in devs) {
            val curr = _uiState.value.runtime[dev.id]?.status
            if (curr == DeviceStatus.BOOTING || curr == DeviceStatus.SHUTTING_DOWN) continue
            probeSingleDevice(dev, syncPeers = !silent)
        }
    }

    fun probeSingleDevice(device: SavedDevice, syncPeers: Boolean = false) {
        viewModelScope.launch {
            // Network Printers (e.g. Brother MFC/HL/DCP): check active print ports 9100/631 vs Deep Sleep
            if (device.isPrinter) {
                val (active, note) = LanDiscoveryService.probePrinterActiveState(device.lanIp)
                _uiState.update { state ->
                    val curr = state.runtime[device.id]
                    if (curr?.status == DeviceStatus.BOOTING) {
                        state
                    } else {
                        val newRt = state.runtime.toMutableMap()
                        newRt[device.id] = DeviceRuntimeState(
                            status = if (active) DeviceStatus.PRINTER_ACTIVE else DeviceStatus.PRINTER_DEEP_SLEEP,
                            activeBaseUrl = if (device.lanIp.isNotBlank()) "http://${device.lanIp}" else "",
                            viaRemote = false,
                            stats = null,
                            statusNote = note,
                            lastCheckedMs = System.currentTimeMillis(),
                        )
                        state.copy(runtime = newRt)
                    }
                }
                return@launch
            }

            val lanUrl = device.lanBaseUrl()
            val remoteUrl = device.remoteBaseUrl()

            // Stage 1: Try HomeLAN Suite API on saved port AND fallback ports (8095, 8090, 8096) on LAN
            var stats: NodeStats? = null
            var activeUrl = ""
            var discoveredPort = device.port
            var viaRemote = false

            val cleanLanIp = device.lanIp.trim()
            if (cleanLanIp.isNotBlank()) {
                val candidateUrls = if (cleanLanIp.startsWith("http://") || cleanLanIp.startsWith("https://")) {
                    listOf(cleanLanIp.trimEnd('/') to device.port)
                } else {
                    listOf(device.port, 8095, 8090, 8096)
                        .filter { it > 0 }
                        .distinct()
                        .map { p -> "http://$cleanLanIp:$p" to p }
                }
                for ((url, p) in candidateUrls) {
                    val res = runCatching { apiClient.probeNode(url) }.getOrNull()
                    if (res != null && res.nodeId.isNotBlank()) {
                        stats = res
                        activeUrl = url
                        discoveredPort = p
                        break
                    }
                }
            }

            if (stats == null && remoteUrl.isNotBlank()) {
                stats = runCatching { apiClient.probeNode(remoteUrl) }.getOrNull()
                if (stats != null) {
                    activeUrl = remoteUrl
                    viaRemote = true
                }
            }

            if (stats != null) {
                // Keep device MAC, OS, and live HomeLAN port updated from probe
                val needsMetaUpdate = (stats.mac.isNotBlank() && device.mac.isBlank()) ||
                    (device.os == "Unknown" && stats.os.isNotBlank()) ||
                    (!viaRemote && discoveredPort != device.port) ||
                    !device.isHomeLan
                if (needsMetaUpdate) {
                    val merged = repository.upsertDiscovered(
                        _uiState.value.devices,
                        device.copy(
                            mac = stats.mac.ifBlank { device.mac },
                            os = stats.os.ifBlank { device.os },
                            port = if (!viaRemote) discoveredPort else device.port,
                            isHomeLan = true,
                        ),
                    )
                    _uiState.update { it.copy(devices = merged) }
                }

                _uiState.update { state ->
                    val newRt = state.runtime.toMutableMap()
                    newRt[device.id] = DeviceRuntimeState(
                        status = if (viaRemote) DeviceStatus.ONLINE_REMOTE else DeviceStatus.ONLINE_LAN,
                        activeBaseUrl = activeUrl,
                        viaRemote = viaRemote,
                        stats = stats,
                        statusNote = if (viaRemote) "Booted · Connected via Remote" else "Booted · Connected via Home LAN",
                        lastCheckedMs = System.currentTimeMillis(),
                    )
                    state.copy(
                        runtime = newRt,
                        selectedDeviceId = state.selectedDeviceId ?: device.id,
                    )
                }

                // Pull peer devices list so offline desktops' MACs are always cached on the phone
                if (syncPeers) {
                    runCatching { apiClient.getDevices(activeUrl) }.onSuccess { peerList ->
                        var currentList = _uiState.value.devices
                        for (peer in peerList) {
                            currentList = repository.upsertDiscovered(currentList, peer)
                        }
                        _uiState.update { it.copy(devices = currentList) }
                    }
                }
                return@launch
            }

            // Stage 2: HomeLAN API didn't answer — check if PC is ALREADY BOOTED on LAN (SMB/RDP/SSH/Ping)
            val (lanBooted, viaService) = LanDiscoveryService.probePcLanReachable(device.lanIp)
            val (remoteBooted, remoteSvc) = if (!lanBooted && device.remoteHost.isNotBlank()) {
                val hostOnly = device.remoteHost.removePrefix("http://").removePrefix("https://").substringBefore("/").substringBefore(":")
                LanDiscoveryService.probePcLanReachable(hostOnly)
            } else {
                false to ""
            }

            _uiState.update { state ->
                val curr = state.runtime[device.id]
                if (curr?.status == DeviceStatus.BOOTING || curr?.status == DeviceStatus.SHUTTING_DOWN) {
                    state
                } else {
                    val newRt = state.runtime.toMutableMap()
                    newRt[device.id] = if (lanBooted || remoteBooted) {
                        val via = if (lanBooted) viaService else remoteSvc
                        DeviceRuntimeState(
                            status = DeviceStatus.ONLINE_NO_SUITE,
                            activeBaseUrl = "",
                            viaRemote = !lanBooted,
                            stats = null,
                            statusNote = "Desktop is ON ($via), but HomeLAN port ${device.port}/8095 didn't answer — start suite or allow Firewall on this PC",
                            lastCheckedMs = System.currentTimeMillis(),
                        )
                    } else {
                        DeviceRuntimeState(
                            status = DeviceStatus.OFFLINE,
                            activeBaseUrl = "",
                            viaRemote = false,
                            stats = null,
                            statusNote = "Offline / Powered off",
                            lastCheckedMs = System.currentTimeMillis(),
                        )
                    }
                    state.copy(runtime = newRt)
                }
            }
        }
    }

    // -------------------- MUST-HAVE: Boot (Wake-on-LAN) & Boot+Login --------------------

    fun wakeDevice(device: SavedDevice, autoOpenSuite: Boolean = false) {
        if (device.isPrinter) {
            wakePrinterDevice(device)
            return
        }

        val currentRt = _uiState.value.runtime[device.id]
        if (currentRt?.isBootedOrActive == true) {
            showMessage("${device.name} is already booted and online.")
            return
        }

        if (device.mac.isBlank()) {
            showMessage("Add a MAC address for ${device.name} first to use Wake-on-LAN.")
            return
        }

        bootJobs[device.id]?.cancel()
        bootJobs[device.id] = viewModelScope.launch {
            _uiState.update { state ->
                val map = state.runtime.toMutableMap()
                map[device.id] = DeviceRuntimeState(
                    status = DeviceStatus.BOOTING,
                    statusNote = "Sending Wake-on-LAN Magic Packet…",
                )
                state.copy(runtime = map)
            }

            // Build list of possible remote relays: global relay + any currently online HomeLAN peer
            val stateNow = _uiState.value
            val relays = buildList {
                if (stateNow.settings.globalRelayUrl.isNotBlank()) add(stateNow.settings.globalRelayUrl)
                stateNow.devices.forEach { other ->
                    if (other.id != device.id) {
                        val rt = stateNow.runtime[other.id]
                        if (rt?.isOnline == true && rt.activeBaseUrl.isNotBlank()) {
                            add(rt.activeBaseUrl)
                        }
                    }
                }
            }

            val wolResult = WolEngine.wakeDevice(appContext, device, relays, apiClient)
            showMessage(wolResult.message)

            if (!wolResult.success) {
                _uiState.update { state ->
                    val map = state.runtime.toMutableMap()
                    map[device.id] = DeviceRuntimeState(
                        status = DeviceStatus.OFFLINE,
                        statusNote = "WOL failed — check Wi-Fi or Remote Relay",
                    )
                    state.copy(runtime = map)
                }
                return@launch
            }

            // Poll for up to 90 seconds until HomeLAN Suite boots up on the desktop
            val maxAttempts = 36
            for (attempt in 1..maxAttempts) {
                val elapsed = attempt * 2.5
                _uiState.update { state ->
                    val map = state.runtime.toMutableMap()
                    map[device.id] = DeviceRuntimeState(
                        status = DeviceStatus.BOOTING,
                        statusNote = "Booting… waiting for HomeLAN Suite (${elapsed.toInt()}s)",
                    )
                    state.copy(runtime = map)
                }

                val lanUrl = device.lanBaseUrl()
                val remoteUrl = device.remoteBaseUrl()
                var stats = if (lanUrl.isNotBlank()) runCatching { apiClient.probeNode(lanUrl) }.getOrNull() else null
                var activeUrl = if (stats != null) lanUrl else ""
                var viaRemote = false

                if (stats == null && remoteUrl.isNotBlank()) {
                    stats = runCatching { apiClient.probeNode(remoteUrl) }.getOrNull()
                    if (stats != null) {
                        activeUrl = remoteUrl
                        viaRemote = true
                    }
                }

                if (stats != null) {
                    _uiState.update { state ->
                        val map = state.runtime.toMutableMap()
                        map[device.id] = DeviceRuntimeState(
                            status = if (viaRemote) DeviceStatus.ONLINE_REMOTE else DeviceStatus.ONLINE_LAN,
                            activeBaseUrl = activeUrl,
                            viaRemote = viaRemote,
                            stats = stats,
                            statusNote = "Online!",
                            lastCheckedMs = System.currentTimeMillis(),
                        )
                        state.copy(runtime = map, selectedDeviceId = device.id)
                    }
                    showMessage("${device.name} is now ONLINE!")
                    if (autoOpenSuite) {
                        openWebSuite(device)
                    }
                    return@launch
                }

                // Re-send a gentle WOL burst at ~15s in case BIOS missed the first packet
                if (attempt == 6) {
                    WolEngine.wakeDevice(appContext, device, relays, apiClient)
                }
                delay(2500)
            }

            _uiState.update { state ->
                val map = state.runtime.toMutableMap()
                map[device.id] = DeviceRuntimeState(
                    status = DeviceStatus.OFFLINE,
                    statusNote = "No response after 90s. Check BIOS WOL / auto-start.",
                )
                state.copy(runtime = map)
            }
            showMessage("${device.name} didn't answer within 90s. Verify Ethernet WOL & auto-start on PC.")
        }
    }

    private fun buildRelayUrls(excludeDeviceId: String = ""): List<String> {
        val stateNow = _uiState.value
        return buildList {
            if (stateNow.settings.globalRelayUrl.isNotBlank()) add(stateNow.settings.globalRelayUrl)
            stateNow.devices.forEach { other ->
                if (other.id != excludeDeviceId && !other.isPrinter) {
                    val rt = stateNow.runtime[other.id]
                    if (rt?.isOnline == true && rt.activeBaseUrl.isNotBlank()) {
                        add(rt.activeBaseUrl)
                    }
                }
            }
        }
    }

    fun wakePrinterDevice(printer: SavedDevice) {
        if (_uiState.value.runtime[printer.id]?.status == DeviceStatus.PRINTER_ACTIVE) {
            showMessage("${printer.name} is already active and ready to print.")
            return
        }
        bootJobs[printer.id]?.cancel()
        bootJobs[printer.id] = viewModelScope.launch {
            _uiState.update { state ->
                val map = state.runtime.toMutableMap()
                map[printer.id] = DeviceRuntimeState(
                    status = DeviceStatus.BOOTING,
                    statusNote = "Waking printer from Deep Sleep (WOL + network nudge)…",
                )
                state.copy(runtime = map)
            }

            val relays = buildRelayUrls(printer.id)
            val res = WolEngine.wakePrinter(appContext, printer.name, printer.mac, printer.lanIp, relays, apiClient)
            showMessage(res.message)

            // Poll ports 9100/631 for up to 36s until Brother/network printer wakes out of Deep Sleep
            for (attempt in 1..18) {
                delay(2000)
                val (active, note) = LanDiscoveryService.probePrinterActiveState(printer.lanIp)
                if (active) {
                    _uiState.update { state ->
                        val map = state.runtime.toMutableMap()
                        map[printer.id] = DeviceRuntimeState(
                            status = DeviceStatus.PRINTER_ACTIVE,
                            activeBaseUrl = if (printer.lanIp.isNotBlank()) "http://${printer.lanIp}" else "",
                            statusNote = note,
                            lastCheckedMs = System.currentTimeMillis(),
                        )
                        state.copy(runtime = map)
                    }
                    showMessage("${printer.name} is now ACTIVE and ready to accept print jobs!")
                    return@launch
                }
                if (attempt == 5) {
                    WolEngine.wakePrinter(appContext, printer.name, printer.mac, printer.lanIp, relays, apiClient)
                }
            }

            _uiState.update { state ->
                val map = state.runtime.toMutableMap()
                map[printer.id] = DeviceRuntimeState(
                    status = DeviceStatus.PRINTER_DEEP_SLEEP,
                    statusNote = "Still sleeping — verify printer power & WOL/Deep Sleep settings",
                )
                state.copy(runtime = map)
            }
            showMessage("${printer.name} did not respond on port 9100/631 after wake attempt.")
        }
    }

    fun wakeSpoolerPrinter(printerName: String, ip: String, mac: String) {
        viewModelScope.launch {
            // Also look up a matching saved printer for MAC if the spooler didn't know it
            val savedMatch = _uiState.value.devices.firstOrNull {
                (ip.isNotBlank() && it.lanIp.equals(ip, true)) ||
                    it.name.equals(printerName, true)
            }
            val effectiveIp = ip.ifBlank { savedMatch?.lanIp.orEmpty() }
            val effectiveMac = mac.ifBlank { savedMatch?.mac.orEmpty() }
            val relays = buildRelayUrls()

            showMessage("Sending WOL & wake probe to $printerName…")
            val res = WolEngine.wakePrinter(appContext, printerName, effectiveMac, effectiveIp, relays, apiClient)
            showMessage(res.message)

            if (effectiveIp.isNotBlank()) {
                repeat(8) {
                    delay(2000)
                    val (active, _) = LanDiscoveryService.probePrinterActiveState(effectiveIp)
                    if (active) {
                        showMessage("$printerName is now ACTIVE and ready to print!")
                        loadPrinters()
                        if (savedMatch != null) probeSingleDevice(savedMatch)
                        return@launch
                    }
                }
            }
            loadPrinters()
        }
    }

    // -------------------- MUST-HAVE: Shutdown / Restart / Sleep --------------------

    fun executePowerAction(device: SavedDevice, action: PowerAction, pinOverride: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val pin = pinOverride.trim().ifBlank {
                device.customPin.ifBlank { state.settings.defaultPin }
            }
            val rt = state.runtime[device.id]
            val targetUrl = rt?.activeBaseUrl?.takeIf { it.isNotBlank() }
                ?: device.lanBaseUrl().takeIf { it.isNotBlank() }
                ?: device.remoteBaseUrl()

            val result = runCatching {
                if (targetUrl.isNotBlank()) {
                    apiClient.sendPowerAction(targetUrl, action, pin)
                } else {
                    throw IllegalStateException("No reachable endpoint for ${device.name}")
                }
            }.recoverCatching { directErr ->
                // Fallback via any online peer relay `/api/peer/{nodeId}/power`
                val relay = state.settings.globalRelayUrl.takeIf { it.isNotBlank() }
                    ?: state.devices.firstNotNullOfOrNull { other ->
                        if (other.id != device.id) state.runtime[other.id]?.takeIf { it.isOnline }?.activeBaseUrl else null
                    }
                if (relay != null) {
                    apiClient.sendPeerPowerAction(relay, device.id, action, pin)
                } else {
                    throw directErr
                }
            }

            result.onSuccess { msg ->
                showMessage("${device.name}: $msg")
                if (state.webSuiteDeviceId == device.id && action != PowerAction.RESTART) {
                    closeWebSuite()
                }
                _uiState.update { s ->
                    val map = s.runtime.toMutableMap()
                    map[device.id] = DeviceRuntimeState(
                        status = DeviceStatus.SHUTTING_DOWN,
                        statusNote = when (action) {
                            PowerAction.SHUTDOWN -> "Shutting down…"
                            PowerAction.SLEEP -> "Entering sleep…"
                            PowerAction.RESTART -> "Restarting…"
                        },
                    )
                    s.copy(runtime = map)
                }
                // Wait a few seconds and re-probe so the card updates cleanly
                delay(6500)
                _uiState.update { s ->
                    val map = s.runtime.toMutableMap()
                    map[device.id] = DeviceRuntimeState(
                        status = DeviceStatus.OFFLINE,
                        statusNote = if (action == PowerAction.RESTART) "Rebooting…" else "Powered off",
                    )
                    s.copy(runtime = map)
                }
                if (action == PowerAction.RESTART) {
                    delay(12_000)
                    probeSingleDevice(device, syncPeers = false)
                } else {
                    probeSingleDevice(device, syncPeers = false)
                }
            }.onFailure { err ->
                showMessage("${action.label} failed: ${err.message}")
            }
        }
    }

    // -------------------- Device CRUD & Settings --------------------

    fun saveDevice(device: SavedDevice) {
        val updated = repository.upsertManual(_uiState.value.devices, device)
        _uiState.update {
            it.copy(
                devices = updated,
                selectedDeviceId = it.selectedDeviceId ?: device.id,
            )
        }
        probeSingleDevice(device, syncPeers = true)
        showMessage("Saved ${device.name}")
    }

    fun deleteDevice(deviceId: String) {
        bootJobs[deviceId]?.cancel()
        val updated = repository.deleteDevice(_uiState.value.devices, deviceId)
        _uiState.update { state ->
            val newRt = state.runtime.toMutableMap().apply { remove(deviceId) }
            state.copy(
                devices = updated,
                runtime = newRt,
                selectedDeviceId = if (state.selectedDeviceId == deviceId) updated.firstOrNull()?.id else state.selectedDeviceId,
            )
        }
        showMessage("Removed device")
    }

    fun saveSettings(settings: AppSettings) {
        repository.saveSettings(settings)
        _uiState.update { it.copy(settings = settings) }
        showMessage("Settings saved")
    }

    // -------------------- Standalone IP Scanner --------------------

    fun startIpScan() {
        scanJob?.cancel()
        val netInfo = LanDiscoveryService.getPhoneNetworkInfo(appContext)
        _uiState.update { it.copy(phoneNetwork = netInfo) }

        if (netInfo.subnetPrefix.isBlank()) {
            showMessage("Connect to Home Wi-Fi to scan your LAN subnet.")
            return
        }

        val onlineRelay = _uiState.value.runtime.values.firstOrNull { it.isOnline }?.activeBaseUrl.orEmpty()

        scanJob = viewModelScope.launch {
            _uiState.update { it.copy(isScanning = true, scanProgress = 0.02f) }
            val found = LanDiscoveryService.scanLocalSubnet(
                subnetPrefix = netInfo.subnetPrefix,
                selfIp = netInfo.ip,
                apiClient = apiClient,
                onlineHomeLanRelayUrl = onlineRelay,
                onProgress = { p -> _uiState.update { it.copy(scanProgress = p) } },
            )
            _uiState.update { it.copy(isScanning = false, scanProgress = 1f, scannedHosts = found) }
            showMessage("Scan complete: ${found.size} device(s) found on ${netInfo.subnetPrefix}.0/24")
        }
    }

    fun stopIpScan() {
        scanJob?.cancel()
        _uiState.update { it.copy(isScanning = false) }
    }

    fun saveScannedHostToHub(host: ScannedHost) {
        val alreadySaved = _uiState.value.devices.any { saved ->
            (host.mac.isNotBlank() && saved.mac.equals(host.mac, ignoreCase = true)) ||
                (host.homeLanNodeId.isNotBlank() && saved.id == host.homeLanNodeId) ||
                (host.ip.isNotBlank() && saved.lanIp.equals(host.ip, ignoreCase = true))
        }
        if (alreadySaved) {
            showMessage("Device is already saved in Power Hub")
            return
        }
        val inferredName = host.homeLanName.ifBlank { host.hostname.ifBlank { "Device ${host.ip}" } }
        val isPrinter = host.isPrinter || DeviceRepository.looksLikePrinterName(inferredName, host.os)
        val dev = SavedDevice(
            id = host.homeLanNodeId.ifBlank { host.mac.replace(":", "").lowercase().ifBlank { "host_${host.ip.replace(".", "_")}" } },
            name = inferredName,
            mac = host.mac,
            lanIp = host.ip,
            port = if (isPrinter) 80 else host.homeLanPort,
            os = if (isPrinter) "Printer" else host.os.ifBlank { if (host.openPorts.contains(3389) || host.openPorts.contains(445)) "Windows" else "Linux" },
            kind = if (isPrinter) DeviceKind.PRINTER else DeviceKind.PC,
            isHomeLan = host.isHomeLan,
        )
        val updated = repository.upsertDiscovered(_uiState.value.devices, dev)
        _uiState.update { it.copy(devices = updated) }
        probeSingleDevice(dev, syncPeers = true)
        showMessage("Added ${dev.name} to Power Hub")
    }

    // -------------------- File Manager & Remote Scripts --------------------

    fun loadDrivesAndFiles() {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            _uiState.update { it.copy(drivesLoading = true, filesError = null) }
            runCatching { apiClient.getDrives(baseUrl) }
                .onSuccess { drives ->
                    val rootId = _uiState.value.currentRootId.takeIf { id -> drives.any { it.id == id } }
                        ?: drives.firstOrNull()?.id.orEmpty()
                    _uiState.update { it.copy(drives = drives, drivesLoading = false, currentRootId = rootId) }
                    if (rootId.isNotBlank()) {
                        browseFolder(rootId, "")
                    }
                }
                .onFailure { err ->
                    _uiState.update { it.copy(drivesLoading = false, filesError = err.message) }
                }
        }
    }

    fun loadDrives() {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            _uiState.update { it.copy(drivesLoading = true) }
            runCatching { apiClient.getDrives(baseUrl) }
                .onSuccess { drives -> _uiState.update { it.copy(drives = drives, drivesLoading = false) } }
                .onFailure { err ->
                    _uiState.update { it.copy(drivesLoading = false) }
                    showMessage("Drives error: ${err.message}")
                }
        }
    }

    fun browseFolder(rootId: String, relPath: String) {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank() || rootId.isBlank()) return@launch
            _uiState.update {
                it.copy(
                    currentRootId = rootId,
                    currentRelPath = relPath,
                    filesLoading = true,
                    filesError = null,
                    searchResults = null,
                )
            }
            runCatching { apiClient.listFiles(baseUrl, rootId, relPath) }
                .onSuccess { list -> _uiState.update { it.copy(listing = list, filesLoading = false) } }
                .onFailure { err -> _uiState.update { it.copy(filesLoading = false, filesError = err.message) } }
        }
    }

    fun navigateUpFolder() {
        val curr = _uiState.value.currentRelPath
        if (curr.isBlank()) return
        val parent = curr.substringBeforeLast("/", "")
        browseFolder(_uiState.value.currentRootId, parent)
    }

    fun searchFiles(query: String) {
        val q = query.trim()
        if (q.isBlank()) {
            _uiState.update { it.copy(searchResults = null) }
            return
        }
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank() || state.currentRootId.isBlank()) return@launch
            _uiState.update { it.copy(filesLoading = true) }
            runCatching { apiClient.searchFiles(baseUrl, state.currentRootId, q, state.currentRelPath) }
                .onSuccess { res -> _uiState.update { it.copy(searchResults = res, filesLoading = false) } }
                .onFailure { err ->
                    _uiState.update { it.copy(filesLoading = false) }
                    showMessage("Search failed: ${err.message}")
                }
        }
    }

    fun createFolder(name: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank() || state.currentRootId.isBlank()) return@launch
            runCatching { apiClient.createFolder(baseUrl, state.currentRootId, state.currentRelPath, name) }
                .onSuccess { msg ->
                    showMessage(msg)
                    browseFolder(state.currentRootId, state.currentRelPath)
                }
                .onFailure { showMessage("Create folder failed: ${it.message}") }
        }
    }

    fun renameEntry(entry: FileEntry, newName: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank() || state.currentRootId.isBlank()) return@launch
            runCatching { apiClient.renameFile(baseUrl, state.currentRootId, entry.relPath, newName) }
                .onSuccess { msg ->
                    showMessage(msg)
                    browseFolder(state.currentRootId, state.currentRelPath)
                }
                .onFailure { showMessage("Rename failed: ${it.message}") }
        }
    }

    fun deleteEntry(entry: FileEntry) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank() || state.currentRootId.isBlank()) return@launch
            runCatching { apiClient.deleteFiles(baseUrl, state.currentRootId, listOf(entry.relPath)) }
                .onSuccess { msg ->
                    showMessage(msg)
                    browseFolder(state.currentRootId, state.currentRelPath)
                }
                .onFailure { showMessage("Delete failed: ${it.message}") }
        }
    }

    fun uploadUriToCurrentFolder(uri: Uri) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank() || state.currentRootId.isBlank()) {
                showMessage("Select an online PC & drive first")
                return@launch
            }
            val resolved = readUriBytes(uri)
            if (resolved == null) {
                showMessage("Could not read selected file")
                return@launch
            }
            val (fileName, mime, bytes) = resolved
            showMessage("Uploading $fileName…")
            runCatching {
                apiClient.uploadFile(baseUrl, state.currentRootId, state.currentRelPath, fileName, bytes, mime)
            }.onSuccess { msg ->
                showMessage(msg)
                browseFolder(state.currentRootId, state.currentRelPath)
            }.onFailure { err ->
                showMessage("Upload failed: ${err.message}")
            }
        }
    }

    fun runPythonScriptOnDesktop(entry: FileEntry, args: String, pin: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            val usePin = pin.ifBlank { state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin }
            _uiState.update { it.copy(isRunningScript = true, scriptOutput = null) }
            runCatching { apiClient.runRemoteScript(baseUrl, state.currentRootId, entry.relPath, args, usePin) }
                .onSuccess { out -> _uiState.update { it.copy(isRunningScript = false, scriptOutput = out) } }
                .onFailure { err -> _uiState.update { it.copy(isRunningScript = false, scriptOutput = "Error: ${err.message}") } }
        }
    }

    fun runQuickCommandOnDesktop(command: String, pin: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            val rootId = state.currentRootId.ifBlank { state.drives.firstOrNull()?.id.orEmpty() }
            val usePin = pin.ifBlank { state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin }
            _uiState.update { it.copy(isRunningScript = true, scriptOutput = null) }
            runCatching { apiClient.execRemoteCommand(baseUrl, rootId, state.currentRelPath, command, usePin) }
                .onSuccess { out -> _uiState.update { it.copy(isRunningScript = false, scriptOutput = out) } }
                .onFailure { err -> _uiState.update { it.copy(isRunningScript = false, scriptOutput = "Error: ${err.message}") } }
        }
    }

    fun clearScriptOutput() {
        _uiState.update { it.copy(scriptOutput = null) }
    }

    fun printFileFromStorage(entry: FileEntry, printerName: String = "") {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            runCatching { apiClient.printStorageFile(baseUrl, state.currentRootId, entry.relPath, printerName) }
                .onSuccess { showMessage(it) }
                .onFailure { showMessage("Print failed: ${it.message}") }
        }
    }

    // -------------------- Disks, Mounts & ScanDisk --------------------

    fun loadDiskHealth() {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            _uiState.update { it.copy(diskHealthLoading = true) }
            runCatching { apiClient.getDiskHealth(baseUrl) }
                .onSuccess { report -> _uiState.update { it.copy(diskHealth = report, diskHealthLoading = false) } }
                .onFailure { err ->
                    _uiState.update { it.copy(diskHealthLoading = false) }
                    showMessage("Disk health unavailable: ${err.message}")
                }
        }
    }

    fun runScanDisk(target: String, mode: String, pin: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            val usePin = pin.ifBlank { state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin }
            _uiState.update { it.copy(isRunningScanDisk = true, scanDiskResult = null) }
            runCatching { apiClient.runScanDisk(baseUrl, target, mode, usePin) }
                .onSuccess { res ->
                    _uiState.update { it.copy(isRunningScanDisk = false, scanDiskResult = res) }
                    showMessage("ScanDisk ${res.target}: ${res.summary}")
                }
                .onFailure { err ->
                    _uiState.update { it.copy(isRunningScanDisk = false) }
                    showMessage("ScanDisk failed: ${err.message}")
                }
        }
    }

    fun mountNetworkShare(
        networkPath: String,
        driveLetter: String,
        mountPoint: String,
        username: String,
        password: String,
        persistent: Boolean,
    ) {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            runCatching {
                apiClient.mountNetworkShare(baseUrl, networkPath, driveLetter, mountPoint, username, password, persistent)
            }.onSuccess { msg ->
                showMessage(msg)
                loadDrives()
            }.onFailure { err ->
                showMessage("Mount failed: ${err.message}")
            }
        }
    }

    fun unmountShare(target: String) {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            runCatching { apiClient.unmountNetworkShare(baseUrl, target) }
                .onSuccess { msg ->
                    showMessage(msg)
                    loadDrives()
                }
                .onFailure { showMessage("Unmount failed: ${it.message}") }
        }
    }

    fun pinLocalFolder(name: String, path: String) {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            runCatching { apiClient.pinFolder(baseUrl, name, path) }
                .onSuccess { msg ->
                    showMessage(msg)
                    loadDrives()
                }
                .onFailure { showMessage("Pin folder failed: ${it.message}") }
        }
    }

    // -------------------- Printers Control --------------------

    fun loadPrinters() {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            _uiState.update { it.copy(printersLoading = true) }
            runCatching { apiClient.getPrinters(baseUrl) }
                .onSuccess { rep -> _uiState.update { it.copy(printersReport = rep, printersLoading = false) } }
                .onFailure { err ->
                    _uiState.update { it.copy(printersLoading = false) }
                    showMessage("Printers unavailable: ${err.message}")
                }
        }
    }

    fun printTestPage(printerName: String) {
        viewModelScope.launch {
            val baseUrl = _uiState.value.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            runCatching { apiClient.printTestPage(baseUrl, printerName) }
                .onSuccess { msg ->
                    showMessage(msg)
                    delay(1200)
                    loadPrinters()
                }
                .onFailure { showMessage("Test page failed: ${it.message}") }
        }
    }

    fun printerQueueAction(printerName: String, action: String) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank()) return@launch
            val pin = state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin
            runCatching { apiClient.printerQueueAction(baseUrl, printerName, action, pin) }
                .onSuccess { msg ->
                    showMessage(msg)
                    loadPrinters()
                }
                .onFailure { showMessage("Printer action failed: ${it.message}") }
        }
    }

    fun setPendingPrintTarget(printerName: String) {
        _uiState.update { it.copy(pendingPrintPrinterName = printerName) }
    }

    fun uploadAndPrintUri(uri: Uri) {
        viewModelScope.launch {
            val state = _uiState.value
            val baseUrl = state.activeBaseUrl
            if (baseUrl.isBlank()) {
                showMessage("Select an online PC first")
                return@launch
            }
            val resolved = readUriBytes(uri) ?: run {
                showMessage("Could not read selected file")
                return@launch
            }
            val (name, mime, bytes) = resolved
            showMessage("Sending $name to printer…")
            runCatching { apiClient.uploadAndPrint(baseUrl, state.pendingPrintPrinterName, name, bytes, mime) }
                .onSuccess { msg ->
                    showMessage(msg)
                    delay(1200)
                    loadPrinters()
                }
                .onFailure { showMessage("Print failed: ${it.message}") }
        }
    }

    fun launchTermuxIfInstalled(): Boolean {
        val intent = appContext.packageManager.getLaunchIntentForPackage("com.termux")
        return if (intent != null) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            appContext.startActivity(intent)
            true
        } else {
            false
        }
    }

    private suspend fun readUriBytes(uri: Uri): Triple<String, String, ByteArray>? = withContext(Dispatchers.IO) {
        runCatching {
            val cr = appContext.contentResolver
            var name = "file_${System.currentTimeMillis()}"
            cr.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0) name = c.getString(idx) ?: name
                }
            }
            val mime = cr.getType(uri) ?: "application/octet-stream"
            val bytes = cr.openInputStream(uri)?.use { it.readBytes() } ?: return@runCatching null
            Triple(name, mime, bytes)
        }.getOrNull()
    }
}
