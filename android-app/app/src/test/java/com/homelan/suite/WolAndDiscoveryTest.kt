package com.homelan.suite

import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.ScannedHost
import com.homelan.suite.network.LanDiscoveryService
import com.homelan.suite.network.WolEngine
import com.homelan.suite.ui.screens.findMatchingSavedDevice
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WolAndDiscoveryTest {

    @Test
    fun normalizeMac_acceptsColonsHyphensAndCompactHex() {
        assertEquals("AA:BB:CC:DD:EE:FF", WolEngine.normalizeMac("aa-bb-cc-dd-ee-ff"))
        assertEquals("01:23:45:67:89:AB", WolEngine.normalizeMac("0123456789ab"))
        assertEquals("DE:AD:BE:EF:00:11", WolEngine.normalizeMac(" de:ad:be:ef:00:11 "))
    }

    @Test
    fun buildMagicPacket_isExact102ByteIeee8023Payload() {
        val packet = WolEngine.buildMagicPacket("AA:BB:CC:DD:EE:FF")
        assertEquals(102, packet.size)
        for (i in 0 until 6) {
            assertEquals(0xFF.toByte(), packet[i])
        }
        val expectedMac = byteArrayOf(
            0xAA.toByte(), 0xBB.toByte(), 0xCC.toByte(),
            0xDD.toByte(), 0xEE.toByte(), 0xFF.toByte(),
        )
        for (repeat in 0 until 16) {
            for (b in 0 until 6) {
                assertEquals(expectedMac[b], packet[6 + repeat * 6 + b])
            }
        }
    }

    @Test(expected = IllegalArgumentException::class)
    fun normalizeMac_rejectsMalformedAddress() {
        WolEngine.normalizeMac("ZZ:BB:CC:DD:EE:FF")
    }

    @Test
    fun parseBeaconPayload_extractsSelfAndKnownDevices() {
        val payload = """
            {
              "magic": "HOMELAN_V1",
              "node_id": "pc1_abc",
              "name": "Desktop-Main",
              "ip": "192.168.1.10",
              "mac": "AA:BB:CC:DD:EE:01",
              "port": 8095,
              "os": "Windows",
              "known": [
                {
                  "id": "pc2_xyz",
                  "name": "Linux-Box",
                  "ip": "192.168.1.11",
                  "mac": "AA:BB:CC:DD:EE:02",
                  "port": 8095,
                  "os": "Linux",
                  "is_homelan": true
                }
              ]
            }
        """.trimIndent()

        val devices = LanDiscoveryService.parseBeaconPayload(payload, "192.168.1.10")
        assertEquals(2, devices.size)
        assertEquals("Desktop-Main", devices[0].name)
        assertEquals("AA:BB:CC:DD:EE:01", devices[0].mac)
        assertEquals("Linux-Box", devices[1].name)
        assertEquals("192.168.1.11", devices[1].lanIp)
        assertTrue(devices[1].isHomeLan)
    }

    @Test
    fun findMatchingSavedDevice_matchesByMacNodeIdOrIp() {
        val saved = listOf(
            SavedDevice(
                id = "pc1_abc",
                name = "Office Desktop",
                mac = "AA:BB:CC:DD:EE:01",
                lanIp = "192.168.1.10",
                port = 8095,
                os = "Windows",
            )
        )

        val matchByIp = findMatchingSavedDevice(ScannedHost(ip = "192.168.1.10"), saved)
        assertNotNull(matchByIp)
        assertEquals("Office Desktop", matchByIp?.name)

        val matchByMac = findMatchingSavedDevice(ScannedHost(ip = "192.168.1.99", mac = "aa:bb:cc:dd:ee:01"), saved)
        assertNotNull(matchByMac)
        assertEquals("Office Desktop", matchByMac?.name)

        val unmatched = findMatchingSavedDevice(ScannedHost(ip = "192.168.1.55", mac = "11:22:33:44:55:66"), saved)
        assertNull(unmatched)
    }
}
