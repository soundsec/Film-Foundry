package com.filmfoundry.workflow

import com.filmfoundry.kernel.RgbVolume
import com.filmfoundry.kernel.materials.MaterialFamily
import com.filmfoundry.kernel.materials.MaterialView
import com.filmfoundry.kernel.materials.PhoneMaterialKernel
import com.filmfoundry.kernel.materials.PhoneMaterialObserve

/** Pixels owned by the caller. The app does not need the kernel type. */
data class StillPixels(val width: Int, val height: Int, val values: FloatArray)
/** A finished single sheet. Peel-apart keeps the donor sheet until the user peels it off. */
data class MaterialPicture(val image: StillPixels, val peelSheet: StillPixels? = null)

/** Hidden single-shot materials. The code is an easter egg, not a recipe. */
object ExperimentalMaterialAccess {
    const val CODE = "FILMFOUNDRY"
    fun matches(text: String) = text.trim().replace(Regex("\\s+"), "").equals(CODE, ignoreCase = true)
    fun visible(developmentPath: Boolean, unlocked: Boolean) = developmentPath || unlocked
}

/** One still, one material, one observed image. It does not create a roll. */
object ExperimentalMaterialShot {
    const val BASIC_LONG_EDGE = 1280
    data class Choice(val id: String, val zh: String, val en: String, val family: MaterialFamily,
                      val parameters: Map<String, Any?>, val steps: List<Pair<String, Map<String, Any?>>>) {
        val familyId get() = family.id
        fun familyName(zh: Boolean) = when (family) {
            MaterialFamily.PEEL -> if (zh) "撕拉片" else "Peel-apart"
            MaterialFamily.INSTANT -> if (zh) "拍立得" else "Integral instant"
            MaterialFamily.SILVER -> if (zh) "银版" else "Silver plate"
            MaterialFamily.PAPER -> if (zh) "相纸" else "Photographic paper"
            MaterialFamily.WET -> if (zh) "湿版" else "Wet plate"
            MaterialFamily.CYANOTYPE -> if (zh) "蓝晒" else "Cyanotype"
            MaterialFamily.PLATINUM -> if (zh) "铂钯" else "Platinum / palladium"
        }
    }

    val choices: List<Choice> = BuiltinSheetMaterials.choices.flatMap { stock ->
        val extra = when (stock.id) {
            "paper-direct_positive" -> stock.copy(id = "paper-flash", zh = "预闪直接正像纸", en = "Preflashed direct-positive paper",
                parameters = stock.parameters + ("preflash_dose" to .035))
            "cyanotype" -> stock.copy(id = "cyanotype-display", zh = "日照褪蓝", en = "Light-faded cyanotype",
                steps = stock.steps + ("display_fade" to mapOf("seconds" to 14400.0)))
            "platinum" -> stock.copy(id = "platinum-out", zh = "晒出型铂钯", en = "Printing-out platinum/palladium",
                parameters = stock.parameters + mapOf("humidity" to .8, "printout_strength" to 1.0),
                steps = stock.steps.filter { it.first != "develop" })
            else -> null
        }
        listOfNotNull(stock, extra)
    }

    fun rotateClockwise(width: Int, height: Int, rgb: FloatArray, degrees: Int): StillPixels {
        require(rgb.size == width * height * 3)
        val turn = ((degrees % 360) + 360) % 360
        require(turn % 90 == 0) { "Rotation must be a quarter turn" }
        if (turn == 0) return StillPixels(width, height, rgb.copyOf())
        val outW = if (turn == 180) width else height
        val outH = if (turn == 180) height else width
        val out = FloatArray(rgb.size)
        for (y in 0 until height) for (x in 0 until width) {
            val dx: Int
            val dy: Int
            when (turn) {
                90 -> { dx = height - 1 - y; dy = x }
                180 -> { dx = width - 1 - x; dy = height - 1 - y }
                else -> { dx = y; dy = width - 1 - x }
            }
            val from = (y * width + x) * 3
            val to = (dy * outW + dx) * 3
            out[to] = rgb[from]; out[to + 1] = rgb[from + 1]; out[to + 2] = rgb[from + 2]
        }
        return StillPixels(outW, outH, out)
    }

    /** Box-filter the still down to the basic camera's long edge. Values stay in the caller's encoding. */
    fun fit(width: Int, height: Int, rgb: FloatArray, longEdge: Int = BASIC_LONG_EDGE): StillPixels {
        require(longEdge >= 2 && rgb.size == width * height * 3)
        val edge = maxOf(width, height)
        if (edge <= longEdge) return StillPixels(width, height, rgb.copyOf())
        val scale = edge.toDouble() / longEdge
        val outW = maxOf(1, (width / scale).toInt())
        val outH = maxOf(1, (height / scale).toInt())
        val out = FloatArray(outW * outH * 3)
        for (y in 0 until outH) for (x in 0 until outW) {
            val x0 = x * width / outW
            val x1 = maxOf(x0 + 1, (x + 1) * width / outW)
            val y0 = y * height / outH
            val y1 = maxOf(y0 + 1, (y + 1) * height / outH)
            var r = 0.0; var g = 0.0; var b = 0.0; var n = 0
            for (yy in y0 until y1) for (xx in x0 until x1) {
                val i = (yy * width + xx) * 3
                r += rgb[i]; g += rgb[i + 1]; b += rgb[i + 2]; n++
            }
            val o = (y * outW + x) * 3
            out[o] = (r / n).toFloat(); out[o + 1] = (g / n).toFloat(); out[o + 2] = (b / n).toFloat()
        }
        return StillPixels(outW, outH, out)
    }

    fun develop(image: StillPixels, choiceId: String, seed: Long = 1L): MaterialPicture {
        val choice = choices.firstOrNull { it.id == choiceId } ?: error("Unknown experimental material")
        val source = RgbVolume(image.width, image.height, linearRgb = image.values)
        val bodies = PhoneMaterialKernel.form(choice.family, source, choice.parameters, "experimental-${choice.id}", seed, choice.steps).bodies
        val print = bodies.first { it.role != "donor_residue" && it.role != "silver_negative" }
        val cover = bodies.firstOrNull { it.role == "donor_residue" }
        fun pixels(body: com.filmfoundry.interchange.MaterialBody): StillPixels {
            val angle = if (choice.family == MaterialFamily.SILVER) Math.toRadians(25.0) else 0.0
            val observed = PhoneMaterialObserve.observe(body, MaterialView(viewDirection = listOf(kotlin.math.sin(angle), 0.0, kotlin.math.cos(angle))))
            return StillPixels(observed.width, observed.height, observed.linearRgb)
        }
        return MaterialPicture(pixels(print), cover?.let(::pixels))
    }
}
