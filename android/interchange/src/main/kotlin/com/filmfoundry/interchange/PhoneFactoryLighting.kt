package com.filmfoundry.interchange

import kotlin.math.abs
import kotlin.math.sin

/** Read-only subset of roll_artwork_v1.lighting. Never rewrite the incoming recipe. */
class PhoneFactoryLighting private constructor(
    val centre: Double, val ev: Double, val temperature: Double, val lamps: List<Lamp>
) {
    data class Strip(val length: Double, val width: Double, val angle: Double, val tilt: Double)
    data class Lamp(val x: Double, val y: Double, val z: Double, val ev: Double, val temperature: Double,
                    val strip: Strip?)

    companion object {
        const val MAX_LAMPS=4
        private val common=setOf("kind","enabled","x_mm","y_mm","z_mm","ev","temperature_k")
        private val stripKeys=common+setOf("length_mm","width_mm","angle_deg","tilt_deg","order")
        private fun Map<*,*>.number(key: String,default: Double,min: Double,max: Double): Double {
            if(key !in this) return default
            val value=get(key)
            require(value is Number && value.toDouble() in min..max) { "Invalid lamp $key" }
            return value.toDouble()
        }
        private fun Map<*,*>.enabled(): Boolean {
            if("enabled" !in this) return true
            return get("enabled") as? Boolean ?: error("Invalid lamp switch")
        }
        fun read(raw: Any?): PhoneFactoryLighting? {
            require(raw is Map<*,*>)
            if(!raw.enabled()) return null
            require(raw.keys.all { it in setOf("lights","enabled","centre_mm","ev","temperature_k") })
            val lamps=readLamps(raw["lights"])
            return PhoneFactoryLighting(raw.number("centre_mm",19.0,-400000.0,400000.0),
                raw.number("ev",-4.0,-20.0,20.0),raw.number("temperature_k",5500.0,2000.0,12000.0),
                lamps).takeIf { lamps.isNotEmpty() }
        }

        /** Shared desktop lamp list. Group exposure belongs only to the receiver. */
        fun readLamps(items: Any?): List<Lamp> {
            require(items is List<*> && items.size in 1..32)
            val lamps=items.mapNotNull {
                require(it is Map<*,*>)
                if(!it.enabled()) return@mapNotNull null
                val strip=it["kind"]=="strip"
                require((strip || it["kind"]=="point") && (if(strip) stripKeys else common).containsAll(it.keys)) {
                    "Use point or strip lamps without field stops"
                }
                val z=it.number("z_mm",36.0,1.0,2000.0)
                val emitter=if(!strip) null else {
                    require(it.number("order",16.0,16.0,64.0) in listOf(16.0,32.0,64.0))
                    val width=it.number("width_mm",3.0,.1,2000.0)
                    val tilt=it.number("tilt_deg",0.0,-80.0,80.0)
                    require(z>width*.5*abs(sin(Math.toRadians(tilt)))) { "Strip intersects film" }
                    Strip(it.number("length_mm",36.0,.1,2000.0),width,
                        it.number("angle_deg",0.0,-180.0,180.0),tilt)
                }
                val kelvin=it.number("temperature_k",0.0,0.0,12000.0)
                require(kelvin==0.0 || kelvin>=2000.0)
                Lamp(it.number("x_mm",0.0,-2000.0,2000.0),it.number("y_mm",0.0,-2000.0,2000.0),
                    z,it.number("ev",0.0,-20.0,20.0),kelvin,emitter)
            }
            require(lamps.size<=MAX_LAMPS) { "Phone lighting supports up to four active lamps" }
            return lamps
        }
    }
}
