package org.waterflow.capture

import android.graphics.ImageFormat
import android.os.SystemClock
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import org.json.JSONObject
import org.waterflow.engine.FlowEngine
import org.waterflow.engine.Y8Frame
import java.nio.ByteBuffer

data class LiveSettings(
    val calibration: JSONObject,
    val waterMask: ByteArray,
    val staticMask: ByteArray,
    val anchor: Y8Frame
) {
    val water = FlowEngine.direct(waterMask)
    val dry = FlowEngine.direct(staticMask)
    val config = FlowEngine.candidate()
}
data class NativeSample(
    val first: Y8Frame, val second: Y8Frame, val settings: LiveSettings, val result: JSONObject,
    val analyzerLatencyMs: Double
)

class CameraXNativeAnalyzer(
    private val settings: () -> LiveSettings?,
    private val render: (Y8Frame, NativeSample?) -> Unit,
    private val onError: (String) -> Unit
) : ImageAnalysis.Analyzer {
    private val engine = FlowEngine()
    private var id = 0
    private var previous: Y8Frame? = null
    private var previousSettings: LiveSettings? = null

    override fun analyze(image: ImageProxy) {
        val received = SystemClock.elapsedRealtimeNanos()
        val ns = image.imageInfo.timestamp
        try {
            val last = previous
            // A pair needs elapsed sensor time and processing headroom.
            if (last != null && ns > last.ns && ns - last.ns < 80_000_000L) return
            require(image.format == ImageFormat.YUV_420_888)
            val y = image.planes[0]
            val width = image.width
            val height = image.height
            val row = y.rowStride
            val pixel = y.pixelStride
            require(width in 1..4096 && height in 1..4096 && row > 0 && pixel > 0)
            val source = y.buffer.slice()
            require(source.isDirect && (height - 1L) * row + (width - 1L) * pixel + 1 <= source.remaining())
            val packed = ByteBuffer.allocateDirect(width * height)
            for (line in 0 until height) {
                if (pixel == 1) {
                    val start = line * row
                    source.position(start)
                    source.limit(start + width)
                    packed.put(source)
                    source.limit(source.capacity())
                } else {
                    for (column in 0 until width) packed.put(source.get(line * row + column * pixel))
                }
            }
            packed.rewind()
            val frame = Y8Frame(packed, id++, ns, width, height, previewRotation = image.imageInfo.rotationDegrees)
            val selected = settings()
            val sample = if (selected != null && previousSettings === selected && last != null &&
                width == selected.anchor.width && height == selected.anchor.height &&
                width == last.width && height == last.height
            ) {
                // The legacy fixed-reference call checks dry-bank motion before exposing metric results.
                val result = engine.pair(last, frame, DOMAIN, selected.water, selected.dry,
                    selected.config, selected.calibration)
                NativeSample(last, frame, selected, result, (SystemClock.elapsedRealtimeNanos() - received) / 1e6)
            } else null
            previous = frame
            previousSettings = selected
            render(frame, sample)
        } catch (error: Exception) {
            onError(error.message ?: "Y8 分析失败")
        } finally {
            image.close()
        }
    }

    companion object {
        const val DOMAIN = "camerax_sensor_ns"
    }
}
