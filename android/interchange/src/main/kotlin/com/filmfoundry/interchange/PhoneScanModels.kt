package com.filmfoundry.interchange

/** Private execution selector for frozen scan jobs; not a portable recipe field. */
object PhoneScanModels {
    const val OPTION="phone_scan_interpretation_model"
    const val LEGACY="phone_coupled_base_inversion_v1"
    const val RESULT_BASE="phone_result_base_inversion_v2"
    const val CALIBRATED="phone_calibrated_light_exposure_v3"
    const val CURRENT="phone_range_first_lamp_color_v4"
    const val NEUTRAL="phone_desktop_neutral_print_v5"

    const val TRANSPARENCY="phone_desktop_transparency_v6"
    const val LINEAR="phone_linear_sensor_v7"
    const val REFLECTION="phone_white_backed_reflection_v8"
    const val SLAB="phone_dielectric_slab_v9"
    const val FREE="phone_free_reflection_v10"
    const val RELIEF="phone_slab_relief_v11"
    const val SLAB_FULL="dielectric_slab_v1"
    const val SLAB_FAST="dielectric_slab_fast_v1"
    private val known=setOf(LEGACY,RESULT_BASE,CALIBRATED,CURRENT,NEUTRAL,TRANSPARENCY,LINEAR,REFLECTION,SLAB,FREE,RELIEF)
    private fun optics(recipe: Map<String,Any?>) =
        (recipe["scanner"] as? Map<*,*>)?.get("film_optics") ?: recipe["film_optics"] ?: "effective"

    fun slab(recipe: Map<String,Any?>): Boolean {
        if ((recipe["observe_mode"] ?: "scanner") != "scanner") return false
        return when (recipe[OPTION]) {
            null,FREE,RELIEF -> optics(recipe).let { it==SLAB_FULL || it==SLAB_FAST }
            SLAB -> true
            else -> false
        }
    }

    data class SlabSettings(val model: String,val index: Double,val order: Int,val cone: Double,val backing: Double)
    fun slabSettings(recipe: Map<String,Any?>): SlabSettings {
        val scanner=recipe["scanner"] as? Map<*,*>
        fun number(key: String,default: Double,range: ClosedFloatingPointRange<Double>): Double {
            val value=scanner?.get(key) ?: recipe[key] ?: default
            require(value is Number && value.toDouble() in range) { "Invalid scanner.$key" }
            return value.toDouble()
        }
        val model=optics(recipe)
        require(model==SLAB_FAST || model==SLAB_FULL) { "Unknown slab optics" }
        val order=number("slab_quadrature_order",16.0,4.0..64.0)
        require(order==order.toInt().toDouble()) { "Invalid scanner.slab_quadrature_order" }
        return SlabSettings(model.toString(),number("slab_refractive_index",1.5,1.0..3.0),order.toInt(),
            number("transmission_cone_deg",0.0,0.0..90.0),number("slab_backing_reflectance",1.0,0.0..1.0))
    }

    private fun geometry(recipe: Map<String,Any?>) =
        (recipe["scanner"] as? Map<*,*>)?.get("capture_geometry") ?: recipe["capture_geometry"] ?: "auto"

    fun reflected(recipe: Map<String,Any?>): Boolean {
        if ((recipe["observe_mode"] ?: "scanner") != "scanner") return false
        return when (recipe[OPTION]) {
            null,SLAB,FREE,RELIEF -> geometry(recipe)=="reflection"
            REFLECTION -> true
            else -> false
        }
    }

    fun free(recipe: Map<String,Any?>): Boolean = reflected(recipe) &&
        ((recipe["scanner"] as? Map<*,*>)?.get("reflection_lighting") ?: recipe["reflection_lighting"])=="free"

    fun relief(recipe: Map<String,Any?>)=reflected(recipe) &&
        ((recipe["scanner"] as? Map<*,*>)?.get("emulsion_relief") ?: recipe["emulsion_relief"])==true

    data class Relief(val height: Double,val roughness: Double,val azimuth: Double)
    fun reliefSettings(recipe: Map<String,Any?>): Relief {
        require(slab(recipe) && !free(recipe)) { "Phone relief requires a directional or diffuse slab" }
        val scanner=recipe["scanner"] as? Map<*,*>
        fun number(key: String,default: Double,range: ClosedFloatingPointRange<Double>): Double {
            val value=scanner?.get(key) ?: recipe[key] ?: default
            require(value is Number && value.toDouble() in range) { "Invalid scanner.$key" }
            return value.toDouble()
        }
        return Relief(number("relief_height_um",3.0,-20.0..20.0),number("relief_roughness",.1,.025..1.0),
            number("relief_azimuth_deg",0.0,-180.0..180.0))
    }

    fun resolvesApertures(recipe: Map<String,Any?>)=slab(recipe) || free(recipe)

    fun validate(recipe: Map<String,Any?>) {
        require(recipe[OPTION]?.let { it in known } != false) { "Unknown scan interpretation implementation" }
        if ((recipe["observe_mode"] ?: "scanner") != "scanner") return
        val path=geometry(recipe)
        require(path=="auto" || path=="transmission" || path=="reflection") { "Unknown capture geometry" }
        if (recipe[OPTION]==REFLECTION) require(path=="reflection" && optics(recipe)=="effective") {
            "Frozen white-backed scan needs its effective reflection recipe"
        }
        if(recipe[OPTION]!=null) require((recipe[OPTION]==FREE)==free(recipe)) {
            "Frozen scan uses a different lighting implementation"
        }
        if(recipe[OPTION]!=null) require((recipe[OPTION]==RELIEF)==relief(recipe)) {
            "Frozen scan uses a different surface implementation"
        }
        if(relief(recipe)) reliefSettings(recipe)
        if (recipe[OPTION]==null || recipe[OPTION]==SLAB || recipe[OPTION]==FREE || recipe[OPTION]==RELIEF) {
            if (slab(recipe)) slabSettings(recipe)
            else require(optics(recipe)=="effective") { "Unknown scanner.film_optics" }
        }
    }

    // An explicit gain (including 0 EV) keeps edits on the same acquisition path.
    // Older recipes and frozen jobs retain their original exposure interpretation.
    fun linear(recipe: Map<String,Any?>): Boolean {
        if ((recipe["observe_mode"] ?: "scanner") != "scanner") return false
        recipe[OPTION]?.let { return it == LINEAR || it == REFLECTION || it == SLAB || it == FREE || it == RELIEF }
        if (slab(recipe) || geometry(recipe)=="reflection") return true
        val scanner=recipe["scanner"] as? Map<*,*>
        fun value(key: String)=scanner?.get(key) ?: recipe[key]
        return value("sensor_gain_ev")!=null || value("scan_fixed_range")!=null ||
            value("base_reference_rgb")!=null || listOf("readout_bits","dark_signal","stray_light_fraction").any { key ->
                value(key)?.let { (it as? Number)?.toDouble()!=0.0 } == true
            }
    }

    private fun legacyPositive(scanner: Map<*,*>) = scanner["interpretation_mode"]=="positive" ||
        scanner["interpreter_key"]=="positive_transparency_scan"

    /** Resolve legacy lamp banks for scanning, without modifying imported stock or viewer settings. */
    fun lightDefaults(recipe: Map<String,Any?>): Map<String,Any?> {
        if ((recipe["observe_mode"] ?: "scanner")!="scanner" ||
            recipe[OPTION] in setOf(LEGACY,RESULT_BASE,CALIBRATED,CURRENT,NEUTRAL)) return emptyMap()
        val scanner=recipe["scanner"] as? Map<*,*> ?: recipe
        val bank=if(legacyPositive(scanner)) "light_table" else "negative_backlight"
        return buildMap {
            for (suffix in listOf("_ev","_temperature_k")) {
                val key="transmission_light"+suffix
                if(scanner[key]==null && recipe[key]==null) scanner[bank+suffix]?.let { put(key,it) }
            }
        }
    }

    fun transparency(recipe: Map<String,Any?>): Boolean {
        val model=recipe[OPTION]
        if(model!=null && model!=LINEAR && model!=REFLECTION && model!=SLAB && model!=FREE && model!=RELIEF) return model==TRANSPARENCY
        val scanner=recipe["scanner"] as? Map<*,*> ?: recipe
        val invert=scanner["invert_transmission"] ?: recipe["invert_transmission"] ?: !legacyPositive(scanner)
        return desktopPrint(recipe) && invert==false &&
            (scanner.containsKey("projection_black_adaptation") || scanner.containsKey("projection_white_softness"))
    }

    fun desktopPrint(recipe: Map<String,Any?>): Boolean {
        val mapping=(recipe["scanner"] as? Map<*,*>)?.get("print_mapping_mode") ?: recipe["print_mapping_mode"]
        return when (recipe[OPTION]) {
            null,LINEAR,REFLECTION,SLAB,FREE,RELIEF -> mapping == "printlike"
            NEUTRAL,TRANSPARENCY -> true
            else -> false
        }
    }
}
