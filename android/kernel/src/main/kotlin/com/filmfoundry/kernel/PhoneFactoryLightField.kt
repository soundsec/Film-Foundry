package com.filmfoundry.kernel

import com.filmfoundry.interchange.PhoneFactoryLighting
import kotlin.math.*

/** A small, unprocessed 135 gate for material editors. Shares the stock sampler. */
fun factoryLightPreview(rig: PhoneFactoryLighting,repeat: Double,width: Int,height: Int): FloatArray {
    require(width in 1..256 && height in 1..256 && repeat.isFinite() && repeat>=0.0)
    val field=PhoneFactoryLightField(rig,repeat,false,36.0,24.0,19.0,width.toLong()*height)
    val rgb=FloatArray(3)
    val output=FloatArray(width*height*3)
    for(y in 0 until height) for(x in 0 until width) {
        field.sample(1.0+(x+.5)*36/width,(y+.5)*24/height,rgb)
        rgb.copyInto(output,(y*width+x)*3)
    }
    return output
}

/** Incident linear RGB on the front surface, before dyes and stock sensitivity. */
internal class PhoneFactoryLightField(
    private val rig: PhoneFactoryLighting, private val repeat: Double, private val sheet: Boolean,
    frameWidth: Double, frameHeight: Double, centreU: Double, pixels: Long
) {
    private class Emitter(private val lamp: PhoneFactoryLighting.Lamp, rig: PhoneFactoryLighting) {
        private val power = colorTemperatureRgb((if(lamp.temperature==0.0) rig.temperature else lamp.temperature).toFloat())
        private val gain = 36.0*36.0*2.0.pow(lamp.ev+rig.ev)
        private val strip = lamp.strip
        private val angle = Math.toRadians(strip?.angle ?: 0.0)
        private val tilt = Math.toRadians(strip?.tilt ?: 0.0)
        private val c=cos(angle); private val s=sin(angle)
        private val ct=cos(tilt); private val st=sin(tilt)
        val clearance = lamp.z - .5*(strip?.width ?: 0.0)*abs(st)

        private fun longEdge(y: Double,z: Double,along: Double,length: Double): Double {
            val r2=y*y+z*z
            val r=sqrt(r2)
            return y/r*atan2(length*r,along+r2)
        }
        private fun shortEdge(x: Double,distance: Double,across: Double,width: Double): Double {
            val r=sqrt(x*x+distance*distance)
            return x*ct/r*atan2(width*r,across+x*x)
        }

        // Projected solid angle of a rectangular emitter integrated along its four edges.
        private fun scale(dx: Double,dy: Double): Double {
            val z=lamp.z
            if(strip==null) {
                val r2=dx*dx+dy*dy+z*z
                return z/(r2*sqrt(r2))
            }
            val u=c*dx+s*dy; val v=c*dy-s*dx
            val distance=z*ct-v*st
            if(distance<=0.0) return 0.0
            val l=strip.length; val w=strip.width
            val left=u-l*.5; val right=u+l*.5
            val bottom=v-w*.5*ct; val top=v+w*.5*ct
            val low=z-w*.5*st; val high=z+w*.5*st
            val along=left*right; val across=bottom*top+low*high
            val integral=longEdge(top,high,along,l)-longEdge(bottom,low,along,l)+
                (shortEdge(right,distance,across,w)-shortEdge(left,distance,across,w))
            return max(0.0,integral)*.5/(l*w)
        }
        fun add(x: Double,y: Double,out: FloatArray,offset: Int) {
            val value=gain*scale(lamp.x-x,lamp.y-y)
            for(k in 0..2) out[offset+k]+=(value*power[k]).toFloat()
        }
    }

    private val lamps=rig.lamps.map { Emitter(it,rig) }.toTypedArray()
    private val spanX=if(repeat>0) repeat else if(sheet) frameWidth else 38.0
    private val spanY=if(sheet) frameHeight else 24.0
    private val left=(if(sheet && repeat==0.0) centreU-rig.centre else 0.0)-spanX*.5
    private val top=-spanY*.5
    private val step=min(.5,lamps.minOf { it.clearance }/20.0)
    private val nx=ceil(spanX/step).toInt().coerceAtLeast(1)
    private val ny=ceil(spanY/step).toInt().coerceAtLeast(1)
    private val sx=nx/spanX
    private val sy=ny/spanY

    // Never interpolate across a cell seam. Tiny frames and extreme near-field lamps
    // use direct sampling instead of allocating a larger table than the frame.
    private val grid=if(nx>384 || ny>256 || pixels<2L*(nx+1)*(ny+1)) null else
        FloatArray((nx+1)*(ny+1)*3).also { table ->
            for(j in 0..ny) for(i in 0..nx)
                for(lamp in lamps) lamp.add(left+i/sx,top+j/sy,table,(j*(nx+1)+i)*3)
        }

    fun sample(u: Double,v: Double,out: FloatArray) {
        val relative=u-rig.centre
        val x=if(repeat==0.0) relative else relative-repeat*floor(relative/repeat+.5)
        val y=v-12.0
        if(!sheet && (v<0 || v>=24 || (repeat==0.0 && (x< -19.0 || x>=19.0)))) {
            out.fill(0f)
            return
        }
        val px=(x-left)*sx; val py=(y-top)*sy
        if(grid==null || px<0 || px>nx || py<0 || py>ny) {
            out.fill(0f)
            for(lamp in lamps) lamp.add(x,y,out,0)
            return
        }
        val i=min(px.toInt(),nx-1); val j=min(py.toInt(),ny-1)
        val a=(px-i).toFloat(); val b=(py-j).toFloat()
        val p=(j*(nx+1)+i)*3; val q=p+3*(nx+1)
        for(k in 0..2) {
            val upper=grid[p+k]*(1-a)+grid[p+k+3]*a
            val lower=grid[q+k]*(1-a)+grid[q+k+3]*a
            out[k]=upper*(1-b)+lower*b
        }
    }
}
