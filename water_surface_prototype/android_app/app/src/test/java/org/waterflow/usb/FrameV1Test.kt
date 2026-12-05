package org.waterflow.usb

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

internal fun wireHex(hex: String) = hex.chunked(2).map { it.toInt(16).toByte() }.toByteArray()

// Independent complete vectors from verify_frame_v1.py's struct/CRC implementation.
internal val wireVectors = listOf(
    "aa5501011000785634120100000000000000e8030000000000001300000102000700000000010200f40100005bc0",
    "aa550102040000000000000000002a000000d00700000000000000002a000000cf9b",
    "aa5501031400785634120100000002000000b80b00000000000013002a000000540b000000000000b80b000000000000633c",
    "aa5501041c00785634120100000003000000102700000000000011006400000038ffffff3200000000000000b0e50000a43201006a0e1400b017",
    "aa550105060078563412010000000400000050c300000000000013005c0d3a079209f0f9",
    "aa550106060078563412010000000500000060ea0000000000001100010101006a0e1958",
).map(::wireHex)

internal fun testFrame(
    type: Int,
    seq: Long,
    tick: Long,
    boot: Int = 1,
    flags: Int = 0,
    payload: ByteArray = ByteArray(FrameV1.payloadLength(type)),
): ByteArray {
    val buf = ByteBuffer.allocate(FrameV1.HEADER + payload.size + 2).order(ByteOrder.LITTLE_ENDIAN)
    buf.putShort(0x55aa).put(1).put(type.toByte()).putShort(payload.size.toShort())
        .putInt(0x12345678).putInt(boot).putInt(seq.toInt()).putLong(tick).putShort(flags.toShort()).put(payload)
    val crc = FrameV1.crc16(buf.array().copyOfRange(2, buf.position()))
    return buf.putShort(crc.toShort()).array()
}

class FrameV1Test {
    @Test fun standardCcittFalseVectorAndIndependentSyncRequest() {
        assertTrue(FrameV1.crcSelfTest())
        assertEquals(0x29b1, FrameV1.crc16("123456789".toByteArray(Charsets.US_ASCII)))
        assertEquals(0xffff, FrameV1.crc16(byteArrayOf()))
        assertArrayEquals(wireVectors[1], FrameV1.syncRequest(42, 2000))
    }

    @Test fun allSixTypesDecodeAtEverySplitBoundary() {
        for (vector in wireVectors) {
            for (split in 0..vector.size) {
                val parser = FrameParser()
                val received = mutableListOf<WireFrame>()
                parser.feed(vector.copyOfRange(0, split), onFrame = received::add)
                assertEquals(if (split == vector.size) 1 else 0, received.size)
                parser.feed(vector.copyOfRange(split, vector.size), onFrame = received::add)
                assertEquals(1, received.size)
                assertArrayEquals(vector.copyOfRange(28, vector.size - 2), received.single().payload)
            }
        }
        val parsed = mutableListOf<WireFrame>()
        FrameParser().feed(wireVectors.reduce(ByteArray::plus), onFrame = parsed::add)
        assertEquals(listOf(1, 2, 3, 4, 5, 6), parsed.map { it.type })
        assertEquals(0x12345678L, parsed[0].deviceId)
        assertEquals(1L, parsed[0].bootId)
        assertEquals(4L, parsed[4].seq)
        assertEquals(50000L, parsed[4].tickUs)
        assertTrue(parsed[4].has(FrameV1.RANGE_VALID))
        assertEquals(-200, parsed[3].fields().getInt(4))
        assertEquals(3690, parsed[3].fields().getShort(24).toInt())
    }

    @Test fun jitteredReadsRecoverAfterNoiseBadVersionLengthTypeAndCrc() {
        val corrupt = wireVectors[4].clone().apply { this[lastIndex] = 0 }
        val stream = wireHex("00ffaa") + wireVectors.reduce(ByteArray::plus) +
            wireHex("aa5501040200aa5501040101aa5502041c00aa5501070000") + corrupt + wireVectors[5]
        val parser = FrameParser()
        val parsed = mutableListOf<WireFrame>()
        val rng = Random(20261203)
        var offset = 0
        while (offset < stream.size) {
            val end = minOf(offset + rng.nextInt(1, 14), stream.size)
            parser.feed(stream.copyOfRange(offset, end), onFrame = parsed::add)
            offset = end
        }
        assertEquals(listOf(1, 2, 3, 4, 5, 6, 6), parsed.map { it.type })
        assertEquals(4L, parser.headerErrors)
        assertEquals(1L, parser.crcErrors)
        assertTrue(parser.discardedBytes >= corrupt.size)
    }

    @Test fun truncatedFrameOverlappingTheNextSyncRecoversExactlyOnce() {
        val parser = FrameParser()
        val received = mutableListOf<WireFrame>()
        parser.feed(wireVectors[3].copyOf(31) + wireVectors[5], onFrame = received::add)
        assertEquals(listOf(FrameV1.CONTROL_EVENT), received.map { it.type })
        assertEquals(1L, parser.crcErrors)
    }

    @Test fun highUnsignedIdsSequencesAndTickBitsSurviveDecode() {
        val bytes = testFrame(5, 0xffff_ffff, Long.MIN_VALUE, boot = -1, flags = 0x8000)
        FrameParser().feed(bytes) {
            assertEquals(0xffff_ffff, it.bootId)
            assertEquals(0xffff_ffff, it.seq)
            assertEquals(Long.MIN_VALUE, it.tickUs)
            assertEquals(0x8000, it.flags)
        }
    }

    @Test fun sequenceWrapGapDuplicateLateAndBootChange() {
        val tracker = FrameSequence()
        fun send(seq: Long, boot: Long = 2, device: Long = 1) =
            tracker.accept(WireFrame(4, device, boot, seq, 1000, 0, ByteArray(0)))

        assertEquals(FrameSequence.Result.FIRST, send(0xffff_fffe))
        assertEquals(FrameSequence.Result.GAP, send(0))
        assertEquals(SequenceGap(0xffff_ffff, 0xffff_ffff, 1), tracker.lastGap)
        assertEquals(FrameSequence.Result.NEXT, send(1))
        assertEquals(FrameSequence.Result.DUPLICATE, send(1))
        assertEquals(FrameSequence.Result.LATE, send(0xffff_ffff))
        assertEquals(FrameSequence.Result.GAP, send(4))
        assertEquals(FrameSequence.Result.DUPLICATE, send(1))
        assertEquals(SequenceGap(2, 3, 2), tracker.lastGap)
        assertEquals(3L, tracker.missing)
        assertEquals(2L, tracker.duplicates)
        assertEquals(1L, tracker.late)
        assertEquals(FrameSequence.Result.NEW_EPOCH, send(0, boot = 3))
        assertEquals(0L, tracker.missing)
        assertNull(tracker.lastGap)
        assertEquals(FrameSequence.Result.LATE, send(5))
        assertEquals(FrameSequence.Result.NEW_EPOCH, send(0, device = 7))
    }
}
