package com.filmfoundry.interchange

/** FFPL2 measures a factory pitch and each rebate in 1000 design units. */
class FreeEdgePlate private constructor(val font: String, val top: List<Component>, val bottom: List<Component>) {
    data class Component(val kind: String, val x: Int, val y: Int, val width: Int, val height: Int, val option: String, val repeat: Int? = null) {
        fun record(): List<Any> = listOf(kind, x, y, width, height, option) + listOfNotNull(repeat)

        /** All stamps whose exposure falls on this factory cell, including neighboring stamps. */
        fun placements(frame: Int): List<Pair<Int, Int>> {
            if (kind != "barcode") return listOf(x to frame)
            val period = repeat ?: 1000
            val origin = (frame - 1) * 1000
            val first = Math.floorDiv(origin - x - width, period) + 1
            val last = Math.floorDiv(origin + 999 - x, period)
            return (first..last).map { i ->
                val left = x + i * period
                left - origin to (1 + Math.floorDiv(left, 1000)).coerceIn(0, 9999)
            }
        }
    }
    fun record(): Map<String, Any> = mapOf("version" to 2, "font" to font, "top" to top.map(Component::record), "bottom" to bottom.map(Component::record))
    fun encode(): String = "FFPL2:" + RecipeShareCodec.canonicalJson(record())

    companion object {
        val barcodeStyles = listOf("blocks", "staggered_blocks", "paired_blocks", "code128c", "legacy")
        val directions = listOf("arrow", "double_arrow", "chevron", "triangle", "outline_triangle", "outline_pentagon")
        val frameStyles = listOf("plain", "arrow", "A", "A_arrow", "previous_A_arrow")

        fun decode(text: String): FreeEdgePlate {
            val value = text.trim()
            require(value.length <= 120000 && value.startsWith("FFPL2:")) { "Expected an FFPL2 plate code" }
            return read(RecipeJson.objectMap(value.substring(6)))
        }

        fun read(raw: Map<*, *>): FreeEdgePlate {
            val font = raw["font"] as? String ?: error("Plate requires a font")
            require(raw.keys == setOf("version", "font", "top", "bottom") && (raw["version"] as? Number)?.toDouble() == 2.0
                && font in listOf("grid", "sans", "rounded")) { "Invalid FFPL2 plate header" }
            fun side(name: String): List<Component> {
                val items = raw[name] as? List<*> ?: error("Expected plate components")
                require(items.size <= 40) { "Each rebate supports up to 40 components" }
                return items.map { item ->
                    require(item is List<*> && item.size in 6..7) { "Expected kind, x, y, width, height, option and optional repeat" }
                    fun integer(index: Int, range: IntRange): Int {
                        val value = (item[index] as? Number)?.toDouble() ?: error("Expected an integer plate coordinate")
                        require(value.toInt() in range && value == value.toInt().toDouble()) { "Plate coordinate is out of range" }
                        return value.toInt()
                    }
                    val kind = item[0] as? String ?: error("Unknown plate component")
                    val x = integer(1, 0..999)
                    val y = integer(2, 0..999)
                    val width = integer(3, 1..(1000 - x))
                    val height = integer(4, 1..(1000 - y))
                    val option = item[5] as? String ?: error("Expected a component option")
                    val normalized = when (kind) {
                        "text" -> option.also { require(it.length <= 32 && it.all { c -> c in 'A'..'Z' || c == ' ' }) }
                        "stencil" -> EdgeMarkPattern.decode(option).encode()
                        "barcode" -> option.also { require(it in barcodeStyles) }
                        "number" -> option.also { require(it in frameStyles) }
                        "direction" -> option.also { require(it in directions) }
                        else -> error("Unknown plate component")
                    }
                    require(item.size == 6 || kind == "barcode") { "Only a barcode can repeat" }
                    Component(kind, x, y, width, height, normalized, if (item.size == 7) integer(6, 125..16000) else null)
                }
            }
            return FreeEdgePlate(font, side("top"), side("bottom"))
        }

        fun fromSlots(plate: EdgeComposition, barcode: String, direction: String, topPattern: String, bottomPattern: String): FreeEdgePlate {
            fun side(slots: List<EdgeSlot>, pattern: String): List<List<Any>> = slots.mapNotNull { slot ->
                val kind = if (slot.kind == "text" && pattern.isNotBlank()) "stencil" else slot.kind
                val option = when (kind) {
                    "stencil" -> pattern
                    "number" -> "plain"
                    "barcode" -> barcode.takeIf { it in barcodeStyles } ?: return@mapNotNull null
                    "direction" -> direction.takeIf { it in directions } ?: return@mapNotNull null
                    else -> ""
                }
                val start = (slot.start * 10).toInt()
                listOf(kind, start, 740, ((slot.end * 10).toInt() - start).coerceAtLeast(1), 230, option)
            }
            return read(mapOf("version" to 2, "font" to plate.font, "top" to side(plate.top, topPattern), "bottom" to side(plate.bottom, bottomPattern)))
        }
    }
}
