package org.waterflow

import android.Manifest
import android.app.ActivityManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.webkit.JavascriptInterface
import androidx.core.content.FileProvider
import org.json.JSONObject
import org.waterflow.engine.GoldenReplay
import org.waterflow.ui.NativeMeasureActivity
import org.waterflow.usb.UsbAccessoryHost
import java.io.File

internal class AndroidBridge(private val activity: MainActivity, private val usbAccessory: UsbAccessoryHost) {
    private val saved = java.util.concurrent.ConcurrentHashMap<String, String>()

    @JavascriptInterface
    fun readUsbAccessoryJson(frameIntervalMs: Double): String = usbAccessory.readJson(frameIntervalMs)

    @JavascriptInterface
    fun getDeviceInfoJson(): String {
        val memory = ActivityManager.MemoryInfo()
        activity.getSystemService(ActivityManager::class.java).getMemoryInfo(memory)
        return JSONObject()
            .put("host_kind", "android_webview")
            .put("manufacturer", Build.MANUFACTURER)
            .put("device_model", Build.MODEL)
            .put("os_version", Build.VERSION.RELEASE)
            .put("abi", Build.SUPPORTED_ABIS.firstOrNull())
            .put("total_memory_bytes", memory.totalMem)
            .put("available_memory_bytes", memory.availMem)
            .put("app_version", activity.packageManager.getPackageInfo(activity.packageName, 0).versionName)
            .toString()
    }

    @JavascriptInterface
    fun saveEvidenceFile(filename: String, mimeType: String, base64Data: String): String = try {
        require(filename.matches(Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,139}"))) { "Invalid filename" }
        require((mimeType == "application/json" && filename.endsWith(".json")) ||
            (mimeType == "image/png" && filename.endsWith(".png"))) { "Unsupported evidence type" }
        require(base64Data.length in 1..40_000_000) { "Invalid evidence size" }
        val data = Base64.decode(base64Data, Base64.DEFAULT)
        val (uri, displayName) = if (Build.VERSION.SDK_INT >= 29) {
            val resolver = activity.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, filename)
                put(MediaStore.Downloads.MIME_TYPE, mimeType)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/FlowVis/")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val item = checkNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values))
            try {
                checkNotNull(resolver.openOutputStream(item)).use { it.write(data) }
                val actualName = resolver.query(item, arrayOf(MediaStore.Downloads.DISPLAY_NAME), null, null, null)?.use {
                    if (it.moveToFirst()) it.getString(0) else null
                } ?: filename
                check(resolver.update(item, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null) == 1)
                item to actualName
            } catch (error: Exception) {
                resolver.delete(item, null, null)
                throw error
            }
        } else {
            check(activity.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED) {
                "Storage permission is required on Android 8–9"
            }
            val folder = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "FlowVis")
            check(folder.isDirectory || folder.mkdirs())
            var file = File(folder, filename)
            var suffix = 1
            while (!file.createNewFile()) {
                file = File(folder, "${filename.substringBeforeLast('.')}-$suffix.${filename.substringAfterLast('.')}")
                suffix++
            }
            try {
                file.writeBytes(data)
                FileProvider.getUriForFile(activity, "${activity.packageName}.evidence", file) to file.name
            } catch (error: Exception) {
                file.delete()
                throw error
            }
        }
        saved[uri.toString()] = mimeType
        JSONObject().put("ok", true).put("filename", displayName).put("uri", uri.toString())
            .put("relativePath", "Downloads/FlowVis/$displayName").toString()
    } catch (error: Exception) {
        JSONObject().put("ok", false).put("error", error.message ?: "Evidence save failed").toString()
    }

    @JavascriptInterface
    fun shareEvidenceFile(uriString: String, mimeType: String) {
        if (saved[uriString] != mimeType) return
        activity.runOnUiThread {
            val uri = Uri.parse(uriString)
            val intent = Intent(Intent.ACTION_SEND).apply {
                type = mimeType
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            activity.startActivity(Intent.createChooser(intent, "分享取证文件"))
        }
    }

    @JavascriptInterface
    fun runNativeGoldenSelfTest(): String = GoldenReplay.run(activity).toString()

    @JavascriptInterface
    fun openNativeMode() {
        activity.runOnUiThread {
            activity.startActivity(Intent(activity, NativeMeasureActivity::class.java))
        }
    }
}
