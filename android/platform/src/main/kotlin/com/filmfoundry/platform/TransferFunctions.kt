package com.filmfoundry.platform

import kotlin.math.pow

/**
 * IEC 61966-2-1 sRGB EOTF used by desktop `srgb_to_linear`.
 *
 * This builds the same display-referred linear working space the desktop
 * loader uses. It is not restored scene irradiance.
 */
object TransferFunctions {
    const val SRGB_TOE = 0.04045f
    const val SRGB_LINEAR_SCALE = 12.92f
    private val byteEncoded=FloatArray(256) { it/255f }
    private val byteLinear=FloatArray(256) { decode(byteEncoded[it]) }

    /** Exact 8-bit decode cache; arbitrary/HDR float values still use the reference formula. */
    fun srgbToLinearInPlace(encoded: FloatArray): FloatArray {
        for(i in encoded.indices) {
            val u=encoded[i];val index=(u.coerceIn(0f,1f)*255f+.5f).toInt()
            encoded[i]=if(u.toRawBits()==byteEncoded[index].toRawBits()) byteLinear[index] else srgbToLinear(u)
        }
        return encoded
    }

    fun srgbToLinear(encoded: Float): Float {
        val u = encoded.coerceIn(0f, 1f)
        val index=(u*255f+.5f).toInt().coerceIn(0,255)
        return if(u.toRawBits()==byteEncoded[index].toRawBits()) byteLinear[index] else decode(u)
    }
    private fun decode(u: Float): Float {
        return if (u <= SRGB_TOE) {
            u / SRGB_LINEAR_SCALE
        } else {
            ((u + 0.055f) / 1.055f).toDouble().pow(2.4).toFloat()
        }
    }

    // Exact rounded sheet PNG code. The display scan's historical truncation is separate.
    private object PrintCodes {
        private fun reference(x: Double): Int {
            val encoded=if(x<=.0031308) 12.92*x else 1.055*x.pow(1.0/2.4)-.055
            return (encoded.coerceIn(0.0,1.0)*255.0+.5).toInt()
        }
        val boundaries=IntArray(255) { code ->
            var lo=0;var hi=1f.toRawBits()
            while(lo<hi) {
                val mid=(lo+hi) ushr 1
                if(reference(Float.fromBits(mid).toDouble())>code) hi=mid else lo=mid+1
            }
            lo
        }
        val lookup=IntArray(4097) { reference(it/4096.0) }
    }

    fun sheetByte(linear: Float): Int {
        if(linear<=0f) return 0
        if(linear>=1f) return 255
        val bits=linear.toRawBits()
        var code=PrintCodes.lookup[(linear*4096).toInt()]
        while(code>0 && bits<PrintCodes.boundaries[code-1]) code--
        while(code<255 && bits>=PrintCodes.boundaries[code]) code++
        return code
    }

    fun srgbToLinear(encoded: FloatArray): FloatArray {
        return FloatArray(encoded.size) { index -> srgbToLinear(encoded[index]) }
    }
}
