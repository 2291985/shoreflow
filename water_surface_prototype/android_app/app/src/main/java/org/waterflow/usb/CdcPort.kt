package org.waterflow.usb

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.Closeable
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

internal class CdcPort private constructor(
    private val connection: UsbDeviceConnection,
    private val control: UsbInterface,
    private val data: UsbInterface,
    private val input: UsbEndpoint,
    private val output: UsbEndpoint,
) : Closeable {
    companion object {
        private const val ACM_SUBCLASS = 2
        private const val CLASS_INTERFACE_OUT = 0x21
        private const val SET_LINE_CODING = 0x20
        private const val SET_CONTROL_LINE_STATE = 0x22
        private const val TIMEOUT_MS = 100

        fun isEsp32(device: UsbDevice) = device.vendorId == 0x303a && device.productId == 0x1001

        fun supports(device: UsbDevice): Boolean {
            val interfaces = interfaces(device)
            return interfaces.any(::isControl) && interfaces.any(::isData)
        }

        fun open(manager: UsbManager, device: UsbDevice): CdcPort {
            val connection = manager.openDevice(device) ?: throw IOException("USB open failed")
            try {
                val interfaces = interfaces(device)
                val controls = interfaces.filter(::isControl)
                val dataPorts = interfaces.filter(::isData)
                val union = cdcUnions(connection.rawDescriptors)
                val pair = controls.firstNotNullOfOrNull { control ->
                    dataPorts.firstOrNull { it.id in union[control.id].orEmpty() }?.let { control to it }
                } ?: if (controls.size == 1 && dataPorts.size == 1 && controls.single().id !in union) {
                    controls.single() to dataPorts.single()
                } else throw IOException("USB CDC-ACM interfaces could not be paired")
                val (control, data) = pair
                val input = bulk(data, UsbConstants.USB_DIR_IN)!!
                val output = bulk(data, UsbConstants.USB_DIR_OUT)!!
                if (!connection.claimInterface(control, true) || !connection.claimInterface(data, true)) {
                    throw IOException("USB CDC claim failed")
                }
                if (data.alternateSetting != 0 && !connection.setInterface(data)) {
                    throw IOException("USB CDC alternate setting failed")
                }
                val coding = ByteBuffer.allocate(7).order(ByteOrder.LITTLE_ENDIAN)
                    .putInt(115200).put(0).put(0).put(8).array()
                val codingResult = connection.controlTransfer(
                    CLASS_INTERFACE_OUT, SET_LINE_CODING, 0, control.id, coding, coding.size, TIMEOUT_MS,
                )
                // Native USB-Serial/JTAG has no physical UART baud rate.
                if (codingResult != coding.size && !isEsp32(device)) throw IOException("USB line coding failed")
                if (connection.controlTransfer(
                        CLASS_INTERFACE_OUT, SET_CONTROL_LINE_STATE, 3, control.id, null, 0, TIMEOUT_MS,
                    ) != 0
                ) throw IOException("USB DTR/RTS failed")
                return CdcPort(connection, control, data, input, output)
            } catch (error: Exception) {
                connection.close()
                throw error
            }
        }

        private fun interfaces(device: UsbDevice) = List(device.interfaceCount) { device.getInterface(it) }
        private fun isControl(intf: UsbInterface) =
            intf.interfaceClass == UsbConstants.USB_CLASS_COMM && intf.interfaceSubclass == ACM_SUBCLASS

        private fun isData(intf: UsbInterface) = intf.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA &&
            bulk(intf, UsbConstants.USB_DIR_IN) != null && bulk(intf, UsbConstants.USB_DIR_OUT) != null

        private fun bulk(intf: UsbInterface, direction: Int): UsbEndpoint? =
            (0 until intf.endpointCount).map(intf::getEndpoint).firstOrNull {
                it.type == UsbConstants.USB_ENDPOINT_XFER_BULK && it.direction == direction
            }

        private fun cdcUnions(raw: ByteArray): Map<Int, List<Int>> {
            val result = mutableMapOf<Int, List<Int>>()
            var i = 0
            while (i + 2 <= raw.size) {
                val length = raw[i].toInt() and 255
                if (length < 2 || i + length > raw.size) break
                if (length >= 5 && raw[i + 1].toInt() == 0x24 && raw[i + 2].toInt() == 6) {
                    result[raw[i + 3].toInt() and 255] = (i + 4 until i + length).map { raw[it].toInt() and 255 }
                }
                i += length
            }
            return result
        }
    }

    fun read(bytes: ByteArray): Int = connection.bulkTransfer(input, bytes, bytes.size, 20)

    fun write(bytes: ByteArray): Boolean {
        var offset = 0
        while (offset < bytes.size) {
            val sent = connection.bulkTransfer(output, bytes, offset, bytes.size - offset, TIMEOUT_MS)
            if (sent <= 0) return false
            offset += sent
        }
        return true
    }

    override fun close() {
        try {
            connection.releaseInterface(data)
            connection.releaseInterface(control)
        } finally {
            connection.close()
        }
    }
}
