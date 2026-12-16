package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class PhoneSlabTest {
    @TempDir lateinit var root: Path
    private val kernel=PhoneReducedKernel()
    private val identity=mapOf("image_polarity" to "positive","view_mode" to "transmissive",
        "compatible_interpreters" to listOf("positive_transparency_scan"))
    private val scanner=mapOf("film_optics" to PhoneScanModels.SLAB_FAST,"remove_base_mask" to false,
        "scan_normalize" to false,"invert_transmission" to false,"slab_backing_reflectance" to .8)
    private fun recipe(vararg edits: Pair<String,Any?>)=mapOf("scanner" to (scanner+edits))
    private val reflection="capture_geometry" to "reflection"
    private val film=OpticalMaster(FloatNd(intArrayOf(1,3,3),FloatArray(9){floatArrayOf(0f,.245f,1f)[it/3]}),
        identity,FloatArray(3){.245f})

    @Test fun linearPowerMatchesDesktopSlabBeforeEncoding() {
        // scan_slab.Slab, unpolarized, n=1.5, order 16. Compare the same linear port.
        fun check(expected: FloatArray,vararg edits: Pair<String,Any?>) {
            val sample=PhoneRowObservation(recipe(*edits)).linear(film)
            val rgb=sample.outputRgb.values
            for(i in 0..2) assertEquals(expected[i],rgb[3*i],1e-6f)
            val blank=sample.metadata["same_exposure_blank_rgb"] as List<*>
            assertEquals(expected[1],(blank[0] as Number).toFloat(),1e-6f)
        }
        fun normal(d: Double): Float {
            val a=Math.pow(10.0,-d)
            return (.96*.96*a/(1-.04*.04*a*a)).toFloat()
        }
        check(floatArrayOf(.92307692f,normal(.245),normal(1.0)))
        check(floatArrayOf(.92237326f,.51547785f,.08611953f),"transmission_cone_deg" to 30)
        check(floatArrayOf(.63047226f,.18412417f,.00464224f),reflection,"reflection_light_angle" to 35,
            "reflection_view_angle" to -20)
        check(floatArrayOf(.71314888f,.20103196f,.00472465f),reflection,"reflection_lighting" to "diffuse",
            "reflection_light_angle" to 75,"reflection_view_angle" to 20,"film_optics" to PhoneScanModels.SLAB_FULL)
        check(floatArrayOf(1f,.4035118f,.04146885f),"slab_refractive_index" to 1,
            "transmission_cone_deg" to 90,"slab_quadrature_order" to 64)
        check(FloatArray(3){1e-6f},reflection,"slab_backing_reflectance" to 0)
    }

    @Test fun isolatedFromViewersOldJobsAndOtherOpticalSettings() {
        val plan=kernel.prepareObservation(film,recipe()) {}
        val front=kernel.prepareObservation(film,recipe(reflection)) {}
        val edited=recipe(reflection,"reflection_light_ev" to -1.5,"sensor_gain_ev" to .5,
            "reflection_light_temperature_k" to 4600,"readout_bits" to 12)
        assertTrue(front.matches(edited))
        val reused=front.observe(edited)
        val fresh=kernel.observe(film,edited)
        assertArrayEquals(fresh.outputRgb.values,reused.outputRgb.values,0f)
        for(key in listOf("capture_measurement","scanner_capture_response","scanner_light_exposure","film_optics"))
            assertEquals(fresh.metadata[key],reused.metadata[key])
        assertFalse(front.matches(recipe(reflection,"slab_backing_reflectance" to .4)))
        for(change in listOf("film_optics" to "effective","slab_refractive_index" to 1.6,
            "transmission_cone_deg" to 30,"slab_quadrature_order" to 8,reflection))
            assertFalse(plan.matches(recipe(change)))
        val effective=recipe("film_optics" to "effective","sensor_gain_ev" to 0)
        assertFalse(kernel.prepareObservation(film,effective) {}.matches(recipe("sensor_gain_ev" to 0)))
        val viewer=mapOf("observe_mode" to "viewer_light_table")
        assertArrayEquals(kernel.observe(film,viewer).outputRgb.values,kernel.observe(film,recipe(reflection)+viewer).outputRgb.values,0f)
        assertThrows(IllegalArgumentException::class.java) {
            ObservationImplementation.frozenRuntime(recipe(reflection),ObservationImplementation.REFLECTION)
        }
        val old=ObservationImplementation.frozenRuntime(recipe(),ObservationImplementation.LINEAR)
        assertEquals(.1f,PhoneRowObservation(old).linear(film).outputRgb.values[6],1e-6f)
        assertThrows(IllegalArgumentException::class.java) { ObservationImplementation.frozenRuntime(effective,ObservationImplementation.SLAB) }
        for(change in listOf("film_optics" to "new_model","slab_backing_reflectance" to 1.2,
            "transmission_cone_deg" to 91,"slab_refractive_index" to .9,"slab_quadrature_order" to 5.5)) {
            assertThrows(IllegalArgumentException::class.java) { kernel.observe(film,recipe(change)) }
            assertTrue(PhoneRecipeCapabilities.inspect(recipe(change),PhoneRecipeCapabilities.Stage.SCAN)
                .warnings.any { it.path=="scanner.film_optics" && it.status==PhoneRecipeCapabilities.Status.UNSUPPORTED })
        }
    }

    @Test fun apertureBypassesBothInterfacesAcrossStreamBoundary() {
        val w=193;val h=91
        val density=FloatArray(w*h*3)
        val metadata=identity+(FilmRebateGeometry.KEY to mapOf("model" to FilmRebateGeometry.MODEL,
            "image_height" to h,"rebate_rows" to 0,"rebate_bottom_rows" to 0,"holes_per_row" to 1,
            "perforation_windows_v1" to listOf(listOf(.25,.85,.75,1.0))))
        val master=OpticalMaster(FloatNd(intArrayOf(h,w,3),density),metadata,FloatArray(3))
        val r=recipe(reflection,"reflection_light_angle" to 60)
        val raw=PhoneRowObservation(r).linear(master).outputRgb.values
        assertEquals(.4f,raw[(w*84+90)*3],1e-6f)
        assertTrue(raw[0]<.4f)
        val archive=DevelopedOpticalArchive(master.opticalDensityRgb,metadata,master.clearBaseOpticalDensityRgb)
        val bytes=NpzMediumArchive().writeDevelopedOptical(archive)
        val io=object: RowMediumIo {
            override val scratchRoot=root.resolve("scratch").toFile()
            override fun sameLocation(a: String,b: String)=a==b
            override fun <T> read(path: String,reader: (InputStream)->T)=bytes.inputStream().use(reader)
            override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit)=error("read only")
        }
        val scan=recipe(reflection,"reflection_light_angle" to 60,"stray_light_fraction" to .1,
            "stray_light_radius_px" to 2,"readout_bits" to 12)
        val model=ObservationImplementation.forRecipe(scan)
        assertEquals(ObservationImplementation.SLAB,model)
        val frozen=ObservationImplementation.frozenRuntime(scan,model)
        val preview=kernel.observe(master,scan)
        val out=FloatArray(density.size)
        val result=RowObservationSession.scan(io,"test",frozen,object: RowObservationSession.Output {
            override fun begin(width: Int,height: Int) { assertEquals(w,width);assertEquals(h,height) }
            override fun rows(start: Int,count: Int,rgb: FloatArray) { rgb.copyInto(out,start*w*3) }
        })
        assertArrayEquals(preview.outputRgb.values,out,0f)
        assertEquals(preview.metadata["capture_measurement"],result["capture_measurement"])
        assertEquals("phone_slab_backed_reflection_v1",result["capture_model"])
        assertEquals(.8,(result["film_optics"] as Map<*,*>)["reflectance"])
        assertArrayEquals(FloatArray(density.size),density,0f)
    }
}
