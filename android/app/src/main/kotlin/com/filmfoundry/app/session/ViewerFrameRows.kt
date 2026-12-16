package com.filmfoundry.app.session

import com.filmfoundry.platform.*
import com.filmfoundry.workflow.liveRgbRows
import com.filmfoundry.workflow.RgbRows
import com.filmfoundry.workflow.forkLiveRows

/** Read camera display encoding as oriented linear rows without another full-frame copy. */
class ViewerFrameRows(private val frame: ViewerStreamFrame,private val check: ()->Unit={},scratch: ViewerRowScratch?=null) {
    private val scratch=scratch ?: if(frame is ViewerYuvFrame) ViewerRowScratch() else null
    private val orientation=CapturePixelOrientation(frame.width,frame.height,when((frame.rotationDegrees%360+360)%360) {
        0->1;90->6;180->3;270->8;else->throw CaptureRejected("Viewer rotation must be a quarter turn")
    })
    val width=orientation.width
    val height=orientation.height
    fun rows(): RgbRows {
        val serial=reader(scratch)
        if(frame !is ViewerYuvFrame || scratch==null || width*height<131072) return serial
        return forkLiveRows(serial) { slot -> reader(scratch.worker(slot)) }
    }
    private fun reader(scratch: ViewerRowScratch?)=liveRgbRows(width,height,check) { start,count ->
        require(start>=0 && count>0 && start+count<=height);check()
        val values=scratch?.take(width*count*3) ?: FloatArray(width*count*3)
        when(val input=frame) {
            is ViewerYuvFrame -> requireNotNull(scratch).readYuv(input.planes,orientation,start,count,values)
            is ViewerPreviewFrame -> for(y in 0 until count) for(x in 0 until width) {
                val source=(orientation.y(x,start+y)*input.width+orientation.x(x,start+y))*3
                val target=(y*width+x)*3
                for(c in 0..2) values[target+c]=if(input.encoding==ViewerPreviewEncoding.LINEAR) input.rgb[source+c]
                    else scratch?.decode(input.rgb[source+c]) ?: TransferFunctions.srgbToLinear(input.rgb[source+c])
            }
        }
        values
    }
}

/** A single camera producer and the UI share at most two buffers. Only the newest
 * completed frame waits for display. Never overwrite pixels while setPixels reads them. */
internal class ViewerDisplayBuffers {
    class Frame(val width: Int,val height: Int) { val pixels=IntArray(width*height) }
    private val slots=arrayOfNulls<Frame>(2)
    private var pending: Frame?=null
    private var reading: Frame?=null
    private var replaced=false

    @Synchronized fun ready()=pending==null || (reading==null && !replaced)

    @Synchronized fun acquire(width: Int,height: Int): Frame? {
        if(!ready()) return null
        val index=if(slots[0]!=null && (slots[0]===pending || slots[0]===reading)) 1 else 0
        return slots[index]?.takeIf { it.width==width && it.height==height }
            ?: Frame(width,height).also { slots[index]=it }
    }
    /** True means the producer must enqueue one UI callback. */
    @Synchronized fun publish(frame: Frame): Boolean {
        check(frame!==reading && frame!==pending)
        replaced=pending!=null
        pending=frame
        return !replaced
    }
    fun consume(draw: (Frame)->Unit) {
        val frame=synchronized(this) {
            checkNotNull(pending).also { pending=null;reading=it;replaced=false }
        }
        try { draw(frame) } finally { synchronized(this) { reading=null } }
    }
}

/** Two row sizes (full block and tail), owned by one strip worker. */
class ViewerRowScratch {
    private var second: ViewerRowScratch?=null
    private var third: ViewerRowScratch?=null
    // One writer per slot. Only the 32-row strips and exact lookup tables persist between frames.
    internal fun worker(slot: Int): ViewerRowScratch = when(slot) {
        1 -> second ?: ViewerRowScratch().also { second=it }
        2 -> third ?: ViewerRowScratch().also { third=it }
        else -> error("Unknown viewer worker")
    }
    // Y and one chroma byte determine red or blue exactly. Store Float bits
    // offset by one to leave zero as the uninitialized slot.
    private val red by lazy(LazyThreadSafetyMode.NONE) { IntArray(65536) }
    private val blue by lazy(LazyThreadSafetyMode.NONE) { IntArray(65536) }
    internal fun readYuv(p: Yuv420888,rotation: CapturePixelOrientation,start: Int,count: Int,out: FloatArray) {
        val r=red;val b=blue
        val dx=rotation.x(1,0)-rotation.x(0,0)
        val dy=rotation.y(1,0)-rotation.y(0,0)
        val width=rotation.width
        if(((width or rotation.height or start or count) and 1) != 0) {
            // An odd dimension or strip boundary may split a rotated chroma cell.
            var dst=0
            for(row in start until start+count) {
                var x=rotation.x(0,row);var y=rotation.y(0,row)
                for(column in 0 until width) {
                    val u=p.u[(y shr 1)*p.uRowStride+(x shr 1)*p.uPixelStride].toInt() and 255
                    val v=p.v[(y shr 1)*p.vRowStride+(x shr 1)*p.vPixelStride].toInt() and 255
                    pixel(out,dst,p.y[y*p.yRowStride+x].toInt() and 255,u,v,r,b)
                    x+=dx;y+=dy;dst+=3
                }
            }
            return
        }
        // Aligned 4:2:0 strips share one U,V pair across all four Y samples,
        // including the quarter turns where the input column runs vertically.
        val step=dx+dy*p.yRowStride
        val nextRow=rotation.x(0,1)-rotation.x(0,0)+(rotation.y(0,1)-rotation.y(0,0))*p.yRowStride
        val stepU=dx*p.uPixelStride+dy*p.uRowStride
        val stepV=dx*p.vPixelStride+dy*p.vRowStride
        val stride=width*3
        // Avoid constructing an IntRange and a stepped progression for every strip.
        var row=start
        while(row<start+count) {
            val x=rotation.x(0,row);val y=rotation.y(0,row)
            var lum=y*p.yRowStride+x
            var ui=(y shr 1)*p.uRowStride+(x shr 1)*p.uPixelStride
            var vi=(y shr 1)*p.vRowStride+(x shr 1)*p.vPixelStride
            var dst=(row-start)*stride
            val end=dst+stride
            while(dst<end) {
                val u=p.u[ui].toInt() and 255
                val v=p.v[vi].toInt() and 255
                pixel(out,dst,p.y[lum].toInt() and 255,u,v,r,b)
                pixel(out,dst+3,p.y[lum+step].toInt() and 255,u,v,r,b)
                pixel(out,dst+stride,p.y[lum+nextRow].toInt() and 255,u,v,r,b)
                pixel(out,dst+stride+3,p.y[lum+nextRow+step].toInt() and 255,u,v,r,b)
                lum+=2*step;ui+=stepU;vi+=stepV;dst+=6
            }
            row+=2
        }
    }

    private fun pixel(out: FloatArray,dst: Int,lum: Int,u: Int,v: Int,r: IntArray,b: IntArray) {
        // Chroma-major addressing keeps neighbouring lumas in the same cache line.
        val ri=(v shl 8) or lum
        val bi=(u shl 8) or lum
        var rv=r[ri];var bv=b[bi]
        val yf=Yuv420.luma(lum)
        if(rv==0) {
            rv=TransferFunctions.srgbToLinear(Yuv420.red(yf,v)).toRawBits()+1
            r[ri]=rv
        }
        if(bv==0) {
            bv=TransferFunctions.srgbToLinear(Yuv420.blue(yf,u)).toRawBits()+1
            b[bi]=bv
        }
        out[dst]=Float.fromBits(rv-1)
        // Keep adjacent luma samples together. A collision always recomputes the exact transfer.
        val key=(v shl 16) or (u shl 8) or lum
        val slot=(v*17389+u*3299+lum) and 32767
        if(greenKeys[slot]!=key) {
            greenValues[slot]=TransferFunctions.srgbToLinear(Yuv420.green(yf,u,v))
            greenKeys[slot]=key
        }
        out[dst+1]=greenValues[slot]
        out[dst+2]=Float.fromBits(bv-1)
    }

    // Serial session-owned exact memoization for the existing YUV-derived Float samples.
    // No quantization, interpolation, global sharing or camera-frame retention.
    private val greenKeys=IntArray(32768) { -1 }
    private val greenValues=FloatArray(32768)
    private val keys by lazy(LazyThreadSafetyMode.NONE) { IntArray(8192){Int.MIN_VALUE} }
    private val decoded by lazy(LazyThreadSafetyMode.NONE) { FloatArray(8192) }
    fun decode(value: Float): Float {
        val v=value.coerceIn(0f,1f);val bits=v.toRawBits()
        val slot=((bits*0x9E3779B9.toInt()) ushr 19) and 8191
        if(keys[slot]==bits) return decoded[slot]
        val linear=TransferFunctions.srgbToLinear(v)
        decoded[slot]=linear;keys[slot]=bits
        return linear
    }
    private var main: FloatArray?=null;private var tail: FloatArray?=null
    fun take(size: Int): FloatArray {
        main?.takeIf { it.size==size }?.let { return it }
        tail?.takeIf { it.size==size }?.let { val found=it;tail=main;main=found;return found }
        return FloatArray(size).also { tail=main;main=it }
    }
}
