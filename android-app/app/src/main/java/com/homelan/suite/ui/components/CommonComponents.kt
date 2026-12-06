package com.homelan.suite.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.DeviceRuntimeState
import com.homelan.suite.model.DeviceStatus
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.ui.theme.HomeLanColors
import java.util.Locale

fun formatBytes(bytes: Long): String {
    if (bytes <= 0L) return "0 B"
    val units = arrayOf("B", "KB", "MB", "GB", "TB")
    var v = bytes.toDouble()
    var idx = 0
    while (v >= 1024.0 && idx < units.lastIndex) {
        v /= 1024.0
        idx++
    }
    return if (idx == 0) "${bytes} B" else String.format(Locale.US, "%.1f %s", v, units[idx])
}

@Composable
fun StatusPill(
    label: String,
    color: Color,
    bgColor: Color,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier,
        color = bgColor,
        shape = RoundedCornerShape(999.dp),
        border = BorderStroke(1.dp, color.copy(alpha = 0.35f)),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(7.dp)
                    .clip(CircleShape)
                    .background(color)
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = color,
                maxLines = 1,
            )
        }
    }
}

@Composable
fun DeviceStatusBadge(status: DeviceStatus) {
    when (status) {
        DeviceStatus.ONLINE_LAN -> StatusPill("Booted · Online", HomeLanColors.Success, HomeLanColors.SuccessSoft)
        DeviceStatus.ONLINE_REMOTE -> StatusPill("Booted · Remote", HomeLanColors.Accent, HomeLanColors.AccentSoft)
        DeviceStatus.ONLINE_NO_SUITE -> StatusPill("Booted · LAN", HomeLanColors.Success, HomeLanColors.SuccessSoft)
        DeviceStatus.PRINTER_ACTIVE -> StatusPill("Active · Ready", HomeLanColors.Success, HomeLanColors.SuccessSoft)
        DeviceStatus.PRINTER_DEEP_SLEEP -> StatusPill("Deep Sleep", HomeLanColors.Warn, HomeLanColors.WarnSoft)
        DeviceStatus.BOOTING -> StatusPill("Waking…", HomeLanColors.Warn, HomeLanColors.WarnSoft)
        DeviceStatus.SHUTTING_DOWN -> StatusPill("Powering off…", HomeLanColors.Danger, HomeLanColors.DangerSoft)
        DeviceStatus.CHECKING -> StatusPill("Checking…", HomeLanColors.TextSecondary, HomeLanColors.CardElevated)
        DeviceStatus.OFFLINE -> StatusPill("Offline", HomeLanColors.TextMuted, HomeLanColors.CardElevated)
    }
}

/**
 * Compact horizontal PC selector shown at the top of Files / Disks / Printers tabs
 * so the user can hop between desktops with a single thumb tap.
 */
@Composable
fun ActiveDeviceSelectorStrip(
    devices: List<SavedDevice>,
    runtime: Map<String, DeviceRuntimeState>,
    selectedDeviceId: String?,
    onSelect: (String) -> Unit,
    onRefresh: () -> Unit,
) {
    val pcDevices = devices.filter { !it.isPrinter }
    if (pcDevices.isEmpty()) return
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState())
            .padding(horizontal = 12.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        pcDevices.forEach { dev ->
            val rt = runtime[dev.id]
            val online = rt?.isOnline == true
            val bootedOnly = rt?.status == DeviceStatus.ONLINE_NO_SUITE
            val selected = dev.id == selectedDeviceId
            val dotColor = when {
                rt?.status == DeviceStatus.BOOTING -> HomeLanColors.Warn
                online -> HomeLanColors.Success
                bootedOnly -> HomeLanColors.Accent
                else -> HomeLanColors.TextMuted
            }
            Surface(
                color = if (selected) HomeLanColors.PrimarySoft else HomeLanColors.Card,
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(
                    1.dp,
                    if (selected) HomeLanColors.Primary else HomeLanColors.Border,
                ),
                modifier = Modifier.clickable { onSelect(dev.id) },
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(8.dp)
                            .clip(CircleShape)
                            .background(dotColor)
                    )
                    Text(
                        text = dev.name,
                        style = MaterialTheme.typography.labelMedium,
                        color = if (selected) HomeLanColors.TextPrimary else HomeLanColors.TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
        Surface(
            color = HomeLanColors.Card,
            shape = RoundedCornerShape(10.dp),
            border = BorderStroke(1.dp, HomeLanColors.Border),
            modifier = Modifier.clickable { onRefresh() },
        ) {
            Box(modifier = Modifier.padding(7.dp)) {
                Icon(
                    imageVector = Icons.Rounded.Refresh,
                    contentDescription = "Refresh",
                    tint = HomeLanColors.TextSecondary,
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

/**
 * Shown on Files / Disks / Printers tabs when the selected desktop is currently offline —
 * gives a direct 1-tap Wake-on-LAN button right where the user is!
 */
@Composable
fun OfflineDeviceWakeCard(
    device: SavedDevice?,
    runtime: DeviceRuntimeState?,
    featureName: String,
    onWake: (SavedDevice) -> Unit,
    onGoToHub: () -> Unit,
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(16.dp),
        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
        border = BorderStroke(1.dp, HomeLanColors.Border),
        shape = RoundedCornerShape(14.dp),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(20.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = if (device != null) Icons.Rounded.PowerSettingsNew else Icons.Rounded.Computer,
                contentDescription = null,
                tint = if (runtime?.status == DeviceStatus.BOOTING) HomeLanColors.Warn else HomeLanColors.Primary,
                modifier = Modifier.size(40.dp),
            )
            if (device == null) {
                Text(
                    text = "No Desktop Added Yet",
                    style = MaterialTheme.typography.titleMedium,
                    color = HomeLanColors.TextPrimary,
                )
                Text(
                    text = "Scan your LAN or add your Windows/Linux desktop in the Home Hub to use $featureName.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = HomeLanColors.TextSecondary,
                )
                Button(
                    onClick = onGoToHub,
                    colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                ) {
                    Text("Go to Home Hub")
                }
            } else if (runtime?.status == DeviceStatus.BOOTING) {
                CircularProgressIndicator(
                    modifier = Modifier.size(26.dp),
                    strokeWidth = 2.5.dp,
                    color = HomeLanColors.Warn,
                )
                Text(
                    text = "Booting ${device.name}…",
                    style = MaterialTheme.typography.titleMedium,
                    color = HomeLanColors.Warn,
                )
                Text(
                    text = runtime.statusNote.ifBlank { "Waiting for HomeLAN Suite to start on ${device.lanIp}…" },
                    style = MaterialTheme.typography.bodySmall,
                    color = HomeLanColors.TextSecondary,
                )
            } else if (runtime?.status == DeviceStatus.ONLINE_NO_SUITE) {
                Text(
                    text = "${device.name} is Already Booted",
                    style = MaterialTheme.typography.titleMedium,
                    color = HomeLanColors.Success,
                )
                Text(
                    text = runtime.statusNote.ifBlank {
                        "Desktop is online on LAN, but HomeLAN Suite backend is not responding on port ${device.port}. Start HomeLAN Suite on the PC for $featureName."
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = HomeLanColors.TextSecondary,
                )
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(
                        onClick = {},
                        enabled = false,
                        colors = ButtonDefaults.buttonColors(
                            disabledContainerColor = HomeLanColors.CardElevated,
                            disabledContentColor = HomeLanColors.TextMuted,
                        ),
                    ) {
                        Icon(Icons.Rounded.Bolt, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(5.dp))
                        Text("Already Booted")
                    }
                    OutlinedButton(
                        onClick = onGoToHub,
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                    ) {
                        Text("Home Hub", color = HomeLanColors.TextPrimary)
                    }
                }
            } else {
                Text(
                    text = "${device.name} is Powered Off",
                    style = MaterialTheme.typography.titleMedium,
                    color = HomeLanColors.TextPrimary,
                )
                Text(
                    text = "Boot ${device.name} over Wake-on-LAN to access $featureName remotely without touching the PC.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = HomeLanColors.TextSecondary,
                )
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(
                        onClick = { onWake(device) },
                        colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Success),
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                    ) {
                        Icon(Icons.Rounded.Bolt, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Wake (Boot PC)", fontWeight = FontWeight.SemiBold)
                    }
                    OutlinedButton(
                        onClick = onGoToHub,
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                    ) {
                        Text("Switch PC", color = HomeLanColors.TextPrimary)
                    }
                }
            }
        }
    }
}
