package com.filmfoundry.kernel

import kotlin.math.pow

/** Opt in only for an immutable frame with separate row buffers and thread-safe cancellation. */
interface SceneRowFork {
    fun workerRows(slot: Int): LinearRgbRows
}

/** A fixed film sheet in front of a spatial RGB scene. Display only; no inversion or material edits. */
class PhoneSceneTransmission(optical: OpticalMaster,checkCancel: ()->Unit={}) {
    init { PhoneReflection.requireFilm(optical.metadata) }
    private val filmWidth=optical.opticalDensityRgb.shape[1]
    private val filmHeight=optical.opticalDensityRgb.shape[0]
    private val transmission=FloatArray(optical.opticalDensityRgb.values.size) { i ->
        if(i%(filmWidth*3)==0) checkCancel()
        10.0.pow((-optical.opticalDensityRgb.values[i].coerceAtLeast(0f)).toDouble()).toFloat().coerceAtLeast(1e-6f)
    }
    // Bounds are half-open in viewport pixel centres. No RGB slots are needed for the surround.
    internal class Layer(val width: Int,val height: Int,val zoom: Float,val x: Float,val y: Float,
        val left: Float,val top: Float,val fw: Float,val fh: Float,previous: Layer?) {
        private fun edge(v: Float,limit: Int)=kotlin.math.ceil(v.toDouble()-.5).toInt().coerceIn(0,limit)
        val x0=edge(left,width)
        val x1=edge(left+fw,width)
        val y0=edge(top,height)
        val y1=edge(top+fh,height)
        val stride=x1-x0
        val size=stride*(y1-y0)
        val placement=Any()
        val samples: FloatArray=buffer(previous?.samples,3)

        // Reuse space while dragging. Grow in steps during a pinch, release a large
        // zoom buffer when the sheet returns to its normal size.
        fun buffer(old: FloatArray?,channels: Int): FloatArray {
            val needed=size*channels
            if(old==null) return FloatArray(needed)
            if(old.size>=needed) {
                if(zoom!=1f || x!=0f || y!=0f || old.size<=maxOf(needed+needed/2,channels*width)) return old
                return FloatArray(needed)
            }
            val capacity=minOf(width*height*channels,old.size+old.size/4)
            return FloatArray(maxOf(needed,capacity))
        }
    }
    private var cached: Layer?=null
    private var columnX=FloatArray(0)

    private fun layer(scene: LinearRgbRows,zoom: Float,x: Float,y: Float): Layer {
        val w=scene.width;val h=scene.height
        require(w>0 && h>0 && zoom.isFinite() && zoom in 1f..5f && x.isFinite() && y.isFinite())
        val previous=cached
        if(previous!=null && previous.width==w && previous.height==h && previous.zoom==zoom &&
            previous.x==x && previous.y==y) return previous
        val scale=minOf(w*.86f/filmWidth,h*.86f/filmHeight)*zoom
        val fw=filmWidth*scale;val fh=filmHeight*scale
        val layer=Layer(w,h,zoom,x,y,(w-fw)/2+x*w,(h-fh)/2+y*h,fw,fh,previous)
        // The old buffer becomes invalid as soon as it is reused, even if this render is cancelled.
        cached=null
        scene.checkActive()
        if(columnX.size!=w) columnX=FloatArray(w)
        for(gx in layer.x0 until layer.x1)
            columnX[gx]=((gx+.5f-layer.left)/scale-.5f).coerceIn(0f,(filmWidth-1).toFloat())
        var offset=0
        for(gy in layer.y0 until layer.y1) {
            scene.checkActive()
            val sy=((gy+.5f-layer.top)/scale-.5f).coerceIn(0f,(filmHeight-1).toFloat())
            for(gx in layer.x0 until layer.x1) {
                sample(columnX[gx],sy,layer.samples,offset)
                offset+=3
            }
        }
        scene.checkActive()
        cached=layer
        return layer
    }
    private fun sample(sx: Float,sy: Float,out: FloatArray,index: Int) {
        val x0=sx.toInt();val y0=sy.toInt();val fx=sx-x0;val fy=sy-y0
        val a=(y0*filmWidth+x0)*3;val b=(y0*filmWidth+minOf(x0+1,filmWidth-1))*3
        val c=(minOf(y0+1,filmHeight-1)*filmWidth+x0)*3;val d=(minOf(y0+1,filmHeight-1)*filmWidth+minOf(x0+1,filmWidth-1))*3
        for(channel in 0..2) out[index+channel]=transmission[a+channel]*(1-fx)*(1-fy)+transmission[b+channel]*fx*(1-fy)+
            transmission[c+channel]*(1-fx)*fy+transmission[d+channel]*fx*fy
    }
    @Synchronized fun render(scene: LinearRgbRows,zoom: Float=1f,x: Float=0f,y: Float=0f): ScanObservation {
        val w=scene.width;val h=scene.height;val layer=layer(scene,zoom,x,y)
        val out=FloatArray(w*h*3)
        var start=0
        while(start<h) {
            scene.checkActive()
            val count=minOf(32,h-start)
            val rgb=scene.borrowRgb(start,count)
            rgb.copyInto(out,start*w*3)
            for(gy in maxOf(start,layer.y0) until minOf(start+count,layer.y1)) {
                var at=(gy*w+layer.x0)*3
                val offset=(gy-layer.y0)*layer.stride*3
                for(i in offset until offset+layer.stride*3) {
                    out[at]=(layer.samples[i]*out[at].coerceAtLeast(1e-6f)).coerceIn(1e-6f,1f)
                    at++
                }
            }
            start+=count
        }
        scene.checkActive();PhoneObserve.encodeRows(out,emptyMap(),true)
        return ScanObservation(com.filmfoundry.interchange.FloatNd(intArrayOf(h,w,3),out),mapOf("observe_mode" to "viewer_light_table",
            "scene_transmission" to mapOf("model" to "phone_live_rgb_film_sheet_v1","film_rect" to listOf(layer.left/w,layer.top/h,layer.fw/w,layer.fh/h),
                "polarity" to "unchanged","light" to "spatial_linear_rgb","display_only" to true)))
    }
    /** One projection per distinct pose or placement. Cache the two interpolation axes separately. */
    class FrontReflection internal constructor(private val surface: PhoneRelief) {
        private val light=FloatArray(surface.width*surface.height)
        private var last: Any?=null
        private var projected=FloatArray(0)
        private var columns=FloatArray(0)
        private var rows=FloatArray(0)
        private lateinit var lamp: DoubleArray
        private lateinit var eye: DoubleArray
        private var weight=0f
        private var dirty=true
        private var left=0;private var right=0;private var top=0;private var bottom=0

        fun update(lamp: DoubleArray,eye: DoubleArray,weight: Float) {
            this.lamp=lamp;this.eye=eye;this.weight=weight
            dirty=true
        }

        internal fun project(layer: Layer,scene: LinearRgbRows): FloatArray? {
            if(layer.size==0) return null
            val moved=last!==layer.placement
            if(!moved && !dirty) return projected
            last=null
            val sw=surface.width;val sh=surface.height
            val w=layer.stride;val h=layer.y1-layer.y0
            if(moved) {
                projected=layer.buffer(projected,1)
                if(columns.size!=layer.width) columns=FloatArray(layer.width)
                if(rows.size!=layer.height) rows=FloatArray(layer.height)
                for(x in 0 until w) columns[x]=((x+layer.x0+.5f-layer.left)*sw/layer.fw-.5f)
                    .coerceIn(0f,(sw-1).toFloat())
                for(y in 0 until h) rows[y]=((y+layer.y0+.5f-layer.top)*sh/layer.fh-.5f)
                    .coerceIn(0f,(sh-1).toFloat())
            }
            // Include both taps of the last bilinear sample. A pan inside the
            // already shaded region can reproject without shading the surface again.
            val x0=columns[0].toInt();val x1=minOf(sw,columns[w-1].toInt()+2)
            val y0=rows[0].toInt();val y1=minOf(sh,rows[h-1].toInt()+2)
            if(dirty || x0<left || x1>right || y0<top || y1>bottom) {
                dirty=true
                surface.front(lamp,eye,weight,light,x0,x1,y0,y1,scene::checkActive)
                left=x0;right=x1;top=y0;bottom=y1
                dirty=false
            }
            var dest=0
            for(y in 0 until h) {
                scene.checkActive()
                val sy=rows[y];val iy=sy.toInt()
                val a=iy*sw;val b=minOf(a+sw,(sh-1)*sw);val fy=sy-iy
                for(x in 0 until w) {
                    val sx=columns[x];val i=sx.toInt();val j=minOf(i+1,sw-1);val fx=sx-i
                    val upper=light[a+i]+fx*(light[a+j]-light[a+i])
                    val lower=light[b+i]+fx*(light[b+j]-light[b+i])
                    projected[dest++]=upper+fy*(lower-upper)
                }
            }
            last=layer.placement
            return projected
        }
    }

    private fun surround(rgb: FloatArray,out: IntArray,first: Int,end: Int,blockStart: Int) {
        var at=(first-blockStart)*3
        for(i in first until end) {
            out[i]=DisplayByteEncoding.argb(rgb[at],rgb[at+1],rgb[at+2])
            at+=3
        }
    }

    /** Same readout and final 8-bit truncation as the viewer, in a caller-owned packed buffer. */
    @Synchronized fun renderArgb(scene: LinearRgbRows,out: IntArray,zoom: Float=1f,x: Float=0f,y: Float=0f,
                                 front: FrontReflection?=null) {
        val w=scene.width;val h=scene.height;require(out.size==w*h)
        val layer=layer(scene,zoom,x,y)
        val glints=front?.project(layer,scene)
        if (scene is SceneRowFork && w*h>=131072) {
            // All workers finish before the camera is allowed to recycle its plane buffers.
            PhonePixelWork.bands((h+31)/32,w*h,65536) { slot,first,end ->
                val input=if(slot==0) scene else scene.workerRows(slot)
                compose(input,out,layer,glints,first*32,minOf(h,end*32))
            }
        } else compose(scene,out,layer,glints,0,h)
        scene.checkActive()
    }

    private fun compose(scene: LinearRgbRows,out: IntArray,layer: Layer,glints: FloatArray?,first: Int,end: Int) {
        val w=scene.width
        val samples=layer.samples
        var start=first
        while(start<end) {
            scene.checkActive()
            val count=minOf(32,end-start)
            val rgb=scene.borrowRgb(start,count)
            val blockStart=start*w
            // Split the scanline at the edges. Only covered pixels need film arithmetic.
            for(gy in start until start+count) {
                val row=gy*w
                if(gy<layer.y0 || gy>=layer.y1 || layer.stride==0) {
                    surround(rgb,out,row,row+w,blockStart)
                    continue
                }
                surround(rgb,out,row,row+layer.x0,blockStart)
                var pixel=(gy-layer.y0)*layer.stride
                var t=pixel*3
                var src=(row+layer.x0-blockStart)*3
                for(dst in row+layer.x0 until row+layer.x1) {
                    val spec=glints?.get(pixel) ?: 0f
                    // Encoding already saturates above white and maps the 1e-6 floor to black.
                    out[dst]=DisplayByteEncoding.argb(
                        samples[t]*rgb[src].coerceAtLeast(1e-6f)+spec,
                        samples[t+1]*rgb[src+1].coerceAtLeast(1e-6f)+spec,
                        samples[t+2]*rgb[src+2].coerceAtLeast(1e-6f)+spec)
                    pixel++;t+=3;src+=3
                }
                surround(rgb,out,row+layer.x1,row+w,blockStart)
            }
            start+=count
        }
    }
    /** Developer fallback: the preceding per-frame bilinear sampling and whole RGB output. */
    internal fun renderReference(scene: LinearRgbRows,zoom: Float=1f,x: Float=0f,y: Float=0f): FloatArray {
        val w=scene.width;val h=scene.height
        val scale=minOf(w*.86f/filmWidth,h*.86f/filmHeight)*zoom
        val fw=filmWidth*scale;val fh=filmHeight*scale;val left=(w-fw)/2+x*w;val top=(h-fh)/2+y*h
        val out=FloatArray(w*h*3);val t=FloatArray(3)
        for(start in 0 until h step 32) {
            scene.checkActive();val count=minOf(32,h-start);val rows=scene.readRows(start,count)
            for(ly in 0 until count) for(gx in 0 until w) {
                val gy=start+ly;val inside=gx+.5f>=left && gx+.5f<left+fw && gy+.5f>=top && gy+.5f<top+fh
                if(inside) {
                    val sx=((gx+.5f-left)/scale-.5f).coerceIn(0f,(filmWidth-1).toFloat())
                    val sy=((gy+.5f-top)/scale-.5f).coerceIn(0f,(filmHeight-1).toFloat())
                    sample(sx,sy,t,0)
                }
                for(c in 0..2) {
                    val light=rows.linearRgb[(ly*w+gx)*3+c]
                    out[(gy*w+gx)*3+c]=if(inside) (t[c]*light.coerceAtLeast(1e-6f)).coerceIn(1e-6f,1f) else light
                }
            }
        }
        PhoneObserve.encodeRows(out,emptyMap(),true);return out
    }
}
