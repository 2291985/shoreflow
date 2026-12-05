package org.waterflow.engine

import org.json.JSONArray
import org.json.JSONObject
import java.nio.ByteBuffer

data class Y8Frame(val bytes: ByteBuffer, val id: Int, val ns: Long, val width: Int, val height: Int,
                   val rowStride: Int = width, val pixelStride: Int = 1, val previewRotation: Int = 0)

class FlowEngine {
    companion object {
        init { System.loadLibrary("flow_jni") }

        fun direct(bytes: ByteArray): ByteBuffer =
            ByteBuffer.allocateDirect(bytes.size).apply { put(bytes); rewind() }

        val countKeys = listOf("grid_step_px", "window_px", "search_radius_px", "min_dt_ns", "max_dt_ns")
        val thresholdKeys = listOf("min_texture_std", "min_ncc", "min_peak_gap", "max_fb_error_px",
            "max_static_motion_px", "min_coverage")
        fun candidate(): JSONObject = JSONObject()
            .put("id", "ncc").put("version", "1")
            .put("grid_step_px", 24).put("window_px", 24).put("search_radius_px", 16)
            .put("min_dt_ns", 18_000_000L).put("max_dt_ns", 300_000_000L)
            .put("min_texture_std", 6.0).put("min_ncc", 0.65).put("min_peak_gap", 0.025)
            .put("max_fb_error_px", 1.5).put("max_static_motion_px", 0.75).put("min_coverage", 0.4)
    }

    fun pair(first: Y8Frame, second: Y8Frame, domain: String, water: ByteBuffer, dry: ByteBuffer,
             config: JSONObject, calibration: JSONObject?, poseChecked: Boolean = false, profile: Int = 0): JSONObject {
        require(first.width == second.width && first.height == second.height)
        checkFrame(first)
        checkFrame(second)
        return JSONObject(nativeAnalyzePair(
            first.bytes.slice(), second.bytes.slice(), first.width, first.height,
            first.rowStride, first.pixelStride, second.rowStride, second.pixelStride,
            first.id.toLong(), second.id.toLong(), first.ns, second.ns, domain,
            water.slice(), dry.slice(), counts(config, profile), thresholds(config), points(calibration),
            calibration?.getBoolean("water_plane_confirmed") ?: false, poseChecked
        ))
    }

    fun ortho(frames: List<Y8Frame>, domain: String, water: ByteBuffer, dry: ByteBuffer?,
              config: JSONObject, calibration: JSONObject, poses: DoubleArray?, depth: Double = 0.0): JSONObject {
        val profile = when (config.optString("version")) {
            "ortho_klt_ptv_v1" -> 3
            "ortho_ptv_piv_hybrid_v1" -> 4
            else -> 2
        }
        val maxFrames = if (profile in 3..4) 15 else 7
        require(frames.size in 2..maxFrames)
        val first = frames.first()
        frames.forEach {
            checkFrame(it)
            require(it.width == first.width && it.height == first.height &&
                it.rowStride == first.rowStride && it.pixelStride == first.pixelStride)
        }
        return JSONObject(nativeAnalyzeOrthoSequence(
            frames.map { it.bytes.slice() }.toTypedArray(), first.width, first.height, first.rowStride, first.pixelStride,
            frames.flatMap { listOf(it.id.toLong(), it.ns) }.toLongArray(), domain, water.slice(), dry?.slice(),
            counts(config, profile), thresholds(config), points(calibration), calibration.getBoolean("water_plane_confirmed"),
            poses, depth
        ))
    }

    private fun checkFrame(frame: Y8Frame) {
        require(frame.width in 1..4096 && frame.height in 1..4096)
        require(frame.rowStride > 0 && frame.pixelStride > 0 && frame.bytes.isDirect)
        val lastRow = (frame.height - 1L) * frame.rowStride
        require(frame.width.toLong() * frame.pixelStride <= frame.rowStride &&
            lastRow + frame.width.toLong() * frame.pixelStride <= frame.bytes.remaining())
    }

    private fun counts(config: JSONObject, profile: Int) =
        (countKeys.map { config.getLong(it) } + profile.toLong()).toLongArray()

    private fun thresholds(config: JSONObject) = thresholdKeys.map { config.getDouble(it) }.toDoubleArray()

    private fun points(calibration: JSONObject?): DoubleArray? {
        val controls = calibration?.getJSONArray("control_points") ?: return null
        require(controls.length() == 4)
        return DoubleArray(16) { index ->
            val point = controls.getJSONObject(index / 4)
            val pair: JSONArray = point.getJSONArray(if (index % 4 < 2) "image_px" else "world_m")
            pair.getDouble(index % 2)
        }
    }

    private external fun nativeAnalyzePair(first: ByteBuffer, second: ByteBuffer, width: Int, height: Int,
        firstRow: Int, firstPixel: Int, secondRow: Int, secondPixel: Int,
        firstId: Long, secondId: Long, firstTime: Long, secondTime: Long, domain: String,
        water: ByteBuffer, dry: ByteBuffer, counts: LongArray, thresholds: DoubleArray, points: DoubleArray?,
        confirmed: Boolean, poseChecked: Boolean): String

    private external fun nativeAnalyzeOrthoSequence(buffers: Array<ByteBuffer>, width: Int, height: Int,
        row: Int, pixel: Int, metadata: LongArray, domain: String, water: ByteBuffer, dry: ByteBuffer?,
        counts: LongArray, thresholds: DoubleArray, points: DoubleArray?, confirmed: Boolean,
        poses: DoubleArray?, depth: Double): String
}
