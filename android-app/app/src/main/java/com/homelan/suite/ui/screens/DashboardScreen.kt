package com.homelan.suite.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Print
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material.icons.rounded.RocketLaunch
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.AppSettings
import com.homelan.suite.model.DeviceKind
import com.homelan.suite.model.DeviceRuntimeState
import com.homelan.suite.model.DeviceStatus
import com.homelan.suite.model.PowerAction
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.ui.HomeLanUiState
import com.homelan.suite.ui.components.DeviceStatusBadge
import com.homelan.suite.ui.components.StatusPill
import com.homelan.suite.ui.theme.HomeLanColors
import java.util.Locale
import java.util.UUID

@Composable
fun DashboardScreen(
    state: HomeLanUiState,
    onRefresh: () -> Unit,
    onWake: (SavedDevice, Boolean) -> Unit,
    onPowerAction: (SavedDevice, PowerAction, String) -> Unit,
    onOpenWebSuite: (SavedDevice) -> Unit,
    onSelectDevice: (String) -> Unit,
    onSaveDevice: (SavedDevice) -> Unit,
    onDeleteDevice: (String) -> Unit,
    onSaveSettings: (AppSettings) -> Unit,
    onGoToScanner: () -> Unit,
    onLaunchTermux: () -> Unit,
) {
    var editingDevice by remember { mutableStateOf<SavedDevice?>(null) }
    var showAddDialog by remember { mutableStateOf(false) }
    var showSettingsDialog by remember { mutableStateOf(false) }
    var pendingPower by remember { mutableStateOf<Pair<SavedDevice, PowerAction>?>(null) }

    val onlineCount = state.devices.count { state.runtime[it.id]?.isBootedOrActive == true }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(HomeLanColors.Bg),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // Compact Pocket Header & Network Status Card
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
                            Text(
                                text = "HomeLAN Suite Mobile",
                                style = MaterialTheme.typography.titleLarge,
                                color = HomeLanColors.TextPrimary,
                            )
                            Text(
                                text = "Always-on WOL, Power & Desktop Control",
                                style = MaterialTheme.typography.bodySmall,
                                color = HomeLanColors.TextSecondary,
                            )
                        }
                        Row {
                            IconButton(onClick = onRefresh) {
                                Icon(Icons.Rounded.Refresh, contentDescription = "Refresh", tint = HomeLanColors.TextSecondary)
                            }
                            IconButton(onClick = { showSettingsDialog = true }) {
                                Icon(Icons.Rounded.Settings, contentDescription = "Settings", tint = HomeLanColors.TextSecondary)
                            }
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        val netLabel = when {
                            state.phoneNetwork.isVpnActive -> "VPN / Tailscale · ${state.phoneNetwork.ip}"
                            state.phoneNetwork.isWifiConnected -> "Wi-Fi · ${state.phoneNetwork.ip}"
                            else -> "Remote · ${state.phoneNetwork.ip}"
                        }
                        StatusPill(
                            label = netLabel,
                            color = if (state.phoneNetwork.isWifiConnected || state.phoneNetwork.isVpnActive) HomeLanColors.Accent else HomeLanColors.Warn,
                            bgColor = if (state.phoneNetwork.isWifiConnected || state.phoneNetwork.isVpnActive) HomeLanColors.AccentSoft else HomeLanColors.WarnSoft,
                        )
                        StatusPill(
                            label = "$onlineCount / ${state.devices.size} Online",
                            color = if (onlineCount > 0) HomeLanColors.Success else HomeLanColors.TextMuted,
                            bgColor = if (onlineCount > 0) HomeLanColors.SuccessSoft else HomeLanColors.CardElevated,
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Button(
                            onClick = { showAddDialog = true },
                            modifier = Modifier.weight(1f),
                            colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                            contentPadding = PaddingValues(vertical = 8.dp),
                        ) {
                            Icon(Icons.Rounded.Add, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Add PC", style = MaterialTheme.typography.labelLarge)
                        }
                        OutlinedButton(
                            onClick = onGoToScanner,
                            modifier = Modifier.weight(1f),
                            border = BorderStroke(1.dp, HomeLanColors.Border),
                            contentPadding = PaddingValues(vertical = 8.dp),
                        ) {
                            Icon(Icons.Rounded.Radar, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Scan LAN", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelLarge)
                        }
                        OutlinedButton(
                            onClick = onLaunchTermux,
                            border = BorderStroke(1.dp, HomeLanColors.Border),
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                        ) {
                            Icon(Icons.Rounded.Terminal, contentDescription = "Termux", tint = HomeLanColors.Success, modifier = Modifier.size(16.dp))
                        }
                    }
                }
            }
        }

        if (state.devices.isEmpty()) {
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
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Wifi,
                            contentDescription = null,
                            tint = HomeLanColors.Primary,
                            modifier = Modifier.size(40.dp),
                        )
                        Text(
                            text = "Listening for HomeLAN PCs (UDP 8091)",
                            style = MaterialTheme.typography.titleMedium,
                            color = HomeLanColors.TextPrimary,
                        )
                        Text(
                            text = "Any awake HomeLAN desktop on Wi-Fi appears automatically and syncs its MAC address for offline Wake-on-LAN. Or tap Add PC / Scan LAN to register your desktops right now.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = HomeLanColors.TextSecondary,
                        )
                    }
                }
            }
        } else {
            items(state.devices, key = { it.id }) { device ->
                val rt = state.runtime[device.id] ?: DeviceRuntimeState()
                DevicePowerCard(
                    device = device,
                    runtime = rt,
                    isSelected = state.selectedDevice?.id == device.id,
                    onSelect = { onSelectDevice(device.id) },
                    onWakeOnly = { onWake(device, false) },
                    onWakeAndLogin = { onWake(device, true) },
                    onPowerClick = { act -> pendingPower = device to act },
                    onOpenWebSuite = { onOpenWebSuite(device) },
                    onRecheck = onRefresh,
                    onEdit = { editingDevice = device },
                )
            }
        }
    }

    // Add or Edit Device Dialog
    if (showAddDialog || editingDevice != null) {
        DeviceEditorDialog(
            initial = editingDevice,
            onDismiss = {
                showAddDialog = false
                editingDevice = null
            },
            onSave = { dev ->
                onSaveDevice(dev)
                showAddDialog = false
                editingDevice = null
            },
            onDelete = editingDevice?.let { dev ->
                {
                    onDeleteDevice(dev.id)
                    editingDevice = null
                }
            },
        )
    }

    // Power Action Confirmation + PIN Dialog
    pendingPower?.let { (dev, action) ->
        PowerConfirmDialog(
            device = dev,
            action = action,
            defaultPin = dev.customPin.ifBlank { state.settings.defaultPin },
            onDismiss = { pendingPower = null },
            onConfirm = { enteredPin ->
                onPowerAction(dev, action, enteredPin)
                pendingPower = null
            },
        )
    }

    // Settings & Remote/Termux Guide Dialog
    if (showSettingsDialog) {
        SettingsAndRemoteDialog(
            settings = state.settings,
            onDismiss = { showSettingsDialog = false },
            onSave = { updated ->
                onSaveSettings(updated)
                showSettingsDialog = false
            },
            onLaunchTermux = onLaunchTermux,
        )
    }
}

@Composable
private fun DevicePowerCard(
    device: SavedDevice,
    runtime: DeviceRuntimeState,
    isSelected: Boolean,
    onSelect: () -> Unit,
    onWakeOnly: () -> Unit,
    onWakeAndLogin: () -> Unit,
    onPowerClick: (PowerAction) -> Unit,
    onOpenWebSuite: () -> Unit,
    onRecheck: () -> Unit,
    onEdit: () -> Unit,
) {
    val isBootedOrActive = runtime.isBootedOrActive
    Card(
        onClick = onSelect,
        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
        border = BorderStroke(
            width = if (isSelected) 1.5.dp else 1.dp,
            color = when {
                isSelected -> HomeLanColors.Primary
                isBootedOrActive -> HomeLanColors.Success.copy(alpha = 0.45f)
                runtime.status == DeviceStatus.PRINTER_DEEP_SLEEP -> HomeLanColors.Warn.copy(alpha = 0.5f)
                else -> HomeLanColors.Border
            },
        ),
        shape = RoundedCornerShape(14.dp),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Top Row: Name + OS + Status + Edit
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(36.dp)
                            .clip(RoundedCornerShape(10.dp))
                            .background(
                                when {
                                    isBootedOrActive -> HomeLanColors.SuccessSoft
                                    runtime.status == DeviceStatus.PRINTER_DEEP_SLEEP -> HomeLanColors.WarnSoft
                                    else -> HomeLanColors.CardElevated
                                }
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = if (device.isPrinter) Icons.Rounded.Print else Icons.Rounded.Computer,
                            contentDescription = null,
                            tint = when {
                                isBootedOrActive -> HomeLanColors.Success
                                runtime.status == DeviceStatus.PRINTER_DEEP_SLEEP -> HomeLanColors.Warn
                                else -> HomeLanColors.TextSecondary
                            },
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = device.name,
                            style = MaterialTheme.typography.titleMedium,
                            color = HomeLanColors.TextPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = buildString {
                                append(if (device.isPrinter) "Network Printer" else device.os.ifBlank { "PC" })
                                if (device.lanIp.isNotBlank()) {
                                    append(" · ${device.lanIp}")
                                    if (!device.isPrinter) append(":${device.port}")
                                }
                                if (device.remoteHost.isNotBlank()) append(" · Remote ✓")
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = HomeLanColors.TextSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    DeviceStatusBadge(runtime.status)
                    IconButton(onClick = onEdit, modifier = Modifier.size(32.dp)) {
                        Icon(Icons.Rounded.Edit, contentDescription = "Edit", tint = HomeLanColors.TextMuted, modifier = Modifier.size(16.dp))
                    }
                }
            }

            // MAC + Status Note / Live Telemetry
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = if (device.mac.isNotBlank()) "MAC: ${device.mac}" else "MAC not set (add for WOL)",
                    style = MaterialTheme.typography.labelSmall,
                    color = HomeLanColors.TextMuted,
                )
                if (runtime.stats != null) {
                    val s = runtime.stats
                    Text(
                        text = String.format(Locale.US, "CPU %.0f%% · RAM %.0f%%", s.cpuPercent, s.ramPercent),
                        style = MaterialTheme.typography.labelSmall,
                        color = HomeLanColors.Accent,
                    )
                }
            }

            if (runtime.status == DeviceStatus.ONLINE_NO_SUITE || runtime.status == DeviceStatus.PRINTER_DEEP_SLEEP || runtime.status == DeviceStatus.PRINTER_ACTIVE) {
                Text(
                    text = runtime.statusNote,
                    style = MaterialTheme.typography.bodySmall,
                    color = when (runtime.status) {
                        DeviceStatus.PRINTER_DEEP_SLEEP -> HomeLanColors.Warn
                        DeviceStatus.ONLINE_NO_SUITE -> HomeLanColors.Accent
                        else -> HomeLanColors.Success
                    },
                )
            }

            if (runtime.status == DeviceStatus.BOOTING || runtime.status == DeviceStatus.SHUTTING_DOWN) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    LinearProgressIndicator(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(4.dp)
                            .clip(RoundedCornerShape(999.dp)),
                        color = if (runtime.status == DeviceStatus.BOOTING) HomeLanColors.Warn else HomeLanColors.Danger,
                        trackColor = HomeLanColors.CardElevated,
                    )
                    Text(
                        text = runtime.statusNote,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (runtime.status == DeviceStatus.BOOTING) HomeLanColors.Warn else HomeLanColors.Danger,
                    )
                }
            }

            HorizontalDivider(color = HomeLanColors.Border.copy(alpha = 0.6f))

            // Primary Action Row — Tailored by Device Kind & Booted/Active State
            if (device.isPrinter) {
                val printerActive = runtime.status == DeviceStatus.PRINTER_ACTIVE
                val waking = runtime.status == DeviceStatus.BOOTING
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = onWakeOnly,
                        modifier = Modifier.weight(1.25f),
                        enabled = !printerActive && !waking,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = HomeLanColors.Warn,
                            disabledContainerColor = HomeLanColors.CardElevated,
                            disabledContentColor = HomeLanColors.TextMuted,
                        ),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                    ) {
                        if (waking) {
                            CircularProgressIndicator(modifier = Modifier.size(15.dp), strokeWidth = 2.dp, color = Color.White)
                        } else {
                            Icon(
                                imageVector = if (printerActive) Icons.Rounded.CheckCircle else Icons.Rounded.Bolt,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                        Spacer(Modifier.width(5.dp))
                        Text(
                            text = when {
                                printerActive -> "Active (WOL Off)"
                                waking -> "Waking Printer…"
                                else -> "Wake Printer (WOL)"
                            },
                            maxLines = 1,
                        )
                    }
                    OutlinedButton(
                        onClick = onOpenWebSuite,
                        enabled = device.lanIp.isNotBlank(),
                        modifier = Modifier.weight(0.9f),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
                    ) {
                        Icon(Icons.Rounded.Language, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Web UI", color = HomeLanColors.TextPrimary, maxLines = 1)
                    }
                }
            } else if (runtime.isOnline) {
                // Desktop is Booted + HomeLAN Suite is Online
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = onOpenWebSuite,
                        modifier = Modifier.weight(1.3f),
                        colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                    ) {
                        Icon(Icons.Rounded.Language, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(5.dp))
                        Text("Open Suite", maxLines = 1)
                    }
                    Button(
                        onClick = { onPowerClick(PowerAction.SHUTDOWN) },
                        modifier = Modifier.weight(1f),
                        colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Danger),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
                    ) {
                        Icon(Icons.Rounded.PowerSettingsNew, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Shutdown", maxLines = 1)
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    // Greyed-out disabled WOL indicator since PC is already booted
                    OutlinedButton(
                        onClick = {},
                        enabled = false,
                        modifier = Modifier.weight(1.1f),
                        border = BorderStroke(1.dp, HomeLanColors.Border.copy(alpha = 0.4f)),
                        contentPadding = PaddingValues(vertical = 6.dp),
                    ) {
                        Icon(Icons.Rounded.CheckCircle, contentDescription = null, tint = HomeLanColors.TextMuted, modifier = Modifier.size(14.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Booted", color = HomeLanColors.TextMuted, style = MaterialTheme.typography.labelSmall, maxLines = 1)
                    }
                    OutlinedButton(
                        onClick = { onPowerClick(PowerAction.RESTART) },
                        modifier = Modifier.weight(1f),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        contentPadding = PaddingValues(vertical = 6.dp),
                    ) {
                        Icon(Icons.Rounded.RestartAlt, contentDescription = null, tint = HomeLanColors.Warn, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Restart", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelSmall)
                    }
                    OutlinedButton(
                        onClick = { onPowerClick(PowerAction.SLEEP) },
                        modifier = Modifier.weight(0.95f),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        contentPadding = PaddingValues(vertical = 6.dp),
                    ) {
                        Icon(Icons.Rounded.Bedtime, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Sleep", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelSmall)
                    }
                }
            } else if (runtime.status == DeviceStatus.ONLINE_NO_SUITE) {
                // Desktop IS already booted & online on LAN, but HomeLAN backend on port 8095 isn't running yet
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = {},
                        enabled = false,
                        modifier = Modifier.weight(1.25f),
                        colors = ButtonDefaults.buttonColors(
                            disabledContainerColor = HomeLanColors.CardElevated,
                            disabledContentColor = HomeLanColors.TextMuted,
                        ),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 9.dp),
                    ) {
                        Icon(Icons.Rounded.CheckCircle, contentDescription = null, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(5.dp))
                        Text("Already Booted (WOL Off)", maxLines = 1, style = MaterialTheme.typography.labelMedium)
                    }
                    OutlinedButton(
                        onClick = onRecheck,
                        modifier = Modifier.weight(0.85f),
                        border = BorderStroke(1.dp, HomeLanColors.Primary),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 9.dp),
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = null, tint = HomeLanColors.Primary, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Recheck", color = HomeLanColors.Primary, maxLines = 1, style = MaterialTheme.typography.labelMedium)
                    }
                }
            } else {
                // Desktop is genuinely Offline — enable Boot & Login and Wake WOL
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = onWakeAndLogin,
                        modifier = Modifier.weight(1.35f),
                        enabled = runtime.status != DeviceStatus.BOOTING,
                        colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Success),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 9.dp),
                    ) {
                        if (runtime.status == DeviceStatus.BOOTING) {
                            CircularProgressIndicator(modifier = Modifier.size(15.dp), strokeWidth = 2.dp, color = Color.White)
                        } else {
                            Icon(Icons.Rounded.RocketLaunch, contentDescription = null, modifier = Modifier.size(16.dp))
                        }
                        Spacer(Modifier.width(5.dp))
                        Text("Boot & Login", fontWeight = FontWeight.SemiBold, maxLines = 1)
                    }
                    OutlinedButton(
                        onClick = onWakeOnly,
                        enabled = runtime.status != DeviceStatus.BOOTING,
                        modifier = Modifier.weight(0.95f),
                        border = BorderStroke(1.dp, HomeLanColors.Success.copy(alpha = 0.6f)),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 9.dp),
                    ) {
                        Icon(Icons.Rounded.Bolt, contentDescription = null, tint = HomeLanColors.Success, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Wake WOL", color = HomeLanColors.Success, maxLines = 1)
                    }
                }
            }
        }
    }
}

@Composable
private fun PowerConfirmDialog(
    device: SavedDevice,
    action: PowerAction,
    defaultPin: String,
    onDismiss: () -> Unit,
    onConfirm: (String) -> Unit,
) {
    var pin by remember { mutableStateOf(defaultPin) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HomeLanColors.Surface,
        title = { Text("${action.label} ${device.name}?", color = HomeLanColors.TextPrimary) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "This will send a ${action.label.lowercase()} command to ${device.name} (${device.lanIp.ifBlank { device.remoteHost }}).",
                    style = MaterialTheme.typography.bodyMedium,
                    color = HomeLanColors.TextSecondary,
                )
                OutlinedTextField(
                    value = pin,
                    onValueChange = { pin = it },
                    label = { Text("HomeLAN Power PIN (default 1234)") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = { onConfirm(pin) },
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (action == PowerAction.SHUTDOWN) HomeLanColors.Danger else HomeLanColors.Primary,
                ),
            ) {
                Text(action.label)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Cancel") }
        },
    )
}

@Composable
private fun DeviceEditorDialog(
    initial: SavedDevice?,
    onDismiss: () -> Unit,
    onSave: (SavedDevice) -> Unit,
    onDelete: (() -> Unit)?,
) {
    var name by remember { mutableStateOf(initial?.name ?: "") }
    var mac by remember { mutableStateOf(initial?.mac ?: "") }
    var lanIp by remember { mutableStateOf(initial?.lanIp ?: "") }
    var port by remember { mutableStateOf((initial?.port ?: 8095).toString()) }
    var os by remember { mutableStateOf(initial?.os ?: "Windows") }
    var kind by remember { mutableStateOf(initial?.kind ?: DeviceKind.PC) }
    var remoteHost by remember { mutableStateOf(initial?.remoteHost ?: "") }
    var remotePort by remember { mutableStateOf((initial?.remotePort ?: 8095).toString()) }
    var remoteWolHost by remember { mutableStateOf(initial?.remoteWolHost ?: "") }
    var remoteWolPort by remember { mutableStateOf((initial?.remoteWolPort ?: 9).toString()) }
    var customPin by remember { mutableStateOf(initial?.customPin ?: "") }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HomeLanColors.Surface,
        title = {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(if (initial == null) "Add Desktop / PC" else "Edit ${initial.name}", color = HomeLanColors.TextPrimary)
                if (onDelete != null) {
                    IconButton(onClick = onDelete) {
                        Icon(Icons.Rounded.Delete, contentDescription = "Delete", tint = HomeLanColors.Danger)
                    }
                }
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(
                        selected = kind == DeviceKind.PC,
                        onClick = {
                            kind = DeviceKind.PC
                            if (os == "Printer") os = "Windows"
                            if (port == "80") port = "8095"
                        },
                        label = { Text("Desktop / PC") },
                    )
                    FilterChip(
                        selected = kind == DeviceKind.PRINTER,
                        onClick = {
                            kind = DeviceKind.PRINTER
                            os = "Printer"
                            port = "80"
                        },
                        label = { Text("Printer (Brother / LAN)") },
                    )
                }
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text(if (kind == DeviceKind.PRINTER) "Printer Name (e.g. Brother MFC)" else "Device Name (e.g. Desktop-1)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = mac,
                    onValueChange = { mac = it },
                    label = { Text("MAC Address (AA:BB:CC:DD:EE:FF)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = lanIp,
                        onValueChange = { lanIp = it },
                        label = { Text("Home LAN IP") },
                        placeholder = { Text("192.168.1.10") },
                        singleLine = true,
                        modifier = Modifier.weight(1.5f),
                    )
                    OutlinedTextField(
                        value = port,
                        onValueChange = { port = it.filter(Char::isDigit) },
                        label = { Text("Port") },
                        singleLine = true,
                        modifier = Modifier.weight(0.8f),
                    )
                }
                OutlinedTextField(
                    value = os,
                    onValueChange = { os = it },
                    label = { Text("OS (Windows / Linux)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )

                HorizontalDivider(color = HomeLanColors.Border)
                Text("Remote Connection (Optional — Outside Home Wi-Fi)", style = MaterialTheme.typography.labelMedium, color = HomeLanColors.Accent)

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = remoteHost,
                        onValueChange = { remoteHost = it },
                        label = { Text("Tailscale IP / DDNS") },
                        placeholder = { Text("100.x.y.z") },
                        singleLine = true,
                        modifier = Modifier.weight(1.5f),
                    )
                    OutlinedTextField(
                        value = remotePort,
                        onValueChange = { remotePort = it.filter(Char::isDigit) },
                        label = { Text("Port") },
                        singleLine = true,
                        modifier = Modifier.weight(0.8f),
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = remoteWolHost,
                        onValueChange = { remoteWolHost = it },
                        label = { Text("Wake-on-WAN Host") },
                        placeholder = { Text("home.duckdns.org") },
                        singleLine = true,
                        modifier = Modifier.weight(1.5f),
                    )
                    OutlinedTextField(
                        value = remoteWolPort,
                        onValueChange = { remoteWolPort = it.filter(Char::isDigit) },
                        label = { Text("UDP") },
                        singleLine = true,
                        modifier = Modifier.weight(0.8f),
                    )
                }
                OutlinedTextField(
                    value = customPin,
                    onValueChange = { customPin = it },
                    label = { Text("Custom Power PIN (optional)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val cleanName = name.trim().ifBlank { lanIp.trim().ifBlank { "My Desktop" } }
                    onSave(
                        SavedDevice(
                            id = initial?.id ?: UUID.randomUUID().toString().take(12),
                            name = cleanName,
                            mac = mac.trim(),
                            lanIp = lanIp.trim(),
                            port = port.toIntOrNull() ?: if (kind == DeviceKind.PRINTER) 80 else 8095,
                            os = os.trim().ifBlank { if (kind == DeviceKind.PRINTER) "Printer" else "Windows" },
                            kind = kind,
                            remoteHost = remoteHost.trim(),
                            remotePort = remotePort.toIntOrNull() ?: 8095,
                            remoteWolHost = remoteWolHost.trim(),
                            remoteWolPort = remoteWolPort.toIntOrNull() ?: 9,
                            customPin = customPin.trim(),
                            isHomeLan = true,
                        )
                    )
                },
                colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
            ) {
                Text("Save")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Cancel") }
        },
    )
}

@Composable
private fun SettingsAndRemoteDialog(
    settings: AppSettings,
    onDismiss: () -> Unit,
    onSave: (AppSettings) -> Unit,
    onLaunchTermux: () -> Unit,
) {
    var defaultPin by remember { mutableStateOf(settings.defaultPin) }
    var globalRelay by remember { mutableStateOf(settings.globalRelayUrl) }
    var autoOpen by remember { mutableStateOf(settings.autoOpenSuiteOnWake) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HomeLanColors.Surface,
        title = { Text("Settings & Remote Setup", color = HomeLanColors.TextPrimary) },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                OutlinedTextField(
                    value = defaultPin,
                    onValueChange = { defaultPin = it },
                    label = { Text("Default Security / Power PIN") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = globalRelay,
                    onValueChange = { globalRelay = it },
                    label = { Text("Global Remote WOL Relay URL (optional)") },
                    placeholder = { Text("http://100.x.y.z:8095") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Auto-open Suite when Boot completes", style = MaterialTheme.typography.bodySmall, color = HomeLanColors.TextPrimary)
                    Switch(checked = autoOpen, onCheckedChange = { autoOpen = it })
                }

                HorizontalDivider(color = HomeLanColors.Border)
                Text("Remote Access & Termux Tips", style = MaterialTheme.typography.titleSmall, color = HomeLanColors.Accent)
                Text(
                    text = "• Home Wi-Fi: App sends direct UDP Magic Packets on ports 9 & 7 — works even when EVERY PC is powered off.\n" +
                        "• Away from Home (Tailscale): Install Tailscale on phone + desktops (or an always-on router/Pi/spare phone running Termux). Add the Tailscale 100.x.y.z IP as Remote Host or Relay URL.\n" +
                        "• Wake-on-WAN (DDNS): Forward UDP port 9 on your router and enter your DuckDNS/DDNS host per PC.\n" +
                        "• Desktop Auto-Start: Run scripts/setup-windows.ps1 -InstallAutoStart on Windows so HomeLAN starts automatically on boot!",
                    style = MaterialTheme.typography.bodySmall,
                    color = HomeLanColors.TextSecondary,
                )
                OutlinedButton(
                    onClick = onLaunchTermux,
                    modifier = Modifier.fillMaxWidth(),
                    border = BorderStroke(1.dp, HomeLanColors.Success.copy(alpha = 0.5f)),
                ) {
                    Icon(Icons.Rounded.Terminal, contentDescription = null, tint = HomeLanColors.Success, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Open Termux (Python on Android)", color = HomeLanColors.Success)
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    onSave(
                        settings.copy(
                            defaultPin = defaultPin.trim().ifBlank { "1234" },
                            globalRelayUrl = globalRelay.trim(),
                            autoOpenSuiteOnWake = autoOpen,
                        )
                    )
                },
                colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
            ) {
                Text("Save")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        },
    )
}
