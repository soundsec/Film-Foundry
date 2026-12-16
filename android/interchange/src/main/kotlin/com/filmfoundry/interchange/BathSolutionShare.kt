package com.filmfoundry.interchange

/** Read the desktop bath definition as data, including coupled and formation-response variants. */
object BathSolutionShare {
    private val reagentActions = mapOf(
        "silver_developer" to "develop_silver", "color_developer" to "develop_color",
        "cd_3" to "develop_color", "cd_4" to "develop_color",
        "iodizing_dye_bleach" to "silver_dye_bleach",
        "rehalogenating_bleach" to "bleach_silver", "reversal_silver_bleach" to "remove_silver",
        "thiosulfate_fixer" to "fix_halide"
    )
    private val rateRanges = mapOf("rate_per_minute" to (0.0..20.0), "q10" to (.1..5.0), "concentration_order" to (.25..4.0),
        "reference_temperature_c" to (0.0..60.0), "activity_remaining" to (0.0..1.0), "hardener_g_l" to (0.0..100.0),
        "hardener_activity_remaining" to (0.0..1.0))
    private val formationRanges = mapOf("granularity_factor" to (0.0..4.0), "grain_radius_factor" to (.25..4.0),
        "grain_clumping_factor" to (.25..4.0), "chemical_fog_factor" to (0.0..4.0))

    fun read(raw: Any?, action: Any? = (raw as? Map<*, *>)?.get("action")): Map<String, Any?> {
        val data = raw as? Map<*, *> ?: error("Expected a bath solution")
        val model = data["model"]
        val registered = model == "bath_solution_v4"
        val role = if (registered) requireNotNull(reagentActions[data["reagent"]]) { "Unknown working-bath reagent" } else action
        require((role in ProcessSteps.actions || role in ProcessSteps.desktopActions) && role !in listOf("activate_remaining_halide", "destroy_dye"))
        require((action == null || action == role) && (data["action"] == role || registered && "action" !in data))
        require(model in listOf("bath_solution_v1", "bath_solution_v2", "bath_solution_v3", "bath_solution_v4")) { "Unknown bath solution model" }
        val allowed = rateRanges.keys + setOf("model", "action") +
            (if (role == "fix_halide") setOf("fix_targets") else emptySet()) +
            (if (model != "bath_solution_v1") setOf("secondary") else emptySet()) +
            (if (model == "bath_solution_v3" || registered) setOf("formation_response") else emptySet()) +
            (if (registered) setOf("reagent") else emptySet()) +
            (if (registered && role == "fix_halide") setOf("fixer_tank") else emptySet()) +
            (if (registered && data["reagent"] == "cd_3") setOf("reversal_carry") else emptySet())
        require(data.keys.all { it in allowed }) { "Unknown bath solution fields" }
        validateNumbers(data, rateRanges)
        validateFixTargets(data)
        val result = data.entries.associate { it.key.toString() to it.value }.toMutableMap()
        result["action"] = role
        if ("reversal_carry" in data) {
            val carry = data["reversal_carry"] as? Map<*, *> ?: error("Expected reversal carryover")
            require(carry.keys == setOf("source_mmol_l", "retained_ml_m2", "half_activation_umol_m2", "wash_exchange_s"))
            require(carry.values.all { it is Number && it.toDouble().isFinite() && it.toDouble() >= 0 })
            fun value(key: String) = (carry[key] as Number).toDouble()
            require(value("half_activation_umol_m2") > 0 && value("wash_exchange_s") > 0)
            require((value("source_mmol_l") * value("retained_ml_m2")).isFinite())
        }
        if ("fixer_tank" in data) {
            val tank = data["fixer_tank"] as? Map<*, *> ?: error("Expected a finite fixer tank")
            val required = setOf("volume_l", "capacity_mg_ag_l", "initial_mg_ag_l", "film_area_m2", "mg_ag_m2_per_pool_unit")
            require(tank.keys.containsAll(required) && tank.keys.all { it in required || it == "exchange_l" })
            fun number(key: String) = (tank[key] as Number).toDouble()
            require(tank.values.all { it is Number && it.toDouble().isFinite() && it.toDouble() >= 0 })
            val volume = number("volume_l")
            require(volume > 0 && number("film_area_m2") > 0 && number("mg_ag_m2_per_pool_unit") > 0)
            require("exchange_l" !in tank || number("exchange_l") <= volume)
            require((volume * number("capacity_mg_ag_l")).isFinite() && (volume * number("initial_mg_ag_l")).isFinite())
            require((number("film_area_m2") * number("mg_ag_m2_per_pool_unit")).isFinite())
        }
        if (model == "bath_solution_v2" || "secondary" in data) {
            require(role in listOf("bleach_silver", "develop_silver"))
            val part = data["secondary"] as? Map<*, *> ?: error("Expected a fixing reaction")
            if (registered) require(part["reagent"] == "thiosulfate_fixer")
            require(part["action"] == "fix_halide" || registered && "action" !in part)
            require(part.keys.all { it == "action" || it == "fix_targets" || registered && it == "reagent" || it in rateRanges && !it.toString().startsWith("hardener_") })
            validateNumbers(part, rateRanges)
            validateFixTargets(part)
            result["secondary"] = part.entries.associate { it.key.toString() to it.value } + ("action" to "fix_halide")
        }
        if (model == "bath_solution_v3" || "formation_response" in data) {
            require(role in listOf("develop_color", "develop_silver"))
            val response = data["formation_response"] as? Map<*, *> ?: error("Expected formation response")
            require(response.keys.all { it in formationRanges })
            validateNumbers(response, formationRanges)
        }
        return result
    }

    private fun validateFixTargets(value: Map<*, *>) {
        if ("fix_targets" !in value) return
        val targets = value["fix_targets"] as? List<*> ?: error("Expected fixing targets")
        require(targets.isNotEmpty() && targets.distinct() == targets &&
            targets.all { it in listOf("halide", "bleached_halide", "non_imaging_salt") })
    }

    private fun validateNumbers(value: Map<*, *>, ranges: Map<String, ClosedFloatingPointRange<Double>>) {
        for ((key, range) in ranges) if (key in value) {
            val n = value[key]
            require(n is Number && n.toDouble() in range) { "$key must be in $range" }
        }
    }
}
