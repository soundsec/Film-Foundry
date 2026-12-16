package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.FilmRebateGeometry
import com.filmfoundry.interchange.PhoneRollArtwork
import kotlin.math.*

/** Millimetres at pixel centres, in the stock coordinate system frozen with the latent. */
internal class PhoneCoating private constructor(
    val design: PhoneRollArtwork, val window: Map<String, Any?>, matrix: Array<FloatArray>,
    exposing: Boolean = false,
) {
    private val gate = window.getValue("gate") as String
    private val frame = formats.getValue(gate)
    private val vertical = window.getValue("vertical") as Boolean
    private val width = window.int("width")
    private val height = window.int("height")
    private val pitch = (window.int("slot") - 1) * frame[2] - (window["loading_offset_mm"] as Number).toDouble()
    private val rebate = window.int("rebate")
    private val across = (if (vertical) width else height) - rebate - ((window["rebate_bottom"] as? Number)?.toInt() ?: rebate)
    private val along = if (vertical) height else width
    private val uScale = frame[0] / along
    private val vScale = frame[1] / across
    private val origin = pitch + (if (gate == "half_frame") 9.5 else 19.0) - frame[0] * .5
    private val rows = design.shapes.map { Stencil(it, matrix) }
    private val imprint = design.mask?.let(::ReserveMask)
    private val repeat = design.repeat
    private val lighting = if (!exposing) null else design.lighting?.let {
        PhoneFactoryLightField(it, repeat, gate != "135" && gate != "half_frame",
            frame[0], frame[1], origin + frame[0]*.5, width.toLong()*height)
    }
    private val frequency = design.stripe?.let { 2 * PI / it.period } ?: 0.0

    init {
        require(across > 0 && along > 0 && window.int("slot") >= 1 && rebate >= 0 &&
            abs((window["loading_offset_mm"] as Number).toDouble()) <= frame[2] / 2)
    }

    /** Reused by one row worker. No per-pixel masks, lists or objects. */
    class Sample {
        var crossings = DoubleArray(0)
        var coverage = 1f
        var silver = 1f
        var coupler: DoubleArray? = null
        val front = FloatArray(3)
        val back = FloatArray(3)
        val flash = FloatArray(3)
    }

    private open class Placement(b: PhoneRollArtwork.Bounds) {
        val cx = b.center[0]; val cy = b.center[1]
        val w = b.size[0]; val h = b.size[1]
        val c = cos(Math.toRadians(b.angle)); val s = sin(Math.toRadians(b.angle))
    }

    private class Stencil(val row: PhoneRollArtwork.Shape, matrix: Array<FloatArray>) : Placement(row.bounds) {
        val front = FloatArray(3) { i -> max(0.0, (0..2).sumOf { j -> matrix[i][j] * row.dye[j] }).toFloat() }
        private val halfW = (abs(c) * w + abs(s) * h) * .5
        private val halfH = (abs(s) * w + abs(c) * h) * .5
        private val outline = if (row.kind == "ellipse") emptyList() else {
            val corners = row.points.ifEmpty { listOf(doubleArrayOf(0.0,0.0), doubleArrayOf(1.0,0.0),
                doubleArrayOf(1.0,1.0), doubleArrayOf(0.0,1.0)) }
            corners.map {
                val x = (it[0] - .5) * w
                val y = (it[1] - .5) * h
                doubleArrayOf(c * x - s * y, s * x + c * y)
            }
        }
        private val a = 4 / (w * w)
        private val b = 4 / (h * h)
        private val scale = a * c * c + b * s * s
        private val cross = c * s * (a - b) / scale
        private val determinant = a * b / scale

        // Test the periodic spans analytically. Work is independent of the number of copies.
        private fun repeated(x: Double, y: Double, pitch: Double, scratch: Sample): Boolean {
            fun covers(left: Double, right: Double): Boolean {
                val length = right - left
                val delta = x - left
                return length >= pitch || delta - floor(delta / pitch) * pitch < length
            }
            if (outline.isEmpty()) {
                val half = sqrt(max(0.0, 1 - determinant * y * y) / scale)
                return covers(-cross * y - half, -cross * y + half)
            }
            if (scratch.crossings.size < outline.size) scratch.crossings = DoubleArray(outline.size)
            val edges = scratch.crossings
            var count = 0
            var last = outline.last()
            for (i in outline.indices) {
                val p = outline[i]
                if ((y >= last[1]) != (y >= p[1]))
                    edges[count++] = p[0] + (p[0] - last[0]) / (p[1] - last[1]) * (y - p[1])
                last = p
            }
            edges.sort(0, count)
            for (i in 1 until count step 2) if (covers(edges[i - 1], edges[i])) return true
            return false
        }

        fun contains(u: Double, v: Double, repeat: Double, scratch: Sample): Boolean {
            val y = v - cy
            if (abs(y) > halfH) return false
            val x = wrap(u - cx, repeat)
            if (abs(x) > halfW) return false
            return if (repeat != 0.0 && repeat < 2 * halfW) repeated(x, y, repeat, scratch)
                else hit(x, y)
        }

        private fun hit(dx: Double, dy: Double): Boolean {
            val a = (c * dx + s * dy) / w + .5
            val b = (c * dy - s * dx) / h + .5
            return when (row.kind) {
                "rectangle" -> a >= 0 && a < 1 && b >= 0 && b < 1
                "ellipse" -> (a - .5) * (a - .5) + (b - .5) * (b - .5) <= .25
                else -> {
                    var inside = false
                    var prev = row.points.last()
                    for (i in row.points.indices) {
                        val p = row.points[i]
                        if ((b > prev[1]) != (b > p[1]) &&
                            a < (p[0] - prev[0]) * (b - prev[1]) / (p[1] - prev[1]) + prev[0]) inside = !inside
                        prev = p
                    }
                    inside
                }
            }
        }
    }

    private class ReserveMask(private val mask: PhoneRollArtwork.Mask) : Placement(mask.bounds) {
        private val width = mask.width
        private val height = mask.height
        private val ink = FloatArray(width * height) { i ->
            fun channel(k: Int): Double {
                val x = (mask.rgba[i * 4 + k].toInt() and 255) / 255.0
                return if (x <= .04045) x / 12.92 else ((x + .055) / 1.055).pow(2.4)
            }
            val alpha = (mask.rgba[i * 4 + 3].toInt() and 255) / 255.0
            ((1.0 - .2126 * channel(0) - .7152 * channel(1) - .0722 * channel(2)) * alpha * mask.strength).toFloat()
        }
        fun at(u: Double, v: Double): Float {
            val a = wrap(c * (u - cx) + s * (v - cy), mask.pitch[0]) / w + .5
            val b = wrap(c * (v - cy) - s * (u - cx), mask.pitch[1]) / h + .5
            if (a < 0 || a >= 1 || b < 0 || b >= 1) return 0f
            // Match the desktop bilinear table, including its replicated outer pixels.
            val x = (round(((a * width - .5).toFloat()) * 32) / 32).coerceIn(0f, width - 1f)
            val y = (round(((b * height - .5).toFloat()) * 32) / 32).coerceIn(0f, height - 1f)
            val x0 = x.toInt(); val x1 = min(x0 + 1, width - 1)
            val y0 = y.toInt(); val y1 = min(y0 + 1, height - 1)
            val fx = x - x0; val fy = y - y0
            fun line(iy: Int) = ink[iy * width + x0] * (1 - fx) + ink[iy * width + x1] * fx
            return (line(y0) * (1 - fy) + line(y1) * fy).coerceIn(0f, 1f)
        }
    }

    fun sample(out: Sample, x: Int, y: Int) {
        val u = origin + ((if (vertical) y else x) + .5) * uScale
        val v = 12 - frame[1] * .5 + ((if (vertical) width - 1 - x else y) + .5 - rebate) * vScale
        var reserve = imprint?.at(u, v) ?: 0f
        out.silver = design.stripe?.let {
            (it.minimum + (1 - it.minimum) * (.5 + .5 * cos((u + it.slope * v) * frequency))).toFloat()
        } ?: 1f
        out.coupler = null
        if (design.hasPrint) { out.front.fill(0f); out.back.fill(0f) }
        for (i in rows.indices) {
            val shape = rows[i]
            if (!shape.contains(u, v, repeat, out)) continue
            val row = shape.row
            reserve = max(reserve, row.reserve)
            row.silver?.let { out.silver = it }
            row.coupler?.let { out.coupler = it }
            if (design.hasPrint) for (k in 0..2) {
                out.front[k] += shape.front[k]
                out.back[k] += row.base?.get(k)?.toFloat() ?: 0f
            }
        }
        out.coverage = 1f - reserve
        if (lighting != null && out.coverage > 0f) lighting.sample(u,v,out.flash)
    }

    companion object {
        private val formats = mapOf("135" to doubleArrayOf(36.0,24.0,38.0), "half_frame" to doubleArrayOf(18.0,24.0,19.0),
            "110" to doubleArrayOf(17.0,13.0,19.0), "120" to doubleArrayOf(56.0,56.0,58.0),
            "6x4.5" to doubleArrayOf(41.5,56.0,43.5), "6x6" to doubleArrayOf(56.0,56.0,58.0),
            "6x7" to doubleArrayOf(69.0,56.0,71.0), "6x9" to doubleArrayOf(82.6,56.0,84.6),
            "4x5" to doubleArrayOf(120.0,96.0,122.0))
        private fun wrap(x: Double, period: Double) = if (period == 0.0) x else x - period * floor(x / period + .5)
        private fun Map<String, Any?>.int(key: String) = (getValue(key) as Number).toInt()

        fun expose(design: PhoneRollArtwork, recipe: Map<String, Any?>, width: Int, height: Int,
                   matrix: Array<FloatArray>): PhoneCoating {
            val border = (recipe["film_border"] as? Map<*, *>).orEmpty()
            val size = (recipe["develop"] as? Map<*, *>)?.get("frame_size")
            val selected = border["format_key"] ?: "135"
            val gate = when {
                selected == "half" -> "half_frame"
                selected == "135" && border["enabled"] != true && size is String && size in formats -> size
                else -> selected as String
            }
            require(border["imprint_pair_gate"] != "pair") { "Paired half frames require desktop" }
            val native = border["enabled"] == true && border["formation_mode"] in listOf("native", "sprocket_panorama")
            val layout = if (native) FilmRebateGeometry.forStock(border, width, height, true) else null
            val vertical = layout?.vertical ?: when (border["transport_axis"]) {
                "vertical" -> true
                "horizontal" -> false
                "short_edge" -> width > height
                else -> if (gate == "half_frame" || gate == "6x4.5") width > height else height > width
            }
            val identity = recipe[DataKernel.FRAME_IDENTITY_KEY] as? Map<*, *>
            val slot = (border["strip_frame_index"] ?: identity?.get("frame_index") ?: border["frame_number"] ?: 1) as Number
            val offset = (border["loading_offset"] as? Number)?.toDouble() ?: 0.0
            val record = mapOf("gate" to gate, "slot" to slot.toInt(), "vertical" to vertical,
                "height" to height, "width" to width, "rebate" to (layout?.rebate ?: 0),
                "loading_offset_mm" to offset * formats.getValue(gate)[2])
            return PhoneCoating(design, record, matrix, exposing = true)
        }

        fun restore(design: PhoneRollArtwork?, metadata: Map<String, Any?>, width: Int, height: Int,
                    matrix: Array<FloatArray>): PhoneCoating? {
            val raw = metadata["roll_window"]
            if (design == null && raw == null) return null
            require(design != null && raw is Map<*, *>) { "Pattern and roll window must be paired" }
            val window = raw.entries.associate { it.key.toString() to it.value }
            require(window.int("width") == width && window.int("height") == height)
            return PhoneCoating(design, window, matrix)
        }

        fun mix(intact: Float, support: Float, fraction: Float): Float = when (fraction) {
            1f -> intact
            0f -> support
            else -> (support - log10(1.0 - fraction + fraction * 10.0.pow(-max(0f, intact - support).toDouble()))).toFloat()
        }
    }
}
