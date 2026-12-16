package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.RgbVolume
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import kotlin.math.*

class LiveSceneReliefTest {
    @Test fun recenteredLightAndHighlightFollowAllEightTilts() {
        // Start upright, rotate about an in-plane axis, then express the pose in world axes.
        fun matrix(x: Double,y: Double,angle: Double): FloatArray {
            val c=cos(Math.toRadians(angle));val s=sin(Math.toRadians(angle));val k=1-c
            return doubleArrayOf(1-k*x*x,-k*x*y,s*x, s*x,s*y,-c, -k*x*y,1-k*y*y,s*y)
                .let { m -> FloatArray(9) { m[it].toFloat() } }
        }
        val orientation=PlateOrientation()
        assertNull(orientation.sensor(FloatArray(9)))
        val home=checkNotNull(orientation.sensor(matrix(1.0,0.0,0.0)))
        val normal=doubleArrayOf(0.0,0.0,1.0)
        assertArrayEquals(normal,home.light,1e-6)
        assertArrayEquals(normal,home.eye,1e-6)
        val spin=floatArrayOf(0f,-1f,0f,0f,0f,-1f,1f,0f,0f)
        assertTrue(home.near(checkNotNull(orientation.sensor(spin))))

        val n=51
        val preview=OpticalPreview(DevelopedOpticalArchive(FloatNd(intArrayOf(n,n,3),FloatArray(n*n*3){.45f}),
            mapOf("medium_process" to "slide")),n,n,1)
        val session=LiveSceneSession(preview,WorkflowControl())
        val surface=LiveSceneRelief(preview,emptyMap()) {}
        session.relief=surface
        val scene=liveRgbRows(n,n,{}) { _,count -> FloatArray(n*count*3){.05f} }
        fun frame(pose: PlatePose): IntArray {
            surface.pose=pose
            return IntArray(n*n).also { session.renderArgb(scene,it) }
        }
        val clear=frame(home)
        val radius=4*n*.86*sin(Math.toRadians(4.0))
        for(i in 0..7) {
            val x=cos(i*PI/4);val y=sin(i*PI/4)
            val pose=checkNotNull(orientation.sensor(matrix(x,y,4.0)))
            assertTrue(pose.near(orientation.manual(x*4,y*4)))
            assertArrayEquals(pose.light,pose.eye,1e-6)
            val tilted=frame(pose)
            val gain=IntArray(n*n) { (tilted[it] and 255)-(clear[it] and 255) }
            val peak=gain.max()
            assertTrue(peak>0)
            val spot=gain.indices.filter { gain[it]==peak }
            // The mirror image is at twice the lateral eye offset. Image y points down.
            assertEquals(-radius*x,spot.map { it%n-n/2 }.average(),1.0,"x, sector $i")
            assertEquals(radius*y,spot.map { it/n-n/2 }.average(),1.0,"y, sector $i")
        }
        orientation.reset()
        assertArrayEquals(clear,frame(checkNotNull(orientation.sensor(matrix(0.0,1.0,25.0)))))
    }

    @Test fun relativeTiltOnlyAddsFrontLightWithinTheMovingFilm() {
        val density=FloatArray(9*5*3) { if (it/3%9<4) .12f else .9f }
        val original=density.copyOf()
        val preview=OpticalPreview(DevelopedOpticalArchive(FloatNd(intArrayOf(5,9,3),density),
            mapOf("medium_process" to "slide")),9,5,1)
        val session=LiveSceneSession(preview,WorkflowControl())
        val scene=object : RgbRows {
            override val width=25
            override val height=31
            override fun readRows(start: Int,count: Int)=RgbVolume(width,count,linearRgb=FloatArray(width*count*3){.15f})
        }
        fun frame(x: Float=0f)=IntArray(scene.width*scene.height).also { session.renderArgb(scene,it,x=x) }
        val bare=frame()
        val orientation=PlateOrientation()
        val surface=LiveSceneRelief(preview,emptyMap()) {}
        session.relief=surface
        assertArrayEquals(bare,frame())
        surface.pose=orientation.manual(1.0)
        assertArrayEquals(bare,frame())
        val neutral=floatArrayOf(1f,0f,0f,0f,1f,0f,0f,0f,1f)
        val shifted=floatArrayOf(.976296f,0f,.216440f,0f,1f,0f,-.216440f,0f,.976296f)
        surface.pose=orientation.sensor(neutral)
        assertArrayEquals(bare,frame())
        surface.pose=orientation.sensor(shifted)
        val tilted=frame()
        assertArrayEquals(tilted,frame())
        assertNotEquals(bare[tilted.size/2],tilted[tilted.size/2])
        // Two samples from the same flat patch have different view angles.
        assertEquals(bare[15*25+16],bare[15*25+21])
        assertNotEquals(tilted[15*25+16],tilted[15*25+21])
        assertEquals(bare.first(),tilted.first())
        assertFalse(tilted.contentEquals(frame(.35f)))
        surface.pose=orientation.sensor(neutral)
        assertArrayEquals(bare,frame())
        orientation.reset()
        surface.pose=orientation.sensor(shifted)
        assertArrayEquals(bare,frame())
        surface.pose=orientation.manual(-12.5)
        assertFalse(frame().contentEquals(tilted))
        surface.pose=orientation.sensor(FloatArray(9))
        assertArrayEquals(bare,frame())
        session.relief=null
        assertArrayEquals(bare,frame())
        assertArrayEquals(original,density,0f)
    }

    @Test fun croppedSurfaceMatchesFullShadingAfterPanOffscreenAndInterruptedTilt() {
        val w=43;val h=35
        val data=FloatArray(w*h*3) { (it%73)/43f }
        val preview=OpticalPreview(DevelopedOpticalArchive(FloatNd(intArrayOf(h,w,3),data),
            mapOf("medium_process" to "slide")),w,h,1)
        val session=LiveSceneSession(preview,WorkflowControl())
        val view=LiveSceneRelief(preview,emptyMap()) {}
        session.relief=view
        val orientation=PlateOrientation()
        val source=object: RgbRows {
            override val width=81;override val height=67
            override fun readRows(start: Int,count: Int)=RgbVolume(width,count,linearRgb=FloatArray(width*count*3){.24f})
        }
        fun frame(z: Float,x: Float)=IntArray(source.width*source.height).also { session.renderArgb(source,it,z,x) }
        view.pose=orientation.manual(11.0)
        frame(1f,0f) // all proxy texels are visible
        val left=frame(4f,1.1f)
        val right=frame(4f,-1.1f)
        view.pose=orientation.manual(3.0)
        frame(1f,2f) // no part of the sheet is visible
        frame(4f,-1.1f)
        view.pose=orientation.manual(11.0)
        var checks=0
        val interrupt=object: RgbRows by source {
            override fun checkActive() { if(++checks==3) throw InterruptedException("cancel shading") }
        }
        assertThrows(InterruptedException::class.java) { session.renderArgb(interrupt,IntArray(right.size),4f,-1.1f) }
        assertArrayEquals(right,frame(4f,-1.1f))
        assertArrayEquals(left,frame(4f,1.1f))
        assertArrayEquals(right,frame(4f,-1.1f))
    }
}
