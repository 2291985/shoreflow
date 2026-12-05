package org.waterflow.ui

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.PointF
import android.graphics.RectF
import android.os.Bundle
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import android.app.AlertDialog
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import org.json.JSONArray
import org.json.JSONObject
import org.waterflow.archive.SessionWriter
import org.waterflow.capture.CameraXNativeAnalyzer
import org.waterflow.capture.LiveSettings
import org.waterflow.capture.NativeSample
import org.waterflow.engine.GoldenReplay
import org.waterflow.engine.Y8Frame
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.min

class NativeMeasureActivity : ComponentActivity() {
    private val analyzerExecutor = Executors.newSingleThreadExecutor()
    private val evidenceExecutor = Executors.newSingleThreadExecutor()
    private var provider: ProcessCameraProvider? = null
    @Volatile private var settings: LiveSettings? = null
    private var lastFrame: Y8Frame? = null
    private var lastSample: NativeSample? = null
    private var anchor: Y8Frame? = null
    private var worldPoints: List<Pair<Double, Double>> = emptyList()
    private val taps = mutableListOf<PointF>()
    private lateinit var display: NativePreview
    private lateinit var status: TextView
    private lateinit var export: Button

    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        if (it) startCamera() else status.text = "相机权限未授予"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        display = NativePreview()
        status = TextView(this).apply { setTextColor(Color.WHITE); text = "等待后置相机" }
        val measure = Button(this).apply { text = "标定水面和岸区"; setOnClickListener { beginCalibration() } }
        val golden = Button(this).apply { text = "原生自检"; setOnClickListener { showGolden() } }
        export = Button(this).apply { text = "导出复算包"; isEnabled = false; setOnClickListener { exportSample() } }
        val back = Button(this).apply { text = "返回 HUD"; setOnClickListener { finish() } }
        val buttons = LinearLayout(this).apply {
            addView(back); addView(measure); addView(golden); addView(export)
        }
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
            addView(this@NativeMeasureActivity.display, LinearLayout.LayoutParams(-1, 0, 1f))
            addView(status)
            addView(buttons)
        })
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) startCamera()
        else permission.launch(Manifest.permission.CAMERA)
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            if (isDestroyed) return@addListener
            try {
                val camera = future.get()
                val analysis = ImageAnalysis.Builder()
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .setTargetRotation(display.display.rotation)
                    .setTargetResolution(android.util.Size(640, 480))
                    .build()
                val analyzer = CameraXNativeAnalyzer({ settings }, { frame, sample ->
                    runOnUiThread { updatePreview(frame, sample) }
                }, { error ->
                    runOnUiThread {
                        if (!isDestroyed) {
                            lastSample = null
                            export.isEnabled = false
                            status.text = error
                        }
                    }
                })
                analysis.setAnalyzer(analyzerExecutor, analyzer)
                camera.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, analysis)
                provider = camera
            } catch (error: Exception) {
                status.text = "相机启动失败：${error.message}"
            } catch (error: LinkageError) {
                status.text = "原生库加载失败：${error.message}"
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun updatePreview(frame: Y8Frame, sample: NativeSample?) {
        if (isDestroyed) return
        lastFrame = frame
        if (anchor != null) return
        val live = sample?.takeIf { it.settings === settings }
        lastSample = live
        export.isEnabled = live != null
        display.show(frame, live)
        if (live == null) {
            status.text = if (settings == null) "固定相机后标定水面四点与独立干岸区域" else "等待分析帧对"
            return
        }
        val result = live.result
        val pairReason = result.getJSONObject("frame_pair").getInt("reason")
        val summary = result.getJSONObject("summary")
        val flags = result.getJSONObject("frame_pair").getJSONArray("flags")
        val calibrationReason = (0 until flags.length()).map { flags.getInt(it) }.firstOrNull { it in 100..103 }
        val reason = (if (pairReason == 0) calibrationReason else pairReason) ?: summary.getInt("reason")
        val measurement = if (reason == 0 && !summary.isNull("median_speed_m_s"))
            String.format(Locale.ROOT, "%.3f m/s · 有效格 %d", summary.getDouble("median_speed_m_s"),
                summary.getInt("metric_valid_cells"))
        else "撤下米制读数 · ${reasonText(reason)}"
        status.text = String.format(Locale.ROOT, "%s · C++ %.1f ms · 分析回调到结果 %.1f ms",
            measurement, result.getDouble("processing_ms"), live.analyzerLatencyMs)
    }

    private fun reasonText(reason: Int) = when (reason) {
        100 -> "标定退化"
        101 -> "标定越界"
        102 -> "标定未确认"
        103 -> "标定条件变化"
        200, 201, 202, 203 -> "帧时间异常 ($reason)"
        204 -> "干岸参照不可靠"
        205 -> "相机移动"
        400 -> "有效测点覆盖不足"
        else -> "原因码 $reason"
    }

    private fun beginCalibration() {
        if (lastFrame == null) return
        val input = EditText(this).apply {
            hint = "宽 长，或 x0 y0 x1 y1 x2 y2 x3 y3"
            setSingleLine(true)
        }
        AlertDialog.Builder(this).setTitle("输入标定点平面坐标（米）")
            .setMessage("矩形输入宽和长。自定义按原点、X、XY、Y 顺序输入四个坐标。确认参照共面后，依次点击画面水面点。")
            .setView(input).setNegativeButton("取消", null)
            .setPositiveButton("开始") { _, _ ->
                val values = input.text.toString().trim().split(Regex("[,\\s]+")).map { it.toDoubleOrNull() }
                if (values.any { it == null || !it.isFinite() }) {
                    status.text = "请输入有限数值"
                    return@setPositiveButton
                }
                val numbers = values.filterNotNull()
                worldPoints = when {
                    numbers.size == 2 && numbers.all { it > 0 } ->
                        listOf(0.0 to 0.0, numbers[0] to 0.0, numbers[0] to numbers[1], 0.0 to numbers[1])
                    numbers.size == 8 -> numbers.chunked(2).map { it[0] to it[1] }
                    else -> {
                        status.text = "需要两个正数边长或八个坐标分量"
                        return@setPositiveButton
                    }
                }
                val snapshot = lastFrame ?: return@setPositiveButton
                taps.clear()
                settings = null
                lastSample = null
                export.isEnabled = false
                anchor = snapshot
                display.show(snapshot, null)
                status.text = "选择水面 1/4（原点）"
            }.show()
    }

    private fun tapped(point: PointF) {
        val frame = anchor ?: return
        taps += point
        display.invalidate()
        status.text = when (taps.size) {
            1 -> "选择水面 2/4（X）"
            2 -> "选择水面 3/4（XY）"
            3 -> "选择水面 4/4（Y）"
            4 -> "选择独立干岸矩形第 1 个角"
            5 -> "选择干岸矩形对角，至少 34 × 34 分析像素"
            else -> {
                if (acceptCalibration(frame)) {
                    anchor = null
                    taps.clear()
                    "已标定，等待帧对"
                } else {
                    taps.removeAt(taps.lastIndex)
                    "干岸区域过小、与水面重叠或水面四点无效，可重新标定"
                }
            }
        }
    }

    private fun acceptCalibration(frame: Y8Frame): Boolean {
        val x0 = floor(minOf(taps[4].x, taps[5].x)).toInt().coerceAtLeast(0)
        val y0 = floor(minOf(taps[4].y, taps[5].y)).toInt().coerceAtLeast(0)
        val x1 = ceil(maxOf(taps[4].x, taps[5].x)).toInt().coerceAtMost(frame.width)
        val y1 = ceil(maxOf(taps[4].y, taps[5].y)).toInt().coerceAtMost(frame.height)
        if (x1 - x0 < 34 || y1 - y0 < 34) return false
        fun cross(a: PointF, b: PointF, x: Float, y: Float) = (b.x-a.x)*(y-a.y)-(b.y-a.y)*(x-a.x)
        val turns = (0..3).map { index ->
            val c = taps[(index + 2) % 4]
            cross(taps[index], taps[(index + 1) % 4], c.x, c.y)
        }
        if (!(turns.all { it > 0 } || turns.all { it < 0 })) return false
        val water = ByteArray(frame.width * frame.height)
        val dry = ByteArray(water.size)
        for (y in 0 until frame.height) for (x in 0 until frame.width) {
            val inside = (0..3).all { i ->
                cross(taps[i], taps[(i+1)%4], x.toFloat(), y.toFloat()) * turns[i] >= 0
            }
            val dryPixel = x in x0 until x1 && y in y0 until y1
            if (inside && dryPixel) return false
            if (inside) water[y*frame.width+x] = 1
            if (dryPixel) dry[y*frame.width+x] = 1
        }
        val controls = JSONArray()
        listOf("origin", "x", "xy", "y").forEachIndexed { index, id ->
            val point = taps[index]
            val (x, y) = worldPoints[index]
            controls.put(JSONObject().put("id", id)
                .put("image_px", JSONArray().put(point.x.toDouble()).put(point.y.toDouble()))
                .put("world_m", JSONArray().put(x).put(y)))
        }
        val transform = JSONObject().put("lens_id", "camerax_back")
            .put("crop_xywh", JSONArray(listOf(0, 0, frame.width, frame.height)))
            .put("rotation_deg", 0).put("mirror_x", false).put("preprocess_version", "raw_y8_v1")
        val calibration = JSONObject().put("id", "manual-${frame.id}").put("model", "planar_control_points")
            .put("water_plane_confirmed", true).put("check_distances", JSONArray())
            .put("control_points", controls).put("image_transform", transform)
        settings = LiveSettings(calibration, water, dry, frame)
        return true
    }

    private fun showGolden() {
        evidenceExecutor.execute {
            val result = GoldenReplay.run(this)
            runOnUiThread {
                if (!isDestroyed) AlertDialog.Builder(this).setTitle("原生黄金夹具自检")
                    .setMessage(result.toString(2)).setPositiveButton("关闭", null).show()
            }
        }
    }

    private fun exportSample() {
        val sample = lastSample ?: return
        evidenceExecutor.execute {
            val saved = runCatching { SessionWriter.write(this, sample) }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                saved.onSuccess {
                    val uri = FileProvider.getUriForFile(this, "$packageName.evidence", it)
                    val share = Intent(Intent.ACTION_SEND).apply {
                        type = "application/zip"
                        putExtra(Intent.EXTRA_STREAM, uri)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    startActivity(Intent.createChooser(share, "保存或分享复算包"))
                }.onFailure { status.text = "导出失败：${it.message}" }
            }
        }
    }

    override fun onDestroy() {
        provider?.unbindAll()
        analyzerExecutor.shutdown()
        evidenceExecutor.shutdown()
        super.onDestroy()
    }

    private inner class NativePreview : View(this@NativeMeasureActivity) {
        private var bitmap: Bitmap? = null
        private var pixels = IntArray(0)
        private var result: JSONObject? = null
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        private val bounds = RectF()
        private val imageToScreen = Matrix()
        private val screenToImage = Matrix()
        private var rotation = 0

        fun show(frame: Y8Frame, sample: NativeSample?) {
            val count = frame.width * frame.height
            if (pixels.size != count) pixels = IntArray(count)
            val source = frame.bytes.duplicate()
            repeat(count) { i ->
                val v = source.get().toInt() and 255
                pixels[i] = Color.rgb(v, v, v)
            }
            val image = bitmap?.takeIf { it.width == frame.width && it.height == frame.height }
                ?: Bitmap.createBitmap(frame.width, frame.height, Bitmap.Config.ARGB_8888).also { bitmap = it }
            image.setPixels(pixels, 0, frame.width, 0, 0, frame.width, frame.height)
            rotation = frame.previewRotation
            result = sample?.result
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            val image = bitmap ?: return
            val source = RectF(0f, 0f, image.width.toFloat(), image.height.toFloat())
            imageToScreen.setRotate(rotation.toFloat())
            imageToScreen.mapRect(bounds, source)
            val scale = min(width / bounds.width(), height / bounds.height())
            val left = (width - bounds.width() * scale) / 2
            val top = (height - bounds.height() * scale) / 2
            imageToScreen.postScale(scale, scale)
            imageToScreen.postTranslate(left - bounds.left * scale, top - bounds.top * scale)
            imageToScreen.mapRect(bounds, source)
            imageToScreen.invert(screenToImage)
            canvas.drawBitmap(image, imageToScreen, paint)
            val saved = canvas.save()
            canvas.concat(imageToScreen)
            paint.color = Color.CYAN
            taps.forEach { canvas.drawCircle(it.x, it.y, 5f / scale, paint) }
            result?.let { drawVectors(canvas, it, scale) }
            canvas.restoreToCount(saved)
        }

        private fun drawVectors(canvas: Canvas, current: JSONObject, scale: Float) {
            if (current.getJSONObject("frame_pair").getInt("reason") != 0 ||
                current.getJSONObject("summary").getInt("reason") != 0) return
            val cells = current.getJSONArray("cells")
            paint.strokeWidth = 2f / scale
            for (i in 0 until cells.length()) {
                val cell = cells.getJSONObject(i)
                if (!cell.getBoolean("metric_valid")) continue
                val p = cell.getJSONArray("position_px")
                val d = cell.getJSONArray("displacement_px")
                val x = p.getDouble(0).toFloat()
                val y = p.getDouble(1).toFloat()
                canvas.drawLine(x, y, x + d.getDouble(0).toFloat() * 3,
                    y + d.getDouble(1).toFloat() * 3, paint)
            }
        }

        override fun onTouchEvent(event: MotionEvent): Boolean {
            if (bitmap == null || anchor == null) return false
            if (event.action == MotionEvent.ACTION_UP && bounds.contains(event.x, event.y)) {
                val point = floatArrayOf(event.x, event.y)
                screenToImage.mapPoints(point)
                tapped(PointF(point[0], point[1]))
                performClick()
            }
            return true
        }

        override fun performClick(): Boolean = super.performClick()
    }
}
