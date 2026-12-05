package org.waterflow.archive

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import org.waterflow.capture.CameraXNativeAnalyzer
import org.waterflow.capture.NativeSample
import org.waterflow.engine.Y8Frame
import java.io.File
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

object SessionWriter {
    fun write(context: Context, sample: NativeSample): File {
        val folder = File(context.cacheDir, "replays")
        check(folder.isDirectory || folder.mkdirs())
        val id = UUID.randomUUID().toString()
        val file = File(folder, "flowvis-$id.zip")
        try {
            ZipOutputStream(file.outputStream().buffered()).use { zip ->
                fun blob(name: String, bytes: ByteArray): JSONObject {
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(bytes)
                    zip.closeEntry()
                    return JSONObject().put("file", name).put("sha256", digest(bytes))
                }
                fun frame(frame: Y8Frame, bytes: ByteArray) =
                    JSONObject().put("id", frame.id).put("timestamp_ns", frame.ns)
                        .put("y8", blob("${frame.id}.y8", bytes))
                val settings = sample.settings
                val roi = JSONObject().put("water_mask_y8", blob("water.y8", settings.waterMask))
                    .put("static_mask_y8", blob("static.y8", settings.staticMask))
                val anchor = blob("anchor.y8", frameBytes(settings.anchor))
                val first = frameBytes(sample.first)
                val second = frameBytes(sample.second)
                val frames = JSONArray().put(frame(sample.first, first)).put(frame(sample.second, second))
                val config = settings.config
                val compactConfig = config.keys().asSequence().sorted().joinToString(",", "{", "}") { key ->
                    val value = config.get(key)
                    val encoded = if (value is Number) JSONObject.numberToString(value) else JSONObject.quote(value.toString())
                    "${JSONObject.quote(key)}:$encoded"
                }
                val configDigest = digest(compactConfig.toByteArray())
                val algorithm = JSONObject(compactConfig).put("config_sha256", configDigest)
                val sensorLog = JSONObject().put("domain", CameraXNativeAnalyzer.DOMAIN)
                    .put("anchor", anchor).put("anchor_timestamp_ns", settings.anchor.ns)
                    .put("calibration_method", "manual_water_plane_and_dry_bank")
                    .put("analyzer_latency_ms", sample.analyzerLatencyMs)
                    .put("processing_ms", sample.result.getDouble("processing_ms"))
                val session = JSONObject().put("schema_version", 1).put("session_id", id).put("segment_id", "001")
                    .put("timing", JSONObject().put("source", "camera_sensor").put("unit", "ns")
                        .put("domain_id", CameraXNativeAnalyzer.DOMAIN))
                    .put("geometry", JSONObject().put("width", sample.first.width).put("height", sample.first.height))
                    .put("frames", frames).put("calibration", settings.calibration).put("roi", roi)
                    .put("algorithm", algorithm)
                    .put("evidence", JSONObject().put("build_id", "android-arm64-jni-v0.9")
                        .put("sensor_log", blob("sensor-log.json", sensorLog.toString().toByteArray())))
                blob("session.json", session.toString(2).toByteArray(StandardCharsets.UTF_8))
                val result = JSONObject().put("schema_version", 1).put("session_id", id).put("segment_id", "001")
                    .put("input_sha256", digest(first + second)).put("config_sha256", configDigest)
                    .put("build_id", "android-arm64-jni-v0.9")
                    .put("coordinate_convention", "plane_x_right_y_up_ccw_from_x")
                    .put("frame_pair", sample.result.getJSONObject("frame_pair"))
                    .put("cells", sample.result.getJSONArray("cells"))
                    .put("summary", sample.result.getJSONObject("summary"))
                blob("result.json", result.toString(2).toByteArray(StandardCharsets.UTF_8))
            }
            return file
        } catch (error: Exception) {
            file.delete()
            throw error
        }
    }

    private fun frameBytes(frame: Y8Frame): ByteArray =
        ByteArray(frame.width * frame.height).also { frame.bytes.duplicate().get(it) }

    private fun digest(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
            (it.toInt() and 0xff).toString(16).padStart(2, '0')
        }
}
