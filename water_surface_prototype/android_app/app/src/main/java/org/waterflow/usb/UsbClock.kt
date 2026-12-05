package org.waterflow.usb

import kotlin.math.abs
import kotlin.math.ceil

internal data class ClockExchange(val h1Ns: Long, val m2Us: Long, val m3Us: Long, val h4Ns: Long) {
    val hostMidNs get() = h1Ns + (h4Ns - h1Ns) / 2.0
    val mcuMidNs get() = (m2Us + (m3Us - m2Us) / 2.0) * 1000.0
    fun netRttNs(a: Double) = (h4Ns - h1Ns) - a * (m3Us - m2Us) * 1000.0
}

internal data class ClockFit(
    val a: Double,
    val anchorMcuNs: Double,
    val anchorHostNs: Double,
    val p95ResidualNs: Double,
    val p95NetRttNs: Double,
    val latestNetRttNs: Double,
    val sampleCount: Int,
    val selectedCount: Int,
    val validUntilNs: Long,
    val latestExchange: ClockExchange,
) {
    val offsetNs get() = anchorHostNs - a * anchorMcuNs
    val uncertaintyNs get() = p95ResidualNs + maxOf(p95NetRttNs, latestNetRttNs) / 2.0

    fun accepts(nowNs: Long, frameIntervalNs: Long): Boolean {
        val limit = frameIntervalNs / 4.0
        return nowNs < validUntilNs && latestNetRttNs < limit && p95NetRttNs < limit &&
            p95ResidualNs < limit && uncertaintyNs < limit
    }

    fun hostNs(tickUs: Long): Long = (anchorHostNs + a * (tickUs * 1000.0 - anchorMcuNs)).toLong()
}

internal class UsbClock {
    companion object {
        const val SECOND_NS = 1_000_000_000L
        const val REQUEST_TIMEOUT_NS = 750_000_000L
        private const val MAX_AGE_NS = 3 * SECOND_NS
        private const val MIN_SAMPLES = 4
        private const val WINDOW_SIZE = 24
    }

    private data class Pending(val txId: Long, val h1: Long)
    private val observations = ArrayDeque<ClockExchange>()
    private var pending: Pending? = null
    private var misses = 0
    var reason = "collecting"
        private set
    var fit: ClockFit? = null
        private set

    fun reset() {
        pending = null
        observations.clear()
        misses = 0
        fit = null
        reason = "collecting"
    }

    fun begin(txId: Long, h1: Long) {
        advance(h1)
        pending = Pending(txId, h1)
    }

    fun advance(nowNs: Long) {
        val request = pending
        if (request != null && nowNs - request.h1 >= REQUEST_TIMEOUT_NS) {
            pending = null
            misses++
        }
        val latest = observations.lastOrNull()
        if (misses >= 3 || (latest != null && nowNs - latest.h4Ns >= MAX_AGE_NS)) {
            reset()
            reason = "sync_timeout"
        }
    }

    fun receive(txId: Long, m2: Long, m3: Long, h4: Long): Boolean {
        advance(h4)
        val request = pending ?: return false
        if (request.txId != txId || h4 < request.h1 || m2 < 0 || m3 < m2) return false
        val point = ClockExchange(request.h1, m2, m3, h4)
        if (observations.lastOrNull()?.let { m2 <= it.m2Us } == true || point.netRttNs(1.0) < -1_000.0) return false
        pending = null
        misses = 0
        if (observations.size == WINDOW_SIZE) observations.removeFirst()
        observations.addLast(point)
        fit = estimate()
        reason = if (fit == null) "collecting" else "fit_available"
        return true
    }

    private fun estimate(): ClockFit? {
        val ranked = observations.sortedBy { it.netRttNs(1.0) }
        if (ranked.size < MIN_SAMPLES) return null
        val selected = ranked.take(maxOf(MIN_SAMPLES, (ranked.size + 1) / 2))
        val m = selected.map { it.mcuMidNs }
        if (m.max() - m.min() < 2.5 * SECOND_NS) return null
        val h = selected.map { it.hostMidNs }
        val mMean = m.average()
        val hMean = h.average()
        val variance = m.sumOf { (it - mMean) * (it - mMean) }
        val a = m.indices.sumOf { (m[it] - mMean) * (h[it] - hMean) } / variance
        if (!a.isFinite() || a !in 0.995..1.005) return null
        val residual = m.indices.map { abs((h[it] - hMean) - a * (m[it] - mMean)) }
        val latest = observations.last()
        return ClockFit(
            a, mMean, hMean, p95(residual), p95(observations.map { maxOf(0.0, it.netRttNs(a)) }),
            maxOf(0.0, latest.netRttNs(a)), observations.size, selected.size, latest.h4Ns + MAX_AGE_NS, latest,
        )
    }

    private fun p95(values: List<Double>) = values.sorted()[ceil(values.size * .95).toInt() - 1]
}
