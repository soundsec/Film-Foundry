package com.filmfoundry.kernel

import com.filmfoundry.interchange.PhoneScanModels.SlabSettings
import kotlin.math.*

/** Local, incoherent sheet in air. Only this transfer is tabulated. Light and sensor stay linear. */
internal class PhoneSlab(private val settings: SlabSettings, reflection: PhoneReflection?) {
    private data class Path(val index: Double,val order: Int,val cone: Double,
                            val rho: Double?,val incident: Double?,val view: Double,val exitOnly: Boolean=false)
    private val path=pathFor(settings,reflection)
    val index get()=settings.index
    val open=(path.rho ?: 1.0)*cos(Math.toRadians(path.incident ?: 0.0))
    private val relief=reflection?.relief==true
    val captureModel=when {
        reflection==null -> "phone_slab_transmission_v1"
        relief -> "phone_slab_relief_reflection_v1"
        else -> "phone_slab_backed_reflection_v1"
    }
    private val table=lookup(path)

    fun record(spectral: Boolean): Map<String,Any?> = mapOf(
        "model" to "phone_slab_power_lookup_v1","requested_model" to settings.model,
        "relative_refractive_index" to path.index,"quadrature_order" to path.order,
        "quadrature" to "gauss_legendre_projected_cosine","normal_density" to "internal_single_pass",
        "integration" to if(spectral) "per_wavelength" else "effective_rgb",
        "surrounding_medium" to "air","polarization" to "unpolarized"
    ) + if(path.rho==null) mapOf("cone_half_angle_deg" to path.cone,"normalization" to "open_gate")
        else mapOf("backing" to "lambertian_air_gap","reflectance" to path.rho,
            "front_specular" to if(relief) "ggx" else "excluded","backing_feedback" to "all_orders")

    // Uniform in sqrt(D) for finer resolution near clear film. Four-point interpolation
    // is bounded by adjacent powers. D>=64 cannot contribute to a Float sensor sample.
    fun through(density: Double): Double {
        require(density.isFinite() && density>=-1e-6) { "Slab needs finite, nonnegative internal density" }
        if(density<=0.0) return table[0]
        if(density>=64.0) return 0.0
        val u=sqrt(density)*SCALE
        val i=u.toInt()
        val j=i.coerceIn(1,table.size-3)
        val t=u-j
        val power=(t-1)*(t-2)*(.5*(t+1)*table[j]-t/6*table[j-1]) +
            (t+1)*t*((2-t)*.5*table[j+1]+(t-1)/6*table[j+2])
        return power.coerceIn(table[i+1],table[i])
    }

    // Spectral deposits are stored per pixel. RGB masters store an open-air power mixture.
    fun spectral(density: Double,hole: Double): Double = when {
        hole<=0.0 -> through(density)
        hole>=1.0 -> open
        else -> hole*open+(1-hole)*through(density/(1-hole))
    }

    fun rgb(density: FloatArray,offset: Int,hole: Float,out: FloatArray) {
        resolveRgb(density,offset,hole,out) { _,d,f -> f*open+(1-f)*through(d) }
    }

    /** Reuse the interface factors at a pixel across all wavelengths. */
    internal class Ray(private val index: Double,mu: Double,val weight: Double=1.0) {
        var mu=mu
            private set
        private var rs=0.0
        private var rp=0.0
        private var slope=0.0
        init { reset(mu) }
        fun reset(cosine: Double) {
            mu=cosine
            if(index==1.0) {
                slope=-ln(10.0)/mu
                return
            }
            val q=sqrt((index-1)*(index+1)+mu*mu)/index
            rs=((mu-index*q)/(mu+index*q)).let { it*it }
            rp=((index*mu-q)/(index*mu+q)).let { it*it }
            slope=-ln(10.0)/q
        }

        // Sum all internal returns separately for s and p before averaging powers.
        inline fun <T> powers(d: Double,accept: (Double,Double)->T): T {
            val a=exp(slope*d)
            val ts=(1-rs)*(1-rs)*a/(1-(rs*a)*(rs*a))
            val tp=(1-rp)*(1-rp)*a/(1-(rp*a)*(rp*a))
            return accept(.5*(ts+tp),.5*(rs+rp+a*(rs*ts+rp*tp)))
        }
        fun transmitted(d: Double)=if(index==1.0) exp(slope*d) else powers(d) { t,_ -> t }
    }

    companion object {
        private fun pathFor(settings: SlabSettings,reflection: PhoneReflection?) =
            if(reflection==null) Path(settings.index,settings.order,settings.cone,null,null,0.0)
            else Path(settings.index,settings.order,0.0,settings.backing,
                if(reflection.diffuse || reflection.lights!=null) null else abs(reflection.incident),
                abs(reflection.receiving),reflection.lights!=null)

        // A touch control only needs the clear sample. Do not build a scan LUT on the UI thread.
        fun clearReturn(settings: SlabSettings,light: PhoneReflection): Double {
            val path=pathFor(settings,light)
            return synchronized(cache) { cache[path]?.get(0) } ?: build(path,1)[0]
        }

        inline fun resolveRgb(density: FloatArray,offset: Int,hole: Float,out: FloatArray,
                              response: (Int,Double,Double)->Double) {
            forBulk(density,offset,hole) { c,d,f -> out[offset+c]=response(c,d,f).toFloat() }
        }

        /** Undo the original RGB open-air mixture once, before the nonlinear light path. */
        inline fun forBulk(density: FloatArray,offset: Int,hole: Float,response: (Int,Double,Double)->Unit) {
            if(hole<=0f) {
                for(i in offset..offset+2) response(i-offset,density[i].toDouble(),0.0)
                return
            }
            val maxD=maxOf(density[offset],density[offset+1],density[offset+2]).toDouble()
            val fraction=min(hole.toDouble(),10.0.pow(-maxD))
            for(i in offset..offset+2) {
                val d=density[i].toDouble()
                require(d.isFinite() && d>=-1e-6) { "Invalid punched density" }
                val bulk=(10.0.pow(-max(d,0.0))-fraction)/max(1-fraction,1e-12)
                response(i-offset,-log10(max(bulk,1e-35)),fraction)
            }
        }

        private const val SCALE=512
        private val cache=object: LinkedHashMap<Path,DoubleArray>(4,.75f,true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Path,DoubleArray>)=size>4
        }
        private fun lookup(path: Path): DoubleArray {
            synchronized(cache) { cache[path]?.let { return it } }
            val built=build(path)
            return synchronized(cache) { cache.getOrPut(path) { built } }
        }

        private fun build(path: Path,size: Int=8*SCALE+1): DoubleArray {
            val rho=path.rho
            if(rho==0.0) return DoubleArray(size)
            val rays=projected(path,if(rho==null) cos(Math.toRadians(path.cone)) else 0.0)
            val light=path.incident?.let { Ray(path.index,cos(Math.toRadians(it))) }
            val view=Ray(path.index,cos(Math.toRadians(path.view)))
            return DoubleArray(size) { i ->
                val x=i.toDouble()/SCALE
                val d=x*x
                var incoming=if(path.exitOnly) 1.0 else 0.0
                var feedback=0.0
                for(ray in rays) ray.powers(d) { t,r ->
                    if(light==null && !path.exitOnly) incoming+=ray.weight*t
                    if(rho!=null) feedback+=ray.weight*r
                }
                if(rho==null) incoming else {
                    if(light!=null) incoming=light.mu*light.transmitted(d)
                    // The card depolarizes each return. Direct front glare is excluded.
                    rho*incoming*view.transmitted(d)/(1-rho*feedback)
                }
            }
        }

        /** Gauss-Legendre on [lower,1] with unit projected flux 2 mu dmu/(1-lower^2). */
        private fun projected(path: Path,lower: Double): Array<Ray> {
            if(lower==1.0) return arrayOf(Ray(path.index,1.0))
            val n=path.order
            return Array(n) { i ->
                var z=cos(PI*(i+.75)/(n+.5))
                var derivative: Double
                var iterations=0
                do {
                    var prev=1.0
                    var current=z
                    for(k in 2..n) {
                        val next=((2*k-1)*z*current-(k-1)*prev)/k
                        prev=current
                        current=next
                    }
                    derivative=n*(prev-z*current)/(1-z*z)
                    val delta=current/derivative
                    z-=delta
                    check(++iterations<=16)
                } while(abs(delta)>1e-15)
                val mu=lower+(1+z)*(1-lower)/2
                val weight=2/((1-z*z)*derivative*derivative)
                Ray(path.index,mu,weight*mu/(1+lower))
            }
        }
    }
}
