package org.waterflow

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.hardware.usb.UsbManager
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.webkit.WebViewAssetLoader
import org.waterflow.usb.UsbAccessoryHost
import java.io.ByteArrayInputStream

class MainActivity : ComponentActivity() {
    private lateinit var webView: WebView
    private lateinit var usbAccessory: UsbAccessoryHost
    private var cameraRequest: PermissionRequest? = null
    private var requestingPermissions = false
    private var fileRequest: ValueCallback<Array<Uri>>? = null
    private val chooseFile = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val pending = fileRequest
        fileRequest = null
        pending?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data))
    }

    private fun hideSystemBars() {
        WindowInsetsControllerCompat(window, window.decorView).apply {
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            hide(WindowInsetsCompat.Type.systemBars())
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideSystemBars()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        usbAccessory = UsbAccessoryHost(this)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val assets = WebViewAssetLoader.AssetsPathHandler(this)
        val loader = WebViewAssetLoader.Builder()
            .setDomain(HOST)
            .addPathHandler("/") { path ->
                if (path.split('/').any { it == ".." || it.contains('\\') }) unavailable()
                else assets.handle("web/$path")
            }
            .build()
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowContentAccess = false
            settings.allowFileAccess = false
            settings.mediaPlaybackRequiresUserGesture = true
            addJavascriptInterface(AndroidBridge(this@MainActivity, usbAccessory), "AndroidBridge")
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) =
                    request.url.scheme != "https" || request.url.host != HOST || request.url.port != -1

                override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse =
                    if (request.url.scheme == "https" && request.url.host == HOST && request.url.port == -1)
                        loader.shouldInterceptRequest(request.url) ?: unavailable()
                    else unavailable()
            }
            webChromeClient = object : WebChromeClient() {
                override fun onPermissionRequest(request: PermissionRequest) {
                    runOnUiThread {
                        val validOrigin = request.origin.scheme == "https" &&
                            request.origin.host == HOST && request.origin.port in listOf(-1, 443)
                        if (!validOrigin || PermissionRequest.RESOURCE_VIDEO_CAPTURE !in request.resources) {
                            request.deny()
                        } else if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                            request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
                        } else {
                            cameraRequest?.deny()
                            cameraRequest = request
                            if (!requestingPermissions) askForPermissions(arrayOf(Manifest.permission.CAMERA))
                        }
                    }
                }

                override fun onPermissionRequestCanceled(request: PermissionRequest) {
                    if (cameraRequest == request) cameraRequest = null
                }

                override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>,
                    params: WebChromeClient.FileChooserParams): Boolean {
                    fileRequest?.onReceiveValue(null)
                    fileRequest = callback
                    try {
                        chooseFile.launch(params.createIntent())
                    } catch (_: ActivityNotFoundException) {
                        fileRequest = null
                        callback.onReceiveValue(null)
                    }
                    return true
                }
            }
        }
        setContentView(webView)
        hideSystemBars()
        webView.loadUrl("https://$HOST/live.html")
        val permissions = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED)
            permissions += Manifest.permission.CAMERA
        if (Build.VERSION.SDK_INT < 29 &&
            checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED)
            permissions += Manifest.permission.WRITE_EXTERNAL_STORAGE
        if (permissions.isNotEmpty()) askForPermissions(permissions.toTypedArray())
    }

    private fun askForPermissions(permissions: Array<String>) {
        requestingPermissions = true
        requestPermissions(permissions, WEB_CAMERA)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, result: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, result)
        if (requestCode != WEB_CAMERA) return
        requestingPermissions = false
        val pending = cameraRequest ?: return
        cameraRequest = null
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
            pending.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
        else pending.deny()
    }

    override fun onPause() {
        webView.onPause()
        super.onPause()
    }

    override fun onStart() {
        super.onStart()
        usbAccessory.start()
    }

    override fun onStop() {
        usbAccessory.stop()
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) usbAccessory.attached()
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
    }

    override fun onDestroy() {
        usbAccessory.close()
        cameraRequest?.deny()
        cameraRequest = null
        fileRequest?.onReceiveValue(null)
        fileRequest = null
        webView.removeJavascriptInterface("AndroidBridge")
        (webView.parent as? android.view.ViewGroup)?.removeView(webView)
        webView.destroy()
        super.onDestroy()
    }

    private fun unavailable() = WebResourceResponse(
        "text/plain", "UTF-8", 404, "Not Found", emptyMap(), ByteArrayInputStream(byteArrayOf())
    )

    companion object {
        private const val HOST = "appassets.androidplatform.net"
        private const val WEB_CAMERA = 17
    }
}
