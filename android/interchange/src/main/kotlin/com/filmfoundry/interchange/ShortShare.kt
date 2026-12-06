package com.filmfoundry.interchange

import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.zip.CRC32
import java.util.zip.DataFormatException
import java.util.zip.Deflater
import java.util.zip.Inflater

/** FFS1 offline text transport. Keep the packaged baseline bytes immutable. */
internal object ShortShare {
    const val PREFIX = "FFS1:"
    private const val limit = 262144
    private const val first = 0x4e00
    private val bases by lazy {
        val stream = checkNotNull(javaClass.getResourceAsStream("/share_bases_v1.txt"))
        val table = linkedMapOf('0' to byteArrayOf())
        stream.bufferedReader(Charsets.US_ASCII).useLines { lines ->
            lines.forEach { line ->
                val (key, code) = line.split(' ')
                val blob = Base64.getUrlDecoder().decode(code.removePrefix("FFC2:"))
                table[key.single()] = inflate(blob, byteArrayOf(), limit)
            }
        }
        table
    }

    private fun crc(raw: ByteArray) = CRC32().apply { update(raw) }.value
    private fun checkDigits(crc: Long) = (crc and 255).toString(16).uppercase().padStart(2, '0')

    private fun pack(bytes: ByteArray) = buildString {
        var bits = 0
        var count = 0
        for (byte in bytes) {
            bits = (bits shl 8) or (byte.toInt() and 255)
            count += 8
            if (count >= 14) {
                count -= 14
                append((first + (bits ushr count)).toChar())
                bits = bits and ((1 shl count) - 1)
            }
        }
        append((first + (((bits shl 1) or 1) shl (13 - count))).toChar())
    }

    private fun unpack(text: String): ByteArray {
        val out = ByteArrayOutputStream()
        var bits = 0
        var count = 0
        for ((index, char) in text.withIndex()) {
            var digit = char.code - first
            require(digit in 0..16383) { "Invalid FFS1 character" }
            var width = 14
            if (index == text.lastIndex) {
                require(digit != 0) { "Invalid FFS1 end marker" }
                val padding = Integer.numberOfTrailingZeros(digit) + 1
                width -= padding
                digit = digit ushr padding
            }
            bits = (bits shl width) or digit
            count += width
            while (count >= 8) {
                count -= 8
                out.write(bits ushr count)
                bits = bits and ((1 shl count) - 1)
            }
        }
        require(count == 0 && out.size() >= 11) { "Incomplete FFS1 packet" }
        return out.toByteArray()
    }

    private fun deflate(data: ByteArray, base: ByteArray): ByteArray {
        val codec = Deflater(9)
        try {
            val size = minOf(base.size, 32768)
            if (size > 0) codec.setDictionary(base, base.size - size, size)
            codec.setInput(data)
            codec.finish()
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(4096)
            while (!codec.finished()) out.write(buffer, 0, codec.deflate(buffer))
            return out.toByteArray()
        } finally { codec.end() }
    }

    private fun inflate(data: ByteArray, base: ByteArray, available: Int): ByteArray {
        val codec = Inflater()
        try {
            codec.setInput(data)
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(4096)
            while (!codec.finished()) {
                val n = codec.inflate(buffer)
                require(out.size() + n <= available) { "Oversized FFS1 document" }
                if (n > 0) out.write(buffer, 0, n)
                else if (codec.needsDictionary() && base.isNotEmpty()) {
                    val size = minOf(base.size, 32768)
                    codec.setDictionary(base, base.size - size, size)
                } else require(codec.finished()) { "Incomplete FFS1 data" }
            }
            require(codec.remaining == 0) { "Trailing FFS1 bytes" }
            return out.toByteArray()
        } catch (e: DataFormatException) {
            throw ConfigShareException("Invalid compressed FFS1 data")
        } finally { codec.end() }
    }

    private fun writeInt(out: ByteArrayOutputStream, value: Long, width: Int) {
        for (i in width - 1 downTo 0) out.write((value ushr (8 * i)).toInt())
    }

    private fun readInt(bytes: ByteArray, offset: Int, width: Int): Long {
        var n = 0L
        for (i in offset until offset + width) n = (n shl 8) or (bytes[i].toLong() and 255)
        return n
    }

    fun encode(raw: ByteArray): String {
        require(raw.size in 1..limit)
        val checksum = crc(raw)
        var bestKey = '0'
        var best: ByteArray? = null
        for ((key, base) in bases) {
            if (raw.contentEquals(base)) return PREFIX + key + checkDigits(checksum)
            val end = minOf(raw.size, base.size)
            var prefix = 0
            while (prefix < end && raw[prefix] == base[prefix]) prefix++
            var suffix = 0
            while (suffix < end - prefix && raw[raw.lastIndex-suffix] == base[base.lastIndex-suffix]) suffix++
            val middle = raw.copyOfRange(prefix, raw.size - suffix)
            val compressed = deflate(middle, base)
            val useZip = compressed.size < middle.size
            val out = ByteArrayOutputStream()
            out.write(if (useZip) 1 else 0)
            writeInt(out, prefix.toLong(), 3)
            writeInt(out, suffix.toLong(), 3)
            writeInt(out, checksum, 4)
            out.write(if (useZip) compressed else middle)
            if (best == null || out.size() < best.size) {
                best = out.toByteArray()
                bestKey = key
            }
        }
        return PREFIX + bestKey + pack(checkNotNull(best))
    }

    fun decode(code: String): ByteArray {
        require(code.length in PREFIX.length+1..(limit+11)*8/14+PREFIX.length+3)
        val key = code[PREFIX.length]
        val base = bases[key] ?: throw ConfigShareException("Unknown FFS1 baseline")
        val body = code.substring(PREFIX.length + 1)
        if (base.isNotEmpty() && body == checkDigits(crc(base))) return base
        val packet = unpack(body)
        val prefix = readInt(packet, 1, 3).toInt()
        val suffix = readInt(packet, 4, 3).toInt()
        require(prefix + suffix <= base.size) { "Invalid FFS1 baseline range" }
        val available = limit - prefix - suffix
        val data = packet.copyOfRange(11, packet.size)
        val middle = when (packet[0].toInt()) {
            0 -> data
            1 -> inflate(data, base, available)
            else -> throw ConfigShareException("Unknown FFS1 packet type")
        }
        require(middle.size <= available) { "Oversized FFS1 document" }
        val raw = base.copyOfRange(0, prefix) + middle + base.copyOfRange(base.size - suffix, base.size)
        require(crc(raw) == readInt(packet, 7, 4)) { "FFS1 checksum mismatch" }
        return raw
    }
}
