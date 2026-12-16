package com.filmfoundry.kernel

import kotlin.math.*

/** Shared, immutable transfer tables. Interpolate inside the measured
 * interval and use the analytical expression outside it. */
internal class DensityCurve(private val evaluate: (Double) -> Double) {
    private val values = FloatArray(2049) { evaluate(it / 512.0).toFloat() }
    fun at(density: Float): Float {
        if (density !in 0f..4f) return evaluate(density.toDouble()).toFloat()
        val x = density * 512f
        val i = min(x.toInt(), 2047)
        return values[i] + (values[i+1] - values[i]) * (x-i)
    }
}

/** The coloured support interacts with the image dye before grain or deposits.
 * Return the change from additive optical density for each observing band. */
internal class PhoneDyeSupport(
    private val absorption: Array<FloatArray>, private val floor: FloatArray,
    base: FloatArray, overlap: Array<FloatArray>, private val strength: Float
) {
    private val reference = Array(3) { c ->
        val sum = overlap[c].sum().coerceAtLeast(1e-6f)
        FloatArray(3) { overlap[c][it] / sum }
    }
    private val weighted = Array(3) { c ->
        val w = FloatArray(3) { reference[c][it] * 10f.pow(-base[it]) }
        val sum = w.sum().coerceAtLeast(1e-6f)
        FloatArray(3) { w[it] / sum }
    }
    private fun dot(row: FloatArray, v: FloatArray) = row[0]*v[0]+row[1]*v[1]+row[2]*v[2]

    fun clearBase(additive: FloatArray): FloatArray {
        val change=FloatArray(3)
        correction(FloatArray(3),FloatArray(3),change)
        return FloatArray(3) { additive[it]+change[it] }
    }

    fun correction(dye: FloatArray, light: FloatArray, change: FloatArray) {
        for (c in 0..2) {
            val density = (floor[c] + dot(absorption[c], dye)).coerceAtLeast(0f)
            change[c] = density
            light[c] = transmission.at(density)
        }
        for (c in 0..2) {
            val ratio = dot(weighted[c],light) / dot(reference[c],light).coerceAtLeast(1e-6f)
            val d = change[c]
            val log = if (ratio in .5f..4f) logRatio.at(ratio) else log10(ratio.coerceIn(1e-4f,1e4f))
            change[c] = (d - strength * log).coerceIn(0f,6f) - d
        }
    }
    companion object {
        private val transmission = DensityCurve { 10.0.pow(-it) }
        private val logRatio = DensityCurve { log10(max(1e-4,it)) }
    }
}

/** Two selective wet exposures followed by activation of the remaining halide.
 * All three records keep their own first silver and cyan until the second light.
 * The output is in developer order (first colour, second colour, final colour). */
internal class PhoneWetCoupling(
    firstLight: DoubleArray, secondLight: DoubleArray, private val cyanBlueDensity: Float,
    private val fogDose: Double
) {
    val firstFog = (-expm1(-fogDose)).toFloat()
    private fun response(dose: Double) =
        if (dose == 0.0) null else DensityCurve { -expm1(-dose * 10.0.pow(-it) - fogDose) }
    private val cyan = Array(3) { response(firstLight[it]) }
    private val yellow = Array(3) { response(secondLight[it]) }

    fun compose(remaining: FloatArray, amounts: FloatArray, fractions: FloatArray) {
        val redSilver = (1f - remaining[0]).coerceAtLeast(0f) / 3f
        fractions[0] = cyan[0]?.at(.5f * redSilver) ?: firstFog
        if (cyan[1]==null && cyan[2]==null) {
            fractions[1]=firstFog
            fractions[2]=firstFog
        } else {
            val greenSilver=(1f - remaining[1]).coerceAtLeast(0f) / 3f
            fractions[1]=cyan[1]?.at(redSilver + .5f * greenSilver) ?: firstFog
            fractions[2]=cyan[2]?.at(redSilver + greenSilver + .5f*((1f-remaining[2]).coerceAtLeast(0f)/3f)) ?: firstFog
        }
        var through = 0f
        var c = 0f
        var y = 0f
        var m = 0f
        for (l in 2 downTo 0) {
            val formed = remaining[l] * fractions[l]
            val layer = (1f - remaining[l] + formed) / 3f + formed * cyanBlueDensity
            val activation = yellow[l]?.at(through + .5f * layer) ?: firstFog
            through += layer
            val first = amounts[l] * fractions[l]
            val left = amounts[l] - first
            val second = left * activation
            c += first
            y += second
            m += left - second
        }
        amounts[0] = c
        amounts[1] = y
        amounts[2] = m
    }
}
