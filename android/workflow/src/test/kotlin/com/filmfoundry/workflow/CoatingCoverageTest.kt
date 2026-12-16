package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.*
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class CoatingCoverageTest {
    @TempDir lateinit var root: Path
    private val io get()=object: RowMediumIo {
        override val scratchRoot=root.resolve("scratch").toFile()
        override fun <T> read(path: String,reader: (InputStream)->T)=root.resolve(path).toFile().inputStream().use(reader)
        override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit) { beforeCommit();root.resolve(path).toFile().outputStream().use(writer) }
        override fun sameLocation(a: String,b: String)=a==b
    }
    private val codec = NpzMediumArchive()
    private val kernel = PhoneReducedKernel()

    private fun stencil(x: Double, reserve: Double) = mapOf(
        "kind" to "rectangle", "center_mm" to listOf(x, 12.0), "size_mm" to listOf(12.0, 24.0),
        "angle_deg" to 0, "silver" to null, "coupler_cmy" to null, "dye_cmy" to listOf(0,0,0),
        "reserve" to reserve, "dose" to 0, "light_rgb" to listOf(1,1,1))
    private val pattern = mapOf("model" to "roll_artwork_v1", "stripe" to null, "repeat_mm" to 38,
        "shapes" to listOf(stencil(7.0, 1.0), stencil(19.0, .5), stencil(7.0, .25)))

    @Test fun bareAreaHasSupportAndHalfCoverageMixesLightOnce() {
        val film = mapOf("halide_pattern" to pattern, "clear_support_density_rgb" to listOf(.035, .04, .05),
            "film_base_density_rgb" to listOf(.25, .3, .45))
        val recipe = mapOf("film" to film, "enable_grain" to false, "develop" to mapOf("form_emulsion_geometry" to true))
        val values = FloatArray(24 * 16 * 3) { .18f }
        val frame = kernel.expose(RgbVolume(24,16,linearRgb=values), recipe)
        val halide = frame.arrays.getValue("halide").values
        assertEquals(0f, halide[0])
        assertEquals(.5f, halide[8*3])
        assertEquals(1f, halide[16*3])
        assertEquals(0f, frame.arrays.getValue("developability").values[0])
        val formed = kernel.develop(frame, recipe - "film")
        val d = formed.opticalDensityRgb.values
        assertEquals(.035f, d[0])
        fun t(i: Int) = Math.pow(10.0, -d[i*3].toDouble())
        assertEquals((t(0)+t(16))*.5, t(8), 2e-6)
        val z = formed.emulsionGeometry!!.values
        assertEquals(0f, z[0])
        assertEquals(z[32] * .5f, z[16], 1e-5f)
        assertNull(formed.spectralArea)
        assertEquals(.5f, halide[8*3])
    }

    @Test fun repeatingMaskUsesFrozenSlotAndDoesNotActivateUnsupportedLights() {
        val mask = mapOf("layer" to "reserve", "size_mm" to listOf(36,24), "center_mm" to listOf(19,12),
            "pitch_mm" to listOf(38,0), "angle_deg" to 0, "pixels" to listOf(1,1), "rgba8" to "AAAA/w==", "strength" to .5)
        val design = pattern + mapOf("imprint" to mask, "shapes" to listOf(stencil(7.0,1.0)))
        val recipe = mapOf("film" to mapOf("halide_pattern" to design),
            "film_border" to mapOf("strip_frame_index" to 2, "transport_axis" to "vertical"))
        val copy = RecipeShareCodec.decode(RecipeShareCodec.encode(recipe))
        val state = kernel.expose(RgbVolume(16,24), copy)
        assertThrows(InterchangeException::class.java) {
            codec.writeLatent(LatentArchive(state.arrays, state.metadata - "roll_window"))
        }
        val window = state.metadata.getValue("roll_window") as Map<*,*>
        assertEquals(2, (window["slot"] as Number).toInt())
        val settings = mapOf("format" to "6x4.5")
        val withoutRebate = PhoneMaterialDefaults.exposureRecipe(mapOf("halide_pattern" to design), settings)
        val window645 = kernel.expose(RgbVolume(24,16), withoutRebate).metadata["roll_window"] as Map<*, *>
        assertEquals("6x4.5", window645["gate"])
        assertEquals(true, window645["vertical"])
        val halide = state.arrays.getValue("halide").values
        assertEquals(0f, halide[0])
        assertEquals(.5f, halide[23*16*3])
        val future = design + ("shapes" to listOf(stencil(7.0,1.0) + ("dose" to .6)))
        val blocked = mapOf("film" to mapOf("halide_pattern" to future))
        val report = PhoneRecipeCapabilities.inspect(blocked, PhoneRecipeCapabilities.Stage.CAPTURE)
        assertTrue(report.warnings.any { it.path == "film.halide_pattern" && it.status == PhoneRecipeCapabilities.Status.UNSUPPORTED })
    }

    @Test fun spectralCoverageSurvivesRowBordersAndCachedPreview() = runBlocking {
        val w = 96; val h = 64
        val source = RecipeShareCodec.decode(File("../kernel/src/test/resources/spectral_optics_sample.ffc2").readText())
        val film = SpectralOptics.objectValue(source["film"]) + ("halide_pattern" to pattern)
        val develop = SpectralOptics.objectValue(source["develop"]) + mapOf("form_emulsion_geometry" to true, "reticulation_strength" to .4)
        val recipe = source + mapOf("film" to film, "develop" to develop, PhoneProcessModels.OPTION to PhoneProcessModels.CURRENT)
        val facade = DefaultWorkflowFacade()
        for (mode in listOf("attached", "native")) {
            val border = FilmEdgeSettings.create("135", true, "FF", patternSettings=mapOf(
                "formation_mode" to mode, "factory_mark_type" to "ink", "factory_ink_transmission_rgb" to listOf(.5,.6,.7)))
            val r = recipe + ("film_border" to border)
            val input = WorkflowRequests.expose("$mode.darkroom_latent.npz", r, w, h, FloatArray(w*h*3){.18f}, rowIo=io)
            facade.run(input.copy(rowBlockPixels = w*7))
            val output = "$mode.darkroom_negative.npz"
            facade.run(WorkflowRequests.developLatent(input.output.path, output, r, rowIo=io).copy(rowBlockPixels=w*5))
            val bytes = Files.readAllBytes(root.resolve(output))
            val result = codec.readDevelopedOptical(bytes)
            val shape = codec.inspect(bytes.inputStream(), false)
            val area = result.spectralArea!!
            assertArrayEquals(intArrayOf(shape.height, w), area.coverage.shape)
            val mid = w * (shape.height / 2)
            assertEquals(0f, area.coverage.values[mid])
            assertEquals(.5f, area.coverage.values[mid + w/2])
            assertEquals(1f, area.coverage.values[mid + w-1])
            assertNotNull(area.coveredDensityRgb)
            assertTrue(result.spectralPostProcessDensityRgb!!.values.any { it > 0 })
            assertThrows(IllegalArgumentException::class.java) { codec.writeDevelopedOptical(result.copy(spectralArea=null)) }
            val preview = readOpticalPreview(bytes.inputStream(), 48)
            val cached = readCachedOpticalPreview(codec.writeDevelopedOptical(preview.archive).inputStream(),
                w, shape.height, preview.stride, 48)
            assertArrayEquals(preview.archive.spectralArea!!.coverage.values, cached.archive.spectralArea!!.coverage.values, 0f)
            val scan = mapOf("scanner" to (SpectralOptics.objectValue(r["scanner"]) + ("capture_geometry" to "reflection")))
            val expected = OpticalPreviewSession().scan(result, scan)
            val rows = FloatArray(expected.rgb.size)
            RowObservationSession.scan(io, output, scan, object : RowObservationSession.Output {
                override fun begin(width: Int, height: Int) { assertEquals(expected.width, width); assertEquals(expected.height, height) }
                override fun rows(start: Int, count: Int, rgb: FloatArray) { rgb.copyInto(rows, start * w * 3, 0, w * count * 3) }
            })
            assertArrayEquals(expected.rgb, rows, 1e-6f)
        }
    }
}
