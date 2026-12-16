package com.filmfoundry.workflow

import com.filmfoundry.interchange.MaterialProductArchive
import com.filmfoundry.kernel.materials.*
import java.io.ByteArrayOutputStream
import kotlin.math.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class SilverViewingTest {
    @Test fun motionMatchesFullMetalObserverAndNeverChangesThePlate() {
        val source=StillPixels(9,6,FloatArray(9*6*3) { (it%31)/32f })
        val picture=ExperimentalMaterialShot.develop(source,"silver",7)
        val formed=checkNotNull(picture.silverPlate)
        val bytes=ByteArrayOutputStream().also { MaterialProductArchive.write(formed,it) }.toByteArray()
        val product=MaterialProductArchive.read(bytes.inputStream())
        val body=product.bodies.single()
        val original=body.fields()
        val probe=SilverPlate(body)
        val viewer=SilverViewing(product)
        val control=PlateOrientation()
        fun matrix(angle: Double): FloatArray {
            val a=Math.toRadians(angle)
            return floatArrayOf(cos(a).toFloat(),0f,sin(a).toFloat(),0f,1f,0f,-sin(a).toFloat(),0f,cos(a).toFloat())
        }
        val home=checkNotNull(control.sensor(matrix(20.0)))
        val tilt=checkNotNull(control.sensor(matrix(32.5)))
        assertTrue(home.near(control.manual()))
        assertTrue(tilt.near(control.manual(12.5)))
        fun render(pose: PlatePose): IntArray {
            val rgb=FloatArray(9*6*3)
            probe.render(pose.light,pose.eye,rgb)
            val ref=PhoneMaterialObserve.observe(body,MaterialView(lightDirection=pose.light.toList(),viewDirection=pose.eye.toList()))
            assertArrayEquals(ref.linearRgb,rgb,1e-5f)
            return IntArray(54).also { viewer.renderArgb(pose,it) }
        }
        val neutral=render(home)
        assertFalse(neutral.contentEquals(render(tilt)))
        control.reset()
        assertArrayEquals(neutral,render(checkNotNull(control.sensor(matrix(49.0)))))
        val rotated=SilverViewing(product,90)
        val output=IntArray(54)
        rotated.renderArgb(PlateOrientation(90).manual(),output)
        for(y in 0 until 6) for(x in 0 until 9) assertEquals(neutral[y*9+x],output[x*6+5-y])
        for((name,field) in body.fields()) assertArrayEquals(original.getValue(name).values,field.values,0f)
        assertNull(ExperimentalMaterialShot.develop(source,"paper",7).silverPlate)
    }
}
