package com.homelan.suite.model

import java.util.UUID

enum class DeviceKind {
    PC,
    PRINTER,
}

enum class DeviceStatus {
    CHECKING,
    ONLINE_LAN,
    ONLINE_REMOTE,
    ONLINE_NO_SUITE,
    PRINTER_ACTIVE,
    PRINTER_DEEP_SLEEP,
    OFFLINE,
    BOOTING,
    SHUTTING_DOWN,
}

enum class PowerAction(val apiValue: String, val label: String) {
    SHUTDOWN("shutdown", "Shutdown"),
    RESTART("restart", "Restart"),
    SLEEP("sleep", "Sleep"),
}

data class SavedDevice(
    val id: String = UUID.randomUUID().toString().take(12),
    val name: String,
    val mac: String,
    val lanIp: String = "",
    val port: Int = 8095,
    val os: String = "Windows",
    val kind: DeviceKind = DeviceKind.PC,
    val remoteHost: String = "",
    val remotePort: Int = 8095,
    val remoteWolHost: String = "",
    val remoteWolPort: Int = 9,
    val customPin: String = "",
    val notes: String = "",
    val isHomeLan: Boolean = true,
    val lastSeen: String = "",
) {
    val isPrinter: Boolean
        get() = kind == DeviceKind.PRINTER

    fun lanBaseUrl(): String {
        val clean = lanIp.trim()
        if (clean.isEmpty()) return ""
        return if (clean.startsWith("http://") || clean.startsWith("https://")) {
            clean.trimEnd('/')
        } else {
            "http://$clean:$port"
        }
    }

    fun remoteBaseUrl(): String {
        val clean = remoteHost.trim()
        if (clean.isEmpty()) return ""
        return if (clean.startsWith("http://") || clean.startsWith("https://")) {
            clean.trimEnd('/')
        } else {
            "http://$clean:$remotePort"
        }
    }
}

data class NodeStats(
    val cpuPercent: Double = 0.0,
    val ramPercent: Double = 0.0,
    val ramUsedGb: Double = 0.0,
    val ramTotalGb: Double = 0.0,
    val diskPercent: Double = 0.0,
    val hostname: String = "",
    val os: String = "",
    val ip: String = "",
    val mac: String = "",
    val port: Int = 8095,
    val nodeId: String = "",
)

data class DeviceRuntimeState(
    val status: DeviceStatus = DeviceStatus.OFFLINE,
    val activeBaseUrl: String = "",
    val viaRemote: Boolean = false,
    val stats: NodeStats? = null,
    val statusNote: String = "",
    val lastCheckedMs: Long = 0L,
) {
    /** True when HomeLAN Suite API is reachable on this PC. */
    val isOnline: Boolean
        get() = status == DeviceStatus.ONLINE_LAN || status == DeviceStatus.ONLINE_REMOTE

    /** True when the hardware is already booted/active on the network (WOL should be disabled). */
    val isBootedOrActive: Boolean
        get() = status == DeviceStatus.ONLINE_LAN ||
            status == DeviceStatus.ONLINE_REMOTE ||
            status == DeviceStatus.ONLINE_NO_SUITE ||
            status == DeviceStatus.PRINTER_ACTIVE
}

data class AppSettings(
    val defaultPin: String = "1234",
    val globalRelayUrl: String = "",
    val discoveryPort: Int = 8091,
    val autoOpenSuiteOnWake: Boolean = true,
)

data class ScannedHost(
    val ip: String,
    val hostname: String = "",
    val mac: String = "",
    val openPorts: List<Int> = emptyList(),
    val services: List<String> = emptyList(),
    val isHomeLan: Boolean = false,
    val isPrinter: Boolean = false,
    val homeLanNodeId: String = "",
    val homeLanName: String = "",
    val homeLanPort: Int = 8095,
    val os: String = "Unknown",
)

data class StorageDrive(
    val id: String,
    val name: String,
    val path: String,
    val kind: String,
    val fstype: String,
    val totalBytes: Long,
    val usedBytes: Long,
    val freeBytes: Long,
    val percent: Double,
    val removable: Boolean = false,
    val isNetwork: Boolean = false,
    val isPinned: Boolean = false,
)

data class FileEntry(
    val name: String,
    val relPath: String,
    val isDir: Boolean,
    val size: Long,
    val modified: String,
    val category: String,
    val mime: String,
    val ext: String,
    val isArchive: Boolean = false,
)

data class BreadcrumbItem(
    val name: String,
    val relPath: String,
)

data class DirectoryListing(
    val rootId: String,
    val relPath: String,
    val fullPath: String,
    val breadcrumbs: List<BreadcrumbItem>,
    val items: List<FileEntry>,
)

data class PhysicalDiskInfo(
    val name: String,
    val mediaType: String,
    val busType: String,
    val health: String,
    val status: String,
    val sizeBytes: Long,
)

data class VolumeHealthInfo(
    val target: String,
    val label: String,
    val fstype: String,
    val driveType: String,
    val health: String,
    val status: String,
    val totalBytes: Long,
    val freeBytes: Long,
    val usedBytes: Long,
)

data class DiskHealthReport(
    val os: String,
    val physicalDisks: List<PhysicalDiskInfo>,
    val volumes: List<VolumeHealthInfo>,
)

data class ScanDiskResult(
    val target: String,
    val mode: String,
    val exitCode: Int,
    val healthy: Boolean,
    val summary: String,
    val output: String,
)

data class PrintJobInfo(
    val id: String,
    val document: String,
    val user: String,
    val status: String,
    val pages: Int,
    val size: Long,
)

data class PrinterInfo(
    val name: String,
    val driver: String,
    val port: String,
    val status: String,
    val shared: Boolean,
    val isDefault: Boolean,
    val jobCount: Int,
    val jobs: List<PrintJobInfo>,
    val networkIp: String = "",
    val networkMac: String = "",
    val networkActive: Boolean = true,
    val isDeepSleep: Boolean = false,
)

data class PrintersReport(
    val os: String,
    val printers: List<PrinterInfo>,
    val error: String = "",
)

data class WolResult(
    val success: Boolean,
    val channels: List<String>,
    val message: String,
)

data class PhoneNetworkInfo(
    val ip: String,
    val subnetPrefix: String,
    val broadcastIp: String,
    val isWifiConnected: Boolean,
    val isVpnActive: Boolean,
)
