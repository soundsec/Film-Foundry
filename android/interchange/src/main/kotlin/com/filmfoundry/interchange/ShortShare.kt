package com.filmfoundry.interchange

import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.zip.CRC32
import java.util.zip.DataFormatException
import java.util.zip.Deflater
import java.util.zip.Inflater

/** Shared offline baselines. Existing keys and bytes must stay immutable. */
internal object ShortShare {
    const val PREFIX = "FFS1:"
    const val ASCII_PREFIX = "FFS2:"
    private const val limit = 262144
    private const val first = 0x4e00
    private val bases by lazy { loadTable("/share_bases_v1.txt", includeEmpty = true) }
    private val asciiBases by lazy {
        val extra = loadTable("/share_bases_v2.txt")
        check(extra.keys.none { it in bases })
        bases + extra
    }

    // Compression dictionaries carry anonymous fragments, never a preset registry.
    private val materialBlocks by lazy {
        loadTable("/share_material_blocks_v1.txt").also { blocks ->
            check(blocks.none { (key, data) -> key in asciiBases || data.size !in 1..32768 })
        }
    }

    private fun loadTable(resource: String, includeEmpty: Boolean = false): Map<Char,ByteArray> {
        val stream = checkNotNull(javaClass.getResourceAsStream(resource))
        val table = linkedMapOf<Char,ByteArray>()
        if (includeEmpty) table['0'] = byteArrayOf()
        stream.bufferedReader(Charsets.US_ASCII).useLines { lines ->
            lines.forEach { line ->
                val (key, code) = line.split(' ')
                val blob = Base64.getUrlDecoder().decode(code.removePrefix("FFC2:"))
                check(table.put(key.single(), inflate(blob, byteArrayOf(), limit)) == null)
            }
        }
        return table
    }

    private fun crc(raw: ByteArray) = CRC32().apply { update(raw) }.value
    private fun checkDigits(crc: Long) = (crc and 255).toString(16).uppercase().padStart(2, '0')

    private fun asciiPacket(bytes: ByteArray) = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)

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

    private fun deflate(data: ByteArray, base: ByteArray, rawStream: Boolean = false): ByteArray {
        val codec = Deflater(9, rawStream)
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

    private fun inflate(data: ByteArray, base: ByteArray, available: Int, rawStream: Boolean = false): ByteArray {
        val codec = Inflater(rawStream)
        try {
            // nowrap requires one lookahead byte. It must remain outside the compressed stream.
            if (rawStream) {
                codec.setDictionary(base)
                codec.setInput(data.copyOf(data.size + 1))
            } else codec.setInput(data)
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(4096)
            while (!codec.finished()) {
                val n = codec.inflate(buffer)
                require(out.size() + n <= available) { "Oversized short code document" }
                if (n > 0) out.write(buffer, 0, n)
                else if (!rawStream && codec.needsDictionary() && base.isNotEmpty()) {
                    val size = minOf(base.size, 32768)
                    codec.setDictionary(base, base.size - size, size)
                } else require(codec.finished()) { "Incomplete short code data" }
            }
            require(codec.remaining == (if (rawStream) 1 else 0)) { "Invalid short code stream boundary" }
            return out.toByteArray()
        } catch (e: DataFormatException) {
            throw ConfigShareException("Invalid compressed short code data")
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
        fun consider(key: Char, base: ByteArray) {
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
            if (out.size() < (best?.size ?: Int.MAX_VALUE)) {
                best = out.toByteArray()
                bestKey = key
            }
        }
        for ((key, base) in asciiBases) {
            if (key in bases && raw.contentEquals(base)) return PREFIX + key + checkDigits(checksum)
            consider(key,base)
        }
        // Preserve existing codes up to 200 characters including the prefix.
        if (checkNotNull(best).size > 145) {
            val document = raw.toString(Charsets.ISO_8859_1)
            if ("\"film\":{" in document) {
                fun considerFragments(kind: Int, data: ByteArray) {
                    for ((key, base) in materialBlocks) {
                        val compressed = deflate(data, base, rawStream = true)
                        if (compressed.size + 5 < checkNotNull(best).size) {
                            val out = ByteArrayOutputStream()
                            out.write(kind)
                            writeInt(out, checksum, 4)
                            out.write(compressed)
                            best = out.toByteArray()
                            bestKey = key
                        }
                    }
                }
                considerFragments(2, raw)
                LayerColumns.pack(document, limit)?.let { considerFragments(3, it) }
            }
        }
        return ASCII_PREFIX + bestKey + asciiPacket(checkNotNull(best))
    }

    fun decode(code: String): ByteArray {
        val ascii = code.startsWith(ASCII_PREFIX)
        val maxLength = if (ascii) (limit + 11) * 4 / 3 + 8 else (limit+11)*8/14+PREFIX.length+3
        require(code.length in PREFIX.length+1..maxLength)
        val key = code[PREFIX.length]
        val fragments = ascii && key !in asciiBases
        val base = (if (fragments) materialBlocks[key] else if (ascii) asciiBases[key] else bases[key])
            ?: throw ConfigShareException("缺少短码基准，请索取 FFC2 / Unknown baseline. Request FFC2.")
        val body = code.substring(PREFIX.length + 1)
        if (!ascii && base.isNotEmpty() && body == checkDigits(crc(base))) return base
        val packet = if (!ascii) unpack(body) else Base64.getUrlDecoder().decode(body).also {
            val minimum = if (fragments) 6 else 11
            require(it.size in minimum..limit+11 && asciiPacket(it) == body) { "Invalid FFS2 packet" }
        }
        if (fragments) {
            val kind = packet[0].toInt()
            require(kind == 2 || kind == 3) { "Invalid material packet type" }
            val data = inflate(packet.copyOfRange(5, packet.size), base, limit, rawStream = true)
            val raw = if (kind == 3) LayerColumns.expand(data, limit) else data
            require(crc(raw) == readInt(packet, 1, 4)) { "Material checksum mismatch" }
            return raw
        }
        val prefix = readInt(packet, 1, 3).toInt()
        val suffix = readInt(packet, 4, 3).toInt()
        require(prefix + suffix <= base.size) { "Invalid short code baseline range" }
        val available = limit - prefix - suffix
        val data = packet.copyOfRange(11, packet.size)
        val middle = when (packet[0].toInt()) {
            0 -> data
            1 -> inflate(data, base, available)
            else -> throw ConfigShareException("Unknown short code packet type")
        }
        require(middle.size <= available) { "Oversized short code document" }
        val raw = base.copyOfRange(0, prefix) + middle + base.copyOfRange(base.size - suffix, base.size)
        require(crc(raw) == readInt(packet, 7, 4)) { "short code checksum mismatch" }
        return raw
    }
}

/** ISO-8859-1 maps each byte to one character, including non-ASCII UTF-8 sequences. */
internal object LayerColumns {
    private const val marker = "\"layers\":[{"
    private const val separator = "},{"
    private const val slot = '\u0001'
    private val tokens = Regex("""[^,:\[\]]+|[,:\[\]]""")

    fun pack(document: String, limit: Int): ByteArray? {
        val index = document.indexOf(marker)
        if (index < 0 || '\u0000' in document || slot in document) return null
        val start = index + marker.length
        val end = document.indexOf("}]", start)
        if (end < 0) return null
        val rows = document.substring(start, end).split(separator, limit = 65)
        if (rows.size !in 3..64) return null
        val parts = rows.map { row ->
            if (row.length !in 1..4096 || '{' in row || '}' in row) return null
            tokens.findAll(row).map { it.value }.toList()
        }
        if (parts.any { it.size != parts.first().size }) return null
        val template = StringBuilder()
        val values = mutableListOf<String>()
        for (i in parts.first().indices) {
            val token = parts.first()[i]
            if (parts.all { it[i] == token }) template.append(token)
            else {
                if (values.size == 64 * rows.size) return null
                template.append(slot)
                for (row in parts) values.add(row[i])
            }
        }
        if (values.isEmpty()) return null
        val fields = listOf(document.substring(0, start), template.toString(), document.substring(end))
        val packed = (fields + values).joinToString("\u0000")
        return if (packed.length <= limit) packed.toByteArray(Charsets.ISO_8859_1) else null
    }

    fun expand(packed: ByteArray, limit: Int): ByteArray {
        val fields = packed.toString(Charsets.ISO_8859_1).split('\u0000', limit = 4 + 64 * 64)
        require(fields.size in 4..(3 + 64 * 64)) { "Invalid layer column packet" }
        val (before, template, after) = fields
        val values = fields.drop(3)
        val literals = template.split(slot, limit = 66)
        val width = literals.size - 1
        require(width in 1..64 && values.size % width == 0 && values.none { it.isEmpty() })
        val count = values.size / width
        require(count in 3..64)
        val size = before.length + after.length + (template.length - width) * count +
            separator.length * (count - 1) + values.sumOf { it.length }
        require(size <= limit) { "Oversized expanded layers" }
        return buildString(size) {
            append(before)
            repeat(count) { row ->
                if (row != 0) append(separator)
                append(literals.first())
                repeat(width) { column ->
                    append(values[column * count + row])
                    append(literals[column + 1])
                }
            }
            append(after)
        }.toByteArray(Charsets.ISO_8859_1)
    }
}
