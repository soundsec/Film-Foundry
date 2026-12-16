package com.filmfoundry.workflow

import com.filmfoundry.interchange.PhoneMaterialPhenomena

/** New-roll defaults only; never applied to an existing roll or latent. */
object PhoneMaterialDefaults {
    const val REVISION=PhoneMaterialPhenomena.SAMPLED_OPTICS
    /** Stock-picker previews describe a newly loaded lightweight roll, never migrate an existing roll. */
    fun previewCaptureSettings(): Map<String,Any?> = mapOf(
        "spatial_effects_revision" to REVISION,"material_model" to com.filmfoundry.interchange.PhoneProcessModels.CURRENT,
        com.filmfoundry.interchange.PhoneFormationProfile.ROLL_SETTING to com.filmfoundry.interchange.PhoneFormationProfile.LIGHTWEIGHT,
        com.filmfoundry.interchange.PhoneMaterialPhenomena.ROLL_SETTING to com.filmfoundry.interchange.PhoneMaterialPhenomena.CURRENT)
    /** One captured integration window only; multiple exposures cannot share a made-up shutter time. */
    fun withCaptureDuration(recipe: Map<String,Any?>,record: Map<String,Any?>): Map<String,Any?> {
        if(!com.filmfoundry.interchange.PhoneFormationProfile.hasTimeResponse(recipe[com.filmfoundry.interchange.PhoneFormationProfile.OPTION])) return recipe
        val exposure=(recipe["exposure"] as? Map<*,*>)?.entries?.associate {it.key.toString() to it.value}.orEmpty()
        if(exposure.containsKey("duration_seconds") || (record["frame_count"] as? Number)?.toInt()!=1) return recipe
        val ns=(record["exposure_time_ns"] as? Number)?.toLong() ?: return recipe
        if(ns<=0 || ns>86_400_000_000_000L)return recipe
        return recipe+("exposure" to (exposure+("duration_seconds" to ns/1_000_000_000.0)))
    }
    /** Loading controls modify a stock's character; Natural retains its own strength. */
    fun withLevels(film: Map<String,Any?>,grain: Int,mtf: Int,halo: Int,size: Double): Map<String,Any?> {
        require(grain in 0..3 && mtf in 0..2 && halo in 0..2)
        fun strength(key: String,standard: Double,multiplier: Double,limit: Double): Double {
            val base=(film[key] as? Number)?.toDouble() ?: standard
            require(base.isFinite() && base in 0.0..limit) { "Invalid $key" }
            if(multiplier==0.0) return 0.0
            if(multiplier==1.0) return base
            return ((if(base==0.0) standard else base)*multiplier).coerceAtMost(limit)
        }
        val grainMultiplier=listOf(0.0,.48,1.0,2.0)[grain]
        val values=mutableMapOf<String,Any?>(
            "grain_strength" to strength("grain_strength",.025,grainMultiplier,.25),
            // Natural inherits the desktop stock default. Keep the existing
            // Soft preset's gain for materials with an explicit strength.
            "emulsion_mtf_strength" to strength("emulsion_mtf_strength",if(mtf==1) .25 else .22,listOf(0.0,1.0,.5/.22)[mtf],1.0),
            "halation_strength" to strength("halation_strength",.12,listOf(0.0,1.0,2.5)[halo],2.0))
        // Grain Off must also disable a stock's independent retained-silver grain.
        if(film.containsKey("silver_grain_strength")) {
            val silver=(film["silver_grain_strength"] as Number).toDouble()
            require(silver.isFinite() && silver in 0.0..0.5)
            values["silver_grain_strength"]=(silver*grainMultiplier).coerceAtMost(.5)
        }
        return withEffects(film,.25,.12,size)+values
    }
    fun withEffects(film: Map<String,Any?>,mtf: Double,halo: Double,size: Double): Map<String,Any?> {
        require(mtf in 0.0..1.0 && halo in 0.0..2.0 && size in .1..8.0)
        val defaults=mapOf("grain_scales" to listOf(.0012*size,.0035*size,.010*size),"grain_scale_weights" to listOf(.70,.22,.08),
            "emulsion_mtf_strength" to mtf,"emulsion_blur_radius" to .0012,
            "halation_strength" to halo,"halation_threshold" to .72,"halation_softness" to .18,
            "halation_core_radius" to .004,"halation_outer_radius" to .018,"halation_core_mix" to .62)
        var result=defaults+film
        if(mtf == 0.0) result=result+("emulsion_mtf_strength" to 0.0)
        if(halo == 0.0) result=result+("halation_strength" to 0.0)
        if(size != 1.0 && film["grain_scales"] is List<*>) result=result+("grain_scales" to (film["grain_scales"] as List<*>).map { (it as Number).toDouble()*size })
        return result
    }
    fun exposureRecipe(film: Map<String,Any?>,captureSettings: Map<String,Any?>): Map<String,Any?> {
        val revision = captureSettings["spatial_effects_revision"]
        var base: Map<String,Any?> =if(revision == REVISION) mapOf("film" to film, PhoneMaterialPhenomena.OPTICS_OPTION to REVISION)
            else if (revision == PhoneMaterialPhenomena.BOX_OPTICS) mapOf("film" to film)
            else mapOf("film" to (film-"grain_scales"-"grain_scale_weights"),"enable_mtf" to false,"enable_halation" to false)
        if(captureSettings[com.filmfoundry.interchange.PhoneMaterialPhenomena.ROLL_SETTING]==com.filmfoundry.interchange.PhoneMaterialPhenomena.CURRENT)
            base=base+(com.filmfoundry.interchange.PhoneMaterialPhenomena.EXPOSURE_OPTION to com.filmfoundry.interchange.PhoneMaterialPhenomena.CURRENT)
        base=base+captureSettings.filterKeys { it=="film_border" }
        captureSettings["film_side"]?.let { side ->
            require(side == "base" || side == "emulsion")
            if (side == "base") base=base+("exposure" to captureSettings.filterKeys { it=="film_side" || it=="rear_optics" })
        }
        com.filmfoundry.interchange.PhoneFormationProfile.validate(captureSettings[com.filmfoundry.interchange.PhoneFormationProfile.ROLL_SETTING])?.let {
            base=base+(com.filmfoundry.interchange.PhoneFormationProfile.OPTION to it)
        }
        captureSettings[com.filmfoundry.interchange.PhoneGrainModels.ROLL_SETTING]?.let {
            require(it==com.filmfoundry.interchange.PhoneGrainModels.LAYERED)
            base=base+(com.filmfoundry.interchange.PhoneGrainModels.EXPOSURE_OPTION to it)
        }
        val model=captureSettings["material_model"]
        val format = captureSettings["format"]?.toString() ?: "135"
        // Equal long edges do not identify a gate (6x4.5 and 6x6 both use 56 mm).
        val gate = if (film["halide_pattern"] == null) emptyMap() else
            mapOf("frame_size" to when (format) { "135" -> "35mm"; "half" -> "half_frame"; else -> format })
        if (!com.filmfoundry.interchange.PhoneProcessModels.interactive(model))
            return if (gate.isEmpty()) base else base + ("develop" to gate)
        return base + mapOf(com.filmfoundry.interchange.PhoneProcessModels.OPTION to model,
            "develop" to (gate + ("frame_long_edge_mm" to com.filmfoundry.interchange.StillFrameFormat.longEdgeMm.getValue(format))))
    }
}
