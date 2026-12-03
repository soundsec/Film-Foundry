package com.filmfoundry.interchange

/** Desktop coating definitions are portable data. A phone exposure freezes an effective record. */
object CoatingStack {
    const val MODEL = "ordered_coatings_v1"

    fun read(raw: Any?): Map<String, Any?>? {
        if (raw == null) return null
        val stack = raw as? Map<*, *> ?: error("Expected an ordered coating stack")
        require(stack["model"] == MODEL && stack.keys.all { it in setOf("model", "layers", "mode", "exposure_basis", "independent_grain") })
        require("mode" !in stack || stack["mode"] in listOf("ordered", "reduced"))
        require(!stack.containsKey("independent_grain") || stack["independent_grain"] is Boolean)
        val basis = if ("exposure_basis" in stack) stack["exposure_basis"] else "physical"
        require(basis in listOf("stock", "physical"))
        val rows = stack["layers"] as? List<*> ?: error("Expected ordered coating rows")
        val ids = mutableSetOf<String>()
        var supports = 0
        var emulsions = 0
        for (entry in rows) {
            val row = entry as? Map<*, *> ?: error("Expected a coating row")
            val id = row["id"] as? String ?: error("A coating ID is required")
            require(id.isNotBlank() && ids.add(id)) { "Each coating needs a unique ID" }
            val density = if ("density_rgb" in row) rgb(row["density_rgb"]) else listOf(0.0, 0.0, 0.0)
            val allowed = mutableSetOf("id", "kind", "density_rgb")
            when (row["kind"]) {
                "support" -> require(++supports == 1 && basis == "physical" && density.all { it == 0.0 })
                "filter" -> allowed.add("spectrum")
                "emulsion" -> {
                    emulsions++
                    allowed.addAll(listOf("record", "speed_ev", "amount", "development_rate", "coupler_fraction", "sensitivity_rgb", "band_nm", "spectrum"))
                    require(row["record"] in listOf("R", "G", "B"))
                    for ((key, range) in mapOf("speed_ev" to (-24.0..24.0), "amount" to (.0001..32.0),
                        "development_rate" to (0.0..8.0), "coupler_fraction" to (0.0..1.0))) {
                        if (key in row) number(row[key], range)
                    }
                    row["sensitivity_rgb"]?.let(::rgb)
                    if ("band_nm" in row) {
                        val band = row["band_nm"] as? List<*> ?: error("Expected a passband")
                        require(basis == "physical" && row["sensitivity_rgb"] == null && band.size == 2)
                        val ends = band.map { number(it, 380.0..780.0) }
                        require(ends.all { it % 5 == 0.0 } && ends[0] < ends[1])
                    }
                }
                else -> error("Unknown coating kind")
            }
            if ("spectrum" in row) {
                require(basis == "physical" && "band_nm" !in row)
                val points = row["spectrum"] as? List<*> ?: error("Expected spectral points")
                require(points.size in 2..81)
                val wavelengths = points.map { point ->
                    require(point is List<*> && point.size == 2)
                    number(point[1], 0.0..1.0)
                    number(point[0], 380.0..780.0)
                }
                require(wavelengths.first() == 380.0 && wavelengths.last() == 780.0 && wavelengths.zipWithNext().all { (a, b) -> a < b })
            }
            require(row.keys.all { it in allowed }) { "Unknown coating fields" }
        }
        require(emulsions > 0) { "The stack needs at least one emulsion" }
        return stack.entries.associate { it.key.toString() to it.value }
    }

    fun effectiveFilm(film: Map<String, Any?>): Map<String, Any?> {
        val stack = read(film["coating_stack"]) ?: return film
        return film + ("coating_stack" to (stack - "independent_grain" + ("mode" to "reduced")))
    }

    private fun number(value: Any?, range: ClosedFloatingPointRange<Double>): Double {
        require(value is Number && value.toDouble() in range) { "Expected a number in $range" }
        return value.toDouble()
    }

    private fun rgb(value: Any?): List<Double> {
        require(value is List<*> && value.size == 3) { "Expected three RGB values" }
        return value.map { number(it, 0.0..32.0) }
    }
}
