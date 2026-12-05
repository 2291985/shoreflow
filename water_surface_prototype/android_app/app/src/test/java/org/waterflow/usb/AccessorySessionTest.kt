package org.waterflow.usb

import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.*
import org.junit.Test

class AccessorySessionTest {
    private val second = UsbClock.SECOND_NS
    private val imuFlags = FrameV1.IMU_VALID or FrameV1.STEADY_READY

    @Test fun deliversBothShutterSourcesOnceAndCarriesEventTimeRange() {
        val session = fittedSession()
        val rangeAt = 5 * second + 60_000_000
        session.send(testFrame(5, 6, rangeAt / 1000, flags = FrameV1.RANGE_VALID, payload = range(3420)), rangeAt)
        val eventAt = rangeAt + 20_000_000
        session.send(testFrame(6, 7, eventAt / 1000, flags = imuFlags, payload = shutter(0)), eventAt)
        val remote = testFrame(6, 8, eventAt / 1000 + 1, flags = imuFlags, payload = shutter(1))
        session.send(remote, eventAt + 1000)
        session.send(remote, eventAt + 2000)
        session.send(testFrame(6, 9, eventAt / 1000 + 3, flags = imuFlags, payload = shutter(1, code = 2)), eventAt + 3000)
        val snapshot = session.snapshot(eventAt + 5000)
        assertEquals(listOf(0, 1), snapshot.shutters.map { it.source })
        assertEquals(1L, snapshot.duplicates)
        snapshot.shutters.forEach {
            assertEquals(3690, it.pitchCdeg)
            assertEquals(3420, it.range?.distanceMm)
            assertTrue(it.steady)
            assertTrue(it.fit?.accepts(it.stamp.receivedNs, 33_333_333L) == true)
            assertEquals(it.stamp.tickUs * 1000, it.fit?.hostNs(it.stamp.tickUs))
        }
        assertTrue(session.snapshot(eventAt + 6000).shutters.isEmpty())
    }

    @Test fun freshValidSensorsAndMotionAreBoundToOneEpoch() {
        val session = fittedSession()
        val now = 5 * second + 100_000_000L
        val payload = ByteBuffer.allocate(28).order(ByteOrder.LITTLE_ENDIAN)
            .putShort(24, 3690).putShort(26, -25).array()
        session.send(testFrame(4, 6, now / 1000, flags = FrameV1.IMU_VALID, payload = payload), now)
        session.send(testFrame(4, 7, now / 1000 + 10_000, flags = imuFlags, payload = payload), now + 10_000_000)
        session.send(testFrame(5, 8, now / 1000 + 20_000, flags = FrameV1.RANGE_VALID, payload = range(3400)), now + 20_000_000)
        val recent = session.snapshot(now + 25_000_000)
        assertEquals(3690, recent.imu?.pitchCdeg)
        assertEquals(-25, recent.imu?.rollCdeg)
        assertTrue(recent.imu?.steady == true)
        assertFalse(checkNotNull(recent.lastShake).steady)
        assertEquals(6L, recent.lastShake.stamp.sequence)
        assertNotNull(recent.lastShakeFit)
        assertEquals(3400, recent.range?.distanceMm)
        assertNull(session.snapshot(now + 270_000_000).imu)
        assertNull(session.snapshot(now + 530_000_000).range)

        val rebootAt = now + 550_000_000
        session.send(testFrame(5, 0, 1000, boot = 2, flags = FrameV1.RANGE_VALID, payload = range(0xffff)), rebootAt)
        session.send(testFrame(4, 9, now / 1000 + 560_000, flags = imuFlags, payload = payload), rebootAt + 1)
        val after = session.snapshot(rebootAt + 2)
        assertEquals(2L, after.origin?.bootId)
        assertEquals(1L, after.late)
        assertNull(after.imu)
        assertNull(after.range)
        assertNull(after.fit)
        assertNull(after.lastShake)

        val unplugged = AccessorySession("reconnected").snapshot(rebootAt)
        assertNull(unplugged.origin)
        assertNull(unplugged.fit)
        assertTrue(unplugged.shutters.isEmpty())
        assertEquals("reconnected", unplugged.connectionEpoch)
    }

    @Test fun invalidSensorFlagsExpireDataAndOldShutterCannotReplay() {
        val session = AccessorySession("test")
        session.send(testFrame(5, 1, 100, flags = FrameV1.RANGE_VALID, payload = range(3000)), 100_000)
        session.send(testFrame(5, 2, 200, payload = range(3000)), 200_000)
        session.send(testFrame(4, 3, 300, flags = imuFlags or FrameV1.GYRO_SAT), 300_000)
        val snapshot = session.snapshot(400_000)
        assertNull(snapshot.range)
        assertFalse(checkNotNull(snapshot.imu).steady)
        session.send(testFrame(4, 4, 500), 500_000)
        session.send(testFrame(6, 5, 600, payload = shutter(1)), 600_000)
        val stale = session.snapshot(600_000 + AccessorySession.SHUTTER_AGE_NS + 1)
        assertNull(stale.imu)
        assertTrue(stale.shutters.isEmpty())
    }

    @Test fun repeatedCorruptReadsWithdrawClockUntilNewFit() {
        val session = fittedSession()
        val bad = wireVectors[4].clone().apply { this[lastIndex] = 0 }
        repeat(3) { session.send(bad, 5 * second + 10_000_000 + it * 1_000_000) }
        val snapshot = session.snapshot(5 * second + 50_000_000)
        assertNull(snapshot.fit)
        assertEquals("frame_errors", snapshot.syncReason)
        assertEquals(3L, snapshot.crcErrors)
    }

    private fun fittedSession() = AccessorySession("test").apply {
        for (k in 1L..5) {
            request(k * second)
            val m2 = k * 1_000_000 + 500
            val m3 = m2 + 100
            val body = ByteBuffer.allocate(20).order(ByteOrder.LITTLE_ENDIAN)
                .putInt(k.toInt()).putLong(m2).putLong(m3).array()
            send(testFrame(3, k, m3, payload = body), k * second + 1_100_000)
        }
        assertNotNull(snapshot(5 * second + 2_000_000).fit)
    }

    private fun range(mm: Int) = ByteBuffer.allocate(6).order(ByteOrder.LITTLE_ENDIAN)
        .putShort(mm.toShort()).putShort(1850).putShort(2450).array()

    private fun shutter(source: Int, code: Int = 1) = ByteBuffer.allocate(6).order(ByteOrder.LITTLE_ENDIAN)
        .put(code.toByte()).put(source.toByte()).put(1).put(0).putShort(3690).array()

    private fun AccessorySession.send(bytes: ByteArray, whenNs: Long) = feed(bytes, bytes.size, whenNs)
}
