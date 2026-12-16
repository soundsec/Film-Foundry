package com.filmfoundry.workflow

import com.filmfoundry.interchange.PhoneFactoryLighting
import com.filmfoundry.interchange.PhoneRollArtwork
import com.filmfoundry.interchange.RecipeJson
import com.filmfoundry.kernel.factoryLightPreview
import com.filmfoundry.workflow.FactoryLightDraft.Layout

/** Only the lighting member is edited. Layout labels and control state stay off the wire. */
class FactoryLightDraft(private val film: Map<String,Any?>) {
    enum class Layout { POINT, HORIZONTAL, VERTICAL, PAIR }

    private val original=film["halide_pattern"] as? Map<*,*>
    private val current=original?.get("lighting") as? Map<*,*>
    val hasGroup get()=current!=null
    val enabled get()=hasGroup && current?.get("enabled")!=false
    val repeat=(original?.get("repeat_mm") as? Number)?.toDouble() ?: 38.0

    data class Settings(val layout: Layout,val x: Double,val y: Double,val ev: Double,val kelvin: Int)

    /** Resume only exact templates. An arbitrary desktop arrangement always opens on Keep. */
    fun editable(): Settings? {
        if(!enabled) return null
        val rig=runCatching { PhoneFactoryLighting.read(current) }.getOrNull() ?: return null
        val kelvin=rig.temperature.toInt()
        if(rig.ev !in -10.0..0.0 || rig.ev*4!=(rig.ev*4).toInt().toDouble() || kelvin%100!=0) return null
        val x=rig.lamps.first().x + if(rig.lamps.size==2) 10.0 else 0.0
        val y=rig.lamps.first().y
        if(x !in -18.0..18.0 || y !in -12.0..12.0) return null
        val layout=Layout.entries.firstOrNull { RecipeJson.equivalent(current,group(it,x,y,rig.ev,kelvin)) }
        return layout?.let { Settings(it,x,y,rig.ev,kelvin) }
    }

    private fun update(group: Map<*,*>): Map<String,Any?> {
        val artwork=when(original?.get("model")) {
            null, "diagonal_halide_v1" -> mapOf("model" to "roll_artwork_v1","repeat_mm" to 38.0,
                "stripe" to original,"shapes" to emptyList<Any>())
            "roll_artwork_v1" -> original.entries.associate { it.key as String to it.value }
            else -> error("Unknown stock preparation")
        }
        val changed=artwork+("lighting" to group)
        PhoneRollArtwork.read(changed)
        return frozenRecipe(film+("halide_pattern" to changed))
    }

    fun switchGroup(on: Boolean): Map<String,Any?> {
        val stored=current ?: return film
        return update(stored.entries.associate { it.key as String to it.value }+("enabled" to on))
    }

    fun place(layout: Layout,x: Double,y: Double,ev: Double,kelvin: Int) = update(group(layout,x,y,ev,kelvin))

    private fun group(layout: Layout,x: Double,y: Double,ev: Double,kelvin: Int): Map<String,Any?> {
        require(x in -18.0..18.0 && y in -12.0..12.0 && ev in -10.0..0.0 && kelvin in 2000..12000)
        val lights=template(layout,x,y,0.0)
        return mapOf("enabled" to true,"lights" to lights,"centre_mm" to 19.0,
            "ev" to ev,"temperature_k" to kelvin.toDouble())
    }

    fun preview(layout: Layout,x: Double,y: Double,ev: Double,kelvin: Int,width: Int,height: Int): FloatArray {
        val rig=requireNotNull(PhoneFactoryLighting.read(group(layout,x,y,ev,kelvin)))
        return factoryLightPreview(rig,repeat,width,height)
    }

    companion object {
        /** Both editors export the desktop lamp list. Relative power belongs to each emitter. */
        internal fun template(layout: Layout,x: Double,y: Double,bias: Double): List<Map<String,Any?>> {
            require(x in -18.0..18.0 && y in -12.0..12.0)
            fun lamp(dx: Double=0.0,offset: Double=0.0)=mapOf("kind" to "point","enabled" to true,
                "x_mm" to x+dx,"y_mm" to y,"z_mm" to 14.0,"temperature_k" to 0.0,"ev" to bias+offset)
            return when(layout) {
                Layout.POINT -> listOf(lamp())
                Layout.PAIR -> listOf(lamp(-10.0,-1.0),lamp(10.0,-1.0))
                Layout.HORIZONTAL,Layout.VERTICAL -> listOf(lamp()+mapOf("kind" to "strip",
                    "z_mm" to 9.0,"length_mm" to 28.0,"width_mm" to 3.0,
                    "angle_deg" to if(layout==Layout.HORIZONTAL) 0.0 else 90.0,"tilt_deg" to 0.0,"order" to 16))
            }
        }
    }
}

/** Scanner edits only return scanner fields, never the stock or its factory exposure. */
class ReflectionLightDraft(scanner: Map<String,Any?>,film: Map<String,Any?>) {
    private val current=scanner["reflection_lights"]
    private val factory=((film["halide_pattern"] as? Map<*,*>)?.get("lighting") as? Map<*,*>)?.get("lights")
    private fun usable(value: Any?)=runCatching { PhoneFactoryLighting.readLamps(value).isNotEmpty() }.getOrDefault(false)
    val canResume=usable(current)
    val canCopy=usable(factory)

    // At 9-14 mm the template lamps are much closer than the 36 mm calibration source.
    private fun lamps(layout: Layout,x: Double,y: Double)=FactoryLightDraft.template(layout,x,y,-3.0)
    private fun select(items: Any?)=frozenRecipe(mapOf("reflection_lighting" to "free","reflection_lights" to items))
    fun place(layout: Layout,x: Double,y: Double)=select(lamps(layout,x,y))
    fun resume(): Map<String,Any?> { require(canResume);return select(current) }
    fun copyStock(): Map<String,Any?> { require(canCopy);return select(factory) }

    fun editable(): FactoryLightDraft.Settings? {
        if(!canResume) return null
        val items=PhoneFactoryLighting.readLamps(current)
        val x=items.first().x+if(items.size==2) 10.0 else 0.0
        val y=items.first().y
        if(x !in -18.0..18.0 || y !in -12.0..12.0) return null
        val layout=Layout.entries.firstOrNull { RecipeJson.equivalent(current,lamps(it,x,y)) } ?: return null
        return FactoryLightDraft.Settings(layout,x,y,0.0,5500)
    }

    /** A fixed 36 x 24 mm incident-light guide. The full scan uses its own physical dimensions. */
    fun preview(layout: Layout,x: Double,y: Double,width: Int,height: Int): FloatArray {
        val rig=PhoneFactoryLighting.read(mapOf("lights" to lamps(layout,x,y),"ev" to 0.0))
        return factoryLightPreview(checkNotNull(rig),0.0,width,height)
    }
}
