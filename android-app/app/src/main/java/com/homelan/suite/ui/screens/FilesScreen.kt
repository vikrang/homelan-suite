package com.homelan.suite.ui.screens

import android.content.Intent
import android.net.Uri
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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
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
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.InsertDriveFile
import androidx.compose.material.icons.rounded.AudioFile
import androidx.compose.material.icons.rounded.Code
import androidx.compose.material.icons.rounded.CreateNewFolder
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.FolderZip
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.PictureAsPdf
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Print
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.Upload
import androidx.compose.material.icons.rounded.VideoFile
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.homelan.suite.model.FileEntry
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.ui.HomeLanUiState
import com.homelan.suite.ui.components.ActiveDeviceSelectorStrip
import com.homelan.suite.ui.components.OfflineDeviceWakeCard
import com.homelan.suite.ui.components.formatBytes
import com.homelan.suite.ui.theme.HomeLanColors

@Composable
fun FilesScreen(
    state: HomeLanUiState,
    buildStreamUrl: (String, String, Boolean) -> String,
    onSelectDevice: (String) -> Unit,
    onRefreshDevices: () -> Unit,
    onWakeDevice: (SavedDevice) -> Unit,
    onGoToHub: () -> Unit,
    onOpenWebSuite: (SavedDevice) -> Unit,
    onReloadFiles: () -> Unit,
    onSelectDrive: (String) -> Unit,
    onBrowseFolder: (String, String) -> Unit,
    onNavigateUp: () -> Unit,
    onSearch: (String) -> Unit,
    onPickUploadFile: () -> Unit,
    onCreateFolder: (String) -> Unit,
    onRename: (FileEntry, String) -> Unit,
    onDelete: (FileEntry) -> Unit,
    onPrintFile: (FileEntry) -> Unit,
    onRunScript: (FileEntry, String, String) -> Unit,
    onExecCommand: (String, String) -> Unit,
    onClearScriptOutput: () -> Unit,
) {
    val context = LocalContext.current
    var searchQuery by remember { mutableStateOf("") }
    var showMkdirDialog by remember { mutableStateOf(false) }
    var renamingEntry by remember { mutableStateOf<FileEntry?>(null) }
    var deletingEntry by remember { mutableStateOf<FileEntry?>(null) }
    var runningScriptEntry by remember { mutableStateOf<FileEntry?>(null) }
    var showQuickCommandDialog by remember { mutableStateOf(false) }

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
                featureName = "File Manager",
                onWake = onWakeDevice,
                onGoToHub = onGoToHub,
            )
            return
        }

        // Compact Top Toolbar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = {
                    searchQuery = it
                    if (it.isBlank()) onSearch("")
                },
                placeholder = { Text("Search files…", style = MaterialTheme.typography.bodySmall) },
                singleLine = true,
                trailingIcon = {
                    IconButton(onClick = { onSearch(searchQuery) }) {
                        Icon(Icons.Rounded.Search, contentDescription = "Search", tint = HomeLanColors.Accent)
                    }
                },
                modifier = Modifier.weight(1f),
            )
            IconButton(onClick = onPickUploadFile) {
                Icon(Icons.Rounded.Upload, contentDescription = "Upload", tint = HomeLanColors.Success)
            }
            IconButton(onClick = { showMkdirDialog = true }) {
                Icon(Icons.Rounded.CreateNewFolder, contentDescription = "New Folder", tint = HomeLanColors.Primary)
            }
            IconButton(onClick = { showQuickCommandDialog = true }) {
                Icon(Icons.Rounded.Terminal, contentDescription = "Run Command", tint = HomeLanColors.Warn)
            }
            IconButton(onClick = { onOpenWebSuite(selected) }) {
                Icon(Icons.Rounded.Language, contentDescription = "Full Web Suite", tint = HomeLanColors.Accent)
            }
        }

        // Drive Chips Strip
        if (state.drives.isNotEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 12.dp, vertical = 2.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                state.drives.forEach { d ->
                    FilterChip(
                        selected = d.id == state.currentRootId,
                        onClick = { onSelectDrive(d.id) },
                        label = {
                            Text(
                                text = d.name,
                                style = MaterialTheme.typography.labelSmall,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        },
                    )
                }
            }
        }

        // Breadcrumb & Back Bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                modifier = Modifier.weight(1f),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                if (state.currentRelPath.isNotBlank()) {
                    IconButton(onClick = onNavigateUp, modifier = Modifier.size(30.dp)) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "Up", tint = HomeLanColors.TextPrimary, modifier = Modifier.size(18.dp))
                    }
                }
                Text(
                    text = state.listing?.fullPath?.ifBlank { "/" } ?: "/",
                    style = MaterialTheme.typography.labelSmall,
                    color = HomeLanColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            IconButton(onClick = onReloadFiles, modifier = Modifier.size(30.dp)) {
                Icon(Icons.Rounded.Refresh, contentDescription = "Reload", tint = HomeLanColors.TextMuted, modifier = Modifier.size(16.dp))
            }
        }

        if (state.filesLoading || state.drivesLoading) {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = HomeLanColors.Primary)
            }
        } else if (state.filesError != null) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(state.filesError, color = HomeLanColors.Danger, style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(onClick = onReloadFiles) { Text("Retry") }
            }
        } else {
            val entries = state.searchResults ?: state.listing?.items.orEmpty()
            if (entries.isEmpty()) {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text("Folder is empty", color = HomeLanColors.TextMuted)
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    items(entries, key = { it.relPath }) { entry ->
                        FileRowCard(
                            entry = entry,
                            onClick = {
                                if (entry.isDir) {
                                    onBrowseFolder(state.currentRootId, entry.relPath)
                                } else {
                                    val url = buildStreamUrl(state.currentRootId, entry.relPath, false)
                                    runCatching {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                                    }
                                }
                            },
                            onDownload = {
                                val url = buildStreamUrl(state.currentRootId, entry.relPath, true)
                                runCatching {
                                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                                }
                            },
                            onRename = { renamingEntry = entry },
                            onDelete = { deletingEntry = entry },
                            onPrint = { onPrintFile(entry) },
                            onRunScript = if (entry.ext.equals(".py", true) || entry.ext.equals(".ps1", true) || entry.ext.equals(".sh", true) || entry.ext.equals(".bat", true)) {
                                { runningScriptEntry = entry }
                            } else {
                                null
                            },
                        )
                    }
                }
            }
        }
    }

    // Create Folder Dialog
    if (showMkdirDialog) {
        var folderName by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showMkdirDialog = false },
            containerColor = HomeLanColors.Surface,
            title = { Text("New Folder") },
            text = {
                OutlinedTextField(
                    value = folderName,
                    onValueChange = { folderName = it },
                    label = { Text("Folder Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            confirmButton = {
                Button(onClick = {
                    if (folderName.isNotBlank()) onCreateFolder(folderName.trim())
                    showMkdirDialog = false
                }) { Text("Create") }
            },
            dismissButton = { TextButton(onClick = { showMkdirDialog = false }) { Text("Cancel") } },
        )
    }

    // Rename Dialog
    renamingEntry?.let { target ->
        var newName by remember { mutableStateOf(target.name) }
        AlertDialog(
            onDismissRequest = { renamingEntry = null },
            containerColor = HomeLanColors.Surface,
            title = { Text("Rename") },
            text = {
                OutlinedTextField(
                    value = newName,
                    onValueChange = { newName = it },
                    label = { Text("New Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            confirmButton = {
                Button(onClick = {
                    if (newName.isNotBlank()) onRename(target, newName.trim())
                    renamingEntry = null
                }) { Text("Rename") }
            },
            dismissButton = { TextButton(onClick = { renamingEntry = null }) { Text("Cancel") } },
        )
    }

    // Delete Dialog
    deletingEntry?.let { target ->
        AlertDialog(
            onDismissRequest = { deletingEntry = null },
            containerColor = HomeLanColors.Surface,
            title = { Text("Delete '${target.name}'?") },
            text = { Text("This permanently deletes the item on the desktop.", color = HomeLanColors.TextSecondary) },
            confirmButton = {
                Button(
                    onClick = {
                        onDelete(target)
                        deletingEntry = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = HomeLanColors.Danger),
                ) { Text("Delete") }
            },
            dismissButton = { TextButton(onClick = { deletingEntry = null }) { Text("Cancel") } },
        )
    }

    // Run .py / Script Dialog
    runningScriptEntry?.let { entry ->
        var args by remember { mutableStateOf("") }
        var pin by remember { mutableStateOf(state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin) }
        AlertDialog(
            onDismissRequest = { runningScriptEntry = null },
            containerColor = HomeLanColors.Surface,
            title = { Text("Run ${entry.name}") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = args,
                        onValueChange = { args = it },
                        label = { Text("Arguments (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = pin,
                        onValueChange = { pin = it },
                        label = { Text("Security PIN") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    onRunScript(entry, args, pin)
                    runningScriptEntry = null
                }) { Text("Run on PC") }
            },
            dismissButton = { TextButton(onClick = { runningScriptEntry = null }) { Text("Cancel") } },
        )
    }

    // Quick Remote Command Dialog
    if (showQuickCommandDialog) {
        var cmd by remember { mutableStateOf("") }
        var pin by remember { mutableStateOf(state.selectedDevice?.customPin?.ifBlank { state.settings.defaultPin } ?: state.settings.defaultPin) }
        AlertDialog(
            onDismissRequest = { showQuickCommandDialog = false },
            containerColor = HomeLanColors.Surface,
            title = { Text("Quick Remote Shell") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "Runs inside the current folder on ${state.selectedDevice?.name}.",
                        style = MaterialTheme.typography.bodySmall,
                        color = HomeLanColors.TextSecondary,
                    )
                    OutlinedTextField(
                        value = cmd,
                        onValueChange = { cmd = it },
                        label = { Text("Command (e.g. python script.py or dir)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = pin,
                        onValueChange = { pin = it },
                        label = { Text("Security PIN") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                Button(onClick = {
                    if (cmd.isNotBlank()) onExecCommand(cmd.trim(), pin)
                    showQuickCommandDialog = false
                }) { Text("Execute") }
            },
            dismissButton = { TextButton(onClick = { showQuickCommandDialog = false }) { Text("Cancel") } },
        )
    }

    // Script / Command Output Viewer
    if (state.isRunningScript || state.scriptOutput != null) {
        AlertDialog(
            onDismissRequest = { if (!state.isRunningScript) onClearScriptOutput() },
            containerColor = HomeLanColors.Surface,
            title = { Text(if (state.isRunningScript) "Running on Desktop…" else "Execution Output") },
            text = {
                if (state.isRunningScript) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.dp)
                        Text("Waiting for desktop output…", color = HomeLanColors.TextSecondary)
                    }
                } else {
                    Surface(
                        color = HomeLanColors.Bg,
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 320.dp),
                    ) {
                        Text(
                            text = state.scriptOutput.orEmpty(),
                            style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                            color = HomeLanColors.TextPrimary,
                            modifier = Modifier
                                .padding(10.dp)
                                .verticalScroll(rememberScrollState()),
                        )
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = onClearScriptOutput, enabled = !state.isRunningScript) { Text("Close") }
            },
        )
    }
}

@Composable
private fun FileRowCard(
    entry: FileEntry,
    onClick: () -> Unit,
    onDownload: () -> Unit,
    onRename: () -> Unit,
    onDelete: () -> Unit,
    onPrint: () -> Unit,
    onRunScript: (() -> Unit)?,
) {
    var menuOpen by remember { mutableStateOf(false) }

    val (icon, tint) = when {
        entry.isDir -> Icons.Rounded.Folder to HomeLanColors.Warn
        entry.category == "image" -> Icons.Rounded.Image to HomeLanColors.Accent
        entry.category == "video" -> Icons.Rounded.VideoFile to HomeLanColors.Primary
        entry.category == "audio" -> Icons.Rounded.AudioFile to HomeLanColors.Success
        entry.ext.equals(".pdf", true) -> Icons.Rounded.PictureAsPdf to HomeLanColors.Danger
        entry.isArchive -> Icons.Rounded.FolderZip to HomeLanColors.Warn
        entry.ext in listOf(".py", ".js", ".ts", ".kt", ".sh", ".ps1", ".json", ".md") -> Icons.Rounded.Code to HomeLanColors.Success
        else -> Icons.AutoMirrored.Rounded.InsertDriveFile to HomeLanColors.TextSecondary
    }

    Card(
        colors = CardDefaults.cardColors(containerColor = HomeLanColors.Card),
        border = BorderStroke(1.dp, HomeLanColors.Border.copy(alpha = 0.75f)),
        shape = RoundedCornerShape(11.dp),
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onClick() },
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(22.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = entry.name,
                    style = MaterialTheme.typography.bodyLarge,
                    color = HomeLanColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = if (entry.isDir) "Folder" else "${formatBytes(entry.size)}  ${entry.ext.uppercase()}",
                    style = MaterialTheme.typography.labelSmall,
                    color = HomeLanColors.TextMuted,
                )
            }
            Box {
                IconButton(onClick = { menuOpen = true }, modifier = Modifier.size(30.dp)) {
                    Icon(Icons.Rounded.MoreVert, contentDescription = "Actions", tint = HomeLanColors.TextSecondary, modifier = Modifier.size(18.dp))
                }
                DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                    if (!entry.isDir) {
                        DropdownMenuItem(
                            text = { Text("Download / Open") },
                            leadingIcon = { Icon(Icons.Rounded.Download, null) },
                            onClick = {
                                menuOpen = false
                                onDownload()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("Print on PC Printer") },
                            leadingIcon = { Icon(Icons.Rounded.Print, null) },
                            onClick = {
                                menuOpen = false
                                onPrint()
                            },
                        )
                    }
                    if (onRunScript != null) {
                        DropdownMenuItem(
                            text = { Text("Run Script on PC") },
                            leadingIcon = { Icon(Icons.Rounded.PlayArrow, null) },
                            onClick = {
                                menuOpen = false
                                onRunScript()
                            },
                        )
                    }
                    DropdownMenuItem(
                        text = { Text("Rename") },
                        leadingIcon = { Icon(Icons.Rounded.Edit, null) },
                        onClick = {
                            menuOpen = false
                            onRename()
                        },
                    )
                    DropdownMenuItem(
                        text = { Text("Delete", color = HomeLanColors.Danger) },
                        leadingIcon = { Icon(Icons.Rounded.Delete, null, tint = HomeLanColors.Danger) },
                        onClick = {
                            menuOpen = false
                            onDelete()
                        },
                    )
                }
            }
        }
    }
}
