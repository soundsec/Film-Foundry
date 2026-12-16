package com.filmfoundry.kernel

import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.sqrt

/**
 * Static white backing for a transparent film. A normal density is one pass.
 * Integrate returning light before any sensor response or polarity operation.
 * Opaque products keep their own surface observer.
 */
internal class PhoneReflection(field: (String)->Any?,val paper: Boolean=false) {
    private fun number(value: Any?,name: String): Double {
        val n=(value as? Number)?.toDouble()
        require(n!=null && n.isFinite()) { "Invalid scanner.$name" }
        return n
    }
    private fun angle(value: Any?,name: String): Double =
        number(value ?: 0,name).also { require(it in -80.0..80.0) { "Invalid scanner.$name" } }

    private val lighting=field("reflection_lighting") ?: "directional"
    val lights=if(lighting=="free") com.filmfoundry.interchange.PhoneFactoryLighting
        .readLamps(field("reflection_lights")).also { require(it.isNotEmpty()) { "Enable a reflection lamp" } }
        else null
    val incident=angle(field("reflection_light_angle"),"reflection_light_angle")
    val receiving=angle(field("reflection_view_angle"),"reflection_view_angle")
    private val manual=field("reflection_light_ev")
    var ev=number(manual ?: (if(paper) 0 else field("transmission_light_ev")) ?: 0,
        "reflection_light_ev").toFloat()
        private set
    val kelvin=number(field("reflection_light_temperature_k") ?: (if(paper) 6500 else field("transmission_light_temperature_k")) ?: 5500,
        "reflection_light_temperature_k").toFloat()
    val diffuse=lighting=="diffuse"
    val relief=field("emulsion_relief")==true
    private val outgoing=1.0/cos(Math.toRadians(receiving))
    private val projected=if(diffuse) 1.0 else cos(Math.toRadians(incident))
    // Equal projected solid angles, matching the two diffuse annuli on desktop.
    private val first=-ln(10.0)*(outgoing+if(diffuse) 1.0/sqrt(.75) else 1.0/projected)
    private val second=-ln(10.0)*(outgoing+2.0)

    init {
        require(lighting=="directional" || diffuse || lights!=null) { "Unknown reflection lighting" }
        require(ev in -32f..32f && kelvin.isFinite() && kelvin>0f) { "Invalid reflection lamp" }
    }

    fun meterSurface(white: ()->Double) {
        if(manual!=null || paper || lighting!="directional" || !relief) return
        val power=white()
        if(power>1.0) ev=minOf(ev,-kotlin.math.log2(power).toFloat())
    }

    /** Also used inside the wavelength integral. No per-sample object or angle calculation. */
    fun returned(density: Double): Double {
        val a=exp(first*density)
        return if(diffuse) (a+exp(second*density))*.5 else projected*a
    }

    fun captureModel(slab: PhoneSlab?)=if(paper) "phone_reflective_paper_v1"
        else if(lights!=null) "phone_near_field_reflection_v1" else slab?.captureModel ?: MODEL

    fun record(light: FloatArray,spectral: Boolean,slab: PhoneSlab?=null)=mapOf(
        "model" to captureModel(slab),"stage" to "reflection_capture","lighting" to lighting,
        "light_angle" to if(diffuse || lights!=null) null else incident,"view_angle" to receiving,
        "lamp_ev" to ev,"effective_ev" to ev,"calibration_ev" to 0f,
        "temperature_k" to if(spectral) null else kelvin,"illuminant_rgb" to light.toList()) + if(slab!=null || paper) emptyMap() else mapOf(
        "passes" to 2,"backing_reflectance_rgb" to listOf(1f,1f,1f))

    companion object {
        const val MODEL="white_backed_reflection_v1"
        fun requireFilm(metadata: Map<String,Any?>) {
            val mode=metadata["view_mode"]
            val base=metadata["base_type"]
            require(mode!="reflective" && mode!="angle_reflective" && base!="metal_plate" &&
                base!="paper_base" && base!="opaque_reflecting_support") {
                "Opaque materials require their own surface reflection observer"
            }
        }
    }
}
