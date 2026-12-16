package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.Path
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class PhoneLinearReadoutTest {
    @TempDir lateinit var root: Path
    private val kernel=PhoneReducedKernel()

    @Test fun distinguishBlankAndBalanceBeforeDeviceEncoding() {
        val film=OpticalMaster(FloatNd(intArrayOf(1,2,3),floatArrayOf(1f,1f,1f,7f,7f,7f)),
            mapOf("image_polarity" to "negative"),floatArrayOf(.30103f,.30103f,.30103f))
        val scanner=mapOf("sensor_gain_ev" to 1,"dark_signal" to .01,"transmission_light_ev" to -1,
            "readout_bits" to 8,"scan_normalize" to false,"remove_base_mask" to true,
            "device_response_rgb" to List(3) { listOf(listOf(0,0),listOf(.5,.25),listOf(1,1)) })
        fun recipe(s: Map<String,Any?>)=mapOf("scanner" to s)
        val prepared=kernel.prepareObservation(film,recipe(scanner)) {}
        val result=prepared.observe(recipe(scanner))
        val meter=result.metadata["capture_measurement"] as Map<*,*>
        assertEquals("nominal_lamp",meter["balance_exposure"])
        val lamp=result.metadata["scanner_light_exposure"] as Map<*,*>
        assertEquals(0f,lamp["calibration_ev"])
        assertEquals((scanner.getValue("transmission_light_ev") as Number).toFloat(),lamp["effective_ev"])
        assertEquals(133f/255f,(meter["reference_rgb"] as List<*>)[0])
        assertEquals(1f,(result.metadata["base_anchor_rgb"] as List<*>)[0])
        assertEquals("linear_sensor",meter["domain"])
        assertArrayEquals(result.outputRgb.values,kernel.observe(film,recipe(scanner-"device_response_rgb")).outputRgb.values,0f)
        val picked=scanner+("base_reference_rgb" to listOf(.25,.25,.25))
        assertFalse(prepared.matches(recipe(picked)))
        assertEquals(.5f,(kernel.observe(film,recipe(picked)).metadata["base_anchor_rgb"] as List<*>)[0])
        for(key in listOf("sensor_gain_ev","transmission_light_ev","readout_bits","dark_signal"))
            assertFalse(prepared.matches(recipe(scanner+(key to 0))))
        val high=kernel.observe(film,recipe(mapOf("sensor_gain_ev" to 10,"scan_normalize" to false)))
        val measured=high.metadata["capture_measurement"] as Map<*,*>
        assertEquals(3.98970f,(measured["max_net_density_rgb"] as List<*>)[0] as Float,.0001f)
    }

    @Test fun sealedReadoutUsesOneWindowAcrossRowsAndFixedLevels() {
        val w=193;val h=91
        val density=FloatArray(w*h*3) { i -> if(i/(w*3)==84) .03f else .5f+(i%13)*.12f }
        val identity=mapOf("image_polarity" to "positive","view_mode" to "transmissive",
            "compatible_interpreters" to listOf("positive_transparency_scan"))
        val master=OpticalMaster(FloatNd(intArrayOf(h,w,3),density),identity,FloatArray(3))
        val archive=DevelopedOpticalArchive(master.opticalDensityRgb,identity,master.clearBaseOpticalDensityRgb)
        val bytes=NpzMediumArchive().writeDevelopedOptical(archive)
        val io=object: RowMediumIo {
            override val scratchRoot=root.resolve("scratch").toFile()
            override fun sameLocation(a: String,b: String)=a==b
            override fun <T> read(path: String,reader: (InputStream)->T)=bytes.inputStream().use(reader)
            override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit)=error("read only")
        }
        val scanner=mapOf("scan_fixed_range" to listOf(listOf(.01,.02,.03),listOf(.72,.65,.59)),
            "sensor_gain_ev" to .25,"stray_light_fraction" to .28,"stray_light_radius_px" to 9,
            "readout_bits" to 12,"scan_normalize_strength" to 1.0)
        val recipe=mapOf("scanner" to scanner)
        val model=ObservationImplementation.forRecipe(recipe)
        assertEquals(ObservationImplementation.LINEAR,model)
        val frozen=ObservationImplementation.frozenRuntime(recipe,model)
        assertFalse(PhoneRowObservation(frozen).requiresNormalization)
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
        val flat=OpticalMaster(FloatNd(intArrayOf(1,3,3),FloatArray(9) { if(it in 3..5) 0f else 1f }), identity)
        val scan=PhoneRowObservation(mapOf("scanner" to mapOf("stray_light_fraction" to 1,"stray_light_radius_px" to 1,
            "remove_base_mask" to false,"scan_normalize" to false))).linear(flat)
        for(i in 0..2) assertEquals(.4f,scan.outputRgb.values[i*3],.00001f)
        assertThrows(IllegalArgumentException::class.java) {
            PhoneRowObservation(mapOf("scanner" to mapOf("scan_fixed_range" to listOf(.8,.1))))
        }
    }
}
