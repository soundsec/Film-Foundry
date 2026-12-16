package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import com.filmfoundry.workflow.FactoryLightDraft.Layout
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class FactoryLightingTest {
    private val kernel=PhoneReducedKernel()
    private val identity=List(3) { y -> List(3) { x -> if(x==y) 1.0 else 0.0 } }
    private val stock=mapOf("contrast" to 1.0,"layer_sensitivity_matrix" to identity,
        "dye_absorption_matrix" to identity)
    private val draft=FactoryLightDraft(stock)
    private fun scene(w: Int,h: Int)=RgbVolume(w,h,linearRgb=FloatArray(w*h*3))
    private fun image(state: LatentState)=state.arrays.getValue("developability").values
    private fun exposure(d: Float)=d*.18f/(1f-d)

    @Test fun fieldGridUsesTheSameRollCoordinatesInEachBlock() {
        // Desktop light_field.factory_dose at (39,21) on a 144 x 96 135 frame.
        val w=144;val h=96
        for((layout,expected) in listOf(Layout.POINT to .05298715f,Layout.HORIZONTAL to .05081551f)) {
            val film=draft.place(layout,0.0,0.0,-6.0,5500)
            val recipe=mapOf("film" to film)
            val full=kernel.expose(scene(w,h),recipe)
            val samples=image(full)
            val i=(21*w+39)*3
            assertEquals(expected,exposure(samples[i]),.0001f)
            val source=object: LinearRgbRows {
                override val width=w
                override val height=h
                override fun readRows(start: Int,count: Int)=scene(w,count)
            }
            kernel.prepareExposure(recipe,w,h).bindSource(source).use {
                assertArrayEquals(samples.copyOfRange(w*19*3,w*26*3),image(it.exposeRows(19,7)),0f)
            }
            val vertical=recipe+("film_border" to mapOf("transport_axis" to "vertical","strip_frame_index" to 2))
            val rotated=image(kernel.expose(scene(h,w),vertical))
            assertEquals(samples[i],rotated[(39*h+h-1-21)*3],1e-6f)
        }
    }

    @Test fun lampIsIndependentOfTheShutterAndPassesThroughFrontDyeOnce() {
        fun stencil(x: Int,reserve: Double)=mapOf("kind" to "rectangle","size_mm" to listOf(12,24),
            "center_mm" to listOf(x,12),"angle_deg" to 0,"reserve" to reserve,"silver" to null,
            "coupler_cmy" to null,"dye_cmy" to listOf(1,0,0),"light_rgb" to listOf(1,1,1),"dose" to 0)
        val pattern=mapOf("model" to "roll_artwork_v1","repeat_mm" to 38,"stripe" to null,
            "shapes" to listOf(stencil(7,1.0),stencil(19,.5)))
        val film=FactoryLightDraft(stock+("halide_pattern" to pattern)).place(Layout.POINT,0.0,0.0,-6.0,5500)+
            ("reciprocity_response" to mapOf("model" to "film_reciprocity_response_v1"))
        val recipe=mapOf("film" to film,PhoneFormationProfile.OPTION to PhoneFormationProfile.LIGHTWEIGHT)
        fun expose(seconds: Double,gain: Int)=kernel.expose(scene(3,1),recipe+mapOf(
            "exposure" to mapOf("duration_seconds" to seconds),"look" to mapOf("exposure_ev" to gain)))
        val a=expose(.01,0)
        assertArrayEquals(image(a),image(expose(64.0,5)),0f)
        assertEquals(0f,image(a)[0])
        assertEquals(.5f,a.arrays.getValue("halide").values[3])
        val centre=36f*36/(14*14*64)
        assertEquals(.1f*centre,exposure(image(a)[3]),1e-6f)
        val switched=FactoryLightDraft(film).switchGroup(false)
        assertTrue(image(kernel.expose(scene(3,1),mapOf("film" to switched))).all { it==0f })
    }

    @Test fun templatesArePortableAndUnsupportedGroupsStayIntact() {
        val stripe=mapOf("model" to "diagonal_halide_v1","period_mm" to 5,"slope" to .1,"minimum_fraction" to .3)
        val base=stock+("halide_pattern" to stripe)
        val entry=FactoryLightDraft(base)
        for(layout in Layout.entries) {
            val film=entry.place(layout,-3.0,2.0,-5.25,4200)
            val restored=RecipeDrafts.material(film)
            val changed=restored["halide_pattern"] as Map<*,*>
            assertTrue(RecipeJson.equivalent(stripe,changed["stripe"]))
            assertEquals(layout,FactoryLightDraft(restored).editable()?.layout)
            assertEquals(38.0,(changed["repeat_mm"] as Number).toDouble())
            assertFalse(changed.containsKey("layout"))
        }
        val rig=mapOf("lights" to List(5) { mapOf("kind" to "point") })
        val original=mapOf("film" to (stock+("halide_pattern" to mapOf("model" to "roll_artwork_v1",
            "repeat_mm" to 38,"stripe" to null,"shapes" to emptyList<Any>(),"lighting" to rig))))
        val received=RecipeShareCodec.decode(RecipeShareCodec.encode(original))
        assertTrue(PhoneRecipeCapabilities.inspect(received,PhoneRecipeCapabilities.Stage.CAPTURE)
            .warnings.any { it.path=="film.halide_pattern" && it.status==PhoneRecipeCapabilities.Status.UNSUPPORTED })
        assertThrows(IllegalArgumentException::class.java) { kernel.expose(scene(1,1),received) }
        assertTrue(RecipeJson.equivalent(original,received))
    }
}
