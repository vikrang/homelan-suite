package com.homelan.suite.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.Print
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.Router
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.ScannedHost
import com.homelan.suite.ui.HomeLanUiState
import com.homelan.suite.ui.components.StatusPill
import com.homelan.suite.ui.theme.HomeLanColors

internal fun findMatchingSavedDevice(host: ScannedHost, savedDevices: List<SavedDevice>): SavedDevice? {
    return savedDevices.firstOrNull { saved ->
        (host.mac.isNotBlank() && saved.mac.equals(host.mac, ignoreCase = true)) ||
            (host.homeLanNodeId.isNotBlank() && saved.id == host.homeLanNodeId) ||
            (host.ip.isNotBlank() && saved.lanIp.equals(host.ip, ignoreCase = true))
    }
}

@Composable
fun ScannerScreen(
    state: HomeLanUiState,
    onStartScan: () -> Unit,
    onStopScan: () -> Unit,
    onAddHost: (ScannedHost) -> Unit,
) {
    var filter by remember { mutableStateOf("all") }

    val filtered = remember(state.scannedHosts, filter) {
        when (filter) {
            "homelan" -> state.scannedHosts.filter { it.isHomeLan }
            "pcs" -> state.scannedHosts.filter {
                it.openPorts.contains(445) || it.openPorts.contains(3389) || it.openPorts.contains(22) || it.isHomeLan
            }
            "printers" -> state.scannedHosts.filter { it.isPrinter }
            else -> state.scannedHosts
        }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(HomeLanColors.Bg),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = HomeLanColors.Surface),
                border = BorderStroke(1.dp, HomeLanColors.Border),
                shape = RoundedCornerShape(14.dp),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("Mobile LAN IP Scanner", style = MaterialTheme.typography.titleLarge, color = HomeLanColors.TextPrimary)
                            Text(
                                text = if (state.phoneNetwork.subnetPrefix.isNotBlank()) {
                                    "Subnet ${state.phoneNetwork.subnetPrefix}.0/24 · Phone IP ${state.phoneNetwork.ip}"
                                } else {
                                    "Connect to Wi-Fi to scan local devices"
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = HomeLanColors.TextSecondary,
                            )
                        }
                        if (state.isScanning) {
                            Button(
                                onClick = onStopScan,
                                colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Danger),
                            ) {
                                Icon(Icons.Rounded.Stop, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Stop")
                            }
                        } else {
                            Button(
                                onClick = onStartScan,
                                colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                            ) {
                                Icon(Icons.Rounded.Radar, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Scan")
                            }
                        }
                    }

                    if (state.isScanning) {
                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            LinearProgressIndicator(
                                progress = { state.scanProgress.coerceIn(0f, 1f) },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(5.dp)
                                    .clip(RoundedCornerShape(999.dp)),
                                color = HomeLanColors.Accent,
                                trackColor = HomeLanColors.CardElevated,
                            )
                            Text(
                                text = "Scanning 254 addresses (HomeLAN, SMB, RDP, SSH, Printers)… ${(state.scanProgress * 100).toInt()}%",
                                style = MaterialTheme.typography.labelSmall,
                                color = HomeLanColors.Accent,
                            )
                        }
                    }

                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("all" to "All (${state.scannedHosts.size})", "homelan" to "HomeLAN", "pcs" to "PCs", "printers" to "Printers")
                            .forEach { (key, label) ->
                                FilterChip(
                                    selected = filter == key,
                                    onClick = { filter = key },
                                    label = { Text(label, style = MaterialTheme.typography.labelSmall) },
                                )
                            }
                    }
                }
            }
        }

        if (filtered.isEmpty() && !state.isScanning) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                    border = BorderStroke(1.dp, HomeLanColors.Border),
                    shape = RoundedCornerShape(14.dp),
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(20.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(Icons.Rounded.Radar, contentDescription = null, tint = HomeLanColors.TextMuted, modifier = Modifier.size(36.dp))
                        Text(
                            text = if (state.scannedHosts.isEmpty()) "Tap Scan to discover devices on your Wi-Fi" else "No hosts match this filter",
                            style = MaterialTheme.typography.bodyMedium,
                            color = HomeLanColors.TextSecondary,
                        )
                    }
                }
            }
        } else {
            items(filtered, key = { it.ip }) { host ->
                val savedMatch = remember(host, state.devices) {
                    findMatchingSavedDevice(host, state.devices)
                }
                ScannedHostCard(
                    host = host,
                    savedDevice = savedMatch,
                    onAdd = { onAddHost(host) },
                )
            }
        }
    }
}

@Composable
private fun ScannedHostCard(
    host: ScannedHost,
    savedDevice: SavedDevice?,
    onAdd: () -> Unit,
) {
    val isSaved = savedDevice != null
    val displayName = savedDevice?.name?.ifBlank { null }
        ?: host.homeLanName.ifBlank { host.hostname.ifBlank { host.ip } }
    val displayMac = host.mac.ifBlank { savedDevice?.mac.orEmpty() }
    val displayOs = savedDevice?.os?.takeIf { it.isNotBlank() && it != "Unknown" }
        ?: host.os.takeIf { it.isNotBlank() && it != "Unknown" }.orEmpty()

    Card(
        colors = CardDefaults.cardColors(
            containerColor = if (isSaved) HomeLanColors.Surface else HomeLanColors.Card,
        ),
        border = BorderStroke(
            width = 1.dp,
            color = when {
                isSaved -> HomeLanColors.Border.copy(alpha = 0.45f)
                host.isHomeLan -> HomeLanColors.Success.copy(alpha = 0.5f)
                else -> HomeLanColors.Border
            },
        ),
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier.alpha(if (isSaved) 0.68f else 1f),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = when {
                    host.isPrinter -> Icons.Rounded.Print
                    host.isHomeLan || host.openPorts.contains(445) || host.openPorts.contains(3389) || host.openPorts.contains(135) || host.openPorts.contains(22) -> Icons.Rounded.Computer
                    else -> Icons.Rounded.Router
                },
                contentDescription = null,
                tint = when {
                    isSaved -> HomeLanColors.TextMuted
                    host.isHomeLan -> HomeLanColors.Success
                    host.isPrinter -> HomeLanColors.Warn
                    else -> HomeLanColors.Accent
                },
                modifier = Modifier.size(26.dp),
            )
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(
                    text = displayName,
                    style = MaterialTheme.typography.titleSmall,
                    color = if (isSaved) HomeLanColors.TextSecondary else HomeLanColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = buildString {
                        append(host.ip)
                        if (savedDevice != null && savedDevice.port > 0) append(":${savedDevice.port}")
                        if (displayOs.isNotBlank()) append(" · $displayOs")
                        if (host.hostname.isNotBlank() && !host.hostname.equals(displayName, ignoreCase = true)) {
                            append(" · ${host.hostname}")
                        }
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = if (isSaved) HomeLanColors.TextMuted else HomeLanColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (displayMac.isNotBlank() || !savedDevice?.remoteHost.isNullOrBlank()) {
                    Text(
                        text = buildString {
                            if (displayMac.isNotBlank()) append("MAC: $displayMac")
                            if (!savedDevice?.remoteHost.isNullOrBlank()) {
                                if (isNotEmpty()) append(" · ")
                                append("Remote: ${savedDevice?.remoteHost}")
                            }
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = HomeLanColors.TextMuted,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (host.services.isNotEmpty()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                        host.services.take(4).forEach { svc ->
                            val c = when {
                                isSaved -> HomeLanColors.TextMuted
                                svc == "homelan" -> HomeLanColors.Success
                                else -> HomeLanColors.Accent
                            }
                            StatusPill(svc.uppercase(), c, c.copy(alpha = 0.14f))
                        }
                    }
                }
            }
            if (isSaved) {
                Surface(
                    color = HomeLanColors.CardElevated,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(1.dp, HomeLanColors.Border.copy(alpha = 0.6f)),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.CheckCircle,
                            contentDescription = "Saved",
                            tint = HomeLanColors.TextMuted,
                            modifier = Modifier.size(14.dp),
                        )
                        Text(
                            text = "Saved",
                            style = MaterialTheme.typography.labelSmall,
                            color = HomeLanColors.TextMuted,
                        )
                    }
                }
            } else {
                OutlinedButton(
                    onClick = onAdd,
                    border = BorderStroke(1.dp, HomeLanColors.Primary),
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
                ) {
                    Icon(Icons.Rounded.Add, contentDescription = null, tint = HomeLanColors.Primary, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(3.dp))
                    Text("Save", color = HomeLanColors.Primary, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}
