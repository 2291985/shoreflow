package org.waterflow.usb

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.roundToLong
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

class UsbClockTest {
    private val second = UsbClock.SECOND_NS
    private val frame33Ms = 33_333_333L

    @Test fun lowDelayFitTracksBothDriftDirectionsAgainstIndependentEvents() {
        for (ppm in listOf(-100.0, 85.0, 100.0)) {
            val clock = UsbClock()
            val random = Random(20261203)
            val a = 1 + ppm / 1_000_000
            val b = 5_400_000_000_000.0
            for (k in 1L..36) {
                val mid = k * 1_000_000
                val hMid = (a * mid * 1000 + b).roundToLong()
                val asymmetry = random.nextLong(-180_000, 180_001)
                val halfRtt = random.nextLong(300_000, 1_100_001)
                clock.begin(k, hMid + asymmetry - halfRtt - 50_000)
                assertTrue(clock.receive(k, mid - 50, mid + 50, hMid + asymmetry + halfRtt + 50_000))
                if (k < 4) assertNull(clock.fit)
            }
            val model = checkNotNull(clock.fit)
            assertEquals(24, model.sampleCount)
            assertEquals(12, model.selectedCount)
            assertEquals(ppm, (model.a - 1) * 1_000_000, 15.0)
            assertTrue(model.accepts(model.validUntilNs - 1, frame33Ms))
            val errors = (0..20).map {
                val eventUs = 25_200_000L + it * 600_000
                abs(model.hostNs(eventUs) - (a * eventUs * 1000 + b).roundToLong())
            }.sorted()
            val p95 = errors[ceil(.95 * errors.size).toInt() - 1]
            println("drift_ppm=$ppm independent_event_p95_ns=$p95 fit_residual_p95_ns=${model.p95ResidualNs}")
            assertTrue("independent event P95 = $p95 ns", p95 < 350_000)
        }
    }

    @Test fun finiteFitNeedsFrameCadenceAndResidualAndRttBelowQuarterFrame() {
        val clock = fittedClock()
        val good = checkNotNull(clock.fit)
        val now = good.validUntilNs - 2 * second
        assertTrue(good.accepts(now, frame33Ms))
        assertFalse(good.accepts(now, 0))
        assertFalse(good.copy(p95ResidualNs = 8_400_000.0).accepts(now, frame33Ms))
        assertFalse(good.copy(p95NetRttNs = 8_400_000.0).accepts(now, frame33Ms))
        assertFalse(good.copy(p95ResidualNs = 7_700_000.0, latestNetRttNs = 2_000_000.0).accepts(now, frame33Ms))
        val next = 6 * second
        clock.begin(6, next)
        assertTrue(clock.receive(6, 6_004_950, 6_005_050, next + 10_000_000L))
        val highDelay = checkNotNull(clock.fit)
        assertFalse(highDelay.accepts(next + 10_000_000, frame33Ms))
        assertTrue(highDelay.accepts(next + 10_000_000, 50_000_000))
    }

    @Test fun responseMustMatchTransactionAndMonotonicPlausibleTimestamps() {
        val clock = UsbClock()
        clock.begin(1, second)
        assertFalse(clock.receive(2, 1_000_000, 1_000_010, second + 100_000))
        assertFalse(clock.receive(1, 1_000_000, 999_999, second + 100_000))
        assertFalse(clock.receive(1, -1, 0, second + 100_000))
        assertFalse(clock.receive(1, 1_000_000, 1_005_000, second + 100_000))
        assertFalse(clock.receive(1, 1_000_000, 1_000_010, second - 1))
        assertTrue(clock.receive(1, 1_000_000, 1_000_010, second + 100_000))
        assertFalse(clock.receive(1, 1_000_000, 1_000_010, second + 150_000))
        clock.begin(2, 2 * second)
        assertFalse(clock.receive(2, 1_000_000, 1_000_010, 2 * second + 100_000))
        assertFalse(clock.receive(2, 2_000_000, 2_000_010, 2 * second + UsbClock.REQUEST_TIMEOUT_NS))
    }

    @Test fun expiryAndThreeMissesDiscardTheOldModelAndRequireRefit() {
        val clock = fittedClock()
        val good = checkNotNull(clock.fit)
        assertFalse(good.accepts(good.validUntilNs, frame33Ms))
        clock.advance(good.validUntilNs)
        assertNull(clock.fit)
        assertEquals("sync_timeout", clock.reason)
        for (k in 10L..12) {
            clock.begin(k, k * second)
            clock.advance(k * second + UsbClock.REQUEST_TIMEOUT_NS)
        }
        assertEquals("sync_timeout", clock.reason)
        clock.begin(13, 13 * second)
        assertTrue(clock.receive(13, 13_000_050, 13_000_150, 13 * second + 200_000))
        assertNull(clock.fit)
    }

    private fun fittedClock() = UsbClock().apply {
        for (k in 1L..5) {
            begin(k, k * second)
            assertTrue(receive(k, k * 1_000_000 + 500, k * 1_000_000 + 600, k * second + 1_100_000))
        }
    }
}
