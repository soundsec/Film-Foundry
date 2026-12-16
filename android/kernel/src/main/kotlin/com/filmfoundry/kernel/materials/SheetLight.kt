package com.filmfoundry.kernel.materials

import com.filmfoundry.kernel.RgbVolume
import kotlin.math.pow

/** Input light, before the receiving sheet's sensitivity or its first bath. */
object SheetLight {
    /** Desktop inverted_photo_exposure, linear_input=true. Never modify the camera buffer. */
    fun inverted(source: RgbVolume): RgbVolume {
        val values=source.linearRgb
        return RgbVolume(source.width,source.height,linearRgb=FloatArray(values.size) { i ->
            val x=values[i].toDouble().coerceIn(0.0,1.0)
            val inverse=1.0-if(x<=.0031308) 12.92*x else 1.055*x.pow(1/2.4)-.055
            (if(inverse<=.04045) inverse/12.92 else ((inverse+.055)/1.055).pow(2.4)).coerceIn(0.0,1.0).toFloat()
        })
    }

    fun dose(light: RgbVolume,ev: Double): RgbVolume {
        require(ev in -20.0..20.0)
        if(ev==0.0) return light
        val gain=2.0.pow(ev).toFloat()
        return RgbVolume(light.width,light.height,linearRgb=FloatArray(light.linearRgb.size) { light.linearRgb[it]*gain })
    }

    /** Integrate transmitted power across the source footprint, never average optical density. */
    fun projectFilm(width: Int,height: Int,outW: Int,outH: Int,read: (Int,Int)->FloatArray): RgbVolume {
        return projectRows(width,height,outW,outH,0,outH,read)
    }

    fun projectRows(width: Int,height: Int,outW: Int,outH: Int,first: Int,count: Int,
                    read: (Int,Int)->FloatArray): RgbVolume {
        require(outW in 1..width && outH in 1..height && count>0 && first in 0..outH-count)
        val out=FloatArray(Math.multiplyExact(3,Math.multiplyExact(outW,count)))
        val sums=DoubleArray(3*outW)
        val step=maxOf(1,16384/width)
        for(y in first until first+count) {
            val top=(y.toLong()*height/outH).toInt()
            val end=((y+1L)*height/outH).toInt()
            sums.fill(0.0)
            for(k in top until end step step) {
                val rows=minOf(step,end-k)
                val block=read(k,rows)
                for(row in 0 until rows) for(x in 0 until outW) {
                    val left=(x.toLong()*width/outW).toInt()
                    val right=((x+1L)*width/outW).toInt()
                    for(i in left until right) for(c in 0..2)
                        sums[x*3+c]+=10.0.pow(-block[(row*width+i)*3+c].toDouble())
                }
            }
            for(x in 0 until outW) {
                val samples=((x+1L)*width/outW-x.toLong()*width/outW)*(end-top)
                for(c in 0..2) out[((y-first)*outW+x)*3+c]=(sums[x*3+c]/samples).toFloat()
            }
        }
        return RgbVolume(outW,count,linearRgb=out)
    }
}
