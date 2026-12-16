package com.filmfoundry.kernel

import kotlin.math.ln
import kotlin.math.max
import kotlin.math.pow

// Shared by scanning and factory lamps. Tanner Helland fit, see THIRD_PARTY_NOTICES.md.
internal fun colorTemperatureRgb(temperatureK: Float): FloatArray {
    val temp = temperatureK.coerceIn(1000f, 40000f) / 100f
    val red: Float
    val green: Float
    val blue: Float
    if (temp <= 66f) {
        red = 255f
        green = (99.4708025861 * ln(max(temp, 1e-6f).toDouble()) - 161.1195681661).toFloat()
        blue = if (temp <= 19f) {
            0f
        } else {
            (138.5177312231 * ln(max(temp - 10f, 1e-6f).toDouble()) - 305.0447927307).toFloat()
        }
    } else {
        red = (329.698727446 * (temp - 60.0).pow(-0.1332047592)).toFloat()
        green = (288.1221695283 * (temp - 60.0).pow(-0.0755148492)).toFloat()
        blue = 255f
    }
    val r = red.coerceIn(0f, 255f)
    val g = green.coerceIn(0f, 255f)
    val b = blue.coerceIn(0f, 255f)
    val peak = max(r, max(g, b)).coerceAtLeast(1e-6f)
    return floatArrayOf(r / peak, g / peak, b / peak)
}
