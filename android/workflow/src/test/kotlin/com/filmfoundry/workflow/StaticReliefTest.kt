package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class StaticReliefTest {
    @TempDir lateinit var root: Path
    private val kernel=PhoneReducedKernel()
    private val identity=mapOf("image_polarity" to "positive","view_mode" to "transmissive",
        "compatible_interpreters" to listOf("positive_transparency_scan"))
    private val scanner=mapOf("film_optics" to PhoneScanModels.SLAB_FAST,"capture_geometry" to "reflection",
        "reflection_light_ev" to -2.0,"slab_backing_reflectance" to 0.0,"emulsion_relief" to true,
        "scan_normalize" to false,"remove_base_mask" to false,"invert_transmission" to false)
    private fun recipe(vararg edits: Pair<String,Any?>)=mapOf("scanner" to scanner+edits)

    @Test fun inheritedLampReservesClearSheetHeadroomAndKeepsExplicitZero() {
        val legacy=mapOf("interpreter_key" to "positive_transparency_scan","light_table_ev" to .35,
            "light_table_temperature_k" to 5400,"print_mapping_mode" to "printlike",
            "projection_white_softness" to .22)
        val original=mapOf("scanner" to legacy)
        assertTrue(PhoneScanModels.transparency(original))
        assertEquals(.35,PhoneScanModels.lightDefaults(original)["transmission_light_ev"])
        val surface=(scanner-"reflection_light_ev"-"slab_backing_reflectance")+legacy
        val auto=ObservationImplementation.reliefLampEv(mapOf("scanner" to surface))
        assertTrue(auto in -1.01f..-.99f)
        val manual=surface+mapOf("reflection_light_ev" to 0.0,"transmission_light_ev" to 0.0)
        assertEquals(0f,ObservationImplementation.reliefLampEv(mapOf("scanner" to manual)))
        assertFalse("transmission_light_ev" in PhoneScanModels.lightDefaults(mapOf("scanner" to manual)))
    }

    @Test fun frontPortIsLinearAndIndependentOfBaseAndViewing() {
        val m=OpticalMaster(FloatNd(intArrayOf(1,1,3),FloatArray(3){1f}),identity,FloatArray(3))
        fun red(vararg edits: Pair<String,Any?>)=PhoneRowObservation(recipe(*edits)).linear(m).outputRgb.values[0]
        // At normal incidence, F=0.04, alpha=.1, incident gain=.25. Black backing.
        assertEquals(.25f,red(),1e-6f)
        assertEquals(1e-6f,red("emulsion_relief" to false),1e-7f)
        assertEquals(.0625f,red("relief_roughness" to .2),1e-6f)
        val diffuse=red("reflection_lighting" to "diffuse")
        assertTrue(diffuse in .009f.. .011f)
        assertEquals(diffuse,red("reflection_lighting" to "diffuse","reflection_light_angle" to 60))
        val prepared=kernel.prepareObservation(m,recipe()) {}
        assertFalse(prepared.matches(recipe("relief_height_um" to 9.0)))
        assertFalse(prepared.matches(recipe("relief_azimuth_deg" to 45.0)))
        assertFalse(prepared.matches(recipe("emulsion_relief" to false)))
        assertTrue(prepared.matches(recipe("sensor_gain_ev" to 1.0)))
        assertThrows(IllegalArgumentException::class.java) { red("reflection_lighting" to "free","reflection_lights" to listOf(mapOf("kind" to "point"))) }
        assertThrows(IllegalArgumentException::class.java) { ObservationImplementation.frozenRuntime(recipe(),ObservationImplementation.SLAB) }
        val viewer=mapOf("observe_mode" to "viewer_light_table")
        assertArrayEquals(kernel.observe(m,viewer).outputRgb.values,kernel.observe(m,recipe()+viewer).outputRgb.values,0f)
    }

    @Test fun dryLayerAndProxyRespectMaterialAndSeams() {
        val w=193;val h=91
        val data=FloatArray(w*h*3) { if(it/(3*w)<84) .02f else .86f }
        val film=mapOf("image_polarity" to "positive","relief_response" to mapOf(
            "model" to "emulsion_relief_response_v1","retention" to .8))
        val context=mapOf("film" to film,"develop" to mapOf("form_emulsion_geometry" to true))
        val master=kernel.develop(kernel.expose(RgbVolume(w,h,linearRgb=data),context),context)
        val density=master.opticalDensityRgb.values
        val dry=checkNotNull(master.emulsionGeometry)
        val before=dry.values.copyOf()
        val scan=recipe("reflection_light_angle" to 22,"reflection_view_angle" to -12,"relief_azimuth_deg" to 90,
            "slab_backing_reflectance" to .66,"stray_light_fraction" to .05,"stray_light_radius_px" to 2)
        val archive=DevelopedOpticalArchive(master.opticalDensityRgb,master.metadata,master.clearBaseOpticalDensityRgb,
            master.spectralComponentAmounts,master.spectralPostProcessDensityRgb,dry,master.spectralArea)
        val bytes=NpzMediumArchive().writeDevelopedOptical(archive)
        val io=object: RowMediumIo {
            override val scratchRoot=root.resolve("scratch").toFile()
            override fun sameLocation(a: String,b: String)=a==b
            override fun <T> read(path: String,reader: (InputStream)->T)=bytes.inputStream().use(reader)
            override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit)=error("read only")
        }
        val model=ObservationImplementation.forRecipe(scan)
        assertEquals(ObservationImplementation.RELIEF,model)
        val frozen=ObservationImplementation.frozenRuntime(scan,model)
        val preview=kernel.observe(master,scan)
        val out=FloatArray(density.size)
        val result=RowObservationSession.scan(io,"test",frozen,object: RowObservationSession.Output {
            override fun begin(width: Int,height: Int) { assertEquals(w,width);assertEquals(h,height) }
            override fun rows(start: Int,count: Int,rgb: FloatArray) { rgb.copyInto(out,start*w*3) }
        })
        assertArrayEquals(preview.outputRgb.values,out,0f)
        assertEquals(preview.metadata["capture_measurement"],result["capture_measurement"])
        assertEquals("developed_geometry",(result["emulsion_relief"] as Map<*,*>)["height_source"])
        assertArrayEquals(before,dry.values,0f)
        val proxy=OpticalMaster(master.opticalDensityRgb,identity,master.clearBaseOpticalDensityRgb)
        val estimate=PhoneRowObservation(scan).linear(proxy)
        assertEquals("net_density_proxy",(estimate.metadata["emulsion_relief"] as Map<*,*>)["height_source"])
        val missing=OpticalMaster(master.opticalDensityRgb,identity+("image_polarity" to "negative"))
        val values=(PhoneRowObservation(scan).linear(missing).metadata["emulsion_relief"] as Map<*,*>)
        assertEquals(.04,(values["material_response"] as Map<*,*>)["retention"])
    }
}
