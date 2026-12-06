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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.ClearAll
import androidx.compose.material.icons.rounded.Description
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Print
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.DeviceRuntimeState
import com.homelan.suite.model.DeviceStatus
import com.homelan.suite.model.PrinterInfo
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.ui.HomeLanUiState
import com.homelan.suite.ui.components.ActiveDeviceSelectorStrip
import com.homelan.suite.ui.components.DeviceStatusBadge
import com.homelan.suite.ui.components.OfflineDeviceWakeCard
import com.homelan.suite.ui.components.StatusPill
import com.homelan.suite.ui.theme.HomeLanColors

@Composable
fun PrintersScreen(
    state: HomeLanUiState,
    onSelectDevice: (String) -> Unit,
    onRefreshDevices: () -> Unit,
    onWakeDevice: (SavedDevice) -> Unit,
    onWakeSpoolerPrinter: (String, String, String) -> Unit,
    onGoToHub: () -> Unit,
    onRefreshPrinters: () -> Unit,
    onPrintTestPage: (String) -> Unit,
    onUploadAndPrint: (String) -> Unit,
    onQueueAction: (String, String) -> Unit,
) {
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
        val savedNetPrinters = state.savedPrinters

        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Direct Network Printers (e.g. Brother) — works even when all PCs are powered off!
            if (savedNetPrinters.isNotEmpty()) {
                item {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Network Printers · Deep Sleep & WOL Guard",
                            style = MaterialTheme.typography.titleSmall,
                            color = HomeLanColors.TextSecondary,
                        )
                        IconButton(onClick = onRefreshDevices, modifier = Modifier.size(28.dp)) {
                            Icon(Icons.Rounded.Refresh, contentDescription = "Recheck Printers", tint = HomeLanColors.TextMuted, modifier = Modifier.size(16.dp))
                        }
                    }
                }
                items(savedNetPrinters, key = { "net_${it.id}" }) { netPrinter ->
                    val prt = state.runtime[netPrinter.id] ?: DeviceRuntimeState(status = DeviceStatus.PRINTER_DEEP_SLEEP)
                    val isActive = prt.status == DeviceStatus.PRINTER_ACTIVE
                    val isWaking = prt.status == DeviceStatus.BOOTING
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                        border = BorderStroke(
                            1.dp,
                            if (isActive) HomeLanColors.Success.copy(alpha = 0.45f) else HomeLanColors.Warn.copy(alpha = 0.55f),
                        ),
                        shape = RoundedCornerShape(13.dp),
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(netPrinter.name, style = MaterialTheme.typography.titleSmall, color = HomeLanColors.TextPrimary)
                                    Text(
                                        buildString {
                                            append(netPrinter.lanIp)
                                            if (netPrinter.mac.isNotBlank()) append(" · ${netPrinter.mac}")
                                        },
                                        style = MaterialTheme.typography.labelSmall,
                                        color = HomeLanColors.TextMuted,
                                    )
                                }
                                DeviceStatusBadge(prt.status)
                            }
                            if (prt.statusNote.isNotBlank()) {
                                Text(
                                    text = prt.statusNote,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = if (isActive) HomeLanColors.Success else HomeLanColors.Warn,
                                )
                            }
                            Button(
                                onClick = { onWakeDevice(netPrinter) },
                                enabled = !isActive && !isWaking,
                                modifier = Modifier.fillMaxWidth(),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = HomeLanColors.Warn,
                                    disabledContainerColor = HomeLanColors.CardElevated,
                                    disabledContentColor = HomeLanColors.TextMuted,
                                ),
                                contentPadding = PaddingValues(vertical = 8.dp),
                            ) {
                                Icon(
                                    imageVector = if (isActive) Icons.Rounded.CheckCircle else Icons.Rounded.Bolt,
                                    contentDescription = null,
                                    modifier = Modifier.size(16.dp),
                                )
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    when {
                                        isActive -> "Active · Ready for Print Jobs (WOL Off)"
                                        isWaking -> "Sending WOL & Waking Printer…"
                                        else -> "Wake from Deep Sleep (Send WOL)"
                                    }
                                )
                            }
                        }
                    }
                }
            }

            if (selected == null || rt?.isOnline != true) {
                item {
                    OfflineDeviceWakeCard(
                        device = selected,
                        runtime = rt,
                        featureName = "PC Print Spooler Control",
                        onWake = onWakeDevice,
                        onGoToHub = onGoToHub,
                    )
                }
            } else {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Surface),
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        shape = RoundedCornerShape(14.dp),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(14.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text("PC Printer Control", style = MaterialTheme.typography.titleLarge, color = HomeLanColors.TextPrimary)
                                Text("Spooler, queues & phone-to-PC print on ${selected.name}", style = MaterialTheme.typography.bodySmall, color = HomeLanColors.TextSecondary)
                            }
                            IconButton(onClick = onRefreshPrinters) {
                                Icon(Icons.Rounded.Refresh, contentDescription = "Refresh", tint = HomeLanColors.TextSecondary)
                            }
                        }
                    }
                }

                if (state.printersLoading) {
                    item {
                        Box(modifier = Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(color = HomeLanColors.Primary)
                        }
                    }
                } else {
                    val printers = state.printersReport?.printers.orEmpty()
                    if (printers.isEmpty()) {
                        item {
                            Card(
                                colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
                                border = BorderStroke(1.dp, HomeLanColors.Border),
                                shape = RoundedCornerShape(12.dp),
                            ) {
                                Column(
                                    modifier = Modifier.fillMaxWidth().padding(20.dp),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    verticalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Icon(Icons.Rounded.Print, contentDescription = null, tint = HomeLanColors.TextMuted, modifier = Modifier.size(34.dp))
                                    Text(
                                        text = state.printersReport?.error?.ifBlank { null } ?: "No printers detected on ${selected.name}",
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = HomeLanColors.TextSecondary,
                                    )
                                }
                            }
                        }
                    } else {
                        items(printers, key = { it.name }) { printer ->
                            PrinterCard(
                                printer = printer,
                                onTestPage = { onPrintTestPage(printer.name) },
                                onPrintFromPhone = { onUploadAndPrint(printer.name) },
                                onWakePrinter = { onWakeSpoolerPrinter(printer.name, printer.networkIp, printer.networkMac) },
                                onAction = { act -> onQueueAction(printer.name, act) },
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun PrinterCard(
    printer: PrinterInfo,
    onTestPage: () -> Unit,
    onPrintFromPhone: () -> Unit,
    onWakePrinter: () -> Unit,
    onAction: (String) -> Unit,
) {
    val isPaused = printer.status.contains("pause", true) || printer.status.contains("error", true)
    val hasNetIp = printer.networkIp.isNotBlank()
    val inDeepSleep = hasNetIp && printer.isDeepSleep

    Card(
        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
        border = BorderStroke(
            1.dp,
            when {
                inDeepSleep -> HomeLanColors.Warn.copy(alpha = 0.65f)
                printer.isDefault -> HomeLanColors.Primary
                else -> HomeLanColors.Border
            },
        ),
        shape = RoundedCornerShape(13.dp),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(13.dp),
            verticalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(9.dp),
                ) {
                    Icon(
                        Icons.Rounded.Print,
                        contentDescription = null,
                        tint = if (inDeepSleep) HomeLanColors.Warn else HomeLanColors.Accent,
                    )
                    Column {
                        Text(
                            text = printer.name,
                            style = MaterialTheme.typography.titleSmall,
                            color = HomeLanColors.TextPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = buildString {
                                if (printer.driver.isNotBlank()) append(printer.driver)
                                if (printer.networkIp.isNotBlank()) append(" · ${printer.networkIp}")
                                else if (printer.port.isNotBlank()) append(" · ${printer.port}")
                            }.ifBlank { "System Printer" },
                            style = MaterialTheme.typography.labelSmall,
                            color = HomeLanColors.TextMuted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    if (hasNetIp) {
                        StatusPill(
                            label = if (inDeepSleep) "Deep Sleep" else "Active",
                            color = if (inDeepSleep) HomeLanColors.Warn else HomeLanColors.Success,
                            bgColor = if (inDeepSleep) HomeLanColors.WarnSoft else HomeLanColors.SuccessSoft,
                        )
                    } else if (printer.isDefault) {
                        StatusPill("Default", HomeLanColors.Primary, HomeLanColors.PrimarySoft)
                    }
                    StatusPill(
                        label = "${printer.status} (${printer.jobCount})",
                        color = if (isPaused) HomeLanColors.Warn else HomeLanColors.Accent,
                        bgColor = if (isPaused) HomeLanColors.WarnSoft else HomeLanColors.AccentSoft,
                    )
                }
            }

            if (inDeepSleep) {
                Button(
                    onClick = onWakePrinter,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Warn),
                    contentPadding = PaddingValues(vertical = 7.dp),
                ) {
                    Icon(Icons.Rounded.Bolt, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(5.dp))
                    Text("Printer in Deep Sleep — Tap to Send WOL & Wake", style = MaterialTheme.typography.labelMedium)
                }
            }

            if (printer.jobs.isNotEmpty()) {
                HorizontalDivider(color = HomeLanColors.Border.copy(alpha = 0.6f))
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    printer.jobs.take(4).forEach { job ->
                        Text(
                            text = "• ${job.document} (${job.status})",
                            style = MaterialTheme.typography.bodySmall,
                            color = HomeLanColors.TextSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onPrintFromPhone,
                    modifier = Modifier.weight(1.2f),
                    colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Primary),
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 7.dp),
                ) {
                    Icon(Icons.Rounded.UploadFile, contentDescription = null, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Print File", style = MaterialTheme.typography.labelMedium)
                }
                OutlinedButton(
                    onClick = onTestPage,
                    modifier = Modifier.weight(1f),
                    border = BorderStroke(1.dp, HomeLanColors.Border),
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 7.dp),
                ) {
                    Icon(Icons.Rounded.Description, contentDescription = null, tint = HomeLanColors.Accent, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Test Page", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelMedium)
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(
                    onClick = { onAction(if (isPaused) "resume" else "pause") },
                    modifier = Modifier.weight(1f),
                    border = BorderStroke(1.dp, HomeLanColors.Border),
                    contentPadding = PaddingValues(vertical = 5.dp),
                ) {
                    Icon(
                        if (isPaused) Icons.Rounded.PlayArrow else Icons.Rounded.Pause,
                        contentDescription = null,
                        tint = HomeLanColors.Warn,
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(Modifier.width(3.dp))
                    Text(if (isPaused) "Resume" else "Pause", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelSmall)
                }
                OutlinedButton(
                    onClick = { onAction("clear") },
                    modifier = Modifier.weight(1f),
                    border = BorderStroke(1.dp, HomeLanColors.Border),
                    contentPadding = PaddingValues(vertical = 5.dp),
                ) {
                    Icon(Icons.Rounded.ClearAll, contentDescription = null, tint = HomeLanColors.Danger, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(3.dp))
                    Text("Clear Jobs", color = HomeLanColors.TextPrimary, style = MaterialTheme.typography.labelSmall)
                }
                if (!printer.isDefault) {
                    OutlinedButton(
                        onClick = { onAction("set-default") },
                        border = BorderStroke(1.dp, HomeLanColors.Border),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 5.dp),
                    ) {
                        Icon(Icons.Rounded.Star, contentDescription = "Set Default", tint = HomeLanColors.Primary, modifier = Modifier.size(14.dp))
                    }
                }
            }
        }
    }
}
