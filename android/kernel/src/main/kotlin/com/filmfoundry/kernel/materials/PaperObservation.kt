package com.filmfoundry.kernel.materials

import com.filmfoundry.interchange.MaterialBody
import kotlin.math.expm1
import kotlin.math.ln
import kotlin.math.pow

/** Static printing light from a paper surface. Resolve channels once per body.
 * All arrays remain owned by the formed medium. A readout has its own wetness cache. */
internal class PaperObservation(
    private val body: MaterialBody,
    private val maxDensity: Double,
    private val light: DoubleArray,
    private val gain: Double,
    private val finish: PhoneMaterialBath.PaperFinish
) {
    private val paper=body.samples("paper")
    private val residue=body.samples("residue")
    private val moisture=if(body.schemaVersion>=2) body.samples("paper_moisture") else null

    fun render(family: MaterialFamily,texture: Double,warmth: Double,color: Boolean,
               out: FloatArray,edge: Int,outWidth: Int,check: ()->Unit) {
        if(family==MaterialFamily.PAPER) {
            val silver=body.samples("silver")
            val halide=body.samples("halide")
            val dye=if(color) body.samples("dye") else null
            val tint=doubleArrayOf(1.0,1+.12*warmth,1+.35*warmth)
            pixels(edge,outWidth,check) { i,target,base ->
                val metal=silver.mean(i)*maxDensity
                val salt=halide.mean(i)*.08
                for(c in 0..2) {
                    var density=metal*tint[c]+salt+residue[i,c]
                    if(dye!=null) for(k in 0..2) density+=dye[i,k]*DYE[k][c]*maxDensity
                    store(out,target,c,base,base*10.0.pow(-density))
                }
            }
            return
        }

        val ferric=body.samples("ferric")
        val ferrous=body.samples("ferrous")
        val fibers=if(body.schemaVersion>=3) body.samples("fibers") else null
        if(family==MaterialFamily.PLATINUM) {
            val spent=body.samples("spent_ferric")
            val pt=body.samples("platinum")
            val pd=body.samples("palladium")
            pixels(edge,outWidth,check) { i,target,base ->
                val iron=ferric[i]+ferrous[i]+spent[i]
                val scatter=if(fibers!=null) 1+texture*.35*fibers[i] else 1.0
                val platinum=pt[i];val palladium=pd[i]
                for(c in 0..2) {
                    val diffuse=if(fibers!=null) {
                        val absorption=.5*expm1((platinum+palladium*PALLADIUM[c])*maxDensity*LOG_TEN)
                        PhoneMaterialBath.remit(base,absorption+iron*IRON[c]+residue[i,c],scatter)
                    } else {
                        val density=(platinum+palladium*OLD_PALLADIUM[c])*maxDensity
                        base*10.0.pow(-density-iron*OLD_IRON[c]-residue[i,c])
                    }
                    store(out,target,c,base,diffuse)
                }
            }
        } else {
            require(family==MaterialFamily.CYANOTYPE)
            val blue=body.samples("blue_pigment")
            val reduced=body.samples("reduced_pigment")
            pixels(edge,outWidth,check) { i,target,base ->
                val iron=ferric[i]+ferrous[i]
                val scatter=if(fibers!=null) 1+texture*.35*fibers[i] else 1.0
                val strength=if(fibers!=null) .5*expm1(blue[i]*maxDensity*LOG_TEN) else blue[i]
                for(c in 0..2) {
                    val diffuse=if(fibers!=null) {
                        val absorption=strength*BLUE[c]+reduced[i]*REDUCED[c]
                        PhoneMaterialBath.remit(base,absorption+iron*IRON[c]+residue[i,c],scatter)
                    } else {
                        val density=(strength*OLD_BLUE[c]+reduced[i]*.04)*maxDensity
                        base*10.0.pow(-density-iron*OLD_IRON[c]-residue[i,c])
                    }
                    store(out,target,c,base,diffuse)
                }
            }
        }
    }

    private inline fun pixels(edge: Int,outWidth: Int,check: ()->Unit,
                              pixel: (Int,Int,Double)->Unit) {
        var i=0
        for(y in 0 until body.height) {
            var target=((y+edge)*outWidth+edge)*3
            for(x in 0 until body.width) {
                if(i and 4095==0) check()
                if(moisture!=null) finish.prepare(moisture[i])
                pixel(i,target,paper[i])
                target+=3
                i++
            }
        }
    }

    private fun store(out: FloatArray,target: Int,c: Int,base: Double,diffuse: Double) {
        val radiance=if(moisture==null) diffuse else finish.dried(diffuse,base)
        out[target+c]=(radiance*light[c]*gain).toFloat()
    }

    private companion object {
        val LOG_TEN=ln(10.0)
        val DYE=arrayOf(doubleArrayOf(1.0,.06,.03),doubleArrayOf(.04,1.0,.04),doubleArrayOf(.02,.08,1.0))
        val PALLADIUM=doubleArrayOf(.98,1.0,1.045)
        val IRON=doubleArrayOf(.04,.16,.65)
        val BLUE=doubleArrayOf(1.35,.85,.12)
        val REDUCED=doubleArrayOf(.15,.1,.03)
        val OLD_PALLADIUM=doubleArrayOf(.88,1.0,1.14)
        val OLD_IRON=doubleArrayOf(.03,.1,.32)
        val OLD_BLUE=doubleArrayOf(1.1,.65,.12)
    }
}
