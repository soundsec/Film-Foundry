package com.filmfoundry.platform

import com.filmfoundry.interchange.OwnedScratch
import com.filmfoundry.workflow.RowObservationSession
import java.io.DataInputStream
import java.io.File
import java.io.RandomAccessFile

interface PackedRgbRows : RowObservationSession.Output {
    fun packedRow(start: Int, rgb: ByteArray)
}

internal fun packRgb(source: FloatArray, start: Int, samples: Int, bytes: ByteArray, offset: Int, bits: Int) {
    var out = offset
    if (bits == 8) {
        for (i in start until start + samples) bytes[out++] = (source[i].coerceIn(0f,1f)*255).toInt().toByte()
    } else {
        for (i in start until start + samples) {
            val v = (source[i].coerceIn(0f,1f)*65535).toInt()
            bytes[out++] = (v ushr 8).toByte()
            bytes[out++] = v.toByte()
        }
    }
}

/** An 18 mm opening advances 19 mm. Save the two half-gaps in film coordinates. */
private abstract class HalfGateRows(val bits: Int) : RowObservationSession.FilmStripOutput {
    var direction: Int? = null
        private set
    var gateColumns: IntRange? = null
        private set
    private val pixelBytes = 3 * (bits / 8)
    private var verticalRebate: Boolean? = null
    private var gateRows: IntRange? = null
    private var width = 0
    private var margin = 0
    private var next = 0
    private var height = 0
    private lateinit var row: ByteArray
    private var rail = ByteArray(0)
    private var railOffsets = IntArray(0)

    override fun filmGate(width: Int, height: Int) {
        direction = width.compareTo(height)
    }

    override fun filmRebate(vertical: Boolean, gate: IntRange) {
        verticalRebate = vertical
        if (vertical) gateColumns = gate else gateRows = gate
    }

    override fun begin(width: Int, height: Int) {
        require(width > 0 && height > 0 && this.width == 0)
        this.width = width
        this.height = height
        if (direction == null) filmGate(width, height)
        if (direction == 1) {
            row = ByteArray(Math.multiplyExact(width, pixelBytes))
            beginPitch(width, height)
            return
        }
        margin = maxOf(1, ((width.toLong() + 18) / 36).toInt())
        val pitch = Math.addExact(width, 2 * margin)
        row = ByteArray(Math.multiplyExact(pitch, pixelBytes))
        if (gateRows != null) {
            rail = ByteArray(row.size)
            railOffsets = IntArray(pitch) { x -> (((2L * x + 1) * width / (2L * pitch)).toInt() + margin) * pixelBytes }
        }
        beginPitch(pitch, height)
    }

    override fun rows(start: Int, count: Int, rgb: FloatArray) {
        require(start == next && count > 0 && count <= height - next)
        if (direction == 1) {
            repeat(count) { y ->
                packRgb(rgb, y * width * 3, width * 3, row, 0, bits)
                putRow(next++, row)
            }
            return
        }
        // Sample the scanned stock at the outside edge. Borderless scans use a neutral black mount.
        if (start == 0 && verticalRebate != null) {
            val span = if (verticalRebate == true) 1 else width
            val samples = minOf(17, span)
            val color = FloatArray(3) { c ->
                val values = FloatArray(samples) { i ->
                    val x = (i.toLong() * (span - 1) / maxOf(1, samples - 1)).toInt()
                    rgb[x * 3 + c]
                }
                values.sort()
                (values[(samples - 1) / 2] + values[samples / 2]) * .5f
            }
            repeat(margin) { x ->
                packRgb(color, 0, 3, row, x * pixelBytes, bits)
                packRgb(color, 0, 3, row, (margin + width + x) * pixelBytes, bits)
            }
        }
        repeat(count) { y ->
            packRgb(rgb, y * width * 3, width * 3, row, margin * pixelBytes, bits)
            val gate = gateRows
            if (gate != null && next !in gate) {
                // Lay the complete factory band across the pitch, including both margins.
                for (x in railOffsets.indices) {
                    val src = railOffsets[x]
                    row.copyInto(rail, x * pixelBytes, src, src + pixelBytes)
                }
                putRow(next++, rail)
            } else putRow(next++, row)
        }
    }

    abstract fun beginPitch(pitch: Int, height: Int)
    abstract fun putRow(y: Int, row: ByteArray)
}

private data class ScannedHalf(val file: File, val width: Int, val height: Int, val gate: IntRange?) {
    val margin get() = maxOf(1, ((height.toLong() + 18) / 36).toInt())
    val pitch get() = Math.addExact(height, 2 * margin)
}

/** The pitch gaps follow the film transport. The factory bands fill the entire pitch. */
private fun writeStackedPair(halves: List<ScannedHalf>, sink: PackedRgbRows, pixelBytes: Int, check: () -> Unit) {
    val width = halves.maxOf { it.width }
    sink.begin(width, Math.addExact(halves[0].pitch, halves[1].pitch))
    val row = ByteArray(Math.multiplyExact(width, pixelBytes))
    var next = 0
    for (half in halves) RandomAccessFile(half.file, "r").use { input ->
        val offset = (width - half.width) / 2 * pixelBytes
        val span = half.width * pixelBytes
        val gate = half.gate
        val gateStart = (gate?.first ?: 0) * pixelBytes
        val gateEnd = ((gate?.last ?: (half.width - 1)) + 1) * pixelBytes
        val gap = ByteArray(pixelBytes)
        if (gate != null) input.readFully(gap)
        for (y in 0 until half.pitch) {
            check()
            val sourceY = ((2L * y + 1) * half.height / (2L * half.pitch)).toInt()
            if (gate != null) {
                input.seek(sourceY.toLong() * span)
                input.readFully(row, offset, span)
            }
            val imageY = y - half.margin
            if (imageY in 0 until half.height) {
                input.seek(imageY.toLong() * span + gateStart)
                input.readFully(row, offset + gateStart, gateEnd - gateStart)
            } else for (x in gateStart until gateEnd step pixelBytes) gap.copyInto(row, offset + x)
            row.fill(0, 0, offset)
            row.fill(0, offset + span)
            sink.packedRow(next++, row)
        }
    }
}

/** Scan adjacent, same-direction gates in film order before applying output rotation. */
internal fun writeHalfPair(root: File, sink: PackedRgbRows, bits: Int, check: () -> Unit,
    scan: (Int, RowObservationSession.FilmStripOutput) -> Unit) {
    require(bits == 8 || bits == 16)
    val pixelBytes = 3 * (bits / 8)
    OwnedScratch.create(root).use { lease ->
        val left = File(lease.directory, "left.rgb")
        var firstDirection = 0
        fun spool(index: Int, path: File): ScannedHalf = path.outputStream().buffered().use { file ->
            var width = 0
            var expectedRows = 0
            var rows = 0
            val output = object : HalfGateRows(bits) {
                override fun beginPitch(pitch: Int, height: Int) {
                    if (index == 0) firstDirection = checkNotNull(direction)
                    require(direction == firstDirection) { "两格方向不同，请分别保存 / Half-frames have different orientations; save separately." }
                    require(root.usableSpace >= pitch.toLong() * height * pixelBytes + 16L * 1048576) { "Insufficient space for paired scan" }
                    width = pitch
                    expectedRows = height
                }
                override fun putRow(y: Int, row: ByteArray) {
                    check()
                    file.write(row)
                    rows++
                }
            }
            scan(index, output)
            require(width > 0 && rows == expectedRows && rows > 0)
            ScannedHalf(path, width, rows, output.gateColumns)
        }
        val first = spool(0, left)
        if (firstDirection == 1) {
            val second = spool(1, File(lease.directory, "second.rgb"))
            writeStackedPair(listOf(first, second), sink, pixelBytes, check)
            return
        }
        val lw = first.width
        val lh = first.height
        DataInputStream(left.inputStream().buffered()).use { input ->
            var outputHeight = 0
            var next = 0
            scan(1, object : HalfGateRows(bits) {
                var top = 0
                var bottom = 0
                lateinit var joined: ByteArray

                fun emit(right: ByteArray?) {
                    check()
                    val offset = lw * pixelBytes
                    val leftTop = (outputHeight - lh) / 2
                    if (next in leftTop until leftTop + lh) input.readFully(joined, 0, offset)
                    else joined.fill(0, 0, offset)
                    if (right == null) joined.fill(0, offset)
                    else right.copyInto(joined, offset)
                    sink.packedRow(next++, joined)
                }

                override fun beginPitch(pitch: Int, height: Int) {
                    require(direction == firstDirection) { "两格方向不同，请分别保存 / Half-frames have different orientations; save separately." }
                    val total = Math.addExact(lw, pitch)
                    val tallest = maxOf(lh, height)
                    top = (tallest - height) / 2
                    bottom = top + height
                    joined = ByteArray(Math.multiplyExact(total, pixelBytes))
                    sink.begin(total, tallest)
                    outputHeight = tallest
                    repeat(top) { emit(null) }
                }

                override fun putRow(y: Int, row: ByteArray) {
                    emit(row)
                    if (next == bottom) while (next < outputHeight) emit(null)
                }
            })
            require(outputHeight > 0 && next == outputHeight)
        }
    }
}
