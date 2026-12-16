package com.filmfoundry.kernel

import kotlin.math.*
import com.filmfoundry.interchange.PhoneMaterialPhenomena

/** Explicit phone spatial models: full-grid separable MTF, bounded low-frequency highlight return. */
internal class PhoneExposureOptics(recipe: Map<String,Any?>,val width: Int,val height: Int,private val gain: Float) {
    private val film=recipe["film"] as? Map<*,*> ?: emptyMap<Any,Any>()
    private val look=recipe["look"] as? Map<*,*> ?: emptyMap<Any,Any>()
    private fun number(key: String,default: Float,range: ClosedFloatingPointRange<Float>): Float {
        val v=film[key] ?: return default
        require(v is Number && v.toFloat().isFinite() && v.toFloat() in range) { "$key must be within $range" }
        return v.toFloat()
    }
    private val geometry=PhoneMaterialGeometry.resolve(recipe,height,width)
    private val referencePixels=geometry?.let { it.referenceShortEdgeMm*max(width,height)/it.longEdgeMm }?.toFloat() ?: min(width,height).toFloat()
    private val sampled=recipe[PhoneMaterialPhenomena.OPTICS_OPTION]==PhoneMaterialPhenomena.SAMPLED_OPTICS
    private val mtf=if(recipe["enable_mtf"] == false) 0f else (look["emulsion_mtf_strength"] as? Number)?.toFloat()
        ?.also { require(it.isFinite() && it in 0f..1f) } ?: number("emulsion_mtf_strength",if(sampled) .25f else 0f,0f..1f)
    private val blurFraction=number("emulsion_blur_radius",.0012f,0f..0.05f)
    private val suppression=if(!sampled || mtf==0f) 0f else
        (look["digital_artifact_suppression"] as? Number)?.toFloat()?.also { require(it in 0f..1f) }
            ?: number("digital_artifact_suppression",.15f,0f..1f)
    private val kernel=if(sampled && mtf>0f && blurFraction>0f)
        SampledMtf.of(blurFraction*referencePixels,mtf,suppression) else null
    private val radius=kernel?.radius ?: if(mtf == 0f || blurFraction == 0f) 0 else max(1,(blurFraction*referencePixels).roundToInt())
    private val halo=if(recipe["enable_halation"] == false) 0f else number("halation_strength",if(sampled) .12f else 0f,0f..2f)*
        ((look["halation_multiplier"] as? Number)?.toFloat() ?: 1f).also { require(it.isFinite() && it in 0f..5f) }
    private val threshold=number("halation_threshold",.72f,0f..16f)
    private val softness=number("halation_softness",.18f,.001f..16f)
    private val core=number("halation_core_radius",.004f,0f..0.25f)*referencePixels
    private val outer=number("halation_outer_radius",.018f,0f..0.25f)*referencePixels
    private val mix=number("halation_core_mix",.62f,0f..1f)
    private val peakThreshold=number("halation_peak_threshold",.12f,.001f..1f)
    private val areaSuppression=number("halation_area_suppression",.75f,0f..1f)
    private val color=(film["halation_color"] as? List<*>)?.let { raw ->
        require(raw.size == 3);FloatArray(3) { c -> (raw[c] as? Number)?.toFloat()?.also { require(it.isFinite() && it in 0f..4f) } ?: error("Invalid halation color") }
    } ?: floatArrayOf(1f,.42f,.16f)
    val enabled get()=mtf > 0f || halo > 0f
    init {
        require(radius <= 64) { "Phone MTF support exceeds 64 rows; reduce emulsion_blur_radius explicitly" }
        if(halo>0f) require(film["halation_return_model"] in listOf(null,"compatibility_rgb")) { "Phone halation currently supports compatibility_rgb return" }
    }
    fun record(): Map<String,Any?> = mapOf("model" to if(sampled) PhoneMaterialPhenomena.SAMPLED_OPTICS else PhoneMaterialPhenomena.BOX_OPTICS,
        "mtf" to when { kernel!=null -> "phone_sampled_mtf_v2"; mtf>0f && !sampled -> "phone_separable_box_mtf_v1";else -> "omitted_v0" },
        "mtf_strength" to mtf,"mtf_radius_px" to radius,
        "halation" to if(halo>0f) "phone_highlight_return_grid_v1" else "omitted_v0","halation_strength" to halo,
        "halation_threshold" to threshold,"halation_softness" to softness,"halation_core_radius_px" to core,
        "halation_outer_radius_px" to outer,"halation_core_mix" to mix,"halation_color" to color.toList(),
        "halation_peak_threshold" to peakThreshold,"halation_area_suppression" to areaSuppression,
        "reference_short_edge_px" to referencePixels,"exposure_gain" to gain,"halation_return_model" to "compatibility_rgb",
        "halation_grid_long_edge_max" to GRID_EDGE,"boundary" to "clamp_material_edge","output_grid" to "unchanged") +
        if (kernel==null) emptyMap() else mapOf("digital_artifact_suppression" to suppression,
            "mtf_outer_weight" to kernel.outer,"mtf_blend" to kernel.blend)

    fun bind(source: LinearRgbRows): Binding {
        require(source.width == width && source.height == height)
        return Binding(source)
    }
    inner class Binding(private val source: LinearRgbRows): LinearRgbRows,AutoCloseable {
        override val width=this@PhoneExposureOptics.width
        override val height=this@PhoneExposureOptics.height
        private val filtered=BoxMtfRows(source,radius,kernel?.blend ?: mtf,kernel?.outer ?: 1.0)
        private var haloField: FloatArray?=null
        private var ready=false
        private val gw=min(GRID_EDGE,width).let { if(width>=height) it else max(1,(width.toLong()*min(GRID_EDGE,height)/height).toInt()) }
        private val gh=if(height>=width) min(GRID_EDGE,height) else max(1,(height.toLong()*gw/width).toInt())
        fun preReturnRows(start: Int,count: Int)=filtered.readRows(start,count)
        override fun readRows(start: Int,count: Int): RgbVolume {
            require(start>=0 && count>0 && start+count<=height)
            // A full request already owns its filtered samples. Read them
            // once for the highlight grid and again for the incident dose.
            val whole=if(!ready && halo>0f && radius>0 && count==height) filtered.readRows(0,height) else null
            if(!ready) { if(halo>0f) haloField=buildHalo(whole?.linearRgb);ready=true }
            val row=whole ?: filtered.readRows(start,count)
            val light=haloField ?: return row
            val values=if(radius>0) row.linearRgb else row.linearRgb.copyOf()
            for(y in 0 until count) for(x in 0 until width) {
                val u=(x+.5f)*gw/width-.5f;val v=(start+y+.5f)*gh/height-.5f
                val a=sample(light,gw,gh,u,v)*halo/gain
                val i=(y*width+x)*3
                for(c in 0..2) values[i+c]+=a*color[c]
            }
            return RgbVolume(width,count,linearRgb=values)
        }
        private fun buildHalo(whole: FloatArray?): FloatArray? {
            val sum=DoubleArray(gw*gh);val excess=DoubleArray(gw*gh);val peaks=FloatArray(gw*gh);val counts=IntArray(gw*gh)
            val step=max(1,16384/width)
            for(start in 0 until height step step) {
                source.checkActive()
                val n=min(step,height-start);val rows=whole ?: filtered.readRows(start,n).linearRgb
                val offset=if(whole==null) 0 else start*width*3
                for(y in 0 until n) for(x in 0 until width) {
                    val i=offset+(y*width+x)*3
                    val luma=max(0f,(rows[i]*.2126f+rows[i+1]*.7152f+rows[i+2]*.0722f)*gain)
                    val g=min(gh-1,(start+y)*gh/height)*gw+min(gw-1,x*gw/width)
                    sum[g]+=luma;peaks[g]=max(peaks[g],luma);counts[g]++
                    val high=max(0f,luma-threshold);val gate=(high/softness).coerceIn(0f,1f)
                    excess[g]+=high*gate*gate*(3f-2f*gate)
                }
            }
            val mean=FloatArray(sum.size) { (sum[it]/max(1,counts[it])).toFloat() }
            val local=blur(mean,gw,gh,1.1f,source::checkActive)
            var nonzero=false
            val energy=FloatArray(mean.size) { i ->
                val peak=((peaks[i]-local[i])/max(peakThreshold*max(peaks[i],1e-6f),1e-6f)).coerceIn(0f,1f)
                val area=(local[i]/max(peaks[i],1e-6f)).coerceIn(0f,1f)
                // Cell mean preserves isolated highlight energy rather than expanding its maximum.
                ((excess[i]/max(1,counts[i])).toFloat()*peak*(1f-areaSuppression*area)).also { if(it>0f) nonzero=true }
            }
            if(!nonzero) return null
            val scale=min(gw.toFloat()/width,gh.toFloat()/height)
            val a=blur(energy,gw,gh,max(.6f,core*scale),source::checkActive)
            val b=blur(energy,gw,gh,max(.6f,outer*scale),source::checkActive)
            for(i in a.indices) a[i]=a[i]*mix+b[i]*(1f-mix)
            return a
        }
        override fun close() { filtered.clear();haloField=null }
    }
    companion object {
        const val KEY="phone_exposure_optics"
        const val GRID_EDGE=384
        internal fun sample(v: FloatArray,w: Int,h: Int,x: Float,y: Float): Float {
            val x0=floor(x).toInt();val y0=floor(y).toInt();val tx=x-x0;val ty=y-y0
            fun at(a: Int,b: Int)=v[b.coerceIn(0,h-1)*w+a.coerceIn(0,w-1)]
            return (at(x0,y0)*(1-tx)+at(x0+1,y0)*tx)*(1-ty)+(at(x0,y0+1)*(1-tx)+at(x0+1,y0+1)*tx)*ty
        }
        internal fun blur(source: FloatArray,w: Int,h: Int,sigma: Float,check: ()->Unit): FloatArray {
            val r=ceil(sigma*3).toInt().coerceIn(1,288)
            val weights=DoubleArray(2*r+1) { exp(-((it-r).toDouble().pow(2))/(2*sigma*sigma)) }
            val total=weights.sum();for(i in weights.indices) weights[i]/=total
            val horizontal=FloatArray(source.size);val out=FloatArray(source.size)
            for(y in 0 until h) { check();val row=y*w
                for(x in 0 until minOf(r,w)) { var sum=0.0;for(k in -r..r) sum+=source[row+(x+k).coerceIn(0,w-1)]*weights[k+r];horizontal[row+x]=sum.toFloat() }
                for(x in r until (w-r).coerceAtLeast(r)) { var sum=0.0;val i=row+x;for(k in -r..r) sum+=source[i+k]*weights[k+r];horizontal[i]=sum.toFloat() }
                for(x in maxOf(r,w-r) until w) { var sum=0.0;for(k in -r..r) sum+=source[row+(x+k).coerceIn(0,w-1)]*weights[k+r];horizontal[row+x]=sum.toFloat() }
            }
            for(y in 0 until h) { check()
                if(y<r || y>=h-r) for(x in 0 until w) { var sum=0.0;for(k in -r..r) sum+=horizontal[(y+k).coerceIn(0,h-1)*w+x]*weights[k+r];out[y*w+x]=sum.toFloat() }
                else for(x in 0 until w) { var sum=0.0;for(k in -r..r) sum+=horizontal[(y+k)*w+x]*weights[k+r];out[y*w+x]=sum.toFloat() }
            }
            return out
        }
    }
}

/** Match the second moment of the two sampled desktop PSFs at full edge response.
 * Fractional outer taps keep the support continuous across pixel boundaries. */
private class SampledMtf(val radius: Int, val outer: Double, val blend: Float) {
    companion object {
        private fun variance(sigma: Double): Double {
            var mass = 1.0
            var moment = 0.0
            for (x in 1..ceil(4 * sigma).toInt()) {
                val w = 2 * exp(-.5 * x * x / (sigma * sigma))
                mass += w
                moment += x * x * w
            }
            return moment / mass
        }
        fun of(diameter: Float, mtf: Float, suppression: Float): SampledMtf {
            require(diameter.isFinite() && diameter <= 128f) { "Phone MTF support exceeds the row budget" }
            val sigma = max(.35, diameter * .5)
            val second = suppression * .55
            val first = mtf * (1.0 - second)
            val strength = first + second
            val v = (first * variance(sigma) + second * variance(1.8 * sigma)) / strength
            val r = max(1, ceil((sqrt(1.0 + 12.0 * v) - 1.0) * .5).toInt())
            val innerMoment = (r - 1.0) * r / 3.0
            val outer = (2 * r - 1) * (v - innerMoment) / (2 * (r * r - v))
            return SampledMtf(r, outer.coerceIn(0.0, 1.0), strength.toFloat())
        }
    }
}

/** Finite separable box PSF with mixed original signal; bounded rows, full-resolution output. */
private class BoxMtfRows(private val source: LinearRgbRows,private val radius: Int,private val strength: Float,
                         outer: Double): LinearRgbRows {
    override val width=source.width;override val height=source.height
    private val trim = 1.0 - outer
    private val norm = 2 * radius + 1 - 2 * trim
    private val compact = radius == 1 && trim != 0.0
    private val tap = outer / norm
    private data class Row(val original: FloatArray,val horizontal: FloatArray)
    private val cache=object: LinkedHashMap<Int,Row>(16,.75f,true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Int,Row>?)=size>2*radius+4
    }
    fun clear()=cache.clear()
    private fun row(y: Int): Row=cache.getOrPut(y.coerceIn(0,height-1)) {
        val input=source.readRows(y.coerceIn(0,height-1),1).linearRgb
        require(input.all { it>=-Float.MAX_VALUE && it<=Float.MAX_VALUE }) { "Non-finite optical exposure source" }
        val out=FloatArray(input.size);val span=2*radius+1
        if (compact) {
            for (i in input.indices) {
                val left = if (i < 3) i else i - 3
                val right = if (i >= input.size - 3) i else i + 3
                out[i] = (input[i] / norm + tap * (input[left].toDouble() + input[right])).toFloat()
            }
        } else for(c in 0..2) {
            var sum=0.0
            for(k in -radius..radius) sum+=input[k.coerceIn(0,width-1)*3+c]
            for(x in 0 until width) {
                out[x*3+c]=if (trim==0.0) (sum/span).toFloat() else {
                    val a=input[max(0,x-radius)*3+c].toDouble()
                    val b=input[min(width-1,x+radius)*3+c].toDouble()
                    ((sum-trim*(a+b))/norm).toFloat()
                }
                if(x+1<width) { sum-=input[(x-radius).coerceIn(0,width-1)*3+c];sum+=input[(x+radius+1).coerceIn(0,width-1)*3+c] }
            }
        }
        Row(input,out)
    }
    override fun readRows(start: Int,count: Int): RgbVolume {
        if(radius==0 || strength==0f) return source.readRows(start,count)
        val out=FloatArray(width*count*3)
        if (compact) {
            for (y in start until start+count) {
                val above=row(y-1).horizontal
                val center=row(y)
                val below=row(y+1).horizontal
                val offset=(y-start)*width*3
                for (i in above.indices) {
                    val value=center.horizontal[i]/norm + tap*(above[i].toDouble()+below[i])
                    out[offset+i]=center.original[i]*(1f-strength)+value.toFloat()*strength
                }
            }
            return RgbVolume(width,count,linearRgb=out)
        }
        val sum=DoubleArray(width*3);val span=2*radius+1
        for(k in -radius..radius) { val v=row(start+k).horizontal;for(i in sum.indices) sum[i]+=v[i] }
        for(y in start until start+count) {
            val center=row(y).original;val offset=(y-start)*width*3
            if (trim==0.0) {
                for(i in sum.indices) out[offset+i]=center[i]*(1f-strength)+(sum[i]/span).toFloat()*strength
            } else {
                val a=row(y-radius).horizontal
                val b=row(y+radius).horizontal
                for(i in sum.indices) {
                    val value=(sum[i]-trim*(a[i].toDouble()+b[i]))/norm
                    out[offset+i]=center[i]*(1f-strength)+value.toFloat()*strength
                }
            }
            if(y+1<start+count) {
                val left=row(y-radius).horizontal;val right=row(y+radius+1).horizontal
                for(i in sum.indices) { sum[i]-=left[i];sum[i]+=right[i] }
                if(y-radius>=0) cache.remove(y-radius)
            }
        }
        return RgbVolume(width,count,linearRgb=out)
    }
}
