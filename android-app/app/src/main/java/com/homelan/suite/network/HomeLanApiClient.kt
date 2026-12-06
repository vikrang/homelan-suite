package com.homelan.suite.network

import com.homelan.suite.model.BreadcrumbItem
import com.homelan.suite.model.DirectoryListing
import com.homelan.suite.model.DiskHealthReport
import com.homelan.suite.model.FileEntry
import com.homelan.suite.model.NodeStats
import com.homelan.suite.model.PhysicalDiskInfo
import com.homelan.suite.model.PowerAction
import com.homelan.suite.model.PrintJobInfo
import com.homelan.suite.model.PrinterInfo
import com.homelan.suite.model.PrintersReport
import com.homelan.suite.model.SavedDevice
import com.homelan.suite.model.ScanDiskResult
import com.homelan.suite.model.ScannedHost
import com.homelan.suite.model.StorageDrive
import com.homelan.suite.model.VolumeHealthInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

class HomeLanApiClient {
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    private val fastClient = OkHttpClient.Builder()
        .connectTimeout(2200, TimeUnit.MILLISECONDS)
        .readTimeout(2800, TimeUnit.MILLISECONDS)
        .writeTimeout(2800, TimeUnit.MILLISECONDS)
        .build()

    private val standardClient = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(25, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    private val longClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(190, TimeUnit.SECONDS)
        .writeTimeout(120, TimeUnit.SECONDS)
        .build()

    private fun normalizeBase(baseUrl: String): String {
        val trimmed = baseUrl.trim().trimEnd('/')
        return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) trimmed else "http://$trimmed"
    }

    private fun parseError(body: String, code: Int): String {
        return try {
            val detail = JSONObject(body).optString("detail")
            if (detail.isNotBlank()) detail else "HTTP $code"
        } catch (_: Exception) {
            body.take(180).ifBlank { "HTTP $code" }
        }
    }

    suspend fun probeNode(baseUrl: String): NodeStats = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/info"
        val req = Request.Builder().url(url).get().build()
        fastClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val obj = JSONObject(raw)
            val node = obj.optJSONObject("node") ?: JSONObject()
            val stats = obj.optJSONObject("stats") ?: JSONObject()
            NodeStats(
                cpuPercent = stats.optDouble("cpu_percent", 0.0),
                ramPercent = stats.optDouble("ram_percent", 0.0),
                ramUsedGb = stats.optDouble("ram_used_gb", 0.0),
                ramTotalGb = stats.optDouble("ram_total_gb", 0.0),
                diskPercent = stats.optDouble("disk_percent", 0.0),
                hostname = node.optString("node_name", ""),
                os = node.optString("os", "Unknown"),
                ip = node.optString("ip", ""),
                mac = node.optString("mac", "").uppercase(),
                port = node.optInt("port", 8095),
                nodeId = node.optString("node_id", ""),
            )
        }
    }

    suspend fun getDevices(baseUrl: String): List<SavedDevice> = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/devices"
        val req = Request.Builder().url(url).get().build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val arr = JSONObject(raw).optJSONArray("devices") ?: JSONArray()
            buildList {
                for (i in 0 until arr.length()) {
                    val d = arr.optJSONObject(i) ?: continue
                    val id = d.optString("node_id").ifBlank { d.optString("id") }
                    val ip = d.optString("ip")
                    val mac = d.optString("mac").uppercase()
                    if (ip.isBlank() && mac.isBlank()) continue
                    add(
                        SavedDevice(
                            id = if (id == "local" || id.isBlank()) (mac.replace(":", "").lowercase().ifBlank { ip }) else id,
                            name = d.optString("name", ip.ifBlank { "HomeLAN PC" }),
                            mac = mac,
                            lanIp = ip,
                            port = d.optInt("port", 8095),
                            os = d.optString("os", "Unknown"),
                            isHomeLan = d.optBoolean("is_homelan", true),
                            lastSeen = d.optString("last_seen", ""),
                            notes = d.optString("notes", ""),
                        )
                    )
                }
            }
        }
    }

    suspend fun triggerRemoteWol(relayBaseUrl: String, mac: String, ipHint: String = ""): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(relayBaseUrl)}/api/wol"
        val payload = JSONObject().apply {
            put("mac", mac)
            put("ip", ipHint)
        }
        val req = Request.Builder()
            .url(url)
            .post(payload.toString().toRequestBody(jsonMediaType))
            .build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "WOL Magic Packet relayed")
        }
    }

    suspend fun sendPowerAction(baseUrl: String, action: PowerAction, pin: String): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/power"
        val payload = JSONObject().apply {
            put("action", action.apiValue)
            put("pin", pin)
        }
        val req = Request.Builder()
            .url(url)
            .post(payload.toString().toRequestBody(jsonMediaType))
            .build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "${action.label} scheduled")
        }
    }

    suspend fun sendPeerPowerAction(relayBaseUrl: String, nodeId: String, action: PowerAction, pin: String): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(relayBaseUrl)}/api/peer/$nodeId/power"
            val payload = JSONObject().apply {
                put("action", action.apiValue)
                put("pin", pin)
            }
            val req = Request.Builder()
                .url(url)
                .post(payload.toString().toRequestBody(jsonMediaType))
                .build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                JSONObject(raw).optString("message", "${action.label} scheduled via peer relay")
            }
        }

    // -------------------- Drives & Mounts --------------------

    suspend fun getDrives(baseUrl: String): List<StorageDrive> = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/drives"
        val req = Request.Builder().url(url).get().build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val arr = JSONObject(raw).optJSONArray("drives") ?: JSONArray()
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val kind = o.optString("kind", o.optString("type", "drive"))
                    add(
                        StorageDrive(
                            id = o.optString("id"),
                            name = o.optString("name", o.optString("path", "Drive")),
                            path = o.optString("path", ""),
                            kind = kind,
                            fstype = o.optString("fstype", ""),
                            totalBytes = o.optLong("total", 0L),
                            usedBytes = o.optLong("used", 0L),
                            freeBytes = o.optLong("free", 0L),
                            percent = o.optDouble("percent", 0.0),
                            removable = o.optBoolean("removable", kind.contains("removable", true)),
                            isNetwork = o.optBoolean("is_network", kind.contains("network", true)),
                            isPinned = o.optBoolean("is_pinned", kind.contains("pin", true)),
                        )
                    )
                }
            }
        }
    }

    suspend fun mountNetworkShare(
        baseUrl: String,
        networkPath: String,
        driveLetter: String = "",
        mountPoint: String = "",
        username: String = "",
        password: String = "",
        persistent: Boolean = false,
    ): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/drives/mount"
        val payload = JSONObject().apply {
            put("network_path", networkPath)
            put("drive_letter", driveLetter)
            put("mount_point", mountPoint)
            put("username", username)
            put("password", password)
            put("persistent", persistent)
        }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "Share mounted")
        }
    }

    suspend fun unmountNetworkShare(baseUrl: String, target: String): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/drives/unmount"
        val payload = JSONObject().apply { put("target", target) }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "Unmounted")
        }
    }

    suspend fun pinFolder(baseUrl: String, name: String, path: String): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/shares/pin"
        val payload = JSONObject().apply {
            put("name", name)
            put("path", path)
        }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            "Pinned '$name'"
        }
    }

    // -------------------- Files --------------------

    suspend fun listFiles(baseUrl: String, rootId: String, relPath: String = ""): DirectoryListing =
        withContext(Dispatchers.IO) {
            val httpUrl = "${normalizeBase(baseUrl)}/api/files/list".toHttpUrlOrNull()!!
                .newBuilder()
                .addQueryParameter("root_id", rootId)
                .addQueryParameter("rel_path", relPath)
                .build()
            val req = Request.Builder().url(httpUrl).get().build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                val obj = JSONObject(raw)
                val crumbsArr = obj.optJSONArray("breadcrumbs") ?: JSONArray()
                val crumbs = buildList {
                    for (i in 0 until crumbsArr.length()) {
                        val c = crumbsArr.optJSONObject(i) ?: continue
                        add(BreadcrumbItem(c.optString("name"), c.optString("rel_path")))
                    }
                }
                val itemsArr = obj.optJSONArray("items") ?: JSONArray()
                val items = parseFileItems(itemsArr)
                DirectoryListing(
                    rootId = obj.optString("root_id", rootId),
                    relPath = obj.optString("rel_path", relPath),
                    fullPath = obj.optString("full_path", ""),
                    breadcrumbs = crumbs,
                    items = items,
                )
            }
        }

    suspend fun searchFiles(baseUrl: String, rootId: String, query: String, relPath: String = ""): List<FileEntry> =
        withContext(Dispatchers.IO) {
            val httpUrl = "${normalizeBase(baseUrl)}/api/files/search".toHttpUrlOrNull()!!
                .newBuilder()
                .addQueryParameter("root_id", rootId)
                .addQueryParameter("q", query)
                .addQueryParameter("rel_path", relPath)
                .build()
            val req = Request.Builder().url(httpUrl).get().build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                parseFileItems(JSONObject(raw).optJSONArray("results") ?: JSONArray())
            }
        }

    private fun parseFileItems(arr: JSONArray): List<FileEntry> = buildList {
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            add(
                FileEntry(
                    name = o.optString("name"),
                    relPath = o.optString("rel_path"),
                    isDir = o.optBoolean("is_dir", false),
                    size = o.optLong("size", 0L),
                    modified = o.optString("modified", ""),
                    category = o.optString("category", "file"),
                    mime = o.optString("mime", ""),
                    ext = o.optString("ext", ""),
                    isArchive = o.optBoolean("is_archive", false),
                )
            )
        }
    }

    fun buildFileStreamUrl(baseUrl: String, rootId: String, relPath: String, download: Boolean = false): String {
        return "${normalizeBase(baseUrl)}/api/files/stream".toHttpUrlOrNull()!!
            .newBuilder()
            .addQueryParameter("root_id", rootId)
            .addQueryParameter("rel_path", relPath)
            .addQueryParameter("download", download.toString())
            .build()
            .toString()
    }

    suspend fun createFolder(baseUrl: String, rootId: String, relPath: String, name: String): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/files/mkdir"
            val payload = JSONObject().apply {
                put("root_id", rootId)
                put("rel_path", relPath)
                put("name", name)
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                "Created folder '$name'"
            }
        }

    suspend fun renameFile(baseUrl: String, rootId: String, relPath: String, newName: String): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/files/rename"
            val payload = JSONObject().apply {
                put("root_id", rootId)
                put("rel_path", relPath)
                put("new_name", newName)
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                "Renamed to '$newName'"
            }
        }

    suspend fun deleteFiles(baseUrl: String, rootId: String, relPaths: List<String>): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/files/delete"
            val payload = JSONObject().apply {
                put("root_id", rootId)
                put("rel_paths", JSONArray(relPaths))
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                "Deleted ${relPaths.size} item(s)"
            }
        }

    suspend fun uploadFile(
        baseUrl: String,
        rootId: String,
        relPath: String,
        fileName: String,
        bytes: ByteArray,
        mimeType: String = "application/octet-stream",
    ): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/files/upload"
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("root_id", rootId)
            .addFormDataPart("rel_path", relPath)
            .addFormDataPart("files", fileName, bytes.toRequestBody(mimeType.toMediaType()))
            .build()
        val req = Request.Builder().url(url).post(body).build()
        longClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            "Uploaded '$fileName'"
        }
    }

    // -------------------- Disk Health & ScanDisk --------------------

    suspend fun getDiskHealth(baseUrl: String): DiskHealthReport = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/disks/health"
        val req = Request.Builder().url(url).get().build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val obj = JSONObject(raw)
            val physArr = obj.optJSONArray("physical_disks") ?: JSONArray()
            val phys = buildList {
                for (i in 0 until physArr.length()) {
                    val p = physArr.optJSONObject(i) ?: continue
                    add(
                        PhysicalDiskInfo(
                            name = p.optString("name", "Disk"),
                            mediaType = p.optString("media_type", "Unknown"),
                            busType = p.optString("bus_type", ""),
                            health = p.optString("health", "Unknown"),
                            status = p.optString("status", "OK"),
                            sizeBytes = p.optLong("size_bytes", 0L),
                        )
                    )
                }
            }
            val volArr = obj.optJSONArray("volumes") ?: JSONArray()
            val vols = buildList {
                for (i in 0 until volArr.length()) {
                    val v = volArr.optJSONObject(i) ?: continue
                    add(
                        VolumeHealthInfo(
                            target = v.optString("target"),
                            label = v.optString("label"),
                            fstype = v.optString("fstype"),
                            driveType = v.optString("drive_type"),
                            health = v.optString("health", "Healthy"),
                            status = v.optString("status", "OK"),
                            totalBytes = v.optLong("total_bytes", 0L),
                            freeBytes = v.optLong("free_bytes", 0L),
                            usedBytes = v.optLong("used_bytes", 0L),
                        )
                    )
                }
            }
            DiskHealthReport(os = obj.optString("os", ""), physicalDisks = phys, volumes = vols)
        }
    }

    suspend fun runScanDisk(baseUrl: String, target: String, mode: String, pin: String): ScanDiskResult =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/disks/scandisk"
            val payload = JSONObject().apply {
                put("target", target)
                put("mode", mode)
                put("pin", pin)
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            longClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                val obj = JSONObject(raw)
                ScanDiskResult(
                    target = obj.optString("target", target),
                    mode = obj.optString("mode", mode),
                    exitCode = obj.optInt("exit_code", 0),
                    healthy = obj.optBoolean("healthy", true),
                    summary = obj.optString("summary", "Completed"),
                    output = obj.optString("output", ""),
                )
            }
        }

    // -------------------- Printers --------------------

    suspend fun getPrinters(baseUrl: String): PrintersReport = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/printers"
        val req = Request.Builder().url(url).get().build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val obj = JSONObject(raw)
            val arr = obj.optJSONArray("printers") ?: JSONArray()
            val list = buildList {
                for (i in 0 until arr.length()) {
                    val p = arr.optJSONObject(i) ?: continue
                    val jobsArr = p.optJSONArray("jobs") ?: JSONArray()
                    val jobs = buildList {
                        for (j in 0 until jobsArr.length()) {
                            val jo = jobsArr.optJSONObject(j) ?: continue
                            add(
                                PrintJobInfo(
                                    id = jo.optString("id"),
                                    document = jo.optString("document", "Document"),
                                    user = jo.optString("user", ""),
                                    status = jo.optString("status", ""),
                                    pages = jo.optInt("pages", 0),
                                    size = jo.optLong("size", 0L),
                                )
                            )
                        }
                    }
                    add(
                        PrinterInfo(
                            name = p.optString("name", "Printer"),
                            driver = p.optString("driver", ""),
                            port = p.optString("port", ""),
                            status = p.optString("status", "Normal"),
                            shared = p.optBoolean("shared", false),
                            isDefault = p.optBoolean("is_default", false),
                            jobCount = p.optInt("job_count", jobs.size),
                            jobs = jobs,
                            networkIp = p.optString("network_ip", ""),
                            networkMac = p.optString("network_mac", "").uppercase(),
                            networkActive = p.optBoolean("network_active", true),
                            isDeepSleep = p.optBoolean("is_deep_sleep", false),
                        )
                    )
                }
            }
            PrintersReport(os = obj.optString("os", ""), printers = list, error = obj.optString("error", ""))
        }
    }

    suspend fun printTestPage(baseUrl: String, printerName: String): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/printers/test-page"
        val payload = JSONObject().apply { put("printer_name", printerName) }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "Test page sent")
        }
    }

    suspend fun printerQueueAction(baseUrl: String, printerName: String, action: String, pin: String = ""): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/printers/queue"
            val payload = JSONObject().apply {
                put("printer_name", printerName)
                put("action", action)
                put("pin", pin)
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                JSONObject(raw).optString("message", "Printer updated")
            }
        }

    suspend fun printStorageFile(baseUrl: String, rootId: String, relPath: String, printerName: String = ""): String =
        withContext(Dispatchers.IO) {
            val url = "${normalizeBase(baseUrl)}/api/printers/print-file"
            val payload = JSONObject().apply {
                put("root_id", rootId)
                put("rel_path", relPath)
                put("printer_name", printerName)
            }
            val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
            standardClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
                JSONObject(raw).optString("message", "Sent to printer")
            }
        }

    suspend fun uploadAndPrint(
        baseUrl: String,
        printerName: String,
        fileName: String,
        bytes: ByteArray,
        mimeType: String = "application/octet-stream",
    ): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/printers/upload-print"
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("printer_name", printerName)
            .addFormDataPart("file", fileName, bytes.toRequestBody(mimeType.toMediaType()))
            .build()
        val req = Request.Builder().url(url).post(body).build()
        longClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            JSONObject(raw).optString("message", "Sent '$fileName' to printer")
        }
    }

    // -------------------- Remote Python Script & Command Runner --------------------

    suspend fun runRemoteScript(
        baseUrl: String,
        rootId: String,
        relPath: String,
        args: String = "",
        pin: String,
    ): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/scripts/run"
        val payload = JSONObject().apply {
            put("root_id", rootId)
            put("rel_path", relPath)
            put("args", args)
            put("interpreter", "system")
            put("timeout", 60)
            put("launch_terminal", false)
            put("pin", pin)
        }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        longClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val obj = JSONObject(raw)
            val stdout = obj.optString("stdout", "")
            val stderr = obj.optString("stderr", "")
            val rc = obj.optInt("exit_code", obj.optInt("returncode", 0))
            buildString {
                appendLine("Exit code: $rc")
                if (stdout.isNotBlank()) {
                    appendLine("--- STDOUT ---")
                    appendLine(stdout.trimEnd())
                }
                if (stderr.isNotBlank()) {
                    appendLine("--- STDERR ---")
                    appendLine(stderr.trimEnd())
                }
            }.trim()
        }
    }

    suspend fun execRemoteCommand(
        baseUrl: String,
        rootId: String,
        relPath: String,
        command: String,
        pin: String,
    ): String = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/terminal/exec"
        val payload = JSONObject().apply {
            put("root_id", rootId)
            put("rel_path", relPath)
            put("command", command)
            put("timeout", 60)
            put("pin", pin)
        }
        val req = Request.Builder().url(url).post(payload.toString().toRequestBody(jsonMediaType)).build()
        longClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val obj = JSONObject(raw)
            val stdout = obj.optString("stdout", "")
            val stderr = obj.optString("stderr", "")
            val rc = obj.optInt("exit_code", obj.optInt("returncode", 0))
            buildString {
                appendLine("Exit code: $rc")
                if (stdout.isNotBlank()) appendLine(stdout.trimEnd())
                if (stderr.isNotBlank()) appendLine(stderr.trimEnd())
            }.trim()
        }
    }

    // -------------------- Desktop-assisted LAN Scan Enrichment --------------------

    suspend fun getNetworkDiscoverFromNode(baseUrl: String): List<ScannedHost> = withContext(Dispatchers.IO) {
        val url = "${normalizeBase(baseUrl)}/api/network/discover"
        val req = Request.Builder().url(url).get().build()
        standardClient.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw IOException(parseError(raw, resp.code))
            val arr = JSONObject(raw).optJSONArray("hosts") ?: JSONArray()
            buildList {
                for (i in 0 until arr.length()) {
                    val h = arr.optJSONObject(i) ?: continue
                    val svcs = buildList {
                        val sa = h.optJSONArray("services") ?: JSONArray()
                        for (j in 0 until sa.length()) add(sa.optString(j))
                    }
                    val ports = buildList {
                        val pa = h.optJSONArray("ports") ?: JSONArray()
                        for (j in 0 until pa.length()) add(pa.optInt(j))
                    }
                    add(
                        ScannedHost(
                            ip = h.optString("ip"),
                            hostname = h.optString("hostname", ""),
                            mac = h.optString("mac", "").uppercase(),
                            openPorts = ports,
                            services = svcs,
                            isHomeLan = svcs.contains("homelan") || ports.contains(8095),
                            isPrinter = svcs.contains("printer") || svcs.contains("ipp_printer") || ports.contains(9100) || ports.contains(631),
                        )
                    )
                }
            }
        }
    }
}
