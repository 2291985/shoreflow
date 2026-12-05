package org.waterflow.usb

internal data class SensorStamp(val tickUs: Long, val sequence: Long, val receivedNs: Long, val flags: Int)
internal data class ImuReading(val stamp: SensorStamp, val pitchCdeg: Int, val rollCdeg: Int) {
    val steady get() = stamp.flags and FrameV1.STEADY_READY != 0 && stamp.flags and FrameV1.GYRO_SAT == 0
}
internal data class RangeReading(val stamp: SensorStamp, val distanceMm: Int, val strength: Int, val tempCdeg: Int)
internal data class AccessoryHello(val version: Long, val caps: Long, val axes: List<Int>, val baseline01mm: Int)

internal data class ShutterEvent(
    val stamp: SensorStamp,
    val source: Int,
    val steady: Boolean,
    val pitchCdeg: Int?,
    val fit: ClockFit?,
    val range: RangeReading?,
)

internal data class AccessorySnapshot(
    val connectionEpoch: String,
    val origin: FrameOrigin?,
    val hello: AccessoryHello?,
    val syncReason: String,
    val fit: ClockFit?,
    val imu: ImuReading?,
    val range: RangeReading?,
    val lastShake: ImuReading?,
    val lastShakeFit: ClockFit?,
    val shutters: List<ShutterEvent>,
    val missing: Long,
    val duplicates: Long,
    val late: Long,
    val lastGap: SequenceGap?,
    val crcErrors: Long,
    val headerErrors: Long,
    val discardedBytes: Long,
)

internal class AccessorySession(private val epoch: String) {
    companion object {
        const val IMU_AGE_NS = 250_000_000L
        const val RANGE_AGE_NS = 500_000_000L
        const val SHUTTER_AGE_NS = 750_000_000L
    }

    private val parser = FrameParser()
    private val sequence = FrameSequence()
    private val clock = UsbClock()
    private var origin: FrameOrigin? = null
    private var hello: AccessoryHello? = null
    private var imu: ImuReading? = null
    private var range: RangeReading? = null
    private var lastShake: ImuReading? = null
    private var lastShakeFit: ClockFit? = null
    private val shutters = ArrayDeque<ShutterEvent>()
    private var corruptReads = 0
    private var recoverClock = false
    private var txId = 0L

    @Synchronized
    fun request(nowNs: Long): ByteArray {
        txId = (txId + 1) and FrameV1.U32_MASK
        clock.begin(txId, nowNs)
        return FrameV1.syncRequest(txId, nowNs / 1000)
    }

    @Synchronized
    fun feed(bytes: ByteArray, count: Int, receivedNs: Long) {
        val errors = parser.crcErrors + parser.headerErrors
        var accepted = false
        clock.advance(receivedNs)
        parser.feed(bytes, count) { frame ->
            if (frame.tickUs >= 0 && frame.type != FrameV1.SYNC_REQ) {
                accepted = accept(frame, receivedNs) || accepted
            }
        }
        if (accepted) corruptReads = 0
        else if (parser.crcErrors + parser.headerErrors > errors && ++corruptReads >= 3) {
            clock.reset()
            recoverClock = true
            lastShake = null
            lastShakeFit = null
        }
    }

    @Synchronized
    fun snapshot(nowNs: Long): AccessorySnapshot {
        clock.advance(nowNs)
        val events = shutters.filter { nowNs - it.stamp.receivedNs in 0..SHUTTER_AGE_NS }
        while (shutters.firstOrNull()?.let { it.stamp.receivedNs <= nowNs } == true) shutters.removeFirst()
        return AccessorySnapshot(
            epoch, origin, hello, if (recoverClock) "frame_errors" else clock.reason, clock.fit,
            imu?.takeIf { nowNs - it.stamp.receivedNs in 0..IMU_AGE_NS },
            range?.takeIf { nowNs - it.stamp.receivedNs in 0..RANGE_AGE_NS },
            lastShake, lastShakeFit, events, sequence.missing, sequence.duplicates, sequence.late, sequence.lastGap,
            parser.crcErrors, parser.headerErrors, parser.discardedBytes,
        )
    }

    private fun accept(frame: WireFrame, receivedNs: Long): Boolean {
        val order = sequence.accept(frame)
        if (order == FrameSequence.Result.DUPLICATE || order == FrameSequence.Result.LATE) return false
        if (order == FrameSequence.Result.NEW_EPOCH) {
            clock.reset()
            hello = null
            imu = null
            range = null
            lastShake = null
            lastShakeFit = null
            shutters.clear()
            recoverClock = false
        }
        origin = FrameOrigin(frame.deviceId, frame.bootId)
        val data = frame.fields()
        val stamp = SensorStamp(frame.tickUs, frame.seq, receivedNs, frame.flags)
        when (frame.type) {
            FrameV1.HELLO -> {
                val version = data.int.toLong() and FrameV1.U32_MASK
                val caps = data.int.toLong() and FrameV1.U32_MASK
                val axes = List(3) { data.get().toInt() and 255 }
                data.get()
                hello = AccessoryHello(version, caps, axes, data.short.toInt() and 0xffff)
            }
            FrameV1.SYNC_RESP -> {
                val id = data.int.toLong() and FrameV1.U32_MASK
                val m2 = data.long
                val m3 = data.long
                if (m3 == frame.tickUs && clock.receive(id, m2, m3, receivedNs) && clock.fit != null) {
                    recoverClock = false
                }
            }
            FrameV1.IMU_SAMPLE -> {
                imu = if (frame.has(FrameV1.IMU_VALID)) {
                    ImuReading(stamp, data.getShort(24).toInt(), data.getShort(26).toInt())
                } else null
                val reading = imu
                if (reading != null && !reading.steady && clock.fit != null) {
                    lastShake = reading
                    lastShakeFit = clock.fit
                }
            }
            FrameV1.RANGE_SAMPLE -> {
                val distance = data.short.toInt() and 0xffff
                range = if (frame.has(FrameV1.RANGE_VALID) && distance in 1..0xfffe) {
                    RangeReading(stamp, distance, data.short.toInt() and 0xffff, data.short.toInt())
                } else null
            }
            FrameV1.CONTROL_EVENT -> {
                val code = data.get().toInt() and 255
                val source = data.get().toInt() and 255
                val steady = data.get().toInt() == 1 && frame.has(FrameV1.STEADY_READY) && !frame.has(FrameV1.GYRO_SAT)
                if (code == FrameV1.SHUTTER && source in 0..1) {
                    if (shutters.size == 8) shutters.removeFirst()
                    shutters.addLast(ShutterEvent(
                        stamp, source, steady, data.getShort(4).toInt().takeIf { frame.has(FrameV1.IMU_VALID) },
                        clock.fit, range?.takeIf { receivedNs - it.stamp.receivedNs in 0..RANGE_AGE_NS },
                    ))
                }
            }
        }
        return true
    }
}
