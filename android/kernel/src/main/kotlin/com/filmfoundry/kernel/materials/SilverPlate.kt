package com.filmfoundry.kernel.materials

import com.filmfoundry.interchange.MaterialBody
import kotlin.math.*

/**
 * Prepared white-light viewer for metal_particle_reflection_v2. The full observer
 * remains the reference. Only the moving preview samples a smaller grid.
 */
class SilverPlate(body: MaterialBody, longEdge: Int=384, check: ()->Unit={}) {
    private val scale=min(1.0,longEdge.toDouble()/max(body.width,body.height))
    val width=max(1,(body.width*scale).roundToInt())
    val height=max(1,(body.height*scale).roundToInt())
    private val surface: DoubleArray
    private val wavelength=doubleArrayOf(650.0,535.0,460.0)
    private val absorption=doubleArrayOf(1.1,1.35,1.7)
    private val goldColor=doubleArrayOf(.02,.08,.22)

    init {
        require(longEdge in 1..1024 && body.family==MaterialFamily.SILVER.id &&
            body.role=="silver_plate" && PhoneMaterialObserve.supported(body))
        surface=DoubleArray(width*height*STRIDE)
        fun centre(i: Int,source: Int,target: Int)=((2L*i+1)*source/(2L*target)).toInt()
        val columns=IntArray(width) { centre(it,body.width,width) }
        for(y in 0 until height) {
            check()
            val fields=body.rows(centre(y,body.height,height),1)
            fun plane(key: String)=fields.getValue(key).values.also { require(it.size==body.width) }
            val px=plane("polish_x");val py=plane("polish_y");val rough=plane("roughness")
            val damage=plane("damage");val pit=plane("pit_depth");val gold=plane("gold")
            val particles=plane("particles");val grain=plane("microtexture");val tarnish=plane("tarnish")
            val metal=plane("metal_reflectance");val scatter=plane("particle_reflectance")
            for(x in columns.indices) {
                val i=columns[x];val a=(y*width+x)*STRIDE
                val nx=(px[i]-.5)*.10;val ny=(py[i]-.5)*.10;val norm=sqrt(nx*nx+ny*ny+1)
                surface[a]=nx/norm;surface[a+1]=ny/norm;surface[a+2]=1/norm
                val d=damage[i].toDouble();val p=pit[i].toDouble();val g=gold[i].toDouble()
                val r=(rough[i]+d*.12+p*.16).coerceIn(.02,1.0)
                val cover=particles[i]*(1-d)
                surface[a+3]=min(2/(r*r)-2,5000.0)
                surface[a+4]=(.018*d+.012*p)*(1-cover)
                surface[a+5]=scatter[i]*(1-g*.08)*(.96+.08*grain[i])*cover
                val t=tarnish[i].toDouble()
                surface[a+6]=4*PI*1.8*t*320
                surface[a+7]=-.31*expm1(-t*7)
                for(c in 0..2) {
                    surface[a+8+c]=metal[i]*(1-g*goldColor[c])*(1-.65*d)*(1-cover)
                    surface[a+11+c]=exp(-t*absorption[c])
                }
            }
        }
    }

    /** Unit light and eye directions, measured in plate coordinates. */
    fun render(light: DoubleArray,eye: DoubleArray,out: FloatArray,check: ()->Unit={}) {
        require(out.size==width*height*3)
        fun unit(v: DoubleArray)=v.size==3 && abs(v.sumOf { it*it }-1)<1e-4
        require(unit(light) && unit(eye) && eye[2]>0)
        val lx=light[0];val ly=light[1];val lz=light[2]
        val vx=eye[0];val vy=eye[1];val vz=eye[2]
        val dot=lx*vx+ly*vy+lz*vz
        var a=0;var o=0
        for(y in 0 until height) {
            check()
            for(x in 0 until width) {
                val nx=surface[a];val ny=surface[a+1];val nz=surface[a+2]
                val nl=max(0.0,nx*lx+ny*ly+nz*lz)
                val alignment=(2*nl*(nx*vx+ny*vy+nz*vz)-dot).coerceIn(0.0,1.0)
                val mirror=.02+alignment.pow(surface[a+3])*nl
                val diffuse=surface[a+4]+surface[a+5]*nl
                val phase=surface[a+6]*max(vz,.1)
                for(c in 0..2) {
                    val interference=if(phase==0.0) 1.0 else 1-surface[a+7]*(1+cos(phase/wavelength[c]))
                    out[o++]=((mirror*surface[a+8+c]+diffuse)*interference*surface[a+11+c]).toFloat()
                }
                a+=STRIDE
            }
        }
    }

    private companion object { const val STRIDE=14 }
}
