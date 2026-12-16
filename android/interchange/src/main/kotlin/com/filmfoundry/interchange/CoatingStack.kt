package com.filmfoundry.interchange

/** Desktop coating definitions are portable data. A phone exposure freezes an effective record. */
object CoatingStack {
    const val MODEL = "ordered_coatings_v1"
    private val desktopFields = setOf("reflectance_rgb", "masking_coupler", "preloaded_dyes", "non_imaging",
        "iodide_mole_fraction", "dissolution_factor", "bleach_donor_to", "bleach_transmission", "rear_return_absorber")

    fun requiresDesktop(raw: Any?): Boolean =
        ((raw as? Map<*, *>)?.get("layers") as? List<*>)?.any { layer ->
            layer is Map<*, *> && layer.keys.any { it in desktopFields }
        } == true

    fun read(raw: Any?): Map<String, Any?>? {
        if (raw == null) return null
        val stack = raw as? Map<*, *> ?: error("Expected an ordered coating stack")
        require(stack["model"] == MODEL && stack.keys.all { it in setOf("model", "layers", "mode", "exposure_basis", "independent_grain") })
        require("mode" !in stack || stack["mode"] in listOf("ordered", "reduced"))
        require(!stack.containsKey("independent_grain") || stack["independent_grain"] is Boolean)
        val basis = if ("exposure_basis" in stack) stack["exposure_basis"] else "physical"
        require(basis in listOf("stock", "physical"))
        val rows = (stack["layers"] as? List<*>)?.map {
            it as? Map<*, *> ?: error("Expected a coating row")
        } ?: error("Expected ordered coating rows")
        val physical = basis == "physical"
        val ordered = physical && stack["mode"] != "reduced"
        val absorptions = mutableMapOf<String, List<Double>>()
        val ids = mutableSetOf<String>()
        var supports = 0
        var emulsions = 0
        for ((index, row) in rows.withIndex()) {
            val id = row["id"] as? String ?: error("A coating ID is required")
            require(id.isNotBlank() && ids.add(id)) { "Each coating needs a unique ID" }
            val density = if ("density_rgb" in row) rgb(row["density_rgb"]) else listOf(0.0, 0.0, 0.0)
            val allowed = mutableSetOf("id", "kind", "density_rgb")
            when (row["kind"]) {
                "support" -> {
                    require(++supports == 1 && physical && density.all { it == 0.0 })
                    allowed.add("reflectance_rgb")
                    if ("reflectance_rgb" in row) require(index == rows.lastIndex && rgb(row["reflectance_rgb"]).all { it <= 1.0 }) {
                        "A reflective support must be last and have a reflectance in 0–1"
                    }
                }
                "filter" -> {
                    allowed.addAll(listOf("spectrum", "non_imaging", "rear_return_absorber", "bleach_transmission"))
                    if ("non_imaging" in row) {
                        require(physical)
                        val spec = row["non_imaging"] as? Map<*, *> ?: error("Expected non-imaging coating")
                        val vectors = setOf("silver_density_rgb", "salt_density_rgb", "permanent_density_rgb")
                        require(spec.keys.filterNot { it == "deposition_pore" }.toSet() == vectors + "initial_silver")
                        number(spec["initial_silver"], 0.0..32.0)
                        vectors.forEach { rgb(spec[it]) }
                        if ("deposition_pore" in spec) require(ordered && listOf(index - 1, index + 1).any { i ->
                            val neighbor = rows.getOrNull(i)
                            neighbor?.get("kind") == "emulsion" && neighbor["id"] == spec["deposition_pore"]
                        }) { "A deposition pore must be an adjacent emulsion" }
                        allowed.add("bleach_donor_to")
                    }
                    if ("bleach_transmission" in row) {
                        require(ordered)
                        number(row["bleach_transmission"], 0.0..1.0)
                    }
                    if ("rear_return_absorber" in row) {
                        require(row["rear_return_absorber"] is Boolean)
                        if (row["rear_return_absorber"] == true) require(physical && density.distinct().size == 1 &&
                            "spectrum" !in row && rows.subList(index + 1, rows.size).none { it["kind"] == "emulsion" })
                    }
                }
                "emulsion" -> {
                    emulsions++
                    allowed.addAll(listOf("record", "speed_ev", "amount", "development_rate", "coupler_fraction", "sensitivity_rgb", "band_nm", "spectrum"))
                    require(row["record"] in listOf("R", "G", "B"))
                    for ((key, range) in mapOf("speed_ev" to (-24.0..24.0), "amount" to (.0001..32.0),
                        "development_rate" to (0.0..8.0), "coupler_fraction" to (0.0..1.0))) {
                        if (key in row) number(row[key], range)
                    }
                    row["sensitivity_rgb"]?.let(::rgb)
                    allowed.addAll(listOf("masking_coupler", "preloaded_dyes", "bleach_donor_to", "iodide_mole_fraction", "dissolution_factor"))
                    if ("iodide_mole_fraction" in row) number(row["iodide_mole_fraction"], 0.0..1.0)
                    if ("dissolution_factor" in row) {
                        require(ordered)
                        number(row["dissolution_factor"], 0.0..1.0)
                    }
                    if ("masking_coupler" in row) {
                        val spec = row["masking_coupler"] as? Map<*, *> ?: error("Expected a masking coupler")
                        require(physical && spec.keys == setOf("fraction", "density_rgb") &&
                            number(spec["fraction"], 0.0..1.0) > 0 && rgb(spec["density_rgb"]).any { it > 0 } &&
                            (row["coupler_fraction"] as? Number)?.toDouble() != 0.0) { "Invalid masking coupler" }
                    }
                    if ("preloaded_dyes" in row) {
                        val dyes = row["preloaded_dyes"] as? Map<*, *> ?: error("Expected named preloaded dyes")
                        require(physical && dyes.isNotEmpty())
                        for ((name, supply) in dyes) {
                            require(name is String && name.matches(Regex("[A-Za-z0-9_-]{1,80}")))
                            require(supply is Map<*, *> && supply.keys == setOf("equivalents_per_unit", "density_rgb"))
                            number(supply["equivalents_per_unit"], 0.0..32.0)
                            val absorption = rgb(supply["density_rgb"])
                            require(absorptions.getOrPut(name) { absorption } == absorption) { "Conflicting dye absorption" }
                        }
                    }
                    if ("band_nm" in row) {
                        val band = row["band_nm"] as? List<*> ?: error("Expected a passband")
                        require(basis == "physical" && row["sensitivity_rgb"] == null && band.size == 2)
                        val ends = band.map { number(it, 380.0..780.0) }
                        require(ends.all { it % 5 == 0.0 } && ends[0] < ends[1])
                    }
                }
                else -> error("Unknown coating kind")
            }
            if ("bleach_donor_to" in row) {
                val direction = row["bleach_donor_to"]
                require(ordered && direction in listOf("next", "previous"))
                val stride = if (direction == "next") 1 else -1
                var target = index + stride
                while (rows.getOrNull(target)?.get("kind") == "filter") target += stride
                require(rows.getOrNull(target)?.get("kind") == "emulsion") { "Expected an emulsion on the receiving side" }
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
        require(!requiresDesktop(stack)) { "此涂层需要在桌面制备 / These coatings require desktop formation" }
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
