package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.FilmRebateGeometry
import com.filmfoundry.interchange.PhoneScanModels
import kotlin.math.*

/** Static front reflection. Add achromatic linear power before spill, lamp EV and readout. */
internal class PhoneReliefScan(private val config: PhoneScanModels.Relief, slab: PhoneScanModels.SlabSettings,
                               light: PhoneReflection) {
    private val index=slab.index
    private val az=Math.toRadians(config.azimuth)
    private val ax=cos(az)
    private val ay=sin(az)
    private val incident=Math.toRadians(light.incident)
    private val view=Math.toRadians(light.receiving)
    private val half=(incident+view)*.5
    private val ls=sin(incident); private val lc=cos(incident)
    private val vs=sin(view); private val vc=cos(view)
    private val hs=sin(half); private val hc=cos(half)
    private val f=fresnel(cos((incident-view)*.5),index)
    private val dome=if(light.diffuse && index>1.0) dome(index) else null

    val flat=glint(0.0,0.0,config.roughness).toFloat()

    private fun glint(dx: Double,dy: Double,alpha: Double): Double {
        if(index==1.0) return 0.0
        val nz=1/sqrt(1+dx*dx+dy*dy)
        val slope=-(dx*ax+dy*ay)*nz
        val v=slope*vs+nz*vc
        if(v<=0) return 0.0
        if(dome!=null) return dome.response(v.coerceAtMost(1.0),alpha)
        val l=slope*ls+nz*lc
        val h=slope*hs+nz*hc
        if(l<=0 || h<=0) return 0.0
        val a=alpha*alpha
        val d=1+(a-1)*h*h
        return .25*f*a/(d*d)*smith(l,v,a)
    }

    fun add(film: OpticalMaster,first: Int,total: Int,holes: FloatArray?,perforations: ScanPerforations?,
            read: ((Int,Int)->OpticalMaster)?,rgb: FloatArray,blank: FloatArray,check: (()->Unit)?): Map<String,Any?> {
        val meta=film.metadata
        val process=meta["film_process_model"] as? Map<*,*>
        val saved=process?.get("relief_response")
        val response=requireNotNull(if(saved!=null) PhoneReliefResponse.parse(saved)
            else PhoneReliefResponse.stock(emptyMap<String,Any?>(),meta)) { "Unknown dry emulsion response" }
        val geometry=process?.get(DataKernel.MATERIAL_GEOMETRY_KEY) as? Map<*,*>
        val length=(geometry?.get("frame_long_edge_mm") as? Number)?.toDouble()?.takeIf { it.isFinite() && it>0 }
        val rows=film.opticalDensityRgb.shape[0];val width=film.opticalDensityRgb.shape[1]
        val gate=max(FilmRebateGeometry.gateRows(meta,width,columns=true).count(),FilmRebateGeometry.gateRows(meta,total).count())
        val pitch=1000.0*(length ?: 36.0)/max(1,gate)
        val dry=film.emulsionGeometry?.values
        val fallbackAlpha=(config.roughness*response.roughness/.08).coerceIn(.025,1.0)
        val sigma=12.0/pitch
        val radius=if(exp(-.5/(sigma*sigma))<1e-8) 0 else min(MAX_RADIUS,ceil(3*sigma).toInt())
        val weights=DoubleArray(2*radius+1) { exp(-.5*((it-radius)/sigma).pow(2)) }
        val sum=weights.sum()
        for(i in weights.indices) weights[i]/=sum
        val heightScale=config.height*(if(dry==null) response.retention else 1.0)/3.0
        val base=film.clearBaseOpticalDensityRgb
        for(c in 0..2) blank[c]+=flat
        val step=max(1,TILE/width)
        val pad=radius+1
        val scale=heightScale/(8*pitch)
        for(start in 0 until rows step step) {
            check?.invoke()
            val end=min(rows,start+step)
            val lo=max(-first,start-pad);val hi=min(total-first,end+pad)
            val size=(hi-lo)*width
            val z=FloatArray(size)
            val mask=if(holes!=null || perforations!=null) FloatArray(size) else null
            fun fill(item: OpticalMaster,from: Int,to: Int,offset: Int,h: FloatArray?) {
                val layer=item.emulsionGeometry?.values
                require((layer==null)==(dry==null))
                val density=item.opticalDensityRgb.values
                for(i in 0 until (to-from)*width) {
                    val p=i+offset*width
                    val dest=i+(from-lo)*width
                    val hole=h?.get(p) ?: 0f
                    if(mask!=null) mask[dest]=1f-hole
                    if(hole>=1f) continue
                    if(layer!=null) z[dest]=layer[2*p]*(1f-hole)
                    else {
                        var amount=0.0
                        PhoneSlab.forBulk(density,p*3,hole) { c,d,_ ->
                            amount+=1-10.0.pow(-max(0.0,d-(base?.get(c) ?: 0f)))
                        }
                        z[dest]=(amount*(1-hole)).toFloat()
                    }
                }
            }
            fun adjacent(from: Int,to: Int) {
                val item=checkNotNull(read)(first+from,to-from)
                fill(item,from,to,0,perforations?.fractions(first+from,to-from))
            }
            if(lo<0) adjacent(lo,0)
            fill(film,max(0,lo),min(rows,hi),max(0,lo),holes)
            if(hi>rows) adjacent(rows,hi)
            if(radius>0) {
                val tmp=FloatArray(size)
                fun filter(values: FloatArray) {
                    for(y in 0 until hi-lo) {
                        check?.invoke()
                        for(x in 0 until width) {
                            var value=0.0
                            for(k in -radius..radius) value+=weights[k+radius]*values[y*width+(x+k).coerceIn(0,width-1)]
                            tmp[y*width+x]=value.toFloat()
                        }
                    }
                    for(y in max(0,start-lo-1) until min(hi-lo,end-lo+1)) for(x in 0 until width) {
                        var value=0.0
                        for(k in -radius..radius) value+=weights[k+radius]*tmp[(y+k).coerceIn(0,hi-lo-1)*width+x]
                        values[y*width+x]=value.toFloat()
                    }
                }
                filter(z)
                if(mask!=null) {
                    filter(mask)
                    for(p in z.indices) z[p]/=max(1e-12f,mask[p])
                }
            } else if(mask!=null) for(p in z.indices) if(mask[p]>0) z[p]/=mask[p]
            for(y in start until end) {
                check?.invoke()
                val mid=(y-lo)*width;val top=max(0,mid-width);val bot=min(size-width,mid+width)
                for(x in 0 until width) {
                    val p=y*width+x
                    val cover=1f-(holes?.get(p) ?: 0f)
                    if(cover<=0) continue
                    val left=max(0,x-1);val right=min(width-1,x+1)
                    val tl=z[top+left];val tr=z[top+right];val bl=z[bot+left];val br=z[bot+right]
                    val dx=(tr-tl+2*(z[mid+right]-z[mid+left])+br-bl)*scale
                    val dy=(bl-tl+2*(z[bot+x]-z[top+x])+br-tr)*scale
                    val alpha=if(dry==null) fallbackAlpha else (dry[p*2+1]*config.roughness/.1).coerceIn(.025,1.0)
                    val spec=(glint(dx,dy,alpha)*cover).toFloat()
                    for(c in 0..2) rgb[3*p+c]+=spec
                }
            }
        }
        return mapOf("emulsion_relief" to mapOf("model" to "phone_static_relief_ggx_v1",
            "height_source" to if(dry==null) "net_density_proxy" else "developed_geometry",
            "height_um" to config.height,"ggx_alpha" to config.roughness,"azimuth_deg" to config.azimuth,
            "material_response" to response.record(),"pixel_pitch_um" to pitch,"smoothing_sigma_um" to 12.0,
            "smoothing_radius_px" to radius,"scale_source" to if(length==null) "assumed_36mm" else "archive"))
    }

    /** Uniform dome. Integrate projected GGX half vectors only for the roughness bands in use. */
    private class Dome(val index: Double) {
        private val tables=Array(33) { k -> lazy { build(.025*40.0.pow(k/32.0)) } }
        private fun build(alpha: Double): DoubleArray {
            val a=alpha*alpha
            val phi=DoubleArray(24) { cos((it+.5)*PI/12) }
            return DoubleArray(129) { i ->
                val v=i/128.0;val sine=sqrt(1-v*v)
                var total=0.0
                for(j in nodes.indices) for(sign in -1..1 step 2) {
                    val u=.5*(1+sign*nodes[j])
                    val hz=1/sqrt(1+a*u/(1-u))
                    val side=sine*sqrt(max(0.0,1-hz*hz))
                    var ring=0.0
                    for(c in phi) {
                        val vh=v*hz+side*c
                        val l=2*vh*hz-v
                        if(l>0) ring+=fresnel(vh,index)*smith(l,v,a)*vh/hz
                    }
                    total+=weights[j]*ring/48.0
                }
                total
            }
        }
        fun response(v: Double,alpha: Double): Double {
            val pos=(ln(alpha/.025)*32/ln(40.0)).coerceIn(0.0,32.0)
            val band=min(31,pos.toInt())
            val x=v*128;val i=min(127,x.toInt())
            val a=tables[band].value;val b=tables[band+1].value
            val lo=a[i]+(a[i+1]-a[i])*(x-i)
            val hi=b[i]+(b[i+1]-b[i])*(x-i)
            return lo+(hi-lo)*(pos-band)
        }
    }

    companion object {
        private const val MAX_RADIUS=12
        private const val TILE=32768
        private val nodes=doubleArrayOf(.125233408511469,.36783149899818,.587317954286617,.769902674194305,.904117256370475,.981560634246719)
        private val weights=doubleArrayOf(.249147045813403,.233492536538355,.203167426723066,.160078328543346,.106939325995318,.047175336386512)
        private val domes=object: LinkedHashMap<Double,Dome>(4,.75f,true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Double,Dome>)=size>4
        }
        private fun dome(index: Double)=synchronized(domes) { domes.getOrPut(index) { Dome(index) } }
        private fun fresnel(c: Double,index: Double): Double {
            val q=sqrt(1-(1-c*c)/(index*index))
            val s=(c-index*q)/(c+index*q);val p=(index*c-q)/(index*c+q)
            return .5*(s*s+p*p)
        }
        private fun smith(l: Double,v: Double,a: Double)=
            2*l/max(1e-20,l*sqrt(a+(1-a)*v*v)+v*sqrt(a+(1-a)*l*l))
        fun scratch(recipe: Map<String,Any?>,width: Int,height: Int,stream: Boolean): Long {
            if(!PhoneScanModels.relief(recipe)) return 0L
            val extra=2L*width*(MAX_RADIUS+1)
            return 12L*min(width.toLong()*height,TILE+extra)+
                (if(stream) 88L*extra+8L*max(16384,width) else 0L)+40*1024
        }
    }
}
