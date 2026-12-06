package com.homelan.suite.ui.screens

import android.annotation.SuppressLint
import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.homelan.suite.model.PowerAction
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.ui.theme.HomeLanColors

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebSuiteScreen(
    device: SavedDevice,
    url: String,
    defaultPin: String,
    onBackToHub: () -> Unit,
    onPowerAction: (SavedDevice, PowerAction, String) -> Unit,
    onRequestFileChooser: (ValueCallback<Array<Uri>>) -> Unit,
    onToast: (String) -> Unit,
) {
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var loadProgress by remember { mutableIntStateOf(0) }
    var powerMenuOpen by remember { mutableStateOf(false) }
    var pendingPower by remember { mutableStateOf<PowerAction?>(null) }

    BackHandler {
        val wv = webViewRef
        if (wv != null && wv.canGoBack()) {
            wv.goBack()
        } else {
            onBackToHub()
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(HomeLanColors.Bg),
    ) {
        // Slim Native Control Bar above the full HomeLAN Web Portal
        Surface(color = HomeLanColors.Surface) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 6.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconButton(onClick = onBackToHub) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "Back to Hub", tint = HomeLanColors.TextPrimary)
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "${device.name} · Web Suite",
                            style = MaterialTheme.typography.titleSmall,
                            color = HomeLanColors.TextPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = url,
                            style = MaterialTheme.typography.labelSmall,
                            color = HomeLanColors.TextMuted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { webViewRef?.reload() }) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "Reload", tint = HomeLanColors.TextSecondary, modifier = Modifier.size(20.dp))
                    }
                    Box {
                        IconButton(onClick = { powerMenuOpen = true }) {
                            Icon(Icons.Rounded.PowerSettingsNew, contentDescription = "Power", tint = HomeLanColors.Danger, modifier = Modifier.size(22.dp))
                        }
                        DropdownMenu(expanded = powerMenuOpen, onDismissRequest = { powerMenuOpen = false }) {
                            DropdownMenuItem(
                                text = { Text("Shutdown ${device.name}", color = HomeLanColors.Danger) },
                                leadingIcon = { Icon(Icons.Rounded.PowerSettingsNew, null, tint = HomeLanColors.Danger) },
                                onClick = {
                                    powerMenuOpen = false
                                    pendingPower = PowerAction.SHUTDOWN
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Restart ${device.name}") },
                                leadingIcon = { Icon(Icons.Rounded.RestartAlt, null, tint = HomeLanColors.Warn) },
                                onClick = {
                                    powerMenuOpen = false
                                    pendingPower = PowerAction.RESTART
                                },
                            )
                            DropdownMenuItem(
                                text = { Text("Sleep ${device.name}") },
                                leadingIcon = { Icon(Icons.Rounded.Bedtime, null, tint = HomeLanColors.Accent) },
                                onClick = {
                                    powerMenuOpen = false
                                    pendingPower = PowerAction.SLEEP
                                },
                            )
                        }
                    }
                }
            }
        }

        if (loadProgress in 1..99) {
            LinearProgressIndicator(
                progress = { loadProgress / 100f },
                modifier = Modifier.fillMaxWidth(),
                color = HomeLanColors.Primary,
                trackColor = HomeLanColors.Card,
            )
        }

        AndroidView(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            factory = { ctx ->
                WebView(ctx).apply {
                    webViewRef = this
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.allowFileAccess = true
                    settings.mediaPlaybackRequiresUserGesture = false
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    settings.loadWithOverviewMode = true
                    settings.useWideViewPort = true
                    CookieManager.getInstance().setAcceptCookie(true)

                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean = false
                    }
                    webChromeClient = object : WebChromeClient() {
                        override fun onProgressChanged(view: WebView?, newProgress: Int) {
                            loadProgress = newProgress
                        }

                        override fun onShowFileChooser(
                            webView: WebView?,
                            filePathCallback: ValueCallback<Array<Uri>>?,
                            fileChooserParams: FileChooserParams?,
                        ): Boolean {
                            if (filePathCallback != null) {
                                onRequestFileChooser(filePathCallback)
                                return true
                            }
                            return false
                        }
                    }
                    setDownloadListener { downloadUrl, _, contentDisposition, mimeType, _ ->
                        runCatching {
                            val fileName = URLUtil.guessFileName(downloadUrl, contentDisposition, mimeType)
                            val dm = ctx.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
                            val req = DownloadManager.Request(Uri.parse(downloadUrl)).apply {
                                setTitle(fileName)
                                setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                                setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fileName)
                            }
                            dm.enqueue(req)
                            onToast("Downloading $fileName…")
                        }.onFailure {
                            onToast("Download failed: ${it.message}")
                        }
                    }
                    loadUrl(url)
                }
            },
        )
    }

    pendingPower?.let { act ->
        var pin by remember { mutableStateOf(device.customPin.ifBlank { defaultPin }) }
        AlertDialog(
            onDismissRequest = { pendingPower = null },
            containerColor = HomeLanColors.Surface,
            title = { Text("${act.label} ${device.name}?") },
            text = {
                OutlinedTextField(
                    value = pin,
                    onValueChange = { pin = it },
                    label = { Text("HomeLAN Power PIN") },
                    visualTransformation = PasswordVisualTransformation(),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        onPowerAction(device, act, pin)
                        pendingPower = null
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (act == PowerAction.SHUTDOWN) HomeLanColors.Danger else HomeLanColors.Primary,
                    ),
                ) { Text(act.label) }
            },
            dismissButton = { TextButton(onClick = { pendingPower = null }) { Text("Cancel") } },
        )
    }
}
