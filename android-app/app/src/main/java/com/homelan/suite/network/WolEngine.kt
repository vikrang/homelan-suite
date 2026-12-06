package com.homelan.suite.network

import android.content.Context
import android.net.wifi.WifiManager
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.WolResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface

object WolEngine {
    private val MAC_REGEX = Regex("^[0-9A-Fa-f]{2}(?:[:-]?[0-9A-Fa-f]{2}){5}$")

    fun normalizeMac(raw: String): String {
        val cleaned = raw.trim().uppercase().replace("-", ":")
        require(MAC_REGEX.matches(cleaned)) { "Invalid MAC address: $raw (use AA:BB:CC:DD:EE:FF)" }
        val hexOnly = cleaned.replace(Regex("[^0-9A-F]"), "")
        return (0 until 12 step 2).joinToString(":") { hexOnly.substring(it, it + 2) }
    }

    fun buildMagicPacket(mac: String): ByteArray {
        val normalized = normalizeMac(mac)
        val macBytes = normalized.split(":").map { it.toInt(16).toByte() }.toByteArray()
        require(macBytes.size == 6) { "MAC must be 6 bytes" }
        val packet = ByteArray(6 + 16 * 6)
        for (i in 0 until 6) {
            packet[i] = 0xFF.toByte()
        }
        for (repeat in 0 until 16) {
            System.arraycopy(macBytes, 0, packet, 6 + repeat * 6, 6)
        }
        return packet
    }

    fun getLocalBroadcastAddresses(): Set<String> {
        val result = linkedSetOf("255.255.255.255")
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return result
            while (interfaces.hasMoreElements()) {
                val nif = interfaces.nextElement()
                if (!nif.isUp || nif.isLoopback) continue
                for (ia in nif.interfaceAddresses) {
                    val addr = ia.address
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        ia.broadcast?.hostAddress?.let { b ->
                            if (b.isNotBlank() && b != "0.0.0.0") result.add(b)
                        }
                        // Also add /24 fallback broadcast for safety
                        val parts = addr.hostAddress?.split(".")
                        if (parts != null && parts.size == 4) {
                            result.add("${parts[0]}.${parts[1]}.${parts[2]}.255")
                        }
                    }
                }
            }
        } catch (_: Exception) {
        }
        return result
    }

    /**
     * Send Wake-on-LAN via all available paths:
     * 1. Local LAN UDP broadcast (ports 9 & 7, 3 bursts for Wi-Fi reliability)
     * 2. Direct Wake-on-WAN (DDNS / public host + custom UDP port) if configured
     * 3. Remote Relay PC (`/api/wol` on any online HomeLAN peer or configured relay URL)
     */
    suspend fun wakeDevice(
        context: Context,
        device: SavedDevice,
        relayUrls: List<String>,
        apiClient: HomeLanApiClient,
    ): WolResult = withContext(Dispatchers.IO) {
        val normalizedMac = try {
            normalizeMac(device.mac)
        } catch (e: Exception) {
            return@withContext WolResult(false, emptyList(), e.message ?: "Invalid MAC address")
        }

        val magicPacket = buildMagicPacket(normalizedMac)
        val channels = mutableListOf<String>()

        // Acquire Wi-Fi multicast lock briefly for reliable LAN broadcast on Android
        val wifiManager = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val lock = runCatching {
            wifiManager?.createMulticastLock("homelan-wol-lock")?.apply {
                setReferenceCounted(false)
                acquire()
            }
        }.getOrNull()

        try {
            // 1. Local LAN broadcast targets + device subnet + direct LAN IP
            val targets = getLocalBroadcastAddresses().toMutableSet()
            val lanParts = device.lanIp.trim().split(".")
            if (lanParts.size == 4 && lanParts.all { it.toIntOrNull() in 0..255 }) {
                targets.add("${lanParts[0]}.${lanParts[1]}.${lanParts[2]}.255")
                targets.add(device.lanIp.trim())
            }

            DatagramSocket().use { socket ->
                socket.broadcast = true
                // Send 3 bursts to beat occasional Wi-Fi packet loss
                repeat(3) { burst ->
                    for (host in targets) {
                        for (port in intArrayOf(9, 7)) {
                            runCatching {
                                val addr = InetAddress.getByName(host)
                                val dp = DatagramPacket(magicPacket, magicPacket.size, addr, port)
                                socket.send(dp)
                                if (burst == 0) channels.add("LAN $host:$port")
                            }
                        }
                    }
                    if (burst < 2) delay(110)
                }

                // 2. Direct Wake-on-WAN (DDNS / Public IP + Router Port Forward)
                val wanHost = device.remoteWolHost.trim()
                if (wanHost.isNotEmpty()) {
                    val wanPort = if (device.remoteWolPort in 1..65535) device.remoteWolPort else 9
                    repeat(2) { burst ->
                        runCatching {
                            val addr = InetAddress.getByName(wanHost)
                            val dp = DatagramPacket(magicPacket, magicPacket.size, addr, wanPort)
                            socket.send(dp)
                            if (burst == 0) channels.add("WAN $wanHost:$wanPort")
                        }
                        if (burst == 0) delay(120)
                    }
                }
            }
        } catch (_: Exception) {
        } finally {
            runCatching { if (lock?.isHeld == true) lock.release() }
        }

        // 3. Remote HomeLAN Relay (e.g., another awake HomeLAN PC over Tailscale/VPN or DDNS)
        for (relay in relayUrls.distinct().filter { it.isNotBlank() }) {
            val res = runCatching {
                apiClient.triggerRemoteWol(relay, normalizedMac, device.lanIp)
            }
            if (res.isSuccess) {
                channels.add("Relay ${relay.removePrefix("http://").removePrefix("https://")}")
                break
            }
        }

        if (channels.isEmpty()) {
            WolResult(
                success = false,
                channels = emptyList(),
                message = "Could not send Magic Packet. Connect to Home Wi-Fi, configure a Remote Relay (Tailscale), or set a Wake-on-WAN DDNS host.",
            )
        } else {
            val summary = buildString {
                append("Wake signal sent to ${device.name} ($normalizedMac) via ")
                val shown = channels.take(3).joinToString(", ")
                append(shown)
                if (channels.size > 3) append(" +${channels.size - 3} more")
            }
            WolResult(success = true, channels = channels, message = summary)
        }
    }

    /**
     * Wake a network printer (e.g., Brother printers in Deep Sleep) by sending:
     * 1. IEEE 802.3 Wake-on-LAN Magic Packets (if MAC is known, across LAN + relays)
     * 2. Directed TCP/HTTP wake nudges to ports 80, 631, and 9100 (wakes Brother Web/IPP engine)
     */
    suspend fun wakePrinter(
        context: Context,
        name: String,
        mac: String,
        ip: String,
        relayUrls: List<String>,
        apiClient: HomeLanApiClient,
    ): WolResult = withContext(Dispatchers.IO) {
        val channels = mutableListOf<String>()

        if (mac.isNotBlank()) {
            val dummy = SavedDevice(name = name, mac = mac, lanIp = ip)
            val wolRes = wakeDevice(context, dummy, relayUrls, apiClient)
            if (wolRes.success) {
                channels.addAll(wolRes.channels)
            }
        }

        val cleanIp = ip.trim()
        if (cleanIp.isNotBlank()) {
            // Send gentle directed TCP/HTTP nudges to bring Brother network interface out of Deep Sleep
            repeat(2) {
                for (port in intArrayOf(80, 631, 9100)) {
                    runCatching {
                        java.net.Socket().use { sock ->
                            sock.connect(java.net.InetSocketAddress(cleanIp, port), 500)
                            if (port == 80) {
                                sock.getOutputStream().write("HEAD / HTTP/1.0\r\nHost: $cleanIp\r\n\r\n".toByteArray())
                                sock.getOutputStream().flush()
                            }
                            channels.add("Wake-Probe $cleanIp:$port")
                        }
                    }
                }
                // Also send ICMP reachability ping to stimulate ARP/NIC wake
                runCatching { InetAddress.getByName(cleanIp).isReachable(500) }
                delay(250)
            }
        }

        val distinct = channels.distinct()
        if (distinct.isEmpty()) {
            WolResult(
                success = false,
                channels = emptyList(),
                message = "Could not wake $name. Add its MAC address and/or LAN IP on Home Wi-Fi.",
            )
        } else {
            WolResult(
                success = true,
                channels = distinct,
                message = "Wake signal (WOL + network nudge) sent to $name.",
            )
        }
    }
}
