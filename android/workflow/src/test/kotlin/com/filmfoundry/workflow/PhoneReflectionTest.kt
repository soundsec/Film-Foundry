package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class PhoneReflectionTest {
    @TempDir lateinit var root: Path
    private val kernel=PhoneReducedKernel()
    private val identity=mapOf("image_polarity" to "positive","view_mode" to "transmissive",
        "compatible_interpreters" to listOf("positive_transparency_scan"))
    private val scanner=mapOf("capture_geometry" to "reflection","remove_base_mask" to false,
        "scan_normalize" to false,"invert_transmission" to false)

    @Test fun whiteBackingAndIncidenceAreIndependentOfViewingAndFrozenTransmission() {
        val film=OpticalMaster(FloatNd(intArrayOf(1,1,3),FloatArray(3){1f}),identity,FloatArray(3){.2f})
        fun recipe(vararg edits: Pair<String,Any?>)=mapOf("scanner" to (scanner+edits))
        fun red(r: Map<String,Any?>)=PhoneRowObservation(r).linear(film).outputRgb.values[0]
        val direct=recipe("reflection_light_angle" to 60)
        assertEquals(.01f,red(recipe()),1e-6f)
        assertEquals(.0005f,red(direct),1e-6f)
        assertEquals(.001f,red(recipe("reflection_view_angle" to -60)),1e-6f)
        val diffuse=recipe("reflection_lighting" to "diffuse")
        val expected=.5*(Math.pow(10.0,-1.0-1.0/Math.sqrt(.75))+.001)
        assertEquals(expected.toFloat(),red(diffuse),1e-6f)
        assertEquals(red(diffuse),red(recipe("reflection_lighting" to "diffuse","reflection_light_angle" to 74)))
        val prepared=kernel.prepareObservation(film,direct) {}
        assertFalse(prepared.matches(recipe("reflection_light_angle" to 35)))
        assertFalse(prepared.matches(diffuse))
        assertFalse(prepared.matches(recipe("capture_geometry" to "transmission")))
        assertEquals(.1f,red(ObservationImplementation.frozenRuntime(direct,ObservationImplementation.LINEAR)),1e-6f)
        val viewer=mapOf("observe_mode" to "viewer_light_table")
        assertArrayEquals(kernel.observe(film,viewer).outputRgb.values,kernel.observe(film,direct+viewer).outputRgb.values,0f)
        val opaque=OpticalMaster(film.opticalDensityRgb,identity+("base_type" to "metal_plate"))
        assertThrows(IllegalArgumentException::class.java) { PhoneSceneTransmission(opaque) }
        assertThrows(IllegalArgumentException::class.java) { kernel.observe(opaque,direct) }
        for(option in listOf("reflection_lighting" to "free","emulsion_relief" to true,
            "film_optics" to "slab","capture_geometry" to "unknown","reflection_view_angle" to 90))
            assertThrows(IllegalArgumentException::class.java) { red(recipe(option)) }
    }

    @Test fun frozenReflectionMatchesWholeFrameAcrossRowBoundaries() {
        val w=193;val h=91
        val density=FloatArray(w*h*3) { i -> if(i/(w*3)==84) .03f else .2f+(i%13)*.05f }
        val master=OpticalMaster(FloatNd(intArrayOf(h,w,3),density),identity,FloatArray(3))
        val archive=DevelopedOpticalArchive(master.opticalDensityRgb,identity,master.clearBaseOpticalDensityRgb)
        val bytes=NpzMediumArchive().writeDevelopedOptical(archive)
        val io=object: RowMediumIo {
            override val scratchRoot=root.resolve("scratch").toFile()
            override fun sameLocation(a: String,b: String)=a==b
            override fun <T> read(path: String,reader: (InputStream)->T)=bytes.inputStream().use(reader)
            override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit)=error("read only")
        }
        val recipe=mapOf("scanner" to scanner+mapOf("reflection_light_ev" to -.5,
            "reflection_light_temperature_k" to 4600,"reflection_light_angle" to 55,
            "reflection_view_angle" to 30,"sensor_gain_ev" to .25,"stray_light_fraction" to .1,
            "stray_light_radius_px" to 2,"readout_bits" to 12))
        val model=ObservationImplementation.forRecipe(recipe)
        assertEquals(ObservationImplementation.REFLECTION,model)
        val frozen=ObservationImplementation.frozenRuntime(recipe,model)
        val before=density.copyOf()
        val preview=kernel.observe(master,recipe)
        val out=FloatArray(density.size)
        val metadata=RowObservationSession.scan(io,"test",frozen,object: RowObservationSession.Output {
            override fun begin(width: Int,height: Int) { assertEquals(w,width);assertEquals(h,height) }
            override fun rows(start: Int,count: Int,rgb: FloatArray) { rgb.copyInto(out,start*w*3) }
        })
        assertArrayEquals(preview.outputRgb.values,out,0f)
        assertEquals(preview.metadata["capture_measurement"],metadata["capture_measurement"])
        assertEquals((w*h).toLong(),(metadata["capture_measurement"] as Map<*,*>)["pixels"])
        assertArrayEquals(before,density,0f)
        assertEquals("white_backed_reflection_v1",metadata["capture_model"])
        assertEquals(preview.metadata["scanner_light_exposure"],metadata["scanner_light_exposure"])
        assertFalse(metadata.containsKey("transmission_capture"))
    }
}
