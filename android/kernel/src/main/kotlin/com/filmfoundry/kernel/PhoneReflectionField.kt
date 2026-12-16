package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.FilmRebateGeometry
import com.filmfoundry.interchange.PhoneFactoryLighting.Lamp
import kotlin.math.*

/** Static near-field return through a transparent film. Coordinates belong to the
 * complete optical master, never to the current strip of a streamed export. */
internal class PhoneReflectionField(
    private val reflection: PhoneReflection, private val slab: PhoneSlab?, metadata: Map<String,Any?>,
    private val width: Int, private val height: Int, private val firstRow: Int, spectral: Boolean,
    cancel: (()->Unit)?
) {
    private val process=metadata["film_process_model"] as? Map<*,*>
    private val geometry=process?.get(DataKernel.MATERIAL_GEOMETRY_KEY) as? Map<*,*>
    private val length=(geometry?.get("frame_long_edge_mm") as? Number)?.toDouble()?.takeIf { it.isFinite() && it>0 }
    private val pitch=(length ?: 36.0)/max(
        FilmRebateGeometry.gateRows(metadata,width,columns=true).count(),
        FilmRebateGeometry.gateRows(metadata,height).count())
    private val exitSlope=-ln(10.0)/cos(Math.toRadians(reflection.receiving))
    private val card=slab?.open ?: 1.0
    private val lamps=checkNotNull(reflection.lights)
    private val sources=if(card==0.0) emptyArray() else Array(lamps.size) { i ->
        val lamp=lamps[i]
        val color=if(spectral) floatArrayOf(1f,1f,1f) else colorTemperatureRgb(
            if(lamp.temperature==0.0) reflection.kelvin else lamp.temperature.toFloat())
        val table=if(lamp.strip==null) null else cached(GridKey(
            lamp.copy(ev=0.0,temperature=0.0),pitch,width,height),cancel)
        Source(lamp,color,table,slab?.index ?: 1.0)
    }

    fun record()=mapOf("model" to "phone_near_field_reflection_v1",
        "frame_mm" to listOf(width*pitch,height*pitch),"scale_source" to if(length==null) "assumed_36mm" else "archive",
        "origin" to "master_centre_x_right_y_down_z_front","reference" to "flat_centre",
        "reference_distance_mm" to 36.0,"active_lamps" to lamps.size,
        "strip_integration" to "projected_cosine_two_node_v1")

    /** A null pixel is the flat centre reference, independent of the crop and row block. */
    fun position(pixel: Int?) {
        val col=if(pixel==null) (width-1)*.5 else (pixel%width).toDouble()
        val row=if(pixel==null) (height-1)*.5 else (pixel/width+firstRow).toDouble()
        val x=(col-(width-1)*.5)*pitch
        val y=(row-(height-1)*.5)*pitch
        for(source in sources) source.move(x,y,col,row)
    }

    private fun power(c: Int,d: Double,hole: Double): Double {
        if(card==0.0) return 0.0
        val exit=if(hole==1.0) 0.0 else (1-hole)*(slab?.through(d) ?: exp(exitSlope*d))
        var total=0.0
        for(source in sources) total+=source.returned(c,d,exit,hole*card)
        return total
    }

    fun reference(c: Int,d: Double)=power(c,d,0.0)
    fun spectral(d: Double,hole: Double)=power(0,if(hole>=1.0) 0.0 else d/(1-hole),hole)
    fun rgb(density: FloatArray,pixel: Int,hole: Float,out: FloatArray) {
        position(pixel)
        PhoneSlab.resolveRgb(density,pixel*3,hole,out) { c,d,f -> power(c,d,f) }
    }

    /** Only the ray directions and intensities change across pixels. Reuse both
     * Fresnel interfaces across all RGB channels, wavelengths and coating fractions. */
    private class Source(val lamp: Lamp,color: FloatArray,val table: Grid?,index: Double) {
        private val first=PhoneSlab.Ray(index,1.0)
        private val second=PhoneSlab.Ray(index,1.0)
        private val gain=36.0*36*2.0.pow(lamp.ev)
        private val rgb=DoubleArray(3) { gain*color[it] }
        private val pair=DoubleArray(4)
        private var a=0.0
        private var b=0.0
        fun move(x: Double,y: Double,col: Double,row: Double) {
            if(table==null) {
                val dx=lamp.x-x; val dy=lamp.y-y
                val r2=dx*dx+dy*dy+lamp.z*lamp.z
                val mu=lamp.z/sqrt(r2)
                a=mu/r2
                first.reset(mu)
            } else {
                table.sample(col,row,pair)
                a=pair[0]; b=pair[2]
                if(a>0) first.reset(pair[1])
                if(b>0) second.reset(pair[3])
            }
        }
        fun returned(c: Int,d: Double,exit: Double,open: Double): Double {
            var value=(a+b)*open
            if(exit>0) {
                if(a>0) value+=a*exit*first.transmitted(d)
                if(b>0) value+=b*exit*second.transmitted(d)
            }
            return value*rgb[c]
        }
    }

    private data class GridKey(val lamp: Lamp,val pitch: Double,val width: Int,val height: Int)

    /** At each site replace the strip's projected distribution by two cosines
     * preserving moments 0..3. Smooth geometry is sampled before the wavelength loop. */
    private class Grid(key: GridKey,cancel: (()->Unit)?) {
        private val nx=intervals(key.width,key.pitch)
        private val ny=intervals(key.height,key.pitch)
        private val sx=nx.toDouble()/max(1,key.width-1)
        private val sy=ny.toDouble()/max(1,key.height-1)
        private val stride=4*(nx+1)
        private val values=FloatArray(stride*(ny+1))

        init {
            val lamp=key.lamp
            val strip=checkNotNull(lamp.strip)
            val angle=Math.toRadians(strip.angle); val tilt=Math.toRadians(strip.tilt)
            val c=cos(angle); val s=sin(angle); val ct=cos(tilt); val st=sin(tilt)
            val w=(key.width-1)*key.pitch; val h=(key.height-1)*key.pitch
            for(j in 0..ny) {
                cancel?.invoke()
                val dy=lamp.y-(j.toDouble()/ny-.5)*h
                for(i in 0..nx) {
                    val dx=lamp.x-(i.toDouble()/nx-.5)*w
                    val u=c*dx+s*dy; val v=c*dy-s*dx
                    val distance=lamp.z*ct-v*st
                    val offset=j*stride+i*4
                    values[offset+1]=1f;values[offset+3]=1f
                    if(distance<=0) continue
                    var m0=0.0;var m1=0.0;var m2=0.0;var m3=0.0
                    for(k in across.indices) {
                        val shift=across[k]*strip.width*.5
                        val z=lamp.z+st*shift;val t=v+ct*shift
                        val r0=z*z+t*t
                        val factor=distance*z*acrossWeight[k]
                        for(l in along.indices) {
                            val r=u+along[l]*strip.length*.5
                            val inv=1.0/(r0+r*r)
                            val mu=z*sqrt(inv)
                            val weight=factor*alongWeight[l]*inv*inv
                            m0+=weight;m1+=weight*mu;m2+=weight*mu*mu;m3+=weight*mu*mu*mu
                        }
                    }
                    val mean=m1/m0
                    val variance=m2/m0-mean*mean
                    if(variance<=1e-12) {
                        values[offset]=m0.toFloat();values[offset+1]=mean.toFloat()
                        continue
                    }
                    val other=(m3/m0-mean*(2*m2/m0-mean*mean))/variance
                    val mid=(mean+other)*.5
                    val spread=sqrt(variance+(mean-mid)*(mean-mid))
                    val lo=(mid-spread).coerceIn(1e-9,mean)
                    val hi=(mid+spread).coerceIn(mean,1.0)
                    val a=m0*(hi-mean)/(hi-lo)
                    values[offset]=a.toFloat(); values[offset+1]=lo.toFloat()
                    values[offset+2]=(m0-a).toFloat(); values[offset+3]=hi.toFloat()
                }
            }
        }
        fun sample(x: Double,y: Double,out: DoubleArray) {
            val u=x*sx;val v=y*sy
            val i=min(nx-1,u.toInt()); val j=min(ny-1,v.toInt())
            val fx=u-i;val fy=v-j
            val p=j*stride+i*4
            for(k in 0..3) {
                val a=p+k; val b=a+stride
                out[k]=(values[a]*(1-fx)+values[a+4]*fx)*(1-fy)+(values[b]*(1-fx)+values[b+4]*fx)*fy
            }
        }
    }

    companion object {
        private const val LIMIT=128
        private fun intervals(size: Int,pitch: Double): Int {
            // Even interval counts place the reference at an actual grid node.
            val count=minOf(size-1,LIMIT,ceil((size-1)*pitch/.4).toInt()).coerceAtLeast(1)
            return count+count%2
        }
        private val cache=object: LinkedHashMap<GridKey,Grid>(4,.75f,true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<GridKey,Grid>)=size>4
        }
        private fun cached(key: GridKey,cancel: (()->Unit)?): Grid {
            synchronized(cache) { cache[key]?.let { return it } }
            val value=Grid(key,cancel)
            return synchronized(cache) { cache.getOrPut(key) { value } }
        }
        fun scratchBytes(recipe: Map<String,Any?>): Long {
            if(!com.filmfoundry.interchange.PhoneScanModels.free(recipe)) return 0L
            val items=(recipe["scanner"] as? Map<*,*>)?.get("reflection_lights") ?: recipe["reflection_lights"]
            val strips=(items as? List<*>)?.count {
                it is Map<*,*> && it["enabled"]!=false && it["kind"]=="strip"
            } ?: 0
            return min(4,strips)*16L*(LIMIT+1)*(LIMIT+1)
        }

        // Gauss-Legendre area rule with weights normalized to unit power.
        private val across=doubleArrayOf(-sqrt(.6),0.0,sqrt(.6))
        private val acrossWeight=doubleArrayOf(5/18.0,4/9.0,5/18.0)
        private val along=doubleArrayOf(-.98940093499165,-.94457502307323,-.86563120238783,-.75540440835500,
            -.61787624440264,-.45801677765723,-.28160355077926,-.09501250983764,
             .09501250983764,.28160355077926,.45801677765723,.61787624440264,
             .75540440835500,.86563120238783,.94457502307323,.98940093499165)
        private val alongWeight=doubleArrayOf(.01357622970588,.03112676196932,.04757925584125,.06231448562777,
            .07479799440829,.08457825969750,.09130170752246,.09472530522753,
            .09472530522753,.09130170752246,.08457825969750,.07479799440829,
            .06231448562777,.04757925584125,.03112676196932,.01357622970588)
    }
}
