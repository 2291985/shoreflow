package org.waterflow.engine

import android.content.Context
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.max

object GoldenReplay {
    fun run(context: Context): JSONObject = try {
        val engine = FlowEngine()
        val cases = listOf("right", "known_velocity_vfr").map { runCase(context, engine, it) }
        JSONObject().put("ok", cases.all { it.getBoolean("ok") })
            .put("abi", Build.SUPPORTED_ABIS.firstOrNull())
            .put("cases", JSONArray(cases))
    } catch (error: Exception) {
        JSONObject().put("ok", false).put("error", error.message)
    } catch (error: LinkageError) {
        JSONObject().put("ok", false).put("error", error.message)
    }

    private fun runCase(context: Context, engine: FlowEngine, name: String): JSONObject {
        fun data(file: String) = context.assets.open("golden/$name/$file").use { it.readBytes() }
        val session = JSONObject(data("session.json").decodeToString())
        val reference = JSONArray(data("expected.json").decodeToString())
        val geometry = session.getJSONObject("geometry")
        val width = geometry.getInt("width")
        val height = geometry.getInt("height")
        fun image(blob: JSONObject) = FlowEngine.direct(data(blob.getString("file")))
        val roi = session.getJSONObject("roi")
        val water = image(roi.getJSONObject("water_mask_y8"))
        val dry = image(roi.getJSONObject("static_mask_y8"))
        val entries = session.getJSONArray("frames")
        val frames = (0 until entries.length()).map {
            val entry = entries.getJSONObject(it)
            Y8Frame(image(entry.getJSONObject("y8")), entry.getInt("id"), entry.getLong("timestamp_ns"), width, height)
        }
        check(reference.length() == frames.size - 1)
        val pairTiming = JSONArray()
        var maxDx = 0.0
        var maxNcc = 0.0
        var maxSpeed = 0.0
        var total = 0.0
        var checkedCells = 0
        for (index in 1 until frames.size) {
            val actual = engine.pair(frames[index - 1], frames[index],
                session.getJSONObject("timing").getString("domain_id"), water, dry,
                session.getJSONObject("algorithm"), session.getJSONObject("calibration"))
            val want = reference.getJSONObject(index - 1)
            val timing = actual.getJSONObject("frame_pair")
            val referenceTiming = want.getJSONObject("frame_pair")
            for (key in listOf("from_id", "to_id", "dt_ns")) check(timing.getLong(key) == referenceTiming.getLong(key))
            check(timing.getInt("reason") == 0 && referenceTiming.getString("reason") == "OK")
            pairTiming.put(timing.getLong("dt_ns"))
            total += actual.getDouble("processing_ms")
            val left = actual.getJSONArray("cells")
            val right = want.getJSONArray("cells")
            check(left.length() == right.length())
            for (cell in 0 until left.length()) {
                val a = left.getJSONObject(cell)
                val b = right.getJSONObject(cell)
                listOf("row", "column", "eligible", "pixel_valid", "metric_valid").forEach { check(a.get(it) == b.get(it)) }
                maxDx = max(maxDx, delta(a, b, "displacement_px"))
                maxSpeed = max(maxSpeed, delta(a, b, "velocity_m_s"))
                maxNcc = max(maxNcc, delta(a.getJSONObject("diagnostics"), b.getJSONObject("diagnostics"), "ncc"))
                checkedCells++
            }
        }
        return JSONObject().put("name", name)
            .put("ok", checkedCells > 0 && maxDx <= 0.001 && maxNcc <= 0.00001 && maxSpeed <= 0.0001)
            .put("pair_dt_ns", pairTiming).put("cells", checkedCells)
            .put("max_dx_err", maxDx).put("max_ncc_err", maxNcc).put("max_speed_err", maxSpeed)
            .put("native_core_total_ms", total)
    }

    private fun delta(a: JSONObject, b: JSONObject, key: String): Double {
        check(a.isNull(key) == b.isNull(key))
        if (a.isNull(key)) return 0.0
        val left = a.optJSONArray(key)
        if (left == null) return abs(a.getDouble(key) - b.getDouble(key))
        val right = b.getJSONArray(key)
        check(left.length() == right.length())
        return (0 until left.length()).maxOf { abs(left.getDouble(it) - right.getDouble(it)) }
    }
}
