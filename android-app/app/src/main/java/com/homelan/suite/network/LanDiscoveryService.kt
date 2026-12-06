package com.homelan.suite.network

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import com.homelan.suite.model.PhoneNetworkInfo
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.ScannedHost
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.time.Instant
import java.util.concurrent.atomic.AtomicInteger

object LanDiscoveryService {

    private val SCAN_PORTS = listOf(
        8095 to "homelan",
        8090 to "homelan",
        8096 to "jellyfin",
        445 to "smb",
        3389 to "rdp",
        135 to "windows_rpc",
        22 to "ssh",
        9100 to "printer",
        631 to "ipp_printer",
        80 to "http",
    )

    fun getPhoneNetworkInfo(context: Context): PhoneNetworkInfo {
        val cm = context.applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
        val activeNet = cm?.activeNetwork
        val caps = if (activeNet != null) cm.getNetworkCapabilities(activeNet) else null
        val isWifi = caps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        val isVpn = caps?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true

        var foundIp = ""
        var foundBroadcast = "255.255.255.255"

        runCatching {
            val interfaces = NetworkInterface.getNetworkInterfaces()
            while (interfaces != null && interfaces.hasMoreElements()) {
                val nif = interfaces.nextElement()
                if (!nif.isUp || nif.isLoopback) continue
                val n = nif.name.lowercase()
                val prefer = n.startsWith("wlan") || n.startsWith("eth") || n.startsWith("en")
                for (ia in nif.interfaceAddresses) {
                    val addr = ia.address
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        val ip = addr.hostAddress.orEmpty()
                        if (ip.isBlank() || ip.startsWith("169.254.")) continue
                        if (foundIp.isBlank() || prefer) {
                            foundIp = ip
                            foundBroadcast = ia.broadcast?.hostAddress
                                ?: ip.split(".").takeIf { it.size == 4 }?.let { "${it[0]}.${it[1]}.${it[2]}.255" }
                                ?: "255.255.255.255"
                            if (prefer) return@runCatching
                        }
                    }
                }
            }
        }

        val prefix = foundIp.split(".").takeIf { it.size == 4 }?.let { "${it[0]}.${it[1]}.${it[2]}" }.orEmpty()
        return PhoneNetworkInfo(
            ip = foundIp.ifBlank { "Offline" },
            subnetPrefix = prefix,
            broadcastIp = foundBroadcast,
            isWifiConnected = isWifi,
            isVpnActive = isVpn,
        )
    }

    /**
     * Listen passively for HomeLAN Suite UDP beacons on port 8091 (`HOMELAN_V1`).
     * Whenever any desktop is awake on LAN, the phone automatically learns its IP, port,
     * MAC address, and all peer MACs it knows — storing them for offline WOL later.
     */
    suspend fun listenForUdpBeacons(
        context: Context,
        discoveryPort: Int = 8091,
        onDiscovered: (List<SavedDevice>) -> Unit,
    ) = withContext(Dispatchers.IO) {
        val wifiManager = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val lock = runCatching {
            wifiManager?.createMulticastLock("homelan-udp-discovery")?.apply {
                setReferenceCounted(false)
                acquire()
            }
        }.getOrNull()

        var socket: DatagramSocket? = null
        try {
            socket = DatagramSocket(null).apply {
                reuseAddress = true
                bind(InetSocketAddress(discoveryPort))
                soTimeout = 2000
            }
            val buf = ByteArray(16384)
            while (currentCoroutineContext().isActive) {
                val packet = DatagramPacket(buf, buf.size)
                try {
                    socket.receive(packet)
                } catch (_: Exception) {
                    continue
                }
                val text = String(packet.data, 0, packet.length, Charsets.UTF_8)
                val senderIp = packet.address?.hostAddress.orEmpty()
                val parsed = parseBeaconPayload(text, senderIp)
                if (parsed.isNotEmpty()) {
                    onDiscovered(parsed)
                }
            }
        } catch (_: Exception) {
        } finally {
            runCatching { socket?.close() }
            runCatching { if (lock?.isHeld == true) lock.release() }
        }
    }

    fun parseBeaconPayload(rawJson: String, senderIp: String): List<SavedDevice> {
        return try {
            val msg = JSONObject(rawJson)
            if (msg.optString("magic") != "HOMELAN_V1") return emptyList()
            val now = Instant.now().toString()
            val out = mutableListOf<SavedDevice>()

            val peerId = msg.optString("node_id")
            val ip = senderIp.ifBlank { msg.optString("ip") }
            val mac = msg.optString("mac").uppercase()
            if (peerId.isNotBlank() || mac.isNotBlank()) {
                out.add(
                    SavedDevice(
                        id = peerId.ifBlank { mac.replace(":", "").lowercase().ifBlank { ip } },
                        name = msg.optString("name", ip.ifBlank { "HomeLAN PC" }),
                        mac = mac,
                        lanIp = ip,
                        port = msg.optInt("port", 8095),
                        os = msg.optString("os", "Unknown"),
                        isHomeLan = true,
                        lastSeen = now,
                    )
                )
            }

            val known = msg.optJSONArray("known")
            if (known != null) {
                for (i in 0 until known.length()) {
                    val k = known.optJSONObject(i) ?: continue
                    val kmac = k.optString("mac").uppercase()
                    val kip = k.optString("ip")
                    if (kmac.isBlank() && kip.isBlank()) continue
                    out.add(
                        SavedDevice(
                            id = k.optString("id").ifBlank { kmac.replace(":", "").lowercase().ifBlank { kip } },
                            name = k.optString("name", kip.ifBlank { kmac }),
                            mac = kmac,
                            lanIp = kip,
                            port = k.optInt("port", 8095),
                            os = k.optString("os", "Unknown"),
                            isHomeLan = k.optBoolean("is_homelan", false),
                            lastSeen = now,
                        )
                    )
                }
            }
            out
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun readArpTableBestEffort(): Map<String, String> {
        val map = mutableMapOf<String, String>()
        runCatching {
            val file = File("/proc/net/arp")
            if (file.canRead()) {
                file.readLines().drop(1).forEach { line ->
                    val cols = line.trim().split(Regex("\\s+"))
                    if (cols.size >= 4) {
                        val ip = cols[0]
                        val mac = cols[3].uppercase()
                        if (mac != "00:00:00:00:00:00" && mac.length == 17) {
                            map[ip] = mac
                        }
                    }
                }
            }
        }
        return map
    }

    private fun isPortOpen(ip: String, port: Int, timeoutMs: Int = 180): Boolean {
        return try {
            Socket().use { s ->
                s.connect(InetSocketAddress(ip, port), timeoutMs)
                true
            }
        } catch (_: Exception) {
            false
        }
    }

    /**
     * Fast LAN reachability check for a PC even if HomeLAN Suite port 8095 isn't running yet.
     * Probes common Windows/Linux ports (SMB 445, RDP 3389, SSH 22, RPC 135, HTTP 80) + ICMP.
     */
    suspend fun probePcLanReachable(ip: String): Pair<Boolean, String> = withContext(Dispatchers.IO) {
        val cleanIp = ip.trim()
        if (cleanIp.isBlank()) return@withContext false to ""

        val portsToCheck = listOf(
            445 to "SMB",
            3389 to "RDP",
            135 to "Windows RPC",
            22 to "SSH",
            80 to "HTTP",
            5357 to "WSD",
        )

        val openLabels = coroutineScope {
            portsToCheck.map { (port, label) ->
                async(Dispatchers.IO) {
                    if (isPortOpen(cleanIp, port, timeoutMs = 450)) label else null
                }
            }.awaitAll().filterNotNull()
        }

        if (openLabels.isNotEmpty()) {
            return@withContext true to openLabels.take(2).joinToString("/")
        }

        val icmpOk = runCatching { InetAddress.getByName(cleanIp).isReachable(700) }.getOrDefault(false)
        if (icmpOk) true to "LAN Ping" else false to ""
    }

    /**
     * Check whether a network printer (e.g., Brother MFC/HL/DCP) is actively accepting print jobs
     * versus in Deep Sleep. Brother printers in Deep Sleep often refuse/timeout on ports 9100 & 631.
     */
    suspend fun probePrinterActiveState(ip: String): Pair<Boolean, String> = withContext(Dispatchers.IO) {
        val cleanIp = ip.trim()
        if (cleanIp.isBlank()) return@withContext false to "No printer IP configured"

        val checks = coroutineScope {
            val p9100 = async(Dispatchers.IO) { isPortOpen(cleanIp, 9100, timeoutMs = 650) }
            val p631 = async(Dispatchers.IO) { isPortOpen(cleanIp, 631, timeoutMs = 650) }
            val p80 = async(Dispatchers.IO) { isPortOpen(cleanIp, 80, timeoutMs = 650) }
            Triple(p9100.await(), p631.await(), p80.await())
        }

        val (jetDirect, ipp, webUi) = checks
        when {
            jetDirect || ipp -> {
                val activePorts = buildList {
                    if (jetDirect) add("9100")
                    if (ipp) add("631")
                }.joinToString("/")
                true to "Active · Ready to print (port $activePorts)"
            }
            webUi -> false to "Deep Sleep · Print port 9100/631 sleeping"
            else -> false to "Deep Sleep / Offline · Wake with WOL"
        }
    }

    /**
     * Standalone mobile IP Scanner — scans the local /24 subnet directly from Android
     * (works even when all desktops are off!) and enriches with HomeLAN `/api/info` + optional peer ARP scan.
     */
    suspend fun scanLocalSubnet(
        subnetPrefix: String,
        selfIp: String,
        apiClient: HomeLanApiClient,
        onlineHomeLanRelayUrl: String = "",
        onProgress: (Float) -> Unit,
    ): List<ScannedHost> = withContext(Dispatchers.IO) {
        if (subnetPrefix.isBlank()) return@withContext emptyList()

        val completed = AtomicInteger(0)
        val total = 254
        val sem = Semaphore(48)

        val directFound = coroutineScope {
            (1..254).map { octet ->
                async(Dispatchers.IO) {
                    sem.withPermit {
                        val ip = "$subnetPrefix.$octet"
                        val result = if (ip == selfIp) {
                            null
                        } else {
                            probeSingleHost(ip, apiClient)
                        }
                        val done = completed.incrementAndGet()
                        if (done % 6 == 0 || done == total) {
                            onProgress(done.toFloat() / total.toFloat())
                        }
                        result
                    }
                }
            }.awaitAll().filterNotNull()
        }

        val arpMap = readArpTableBestEffort()
        val merged = linkedMapOf<String, ScannedHost>()
        for (h in directFound) {
            merged[h.ip] = h.copy(mac = h.mac.ifBlank { arpMap[h.ip].orEmpty() })
        }

        // If an online HomeLAN desktop is reachable, also merge its ARP/SMB discovery (adds MACs!)
        if (onlineHomeLanRelayUrl.isNotBlank()) {
            runCatching {
                val peerHosts = apiClient.getNetworkDiscoverFromNode(onlineHomeLanRelayUrl)
                for (ph in peerHosts) {
                    val existing = merged[ph.ip]
                    if (existing == null) {
                        merged[ph.ip] = ph
                    } else {
                        merged[ph.ip] = existing.copy(
                            hostname = existing.hostname.ifBlank { ph.hostname },
                            mac = existing.mac.ifBlank { ph.mac },
                            openPorts = (existing.openPorts + ph.openPorts).distinct(),
                            services = (existing.services + ph.services).distinct(),
                            isHomeLan = existing.isHomeLan || ph.isHomeLan,
                            isPrinter = existing.isPrinter || ph.isPrinter,
                        )
                    }
                }
            }
        }

        merged.values.sortedWith(
            compareByDescending<ScannedHost> { it.isHomeLan }
                .thenByDescending { it.isPrinter }
                .thenBy { ipSortKey(it.ip) }
        )
    }

    private suspend fun probeSingleHost(ip: String, apiClient: HomeLanApiClient): ScannedHost? {
        val openPorts = mutableListOf<Int>()
        val services = mutableListOf<String>()

        for ((port, svc) in SCAN_PORTS) {
            if (isPortOpen(ip, port, timeoutMs = 170)) {
                openPorts.add(port)
                services.add(svc)
            }
        }

        val reachable = openPorts.isNotEmpty() || runCatching { InetAddress.getByName(ip).isReachable(160) }.getOrDefault(false)
        if (!reachable) return null

        var hostname = runCatching {
            val h = InetAddress.getByName(ip).canonicalHostName
            if (h != ip) h.substringBefore(".") else ""
        }.getOrDefault("")

        var isHomeLan = false
        var homeLanPort = 8095
        var homeLanName = ""
        var homeLanNodeId = ""
        var mac = ""
        var os = when {
            openPorts.contains(445) || openPorts.contains(3389) || openPorts.contains(135) -> "Windows"
            openPorts.contains(22) -> "Linux"
            else -> "Unknown"
        }

        // Probe candidate HomeLAN ports (8095, 8090) and verify actual /api/info response
        val candidatePorts = listOf(8095, 8090).filter { openPorts.contains(it) }
        for (p in candidatePorts) {
            val info = runCatching { apiClient.probeNode("http://$ip:$p") }.getOrNull()
            if (info != null && info.nodeId.isNotBlank()) {
                isHomeLan = true
                homeLanPort = p
                homeLanName = info.hostname
                homeLanNodeId = info.nodeId
                mac = info.mac
                os = info.os.ifBlank { os }
                if (hostname.isBlank()) hostname = info.hostname
                break
            }
        }
        // Clean false "homelan" service tag if port 8090 belonged to another app (not HomeLAN)
        val finalServices = if (isHomeLan) {
            services.distinct()
        } else {
            services.filterNot { it == "homelan" }.distinct()
        }

        val isPrinter = openPorts.contains(9100) || openPorts.contains(631)
        return ScannedHost(
            ip = ip,
            hostname = hostname,
            mac = mac,
            openPorts = openPorts,
            services = finalServices,
            isHomeLan = isHomeLan,
            isPrinter = isPrinter,
            homeLanNodeId = homeLanNodeId,
            homeLanName = homeLanName,
            homeLanPort = homeLanPort,
            os = os,
        )
    }

    private fun ipSortKey(ip: String): Int {
        val parts = ip.split(".")
        if (parts.size != 4) return Int.MAX_VALUE
        return (parts[0].toIntOrNull() ?: 0) * 16777216 +
            (parts[1].toIntOrNull() ?: 0) * 65536 +
            (parts[2].toIntOrNull() ?: 0) * 256 +
            (parts[3].toIntOrNull() ?: 0)
    }
}
