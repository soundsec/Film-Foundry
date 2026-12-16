package com.filmfoundry.interchange

/** FFPL2 measures a factory pitch and each rebate in 1000 design units. */
class FreeEdgePlate private constructor(val font: String, val top: List<Component>, val bottom: List<Component>) {
    val printFields=(top+bottom).filter { it.kind=="field" }.map { it.option }.toSet()

    data class Component(val kind: String, val x: Int, val y: Int, val width: Int, val height: Int, val option: String,
                         val repeat: Int? = null, val printOptions: Map<String, Any>? = null) {
        fun record(): List<Any> = listOf(kind, x, y, width, height, option) + listOfNotNull(repeat, printOptions)

        fun digits(batch: Int,owner: Int): String {
            val code=FilmEdgeCode.payload(batch,owner)
            return when(printOptions?.get("source")) {
                "custom" -> printOptions.getValue("digits") as String
                "batch" -> code.take(4)
                "frame" -> code.takeLast(4)
                else -> code
            }
        }
        val quiet get()=(printOptions?.get("quiet") as? Number)?.toInt() ?: 10
        /** Center only complete modules (including both quiet zones). Units are 1/1000 of a pitch. */
        fun printedWidth(pitchMm: Double): Double {
            val length=(printOptions?.get("length_mm") as? Number)?.toDouble() ?: return width.toDouble()
            val module=(printOptions.getValue("module_mm") as Number).toDouble()
            val symbol=if(option=="code128c") FilmEdgeCode.modules(digits(0,0).length,quiet) else 1
            val n=kotlin.math.floor(minOf(width*pitchMm/1000,length)/(symbol*module)+1e-9)
            return n*symbol*module*1000/pitchMm
        }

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
        private val fields = FrameExposure.fields
        fun pitchMm(format: String,paired: Boolean)=when(format) {
            "110" -> 17.0
            "half","half_frame" -> if(paired) 36.0 else 18.0
            "120","6x6" -> 56.0
            "6x4.5" -> 41.5
            "6x7" -> 69.0
            "6x9" -> 82.6
            else -> 36.0
        }

        /** Match the desktop FFPL2 print settings without substituting the mobile barcode. */
        private fun printOptions(raw: Any?, style: String): Map<String, Any> {
            require(raw is Map<*, *>) { "Expected barcode settings" }
            val result = mutableMapOf<String, Any>()
            if ("length_mm" in raw || "module_mm" in raw) {
                val length = raw["length_mm"]
                val module = raw["module_mm"]
                require(length is Number && length.toDouble() in 0.1..100.0) { "Invalid barcode length" }
                require(module is Number && module.toDouble() in 0.01..1.0) { "Invalid barcode module" }
                result["length_mm"] = length
                result["module_mm"] = module
            }
            if (style == "code128c") {
                val source = raw["source"]
                val quiet = raw["quiet"]
                require(source is String && source in setOf("batch_frame", "batch", "frame", "custom")) { "Invalid barcode source" }
                require(quiet is Number && quiet.toDouble() == quiet.toInt().toDouble() && quiet.toInt() in 10..32) { "Invalid quiet zone" }
                result["source"] = source
                result["quiet"] = quiet.toInt()
                if (source == "custom") {
                    val digits = raw["digits"]
                    require(digits is String && digits.length in 2..32 && digits.length % 2 == 0 && digits.all { it in '0'..'9' }) {
                        "Code 128 C requires 2–32 ASCII digits in pairs"
                    }
                    result["digits"] = digits
                }
            } else require(style in setOf("blocks", "staggered_blocks", "paired_blocks") && result.isNotEmpty()) {
                "Expected a fixed-length track"
            }
            require(result.keys == raw.keys) { "Unexpected barcode parameter" }
            return result
        }

        fun decode(text: String): FreeEdgePlate {
            val value = text.trim()
            require(value.length <= 120000 && value.startsWith("FFPL2:")) { "Expected an FFPL2 plate code" }
            return read(RecipeJson.objectMap(value.substring(6)))
        }

        fun read(raw: Map<*, *>): FreeEdgePlate {
            val font = raw["font"] as? String ?: error("Plate requires a font")
            require(raw.keys == setOf("version", "font", "top", "bottom") && (raw["version"] as? Number)?.toDouble() == 2.0
                && font in listOf("grid", "sans", "rounded", "print_sans")) { "Invalid FFPL2 plate header" }
            fun side(name: String): List<Component> {
                val items = raw[name] as? List<*> ?: error("Expected plate components")
                require(items.size <= 40) { "Each rebate supports up to 40 components" }
                return items.map { item ->
                    require(item is List<*> && item.size in 6..8) { "Expected a plate component with optional repeat and print settings" }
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
                        "field" -> option.also { require(it in fields) { "Invalid exposure field" } }
                        "number" -> option.also { require(it in frameStyles) }
                        "direction" -> option.also { require(it in directions) }
                        else -> error("Unknown plate component")
                    }
                    require(item.size == 6 || kind == "barcode") { "Only a barcode can repeat" }
                    Component(kind, x, y, width, height, normalized,
                        if (item.size >= 7) integer(6, 125..16000) else null,
                        if (item.size == 8) printOptions(item[7], normalized) else null)
                }
            }
            return FreeEdgePlate(font, side("top"), side("bottom"))
        }

        fun fromSlots(plate: EdgeComposition, barcode: String, direction: String, topPattern: String, bottomPattern: String): FreeEdgePlate {
            fun side(slots: List<EdgeSlot>, pattern: String, y: Int): List<List<Any>> = slots.mapNotNull { slot ->
                val kind = if (slot.kind == "text" && pattern.isNotBlank()) "stencil" else slot.kind
                val option = when (kind) {
                    "stencil" -> pattern
                    "number" -> "plain"
                    "barcode" -> barcode.takeIf { it in barcodeStyles } ?: return@mapNotNull null
                    "direction" -> direction.takeIf { it in directions } ?: return@mapNotNull null
                    else -> ""
                }
                val start = (slot.start * 10).toInt()
                listOf(kind, start, y, ((slot.end * 10).toInt() - start).coerceAtLeast(1), 230, option)
            }
            return read(mapOf("version" to 2, "font" to plate.font, "top" to side(plate.top, topPattern,30), "bottom" to side(plate.bottom, bottomPattern,740)))
        }
    }
}
