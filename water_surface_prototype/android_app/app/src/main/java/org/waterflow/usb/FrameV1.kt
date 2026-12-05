package org.waterflow.usb

import java.nio.ByteBuffer
import java.nio.ByteOrder

internal object FrameV1 {
    const val HELLO = 1
    const val SYNC_REQ = 2
    const val SYNC_RESP = 3
    const val IMU_SAMPLE = 4
    const val RANGE_SAMPLE = 5
    const val CONTROL_EVENT = 6
    const val IMU_VALID = 1
    const val RANGE_VALID = 2
    const val GYRO_SAT = 4
    const val STEADY_READY = 16
    const val SHUTTER = 1
    const val U32_MASK = 0xffff_ffffL
    const val HEADER = 28
    const val MAX_PAYLOAD = 256
    private val lengths = intArrayOf(-1, 16, 4, 20, 28, 6, 6)

    fun payloadLength(type: Int) = lengths.getOrElse(type) { -1 }

    fun crcSelfTest() = crc16("123456789".toByteArray(Charsets.US_ASCII)) == 0x29b1

    fun crc16(bytes: ByteArray): Int = crc16(0, bytes.size) { bytes[it].toInt() and 255 }

    fun crc16(offset: Int, length: Int, byteAt: (Int) -> Int): Int {
        var crc = 0xffff
        for (index in offset until offset + length) {
            crc = crc xor (byteAt(index) shl 8)
            repeat(8) {
                crc = ((crc shl 1) xor (if (crc and 0x8000 != 0) 0x1021 else 0)) and 0xffff
            }
        }
        return crc
    }

    fun syncRequest(txId: Long, tickUs: Long): ByteArray {
        val bytes = ByteBuffer.allocate(HEADER + payloadLength(SYNC_REQ) + 2).order(ByteOrder.LITTLE_ENDIAN)
        bytes.putShort(0x55aa).put(1).put(SYNC_REQ.toByte()).putShort(4)
        bytes.putInt(0).putInt(0).putInt(txId.toInt()).putLong(tickUs).putShort(0)
        bytes.putInt(txId.toInt())
        bytes.putShort(crc16(2, bytes.position() - 2) { bytes.get(it).toInt() and 255 }.toShort())
        return bytes.array()
    }
}

internal data class WireFrame(
    val type: Int,
    val deviceId: Long,
    val bootId: Long,
    val seq: Long,
    // Retains the unsigned wire bits. Physical MCU tick use requires a nonnegative value.
    val tickUs: Long,
    val flags: Int,
    val payload: ByteArray,
) {
    fun fields(): ByteBuffer = ByteBuffer.wrap(payload).order(ByteOrder.LITTLE_ENDIAN)
    fun has(flag: Int) = flags and flag != 0
}

internal class FrameParser {
    private val ring = ByteArray(FrameV1.HEADER + FrameV1.MAX_PAYLOAD + 2)
    private var head = 0
    private var size = 0
    var crcErrors = 0L
        private set
    var headerErrors = 0L
        private set
    var discardedBytes = 0L
        private set

    fun feed(bytes: ByteArray, count: Int = bytes.size, onFrame: (WireFrame) -> Unit) {
        require(count in 0..bytes.size)
        for (index in 0 until count) {
            ring[(head + size) % ring.size] = bytes[index]
            size++
            drain(onFrame)
        }
    }

    private fun at(offset: Int) = ring[(head + offset) % ring.size].toInt() and 255

    private fun drop(count: Int) {
        size -= count
        head = (head + count) % ring.size
    }

    private fun discard() {
        discardedBytes++
        drop(1)
    }

    private fun unsigned(offset: Int, width: Int): Long {
        var value = 0L
        for (i in 0 until width) value = value or (at(offset + i).toLong() shl (8 * i))
        return value
    }

    private fun drain(onFrame: (WireFrame) -> Unit) {
        while (size > 0) {
            if (at(0) != 0xaa || (size >= 2 && at(1) != 0x55)) {
                discard()
                continue
            }
            if (size < 6) return
            val type = at(3)
            val length = unsigned(4, 2).toInt()
            if (at(2) != 1 || length > FrameV1.MAX_PAYLOAD || length != FrameV1.payloadLength(type)) {
                headerErrors++
                discard()
                continue
            }
            val end = FrameV1.HEADER + length
            if (size < end + 2) return
            if (FrameV1.crc16(2, end - 2, ::at) != unsigned(end, 2).toInt()) {
                crcErrors++
                discard()
                continue
            }
            val frame = WireFrame(
                type, unsigned(6, 4), unsigned(10, 4), unsigned(14, 4), unsigned(18, 8),
                unsigned(26, 2).toInt(), ByteArray(length) { at(FrameV1.HEADER + it).toByte() },
            )
            drop(end + 2)
            onFrame(frame)
        }
    }
}

internal data class FrameOrigin(val deviceId: Long, val bootId: Long)
internal data class SequenceGap(val first: Long, val last: Long, val count: Long)

internal class FrameSequence {
    enum class Result { FIRST, NEXT, GAP, DUPLICATE, LATE, NEW_EPOCH }

    private var origin: FrameOrigin? = null
    private val retired = ArrayDeque<FrameOrigin>()
    private val recent = LinkedHashSet<Long>()
    private var last = 0L
    var missing = 0L
        private set
    var duplicates = 0L
        private set
    var late = 0L
        private set
    var lastGap: SequenceGap? = null
        private set

    fun accept(frame: WireFrame): Result {
        val incoming = FrameOrigin(frame.deviceId, frame.bootId)
        val previous = origin
        if (previous != incoming) {
            if (incoming in retired) {
                late++
                return Result.LATE
            }
            if (previous != null) {
                if (retired.size == 8) retired.removeFirst()
                retired.addLast(previous)
            }
            origin = incoming
            last = frame.seq
            recent.clear()
            recent.add(last)
            missing = 0L
            duplicates = 0L
            late = 0L
            lastGap = null
            return if (previous == null) Result.FIRST else Result.NEW_EPOCH
        }
        val delta = (frame.seq - last) and FrameV1.U32_MASK
        if (frame.seq in recent) {
            duplicates++
            return Result.DUPLICATE
        }
        if (delta >= 0x8000_0000L) {
            late++
            return Result.LATE
        }
        val previousSeq = last
        last = frame.seq
        if (recent.size == 128) recent.remove(recent.first())
        recent.add(last)
        if (delta == 1L) return Result.NEXT
        missing += delta - 1
        lastGap = SequenceGap((previousSeq + 1) and FrameV1.U32_MASK, (last - 1) and FrameV1.U32_MASK, delta - 1)
        return Result.GAP
    }
}
