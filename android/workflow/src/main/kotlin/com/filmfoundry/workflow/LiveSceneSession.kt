package com.filmfoundry.workflow

import com.filmfoundry.interchange.OpticalPreview
import com.filmfoundry.kernel.*

/** Primitive row arguments avoid boxing both coordinates on every strip of a camera frame. */
fun interface LiveRowReader {
    fun read(start: Int,count: Int): FloatArray
}

fun liveRgbRows(width: Int,height: Int,check: ()->Unit,reader: LiveRowReader): RgbRows = object: RgbRows {
    override val width=width
    override val height=height
    override fun checkActive()=check()
    override fun borrowRgb(start: Int,count: Int)=reader.read(start,count).also {
        require(it.size==width*count*3)
    }
    override fun readRows(start: Int,count: Int)=RgbVolume(width,count,3,borrowRgb(start,count))
}

/** Only use for independent scratch buffers reading the same immutable camera packet. */
fun forkLiveRows(serial: RgbRows, worker: (Int)->RgbRows): RgbRows =
    object : RgbRows by serial, SceneRowFork {
        override fun workerRows(slot: Int): LinearRgbRows = worker(slot)
    }

/** Task-owned fixed transmittance. Moving camera frames never become media or scans. */
class LiveSceneSession(preview: OpticalPreview,control: WorkflowControl) {
    private val width=preview.sourceWidth
    private val height=preview.sourceHeight
    private val film=PhoneSceneTransmission(OpticalMaster(preview.archive.opticalDensityRgb,preview.archive.metadata),control::checkCancel)
    val filmAspect=preview.archive.opticalDensityRgb.shape[1].toFloat()/preview.archive.opticalDensityRgb.shape[0]
    @Volatile var relief: LiveSceneRelief?=null
    fun renderArgb(scene: RgbRows,out: IntArray,zoom: Float=1f,x: Float=0f,y: Float=0f) {
        val front=relief?.sample()
        film.renderArgb(scene,out,zoom,x,y,front)
    }
    fun render(scene: RgbRows): OpticalPreviewSession.Observation {
        val seen=film.render(scene)
        return OpticalPreviewSession.Observation(seen.outputRgb.shape[1],seen.outputRgb.shape[0],seen.outputRgb.values,width,height,seen.metadata)
    }
}

/** A single camera worker consumes the latest relative pose. Never queue a surface frame per event. */
class LiveSceneRelief(preview: OpticalPreview,originalFilm: Map<String,Any?>,check: ()->Unit) {
    private val front=PhoneRelief.frontSurface(preview.archive,originalFilm,check)
    @Volatile var pose: PlatePose?=null
    private var rendered: PlatePose?=null

    // The lamp is aligned to the display normal at reset. Roll about that axis is not tilt.
    internal fun sample(): PhoneSceneTransmission.FrontReflection? {
        val next=pose ?: return null
        val cosine=next.light[2]
        if(cosine>=START) return null
        if(rendered?.near(next)!=true) {
            val t=((START-cosine)/(START-FULL)).coerceIn(0.0,1.0)
            front.update(next.light,next.eye,(t*t*(3-2*t)).toFloat())
            rendered=next
        }
        return front
    }
    private companion object {
        val START=kotlin.math.cos(Math.toRadians(2.0))
        // At eye distance 2× the long edge, the coaxial glint crosses the short
        // edge of a 3:2 frame at ~4.8°. Finish fading in while it is still visible.
        val FULL=kotlin.math.cos(Math.toRadians(4.0))
    }
}
