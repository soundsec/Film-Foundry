package com.filmfoundry.workflow

import com.filmfoundry.interchange.MaterialProducts
import com.filmfoundry.kernel.materials.SilverPlate
import kotlin.math.*

/** The lamp and eye stay fixed in space. Express both in the moving plate basis. */
class PlatePose internal constructor(internal val light: DoubleArray,internal val eye: DoubleArray) {
    fun near(other: PlatePose): Boolean {
        // Ignore sub-pixel sensor jitter. Compare to the last rendered pose so slow motion accumulates.
        fun close(a: DoubleArray,b: DoubleArray): Boolean {
            val x=a[0]-b[0];val y=a[1]-b[1];val z=a[2]-b[2]
            return x*x+y*y+z*z<=.0015*.0015
        }
        return close(light,other.light) && ((light===eye && other.light===other.eye) || close(eye,other.eye))
    }
}

class PlateOrientation(private val rotation: Int=0) {
    init { require(rotation in setOf(0,90,180,270)) }
    // Parallel illumination and the central viewing ray share the recentered normal.
    // Store it in world coordinates. Sensor callbacks reuse the matrix.
    private var reference: DoubleArray?=null
    fun reset() { reference=null }

    // Screen x right, y up. The saved image may have been turned clockwise.
    private fun pose(x: Double,y: Double,z: Double): PlatePose {
        val axis=when(rotation) {
            90 -> doubleArrayOf(-y,x,z)
            180 -> doubleArrayOf(-x,-y,z)
            270 -> doubleArrayOf(y,-x,z)
            else -> doubleArrayOf(x,y,z)
        }
        return PlatePose(axis,axis)
    }

    /** Row-major rotation from display axes to world axes, already remapped for display rotation. */
    fun sensor(matrix: FloatArray): PlatePose? {
        if(matrix.size!=9 || matrix.any { !it.isFinite() }) return null
        val initial=reference ?: doubleArrayOf(matrix[2].toDouble(),matrix[5].toDouble(),matrix[8].toDouble())
        // R(t)^T R(0) z. Spinning in the reference plane does not produce tilt.
        fun local(i: Int)=matrix[i]*initial[0]+matrix[i+3]*initial[1]+matrix[i+6]*initial[2]
        val x=local(0);val y=local(1);val z=local(2)
        val norm=sqrt(x*x+y*y+z*z)
        if(abs(norm-1.0)>.001 || z<=.05*norm) return null
        if(reference==null) reference=initial
        return pose(x/norm,y/norm,z/norm)
    }

    fun manual(horizontal: Double=0.0,vertical: Double=0.0): PlatePose {
        val a=Math.toRadians(horizontal.coerceIn(-40.0,40.0))
        val b=Math.toRadians(vertical.coerceIn(-40.0,40.0))
        // A radial tilt has no preferred order of horizontal and vertical rotations.
        val angle=hypot(a,b)
        val scale=if(angle==0.0) 1.0 else sin(angle)/angle
        return pose(-a*scale,-b*scale,cos(angle))
    }
}

class SilverViewing private constructor(private val plate: SilverPlate, rotation: Int) :
    SurfaceViewing(plate.width, plate.height, rotation) {
    constructor(products: MaterialProducts, rotation: Int = 0, check: () -> Unit = {}) :
        this(SilverPlate(products.bodies.single(), check = check), rotation)

    override fun render(pose: PlatePose, linear: FloatArray, check: () -> Unit) =
        plate.render(pose.light, pose.eye, linear, check)
}

/** Display rotation, packing and reusable buffers only. Each material owns its reflection law. */
sealed class SurfaceViewing(private val sourceWidth: Int, private val sourceHeight: Int, private val rotation: Int) {
    private val linear = FloatArray(sourceWidth * sourceHeight * 3)
    init { require(rotation in setOf(0, 90, 180, 270)) }
    val width = if (rotation % 180 == 0) sourceWidth else sourceHeight
    val height = if (rotation % 180 == 0) sourceHeight else sourceWidth
    protected abstract fun render(pose: PlatePose, linear: FloatArray, check: () -> Unit)

    fun renderArgb(pose: PlatePose,pixels: IntArray,check: ()->Unit={}) {
        require(pixels.size==width*height)
        render(pose,linear,check)
        var i=0
        for(y in 0 until sourceHeight) {
            check()
            var at=when(rotation) {
                90 -> width-1-y
                180 -> pixels.lastIndex-y*width
                270 -> (height-1)*width+y
                else -> y*width
            }
            val step=when(rotation) { 90->width;180->-1;270->-width;else->1 }
            for(x in 0 until sourceWidth) {
                pixels[at]=0xff000000.toInt() or (byte(linear[i++]) shl 16) or (byte(linear[i++]) shl 8) or byte(linear[i++])
                at+=step
            }
        }
    }

    private companion object {
        // Same nearest-byte transfer as the static sheet. Invert the half-code
        // boundaries once to avoid three power functions per moving pixel.
        val boundaries=DoubleArray(255) { i ->
            val u=(i+.5)/255
            if(u<=.04045) u/12.92 else ((u+.055)/1.055).pow(2.4)
        }
        val coarse=IntArray(4097).also { table ->
            var code=0
            for(i in table.indices) {
                while(code<255 && boundaries[code]<=i/4096.0) code++
                table[i]=code
            }
        }
        fun byte(x: Float): Int {
            if(x>=1f) return 255
            if(x<=0f) return 0
            val code=coarse[(x*4096).toInt()]
            return if(code<255 && x>=boundaries[code]) code+1 else code
        }
    }
}
