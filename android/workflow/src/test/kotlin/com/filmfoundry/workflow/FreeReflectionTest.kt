package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class FreeReflectionTest {
    @TempDir lateinit var root: Path
    private val kernel=PhoneReducedKernel()
    private val identity=mapOf("image_polarity" to "positive","view_mode" to "transmissive",
        "compatible_interpreters" to listOf("positive_transparency_scan"))
    private val point=mapOf("kind" to "point")
    private val scanner=mapOf("capture_geometry" to "reflection","reflection_lighting" to "free",
        "reflection_lights" to listOf(point),"remove_base_mask" to false,
        "scan_normalize" to false,"invert_transmission" to false)
    private fun recipe(vararg edits: Pair<String,Any?>)=mapOf("scanner" to (scanner+edits))

    @Test fun singlePointAndReuseOfTheSameLightField() {
        val film=OpticalMaster(FloatNd(intArrayOf(1,1,3),FloatArray(3){.5f}),identity,FloatArray(3))
        fun red(vararg edits: Pair<String,Any?>)=PhoneRowObservation(recipe(*edits)).linear(film).outputRgb.values[0]
        assertEquals(.1f,red(),1e-6f)
        assertEquals(.1f,red("reflection_light_angle" to 55),1e-6f)
        assertEquals(.03162278f,red("reflection_view_angle" to 60),1e-6f)
        val prepared=kernel.prepareObservation(film,recipe()) {}
        val gain=recipe("reflection_light_ev" to -1,"sensor_gain_ev" to .25)
        assertTrue(prepared.matches(gain))
        assertArrayEquals(kernel.observe(film,gain).outputRgb.values,prepared.observe(gain).outputRgb.values,0f)
        assertFalse(prepared.matches(recipe("reflection_view_angle" to 10)))
        assertFalse(prepared.matches(recipe("reflection_light_temperature_k" to 4100)))
        assertFalse(prepared.matches(recipe("reflection_lights" to listOf(point+("x_mm" to 10)))))
        assertThrows(IllegalArgumentException::class.java) {
            ObservationImplementation.frozenRuntime(recipe(),ObservationImplementation.REFLECTION)
        }
    }

    @Test fun templatesAndCopyKeepStockSeparateFromTheScan() {
        val lamps=listOf(point+("temperature_k" to 3200),mapOf("kind" to "strip","tilt_deg" to 40))
        val group=mapOf("lights" to lamps,"ev" to -7,"centre_mm" to 8)
        val film=mapOf("halide_pattern" to mapOf("lighting" to group))
        val editor=ReflectionLightDraft(scanner,film)
        assertEquals(scanner["reflection_lights"],editor.resume()["reflection_lights"])
        assertEquals(mapOf("reflection_lighting" to "free","reflection_lights" to lamps),editor.copyStock())
        for(layout in FactoryLightDraft.Layout.entries) {
            val fields=editor.place(layout,3.0,-2.0)
            val restored=ReflectionLightDraft(fields,film)
            assertEquals(layout,restored.editable()?.layout)
            assertEquals(fields,restored.resume())
            assertEquals(lamps,restored.copyStock()["reflection_lights"])
        }
        val many=List(5){point}
        assertFalse(ReflectionLightDraft(scanner+("reflection_lights" to many),film).canResume)
        val invalid=recipe("reflection_lights" to many)
        assertTrue(PhoneRecipeCapabilities.inspect(invalid,PhoneRecipeCapabilities.Stage.SCAN).warnings.any {
            it.path=="scanner.reflection_lights" && it.status==PhoneRecipeCapabilities.Status.UNSUPPORTED })
    }

    @Test fun stripCoordinatesAndPerforationsAcrossRowBoundaries() {
        val w=193;val h=91
        val density=FloatArray(w*h*3)
        val metadata=identity+(FilmRebateGeometry.KEY to mapOf("model" to FilmRebateGeometry.MODEL,
            "image_height" to h,"rebate_rows" to 0,"rebate_bottom_rows" to 0,"holes_per_row" to 1,
            "perforation_windows_v1" to listOf(listOf(.25,.85,.75,1.0))))
        val master=OpticalMaster(FloatNd(intArrayOf(h,w,3),density),metadata,FloatArray(3))
        val strip=ReflectionLightDraft(scanner,emptyMap()).place(FactoryLightDraft.Layout.VERTICAL,3.0,-2.0)
        val scan=mapOf("scanner" to (scanner+strip+mapOf("film_optics" to PhoneScanModels.SLAB_FAST,
            "slab_backing_reflectance" to .8,"reflection_view_angle" to 20,"readout_bits" to 12)))
        val raw=PhoneRowObservation(scan).linear(master).outputRgb.values
        assertNotEquals(raw[0],raw[(w-1)*3])
        val noHoles=OpticalMaster(master.opticalDensityRgb,identity,FloatArray(3))
        val flat=PhoneRowObservation(scan).linear(noHoles).outputRgb.values
        val hole=(w*84+90)*3
        assertTrue(raw[hole]>flat[hole])
        val archive=DevelopedOpticalArchive(master.opticalDensityRgb,metadata,master.clearBaseOpticalDensityRgb)
        val bytes=NpzMediumArchive().writeDevelopedOptical(archive)
        val io=object: RowMediumIo {
            override val scratchRoot=root.resolve("scratch").toFile()
            override fun sameLocation(a: String,b: String)=a==b
            override fun <T> read(path: String,reader: (InputStream)->T)=bytes.inputStream().use(reader)
            override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit)=error("read only")
        }
        val model=ObservationImplementation.forRecipe(scan)
        assertEquals(ObservationImplementation.FREE,model)
        val frozen=ObservationImplementation.frozenRuntime(scan,model)
        val preview=kernel.observe(master,scan)
        val out=FloatArray(density.size)
        val result=RowObservationSession.scan(io,"test",frozen,object: RowObservationSession.Output {
            override fun begin(width: Int,height: Int) { assertEquals(w,width);assertEquals(h,height) }
            override fun rows(start: Int,count: Int,rgb: FloatArray) { rgb.copyInto(out,start*w*3) }
        })
        assertArrayEquals(preview.outputRgb.values,out,0f)
        assertEquals(preview.metadata["capture_measurement"],result["capture_measurement"])
        assertEquals("phone_near_field_reflection_v1",result["capture_model"])
        assertEquals(.8,(result["film_optics"] as Map<*,*>)["reflectance"])
        assertArrayEquals(FloatArray(density.size),density,0f)
    }
}
