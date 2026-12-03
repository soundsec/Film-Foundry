package com.filmfoundry.interchange

/** Read the desktop bath definition as data, including coupled and formation-response variants. */
object BathSolutionShare {
    private val rateRanges = mapOf("rate_per_minute" to (0.0..20.0), "q10" to (.1..5.0),
        "reference_temperature_c" to (0.0..60.0), "activity_remaining" to (0.0..1.0), "hardener_g_l" to (0.0..100.0))
    private val formationRanges = mapOf("granularity_factor" to (0.0..4.0), "grain_radius_factor" to (.25..4.0),
        "grain_clumping_factor" to (.25..4.0), "chemical_fog_factor" to (0.0..4.0))

    fun read(raw: Any?, action: Any? = (raw as? Map<*, *>)?.get("action")): Map<String, Any?> {
        val data = raw as? Map<*, *> ?: error("Expected a bath solution")
        require(action in ProcessSteps.actions && action !in listOf("activate_remaining_halide", "destroy_dye") && data["action"] == action)
        val model = data["model"]
        require(model in listOf("bath_solution_v1", "bath_solution_v2", "bath_solution_v3")) { "Unknown bath solution model" }
        val allowed = rateRanges.keys + setOf("model", "action") +
            (if (model != "bath_solution_v1") setOf("secondary") else emptySet()) +
            (if (model == "bath_solution_v3") setOf("formation_response") else emptySet())
        require(data.keys.all { it in allowed }) { "Unknown bath solution fields" }
        validateNumbers(data, rateRanges)
        if (model == "bath_solution_v2" || "secondary" in data) {
            require(action in listOf("bleach_silver", "develop_silver"))
            val part = data["secondary"] as? Map<*, *> ?: error("Expected a fixing reaction")
            require(part["action"] == "fix_halide" && part.keys.all { it == "action" || it in rateRanges && it != "hardener_g_l" })
            validateNumbers(part, rateRanges)
        }
        if (model == "bath_solution_v3") {
            require(action in listOf("develop_color", "develop_silver"))
            val response = data["formation_response"] as? Map<*, *> ?: error("Expected formation response")
            require(response.keys.all { it in formationRanges })
            validateNumbers(response, formationRanges)
        }
        return data.entries.associate { it.key.toString() to it.value }
    }

    private fun validateNumbers(value: Map<*, *>, ranges: Map<String, ClosedFloatingPointRange<Double>>) {
        for ((key, range) in ranges) if (key in value) {
            val n = value[key]
            require(n is Number && n.toDouble() in range) { "$key must be in $range" }
        }
    }
}
