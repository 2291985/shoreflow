package org.waterflow.usb

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import java.util.UUID
import java.util.concurrent.Executors

internal class UsbAccessoryHost(context: Context) {
    private val app = context.applicationContext
    private val manager = app.getSystemService(UsbManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private val executor = Executors.newSingleThreadExecutor()
    private val permissionAction = "${app.packageName}.USB_PERMISSION.${UUID.randomUUID()}"
    private val crcVerified = FrameV1.crcSelfTest()
    private val denied = mutableSetOf<String>()
    private var pending: UsbDevice? = null
    private var permissionIntent: PendingIntent? = null
    private var foreground = false
    private var retryAtMs = 0L

    private class Link(val device: UsbDevice) {
        val session = AccessorySession(UUID.randomUUID().toString())
        @Volatile var cancelled = false
        @Volatile var opened = false
    }

    @Volatile private var link: Link? = null
    @Volatile private var state = "not_connected"

    private val rescan = object : Runnable {
        override fun run() {
            scan()
            if (foreground) main.postDelayed(this, 1000)
        }
    }

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                permissionAction -> {
                    if (intent.getIntExtra("request", -1) != permissionRequest) return
                    val device = pending ?: return
                    clearPermissionRequest()
                    // The immutable callback is just a signal. Read permission from UsbManager.
                    if (manager?.hasPermission(device) != true) denied += device.deviceName
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    @Suppress("DEPRECATION")
                    val device = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
                    if (device != null) {
                        if (link?.device?.deviceName == device.deviceName) disconnect()
                        if (pending?.deviceName == device.deviceName) clearPermissionRequest()
                        denied.remove(device.deviceName)
                        retryAtMs = 0
                    }
                }
            }
            scan()
        }
    }

    private var permissionRequest = 0

    init {
        if (manager != null) ContextCompat.registerReceiver(app, receiver, IntentFilter().apply {
            addAction(permissionAction)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    fun start() {
        if (foreground || manager == null) return
        if (!crcVerified) {
            state = "usb_error"
            return
        }
        foreground = true
        rescan.run()
    }

    fun attached() = scan()

    fun stop() {
        foreground = false
        main.removeCallbacks(rescan)
        disconnect()
        state = "not_connected"
    }

    fun close() {
        stop()
        clearPermissionRequest()
        if (manager != null) app.unregisterReceiver(receiver)
        executor.shutdown()
    }

    fun readJson(frameIntervalMs: Double): String {
        val current = link
        val now = SystemClock.elapsedRealtimeNanos()
        val interval = if (frameIntervalMs.isFinite() && frameIntervalMs in 4.0..150.0) {
            (frameIntervalMs * 1_000_000).toLong()
        } else 0L
        val snapshot = current?.takeIf { it.opened }?.session?.snapshot(now)
        return if (current != null && current === link && snapshot != null) {
            accessoryJson(snapshot, now, interval).toString()
        } else accessoryStateJson(state).toString()
    }

    private fun clearPermissionRequest() {
        pending = null
        permissionIntent?.cancel()
        permissionIntent = null
    }

    private fun scan() {
        val usb = manager ?: return
        if (!foreground) return
        try {
            val available = usb.deviceList
            denied.retainAll(available.keys)
            if (pending?.let { it.deviceName !in available } == true) clearPermissionRequest()
            link?.let {
                if (it.device.deviceName in available && usb.hasPermission(it.device)) return
                disconnect()
            }
            if (pending != null) {
                state = "permission_pending"
                return
            }
            if (SystemClock.elapsedRealtime() < retryAtMs) return
            val devices = available.values.filter(CdcPort::supports)
                .sortedWith(compareBy<UsbDevice> { !CdcPort.isEsp32(it) }.thenBy { it.deviceName })
            val device = devices.firstOrNull { it.deviceName !in denied || usb.hasPermission(it) }
            when {
                device == null -> state = if (devices.isEmpty()) "not_connected" else "permission_denied"
                usb.hasPermission(device) -> connect(usb, device)
                else -> {
                    state = "permission_pending"
                    pending = device
                    val request = ++permissionRequest
                    val callback = Intent(permissionAction).setPackage(app.packageName).putExtra("request", request)
                    val token = PendingIntent.getBroadcast(
                        app, request, callback, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_ONE_SHOT,
                    )
                    permissionIntent = token
                    usb.requestPermission(device, token)
                }
            }
        } catch (error: RuntimeException) {
            clearPermissionRequest()
            state = "usb_error"
            retryAtMs = SystemClock.elapsedRealtime() + 2000
            Log.w("FlowVisUsb", "USB discovery failed", error)
        }
    }

    private fun disconnect() {
        link?.cancelled = true
        link = null
    }

    private fun connect(usb: UsbManager, device: UsbDevice) {
        val current = Link(device)
        link = current
        state = "opening"
        executor.execute {
            try {
                if (!current.cancelled) CdcPort.open(usb, device).use { port ->
                    current.opened = true
                    val bytes = ByteArray(512)
                    var nextSync = 0L
                    var failedWrites = 0
                    while (!current.cancelled) {
                        val now = SystemClock.elapsedRealtimeNanos()
                        if (now >= nextSync) {
                            nextSync = now + UsbClock.SECOND_NS
                            val sent = port.write(current.session.request(now))
                            failedWrites = if (sent) 0 else failedWrites + 1
                            check(failedWrites < 3) { "USB sync writes failed" }
                        }
                        val count = port.read(bytes)
                        val receivedNs = SystemClock.elapsedRealtimeNanos()
                        if (count > 0) current.session.feed(bytes, count, receivedNs)
                    }
                }
            } catch (error: Exception) {
                if (!current.cancelled) Log.w("FlowVisUsb", "USB session ended", error)
            } finally {
                current.opened = false
                main.post {
                    if (link === current) {
                        disconnect()
                        state = "usb_error"
                        retryAtMs = SystemClock.elapsedRealtime() + 2000
                    }
                }
            }
        }
    }
}
