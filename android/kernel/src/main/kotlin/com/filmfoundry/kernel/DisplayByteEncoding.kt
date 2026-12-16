package com.filmfoundry.kernel

/** Exact existing Float sRGB -> truncated byte, using monotonic Float boundaries. */
internal object DisplayByteEncoding {
    private fun reference(value: Float)=(PhoneObserve.encodeDisplaySample(value)*255).toInt()
    // A bin spans 65536 adjacent positive Floats. Between 2^-12 and 1 it
    // crosses at most one sRGB byte boundary. Encode that step as an integer
    // carry so each channel needs just one lookup, even next to a boundary.
    private const val FIRST=0x3980 // upper bits of 2^-12, below the first step
    private const val END=0x3f80   // upper bits of 1
    private val steps=IntArray(END-FIRST) { bin ->
        val start=(FIRST+bin) shl 16
        val base=reference(Float.fromBits(start))
        val high=reference(Float.fromBits(start+0xffff))
        if(high==base) base shl 16 else {
            check(high==base+1)
            var lo=1;var hi=0xffff
            while(lo<hi) {
                val mid=(lo+hi) ushr 1
                if(reference(Float.fromBits(start+mid))>base) hi=mid else lo=mid+1
            }
            (high shl 16)-lo
        }
    }
    fun encode(linear: Float): Int {
        val bits=linear.toRawBits()
        val bin=bits ushr 16
        if(bin<FIRST || bin>=END) return if(linear>=1f) 255 else 0
        return (steps[bin-FIRST]+(bits and 0xffff)) ushr 16
    }

    fun argb(r: Float,g: Float,b: Float)=0xff000000.toInt() or
        (encode(r) shl 16) or (encode(g) shl 8) or encode(b)
}
