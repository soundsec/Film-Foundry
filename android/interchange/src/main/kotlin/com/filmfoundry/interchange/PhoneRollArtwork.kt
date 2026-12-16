package com.filmfoundry.interchange

import java.util.Base64

/** Supported subset of the portable pattern. Unsupported designs remain shareable as a whole. */
class PhoneRollArtwork private constructor(
    val repeat: Double, val stripe: Stripe?, val shapes: List<Shape>, val mask: Mask?,
    val lighting: PhoneFactoryLighting? = null,
) {
    data class Stripe(val period: Double, val slope: Double, val minimum: Double)
    data class Bounds(val center: DoubleArray, val size: DoubleArray, val angle: Double)
    class Shape(val bounds: Bounds, val kind: String, val points: List<DoubleArray>, val reserve: Float,
                val silver: Float?, val coupler: DoubleArray?, val base: DoubleArray?, val dye: DoubleArray)
    class Mask(val bounds: Bounds, val pitch: DoubleArray, val strength: Double,
               val width: Int, val height: Int, val rgba: ByteArray)

    val hasCoverage = mask != null || shapes.any { it.reserve > 0 }
    val hasPrint = shapes.any { row -> row.base?.any { it > 0 } == true || row.dye.any { it > 0 } }

    companion object {
        private fun num(value: Any?, min: Double, max: Double) =
            requireNotNull((value as? Number)?.toDouble()?.takeIf { it in min..max }) { "Invalid coating parameter" }
        private fun vector(value: Any?, size: Int, min: Double, max: Double): DoubleArray {
            require(value is List<*> && value.size == size)
            return DoubleArray(size) { num(value[it], min, max) }
        }
        private fun bounds(row: Map<*, *>) = Bounds(vector(row["center_mm"], 2, -400000.0, 400000.0),
            vector(row["size_mm"], 2, .01, 400000.0), num(row["angle_deg"], -360.0, 360.0))

        private fun stripe(raw: Any?): Stripe {
            require(raw is Map<*, *> && raw["model"] == "diagonal_halide_v1" &&
                raw.keys == setOf("model", "period_mm", "slope", "minimum_fraction"))
            return Stripe(num(raw["period_mm"], .1, 1000.0), num(raw["slope"], -16.0, 16.0),
                num(raw["minimum_fraction"], 0.0, 1.0))
        }

        private fun mask(raw: Any?): Mask {
            require(raw is Map<*, *> && raw["layer"] == "reserve" &&
                raw.keys == setOf("layer", "pixels", "rgba8", "strength", "angle_deg", "center_mm", "size_mm", "pitch_mm"))
            val dims = vector(raw["pixels"], 2, 1.0, 192.0)
            require(dims.all { it == it.toInt().toDouble() })
            val w = dims[0].toInt()
            val h = dims[1].toInt()
            val encoded = raw["rgba8"]
            require(encoded is String && encoded.length == 4 * ((w * h * 4 + 2) / 3))
            val bytes = Base64.getDecoder().decode(encoded)
            require(bytes.size == w * h * 4)
            return Mask(bounds(raw), vector(raw["pitch_mm"], 2, 0.0, 400000.0),
                num(raw["strength"], 0.0, 1.0), w, h, bytes)
        }

        private fun shape(raw: Any?): Shape {
            val required = setOf("kind", "center_mm", "size_mm", "angle_deg", "silver", "coupler_cmy",
                "dye_cmy", "dose", "light_rgb")
            require(raw is Map<*, *> && raw.keys.containsAll(required))
            val kind = raw["kind"] as? String
            require(kind != null && kind in setOf("ellipse", "rectangle", "polygon"))
            val points = if (kind == "polygon") {
                val p = raw["points"]
                require(p is List<*> && p.size in 3..256)
                p.map { vector(it, 2, 0.0, 1.0) }
            } else emptyList()
            val keys = required + setOf("base_cmy", "reserve", "beam") + if (kind == "polygon") setOf("points") else emptySet()
            require(keys.containsAll(raw.keys))
            val light = vector(raw["light_rgb"], 3, 0.0, 1.0)
            require(num(raw["dose"], 0.0, 16.0) == 0.0 || light.all { it == 0.0 }) { "Factory exposure requires desktop" }
            return Shape(bounds(raw), kind, points, num(raw["reserve"] ?: 0, 0.0, 1.0).toFloat(),
                raw["silver"]?.let { num(it, 0.0, 4.0).toFloat() },
                raw["coupler_cmy"]?.let { vector(it, 3, 0.0, 4.0) },
                raw["base_cmy"]?.let { vector(it, 3, 0.0, 4.0) }, vector(raw["dye_cmy"], 3, 0.0, 4.0))
        }

        fun read(value: Any?): PhoneRollArtwork? {
            if (value == null) return null
            require(value is Map<*, *>)
            if (value["model"] == "diagonal_halide_v1") return PhoneRollArtwork(0.0, stripe(value), emptyList(), null)
            require(value["model"] == "roll_artwork_v1" &&
                value.keys - setOf("lighting", "imprint") == setOf("model", "repeat_mm", "stripe", "shapes"))
            val lighting = if ("lighting" in value) PhoneFactoryLighting.read(value["lighting"]) else null
            val repeat = num(value["repeat_mm"], 0.0, 400000.0)
            require(repeat == 0.0 || repeat >= .001)
            val rows = value["shapes"]
            require(rows is List<*> && rows.size <= 64)
            return PhoneRollArtwork(repeat, value["stripe"]?.let(::stripe), rows.map(::shape), value["imprint"]?.let(::mask), lighting)
        }
    }
}
