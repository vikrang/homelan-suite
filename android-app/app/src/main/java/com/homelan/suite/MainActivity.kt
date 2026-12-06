package com.homelan.suite

import android.net.Uri
import android.os.Bundle
import android.webkit.ValueCallback
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Print
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.Storage
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.homelan.suite.ui.HomeLanViewModel
import com.homelan.suite.ui.NavTab
import com.homelan.suite.ui.screens.DashboardScreen
import com.homelan.suite.ui.screens.DisksScreen
import com.homelan.suite.ui.screens.FilesScreen
import com.homelan.suite.ui.screens.PrintersScreen
import com.homelan.suite.ui.screens.ScannerScreen
import com.homelan.suite.ui.screens.WebSuiteScreen
import com.homelan.suite.ui.theme.HomeLanColors
import com.homelan.suite.ui.theme.HomeLanTheme

class MainActivity : ComponentActivity() {
    private val viewModel: HomeLanViewModel by viewModels()

    private var webFileCallback: ValueCallback<Array<Uri>>? = null

    private val uploadFilePicker = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            viewModel.uploadUriToCurrentFolder(uri)
        }
    }

    private val printFilePicker = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            viewModel.uploadAndPrintUri(uri)
        }
    }

    private val webFilePicker = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        webFileCallback?.onReceiveValue(uris.toTypedArray())
        webFileCallback = null
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        setContent {
            HomeLanTheme {
                val state by viewModel.uiState.collectAsState()
                val snackbarHostState = remember { SnackbarHostState() }

                LaunchedEffect(state.snackbarMessage) {
                    val msg = state.snackbarMessage
                    if (!msg.isNullOrBlank()) {
                        snackbarHostState.showSnackbar(msg)
                        viewModel.consumeMessage()
                    }
                }

                val webDevice = state.webSuiteDeviceId?.let { id -> state.devices.firstOrNull { it.id == id } }
                val webUrl = state.webSuiteUrl

                if (webDevice != null && !webUrl.isNullOrBlank()) {
                    Scaffold(
                        containerColor = HomeLanColors.Bg,
                        snackbarHost = { SnackbarHost(snackbarHostState) },
                    ) { innerPadding ->
                        Box(modifier = Modifier.fillMaxSize().padding(innerPadding)) {
                            WebSuiteScreen(
                                device = webDevice,
                                url = webUrl,
                                defaultPin = state.settings.defaultPin,
                                onBackToHub = { viewModel.closeWebSuite() },
                                onPowerAction = { dev, act, pin -> viewModel.executePowerAction(dev, act, pin) },
                                onRequestFileChooser = { cb ->
                                    webFileCallback?.onReceiveValue(null)
                                    webFileCallback = cb
                                    webFilePicker.launch(arrayOf("*/*"))
                                },
                                onToast = { viewModel.showMessage(it) },
                            )
                        }
                    }
                } else {
                    Scaffold(
                        containerColor = HomeLanColors.Bg,
                        snackbarHost = { SnackbarHost(snackbarHostState) },
                        bottomBar = {
                            NavigationBar(
                                containerColor = HomeLanColors.Surface,
                                tonalElevation = 0.dp,
                            ) {
                                val navItems = listOf(
                                    NavTab.DASHBOARD to Icons.Rounded.Home,
                                    NavTab.SCANNER to Icons.Rounded.Radar,
                                    NavTab.FILES to Icons.Rounded.Folder,
                                    NavTab.DISKS to Icons.Rounded.Storage,
                                    NavTab.PRINTERS to Icons.Rounded.Print,
                                )
                                navItems.forEach { (tab, icon) ->
                                    NavigationBarItem(
                                        selected = state.activeTab == tab,
                                        onClick = { viewModel.selectTab(tab) },
                                        icon = { Icon(icon, contentDescription = tab.label) },
                                        label = { Text(tab.label, maxLines = 1) },
                                        colors = NavigationBarItemDefaults.colors(
                                            selectedIconColor = HomeLanColors.TextPrimary,
                                            selectedTextColor = HomeLanColors.TextPrimary,
                                            indicatorColor = HomeLanColors.PrimarySoft,
                                            unselectedIconColor = HomeLanColors.TextMuted,
                                            unselectedTextColor = HomeLanColors.TextMuted,
                                        ),
                                    )
                                }
                            }
                        },
                    ) { innerPadding ->
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(innerPadding),
                        ) {
                            when (state.activeTab) {
                                NavTab.DASHBOARD -> DashboardScreen(
                                    state = state,
                                    onRefresh = { viewModel.refreshAllDevices() },
                                    onWake = { dev, autoOpen -> viewModel.wakeDevice(dev, autoOpen) },
                                    onPowerAction = { dev, act, pin -> viewModel.executePowerAction(dev, act, pin) },
                                    onOpenWebSuite = { dev -> viewModel.openWebSuite(dev) },
                                    onSelectDevice = { viewModel.selectDevice(it) },
                                    onSaveDevice = { viewModel.saveDevice(it) },
                                    onDeleteDevice = { viewModel.deleteDevice(it) },
                                    onSaveSettings = { viewModel.saveSettings(it) },
                                    onGoToScanner = { viewModel.selectTab(NavTab.SCANNER) },
                                    onLaunchTermux = {
                                        if (!viewModel.launchTermuxIfInstalled()) {
                                            viewModel.showMessage("Termux not installed. Install Termux from F-Droid & run scripts/setup-termux.sh")
                                        }
                                    },
                                )

                                NavTab.SCANNER -> ScannerScreen(
                                    state = state,
                                    onStartScan = { viewModel.startIpScan() },
                                    onStopScan = { viewModel.stopIpScan() },
                                    onAddHost = { viewModel.saveScannedHostToHub(it) },
                                )

                                NavTab.FILES -> FilesScreen(
                                    state = state,
                                    buildStreamUrl = { rootId, relPath, dl ->
                                        viewModel.apiClient.buildFileStreamUrl(state.activeBaseUrl, rootId, relPath, dl)
                                    },
                                    onSelectDevice = { viewModel.selectDevice(it) },
                                    onRefreshDevices = { viewModel.refreshAllDevices() },
                                    onWakeDevice = { viewModel.wakeDevice(it, autoOpenSuite = false) },
                                    onGoToHub = { viewModel.selectTab(NavTab.DASHBOARD) },
                                    onOpenWebSuite = { viewModel.openWebSuite(it) },
                                    onReloadFiles = {
                                        if (state.currentRootId.isBlank()) {
                                            viewModel.loadDrivesAndFiles()
                                        } else {
                                            viewModel.browseFolder(state.currentRootId, state.currentRelPath)
                                        }
                                    },
                                    onSelectDrive = { viewModel.browseFolder(it, "") },
                                    onBrowseFolder = { r, p -> viewModel.browseFolder(r, p) },
                                    onNavigateUp = { viewModel.navigateUpFolder() },
                                    onSearch = { viewModel.searchFiles(it) },
                                    onPickUploadFile = { uploadFilePicker.launch(arrayOf("*/*")) },
                                    onCreateFolder = { viewModel.createFolder(it) },
                                    onRename = { e, n -> viewModel.renameEntry(e, n) },
                                    onDelete = { viewModel.deleteEntry(it) },
                                    onPrintFile = { viewModel.printFileFromStorage(it) },
                                    onRunScript = { e, a, p -> viewModel.runPythonScriptOnDesktop(e, a, p) },
                                    onExecCommand = { c, p -> viewModel.runQuickCommandOnDesktop(c, p) },
                                    onClearScriptOutput = { viewModel.clearScriptOutput() },
                                )

                                NavTab.DISKS -> DisksScreen(
                                    state = state,
                                    onSelectDevice = { viewModel.selectDevice(it) },
                                    onRefreshDevices = { viewModel.refreshAllDevices() },
                                    onWakeDevice = { viewModel.wakeDevice(it, autoOpenSuite = false) },
                                    onGoToHub = { viewModel.selectTab(NavTab.DASHBOARD) },
                                    onRefreshDisks = {
                                        viewModel.loadDrives()
                                        viewModel.loadDiskHealth()
                                    },
                                    onMountShare = { np, dl, mp, u, p, pers ->
                                        viewModel.mountNetworkShare(np, dl, mp, u, p, pers)
                                    },
                                    onUnmountShare = { viewModel.unmountShare(it) },
                                    onPinFolder = { n, p -> viewModel.pinLocalFolder(n, p) },
                                    onRunScanDisk = { t, m, pin -> viewModel.runScanDisk(t, m, pin) },
                                )

                                NavTab.PRINTERS -> PrintersScreen(
                                    state = state,
                                    onSelectDevice = { viewModel.selectDevice(it) },
                                    onRefreshDevices = { viewModel.refreshAllDevices() },
                                    onWakeDevice = { viewModel.wakeDevice(it, autoOpenSuite = false) },
                                    onWakeSpoolerPrinter = { name, ip, mac -> viewModel.wakeSpoolerPrinter(name, ip, mac) },
                                    onGoToHub = { viewModel.selectTab(NavTab.DASHBOARD) },
                                    onRefreshPrinters = { viewModel.loadPrinters() },
                                    onPrintTestPage = { viewModel.printTestPage(it) },
                                    onUploadAndPrint = { printerName ->
                                        viewModel.setPendingPrintTarget(printerName)
                                        printFilePicker.launch(arrayOf("*/*"))
                                    },
                                    onQueueAction = { pname, act -> viewModel.printerQueueAction(pname, act) },
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
