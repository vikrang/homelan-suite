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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AddLink
import androidx.compose.material.icons.rounded.Build
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Eject
import androidx.compose.material.icons.rounded.HealthAndSafety
import androidx.compose.material.icons.rounded.PushPin
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Storage
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.StorageDrive
import com.homelan.suite.model.VolumeHealthInfo
import com.homelan.suite.ui.HomeLanUiState
import com.homelan.suite.ui.components.ActiveDeviceSelectorStrip
import com.homelan.suite.ui.components.OfflineDeviceWakeCard
import com.homelan.suite.ui.components.StatusPill
import com.homelan.suite.ui.components.formatBytes
import com.homelan.suite.ui.theme.HomeLanColors
import java.util.Locale

@Composable
fun DisksScreen(
    state: HomeLanUiState,
    onSelectDevice: (String) -> Unit,
    onRefreshDevices: () -> Unit,
    onWakeDevice: (SavedDevice) -> Unit,
    onGoToHub: () -> Unit,
    onRefreshDisks: () -> Unit,
    onMountShare: (String, String, String, String, String, Boolean) -> Unit,
    onUnmountShare: (String) -> Unit,
    onPinFolder: (String, String) -> Unit,
    onRunScanDisk: (String, String, String) -> Unit,
) {
    var showMountDialog by remember { mutableStateOf(false) }
    var showPinDialog by remember { mutableStateOf(false) }
    var scanTargetVolume by remember { mutableStateOf<VolumeHealthInfo?>(null) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(HomeLanColors.Bg),
    ) {
        ActiveDeviceSelectorStrip(
            devices = state.devices,
            runtime = state.runtime,
            selectedDeviceId = state.selectedDevice?.id,
            onSelect = onSelectDevice,
            onRefresh = onRefreshDevices,
        )

        val selected = state.selectedDevice
        val rt = state.selectedRuntime
        if (selected == null || rt?.isOnline != true) {
            OfflineDeviceWakeCard(
                device = selected,
                runtime = rt,
                featureName = "Disk Mount & ScanDisk",
                onWake = onWakeDevice,
                onGoToHub = onGoToHub,
            )
            return
        }

        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Actions Header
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
                            Column {
                                Text("Disks, Mounts & ScanDisk", style = MaterialTheme.typography.titleLarge, color = HomeLanColors.TextPrimary)
                                Text("Manage ${selected.name} storage pool & health", style = MaterialTheme.typography.bodySmall, color = HomeLanColors.TextSecondary)
                            }
                            IconButton(onClick = onRefreshDisks) {
                                Icon(Icons.Rounded.Refresh, contentDescription = "Refresh", tint = HomeLanColors.TextSecondary)
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(
                                onClick = { showMountDialog = true },
                                modifier = Modifier.weight(1f),
                                colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                                contentPadding = PaddingValues(vertical = 8.dp),
                            ) {
                                Icon(Icons.Rounded.AddLink, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(5.dp))
                                Text("Mount SMB")
                            }
                            OutlinedButton(
                                onClick = { showPinDialog = true },
                                modifier = Modifier.weight(1f),
                                border = BorderStroke(1.dp, HomeLanColors.Border),
                                contentPadding = PaddingValues(vertical = 8.dp),
                            ) {
                                Icon(Icons.Rounded.PushPin, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(5.dp))
                                Text("Pin Folder", color = HomeLanColors.TextPrimary)
                            }
                        }
                    }
                }
            }

            // ScanDisk Running / Result Banner
            if (state.isRunningScanDisk) {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                        border = BorderStroke(1.dp, HomeLanColors.Warn),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.5.dp, color = HomeLanColors.Warn)
                            Column {
                                Text("Running ScanDisk…", style = MaterialTheme.typography.titleSmall, color = HomeLanColors.Warn)
                                Text("Checking filesystem integrity on ${selected.name}. This can take 10–60 seconds.", style = MaterialTheme.typography.bodySmall, color = HomeLanColors.TextSecondary)
                            }
                        }
                    }
                }
            }

            state.scanDiskResult?.let { res ->
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                        border = BorderStroke(1.dp, if (res.healthy) HomeLanColors.Success else HomeLanColors.Warn),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Icon(
                                    imageVector = if (res.healthy) Icons.Rounded.CheckCircle else Icons.Rounded.Warning,
                                    contentDescription = null,
                                    tint = if (res.healthy) HomeLanColors.Success else HomeLanColors.Warn,
                                )
                                Text(
                                    text = "ScanDisk ${res.target}: ${res.summary}",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = if (res.healthy) HomeLanColors.Success else HomeLanColors.Warn,
                                )
                            }
                            Surface(
                                color = HomeLanColors.Bg,
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .heightIn(max = 220.dp),
                            ) {
                                Text(
                                    text = res.output.ifBlank { "Exit code: ${res.exitCode}" },
                                    style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                                    color = HomeLanColors.TextPrimary,
                                    modifier = Modifier
                                        .padding(10.dp)
                                        .verticalScroll(rememberScrollState()),
                                )
                            }
                        }
                    }
                }
            }

            // Volumes & ScanDisk Section
            val volumes = state.diskHealth?.volumes.orEmpty()
            if (volumes.isNotEmpty()) {
                item {
                    Text(
                        text = "Volumes & ScanDisk",
                        style = MaterialTheme.typography.titleSmall,
                        color = HomeLanColors.TextSecondary,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }
                items(volumes, key = { it.target }) { vol ->
                    val pct = if (vol.totalBytes > 0) vol.usedBytes.toFloat() / vol.totalBytes.toFloat() else 0f
                    val healthy = vol.health.equals("Healthy", true) || vol.health.equals("OK", true)
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(7.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Icon(Icons.Rounded.HealthAndSafety, contentDescription = null, tint = if (healthy) HomeLanColors.Success else HomeLanColors.Warn)
                                    Column {
                                        Text(
                                            text = "${vol.target} ${vol.label.ifBlank { vol.driveType }}",
                                            style = MaterialTheme.typography.titleSmall,
                                            color = HomeLanColors.TextPrimary,
                                        )
                                        Text(
                                            text = "${vol.fstype} · ${formatBytes(vol.freeBytes)} free of ${formatBytes(vol.totalBytes)}",
                                            style = MaterialTheme.typography.labelSmall,
                                            color = HomeLanColors.TextSecondary,
                                        )
                                    }
                                }
                                OutlinedButton(
                                    onClick = { scanTargetVolume = vol },
                                    enabled = !state.isRunningScanDisk,
                                    border = BorderStroke(1.dp, HomeLanColors.Accent.copy(alpha = 0.6f)),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 5.dp),
                                ) {
                                    Icon(Icons.Rounded.Build, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(14.dp))
                                    Spacer(Modifier.width(4.dp))
                                    Text("ScanDisk", color = HomeLanColors.Accent, style = MaterialTheme.typography.labelSmall)
                                }
                            }
                            LinearProgressIndicator(
                                progress = { pct.coerceIn(0f, 1f) },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(5.dp)
                                    .clip(RoundedCornerShape(999.dp)),
                                color = if (pct > 0.88f) HomeLanColors.Danger else HomeLanColors.Primary,
                                trackColor = HomeLanColors.CardElevated,
                            )
                        }
                    }
                }
            }

            // Physical Hardware Disks (NVMe / SSD / HDD)
            val phys = state.diskHealth?.physicalDisks.orEmpty()
            if (phys.isNotEmpty()) {
                item {
                    Text(
                        text = "Physical Disks (Hardware Health)",
                        style = MaterialTheme.typography.titleSmall,
                        color = HomeLanColors.TextSecondary,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }
                items(phys) { pd ->
                    val ok = pd.health.equals("Healthy", true) || pd.status.equals("OK", true)
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(12.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(pd.name, style = MaterialTheme.typography.titleSmall, color = HomeLanColors.TextPrimary)
                                Text(
                                    "${pd.mediaType} · ${pd.busType} · ${formatBytes(pd.sizeBytes)}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = HomeLanColors.TextSecondary,
                                )
                            }
                            StatusPill(
                                label = pd.health.ifBlank { pd.status },
                                color = if (ok) HomeLanColors.Success else HomeLanColors.Warn,
                                bgColor = if (ok) HomeLanColors.SuccessSoft else HomeLanColors.WarnSoft,
                            )
                        }
                    }
                }
            }

            // Mounted Drives & Network Shares
            if (state.drives.isNotEmpty()) {
                item {
                    Text(
                        text = "Mounted Drives & Shares (${state.drives.size})",
                        style = MaterialTheme.typography.titleSmall,
                        color = HomeLanColors.TextSecondary,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }
                items(state.drives, key = { it.id }) { drive ->
                    DriveMountCard(
                        drive = drive,
                        onUnmount = if (drive.isNetwork) ({ onUnmountShare(drive.path) }) else null,
                    )
                }
            }
        }
    }

    // Mount SMB Dialog
    if (showMountDialog) {
        var netPath by remember { mutableStateOf("") }
        var driveLetter by remember { mutableStateOf("Z:") }
        var user by remember { mutableStateOf("") }
        var pass by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showMountDialog = false },
            containerColor = HomeLanColors.Surface,
            title = { Text("Mount Network SMB Share") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = netPath,
                        onValueChange = { netPath = it },
                        label = { Text("Network Path (\\\\192.168.1.11\\Movies)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = driveLetter,
                        onValueChange = { driveLetter = it },
                        label = { Text("Drive Letter / Mount Point (e.g. Z:)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = user,
                        onValueChange = { user = it },
                        label = { Text("Username (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = pass,
                        onValueChange = { pass = it },
                        label = { Text("Password (optional)") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    if (netPath.isNotBlank()) {
                        onMountShare(netPath.trim(), driveLetter.trim(), "", user.trim(), pass, false)
                    }
                    showMountDialog = false
                }) { Text("Mount") }
            },
            dismissButton = { TextButton(onClick = { showMountDialog = false }) { Text("Cancel") } },
        )
    }

    // Pin Folder Dialog
    if (showPinDialog) {
        var name by remember { mutableStateOf("") }
        var path by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showPinDialog = false },
            containerColor = HomeLanColors.Surface,
            title = { Text("Pin Local Folder to Storage Pool") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        label = { Text("Display Name (e.g. Projects)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = path,
                        onValueChange = { path = it },
                        label = { Text("Folder Path on PC (e.g. D:\\Media)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    if (path.isNotBlank()) onPinFolder(name.trim().ifBlank { path.trim() }, path.trim())
                    showPinDialog = false
                }) { Text("Pin") }
            },
            dismissButton = { TextButton(onClick = { showPinDialog = false }) { Text("Cancel") } },
        )
    }

    // ScanDisk PIN Confirmation Dialog
    scanTargetVolume?.let { vol ->
        var pin by remember { mutableStateOf(state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin) }
        AlertDialog(
            onDismissRequest = { scanTargetVolume = null },
            containerColor = HomeLanColors.Surface,
            title = { Text("Run ScanDisk on ${vol.target}?") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "Runs a safe, non-destructive read-only filesystem integrity check (chkdsk / SMART) on ${vol.target}.",
                        style = MaterialTheme.typography.bodySmall,
                        color = HomeLanColors.TextSecondary,
                    )
                    OutlinedTextField(
                        value = pin,
                        onValueChange = { pin = it },
                        label = { Text("Security PIN") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    onRunScanDisk(vol.target, "scan", pin)
                    scanTargetVolume = null
                }) { Text("Start ScanDisk") }
            },
            dismissButton = { TextButton(onClick = { scanTargetVolume = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun DriveMountCard(
    drive: StorageDrive,
    onUnmount: (() -> Unit)?,
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
        border = BorderStroke(1.dp, HomeLanColors.Border),
        shape = RoundedCornerShape(12.dp),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(Icons.Rounded.Storage, contentDescription = null, tint = HomeLanColors.Primary)
                    Column {
                        Text(drive.name, style = MaterialTheme.typography.titleSmall, color = HomeLanColors.TextPrimary)
                        Text(
                            "${drive.path} · ${drive.fstype.ifBlank { drive.kind }}",
                            style = MaterialTheme.typography.labelSmall,
                            color = HomeLanColors.TextMuted,
                        )
                    }
                }
                if (onUnmount != null) {
                    IconButton(onClick = onUnmount, modifier = Modifier.size(30.dp)) {
                        Icon(Icons.Rounded.Eject, contentDescription = "Unmount", tint = HomeLanColors.Danger, modifier = Modifier.size(18.dp))
                    }
                }
            }
            if (drive.totalBytes > 0) {
                val pct = (drive.percent / 100.0).toFloat().coerceIn(0f, 1f)
                LinearProgressIndicator(
                    progress = { pct },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(4.dp)
                        .clip(RoundedCornerShape(999.dp)),
                    color = HomeLanColors.Accent,
                    trackColor = HomeLanColors.CardElevated,
                )
                Text(
                    text = String.format(
                        Locale.US,
                        "%s used / %s total (%.0f%%) · %s free",
                        formatBytes(drive.usedBytes),
                        formatBytes(drive.totalBytes),
                        drive.percent,
                        formatBytes(drive.freeBytes),
                    ),
                    style = MaterialTheme.typography.labelSmall,
                    color = HomeLanColors.TextSecondary,
                )
            }
        }
    }
}
