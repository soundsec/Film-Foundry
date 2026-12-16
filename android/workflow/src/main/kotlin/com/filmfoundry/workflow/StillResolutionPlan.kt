package com.filmfoundry.workflow

import com.filmfoundry.interchange.StillFrameFormat

/** Capture planning only. Reuses the frozen aperture geometry; never resamples an exposure. */
object StillResolutionPlan {
    private fun sameSize(a: Pair<Int,Int>,b: Pair<Int,Int>) =
        a == b || a.first == b.second && a.second == b.first
    /** Resolve a locked sensor grid without changing its pixel count or aspect ratio. */
    fun match(size: Pair<Int,Int>,advertised: List<Pair<Int,Int>>): Pair<Int,Int>? =
        advertised.firstOrNull { sameSize(it,size) && it.first>0 && it.second>0 }

    /** Exact means exact, even when the selected dimensions happened to be the largest. */
    fun forLens(requested: Pair<Int,Int>?,sizes: List<Pair<Int,Int>>,format: String?,
               followMaximum: Boolean,held: Pair<Int,Int>?=null): Pair<Int,Int>? {
        if(held!=null) return checkNotNull(match(held,sizes)) { "The current exposure requires the same dimensions" }
        if(followMaximum) return requireNotNull(if(format!=null) ranked(sizes,format).firstOrNull()?.source
            else sizes.filter { it.first>0 && it.second>0 }.maxByOrNull { it.first.toLong()*it.second })
        return requested?.let { requireNotNull(match(it,sizes)) { "Selected capture size unavailable" } }
    }

    fun isMaximum(size: Pair<Int,Int>,sizes: List<Pair<Int,Int>>,format: String): Boolean =
        ranked(sizes,format).firstOrNull()?.source?.let { sameSize(size,it) } == true ||
            sizes.maxByOrNull { it.first.toLong()*it.second }?.let { sameSize(size,it) } == true

    data class Estimate(val source: Pair<Int,Int>,val gate: StillFrameFormat) {
        val sourcePixels: Long get()=source.first.toLong()*source.second
        val imagePixels: Long get()=gate.width.toLong()*gate.height
        val exposedPixels: Long get()=gate.openArea().let { it[2].toLong()*it[3] }
        val retainedFraction: Double get()=imagePixels.toDouble()/sourcePixels
    }

    fun estimate(size: Pair<Int,Int>,format: String,panorama: Boolean=false,
        model: String=StillFrameFormat.MODEL): Estimate =
        Estimate(size,StillFrameFormat.create(format,panorama,size.first,size.second,model))

    /** Only advertised normal outputs. Largest useful aperture wins, not the source MP label. */
    fun ranked(sizes: List<Pair<Int,Int>>,format: String): List<Estimate> = sizes
        .filter { it.first>0 && it.second>0 }.distinct().map { estimate(it,format) }
        .sortedWith(compareByDescending<Estimate> { it.imagePixels }
            .thenByDescending { it.retainedFraction }.thenBy { it.sourcePixels }
            .thenByDescending { it.source.first }.thenByDescending { it.source.second })
}
