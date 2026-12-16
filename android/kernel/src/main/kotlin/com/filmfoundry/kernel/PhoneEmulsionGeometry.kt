package com.filmfoundry.kernel

import kotlin.math.exp
import kotlin.math.expm1
import kotlin.math.sqrt

/** The originating emulsion owns this response, including after cross-processing. */
@ConsistentCopyVisibility
data class PhoneReliefResponse private constructor(
    val retention: Double, val layerUm: Double, val roughness: Double, val dryingTau: Double,
) {
    fun record() = mapOf("model" to MODEL, "retention" to retention, "layer_um" to layerUm,
        "roughness" to roughness, "drying_tau_s" to dryingTau)

    companion object {
        private const val MODEL = "emulsion_relief_response_v1"
        private val keys = setOf("model", "retention", "layer_um", "roughness", "drying_tau_s")

        fun parse(value: Any?): PhoneReliefResponse? {
            val raw = value as? Map<*, *> ?: return null
            if (raw["model"] != MODEL || "retention" !in raw || !keys.containsAll(raw.keys)) return null
            fun number(key: String, fallback: Double, min: Double, max: Double): Double? =
                if (key !in raw) fallback else (raw[key] as? Number)?.toDouble()?.takeIf { it in min..max }
            return PhoneReliefResponse(
                number("retention", 0.0, 0.0, 1.0) ?: return null,
                number("layer_um", 2.0, .05, 50.0) ?: return null,
                number("roughness", .08, .025, 1.0) ?: return null,
                number("drying_tau_s", 120.0, 1.0, 86400.0) ?: return null,
            )
        }

        fun stock(film: Map<*, *>, source: Map<*, *>): PhoneReliefResponse? {
            film["relief_response"]?.let { return parse(it) }
            val process = film["medium_process"] ?: source["medium_process"]
            val slide = if (process == null) (film["image_polarity"] ?: source["image_polarity"]) == "positive"
                else process == "positive" || process == "reversal" || process == "slide"
            return PhoneReliefResponse(if (slide) .20 else .04, 2.0, .08, 120.0)
        }
    }
}

/** Reduced hydration history. Pool equivalents match the desktop dry layer contract. */
internal class PhoneEmulsionGeometry(
    private val response: PhoneReliefResponse, private val layers: Int,
    film: Map<String, Any?>, develop: Map<String, Any?>, minutes: Float,
    steps: List<Map<String, Any?>>,
) {
    private val process = film["process_response"] as? Map<*, *>
    private val hard = ((process?.get("initial_hardening") as? Number)?.toDouble() ?: .4).coerceIn(0.0, 1.0)
    private val hydration = ((process?.get("hydration_s") as? Number)?.toDouble() ?: 30.0).coerceIn(.01, 10000.0)
    private val durations = steps.mapNotNull { (it["time_min"] as? Number)?.toDouble() }
    private val wet = 60.0 * (if (durations.isEmpty()) minutes.toDouble() else durations.sum())
    private val dry = if ("emulsion_dry_s" !in develop) 600.0 else
        requireNotNull((develop["emulsion_dry_s"] as? Number)?.toDouble()?.takeIf { it in 0.0..86400.0 }) {
            "emulsion_dry_s must be in 0..86400"
        }
    private val uptake = -expm1(-wet / hydration)
    private val swelling = .55 * (1 - hard) * uptake
    private val retained = exp(-dry / response.dryingTau)
    private val shrink = swelling * (1 - retained)
    private val nominal = response.layerUm * layers
    private val alpha = minOf(1.0, response.roughness + .02 * hard)

    fun record() = mapOf(
        "model" to "gelatin_layer_relaxation_v1", "channels" to listOf("thickness_um", "ggx_alpha"),
        "layers" to layers, "wet_seconds" to wet, "wet_source" to if (durations.isEmpty()) "recipe_time" else "phone_step_durations",
        "hardening" to hard, "hydration_s" to hydration, "dry_seconds" to dry, "dry_tau_s" to response.dryingTau,
        "uptake" to uptake, "residual_water_fraction" to retained, "nominal_gelatin_um_per_layer" to response.layerUm,
        "relief_retention" to response.retention, "volume_um_per_equivalent" to mapOf(
            "dye" to 1.0, "metallic_silver" to .18, "halide" to .50, "bleached_halide" to .50),
        "neutral_rebate" to false, "calibration" to "hypothesis",
    )

    // Use the two output slots as running load and squared inter-layer mismatch.
    fun accumulate(out: FloatArray, pixel: Int, layer: Int, dye: Float, silver: Float, halide: Float, bleached: Float, fraction: Float) {
        val i = 2 * pixel
        val load = dye + .18f * silver + .50f * (halide + bleached)
        if (layer > 0) {
            val delta = load - out[i] / layer
            out[i + 1] += delta * delta * layer / (layer + 1)
        }
        out[i] += load
        if (layer + 1 == layers) {
            val mismatch = sqrt(out[i + 1] / layers) * response.retention
            val volume = nominal * fraction + out[i] * response.retention
            out[i] = (volume * (1 + swelling * retained) - .35 * shrink * mismatch).coerceAtLeast(0.0).toFloat()
            out[i + 1] = (alpha + (.04 + .18 * shrink) * mismatch).coerceIn(.025, 1.0).toFloat()
        }
    }
}
