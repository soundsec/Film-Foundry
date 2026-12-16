package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.*
import java.nio.file.*
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir

class ReliefViewingTest {
    @TempDir lateinit var root: Path
    private val w = 96
    private val h = 48
    private val kernel = PhoneReducedKernel()
    private val codec = NpzMediumArchive()
    private val pixels = FloatArray(w * h * 3) { if (it / 3 % w < w / 2) .015f else .9f }
    private val develop = mapOf("form_emulsion_geometry" to true, "emulsion_dry_s" to 600.0)
    private fun response(rate: Double) = mapOf("model" to "emulsion_relief_response_v1", "retention" to rate)
    private fun form(film: Map<String, Any?>, dry: Boolean): DevelopedOpticalArchive {
        val recipe = mapOf("film" to film, "develop" to if (dry) develop else emptyMap())
        val latent = kernel.expose(RgbVolume(w, h, linearRgb = pixels.copyOf()), recipe)
        val result = kernel.develop(latent, recipe)
        return DevelopedOpticalArchive(result.opticalDensityRgb, result.metadata, result.clearBaseOpticalDensityRgb,
            result.spectralComponentAmounts, result.spectralPostProcessDensityRgb, result.emulsionGeometry)
    }

    @Test fun dryGeometryKeepsDensityAndSeparatesStockResponseFromViewing() {
        val film = mapOf("image_polarity" to "positive", "relief_response" to response(1.0))
        val old = form(film, false)
        val fresh = form(film, true)
        assertNull(old.emulsionGeometry)
        assertArrayEquals(old.opticalDensityRgb.values, fresh.opticalDensityRgb.values, 0f)
        val geometry = fresh.emulsionGeometry!!
        val before = geometry.values.copyOf()
        assertTrue(before[0] != before[2 * (w - 1)])
        val view = ReliefViewing(OpticalPreview(fresh, w, h, 1), mapOf("relief_response" to response(.04)))
        assertTrue(view.recorded)
        assertEquals(1.0, view.retention)
        val pose = PlateOrientation()
        fun draw(angle: Double) = IntArray(w * h).also { view.renderArgb(pose.manual(angle), it) }
        val first = draw(0.0)
        val tilted = draw(9.0)
        assertFalse(first.contentEquals(tilted))
        view.enhanced = true
        val enhanced = draw(9.0)
        assertNotEquals(tilted[w / 2], enhanced[w / 2])
        assertEquals(tilted[1], enhanced[1])
        view.enhanced = false
        assertArrayEquals(first, draw(0.0))
        assertArrayEquals(before, geometry.values, 0f)
        assertThrows(IllegalArgumentException::class.java) { codec.writeDevelopedOptical(fresh.copy(emulsionGeometry = null)) }
    }

    @Test fun legacyFallbackAndZeroRetentionDoNotInventStrongRelief() {
        fun legacy(positive: Boolean): ReliefViewing {
            val value = form(mapOf("image_polarity" to if (positive) "positive" else "negative"), false)
            val old = value.copy(metadata = value.metadata - "film_process_model")
            return ReliefViewing(OpticalPreview(old, w, h, 1))
        }
        assertEquals(.04, legacy(false).retention)
        assertEquals(.20, legacy(true).retention)
        val flat = form(mapOf("relief_response" to response(0.0)), true)
        val view = ReliefViewing(OpticalPreview(flat, w, h, 1), rotation = 90)
        assertEquals(h, view.width)
        val angle = PlateOrientation(90).manual(8.0)
        val a = IntArray(w * h); val b = IntArray(w * h)
        view.renderArgb(angle, a)
        view.enhanced = true
        view.renderArgb(angle, b)
        assertArrayEquals(a, b)
    }

    private val io get()=object: RowMediumIo {
        override val scratchRoot=root.resolve("scratch").toFile()
        override fun <T> read(path: String,reader: (InputStream)->T)=root.resolve(path).toFile().inputStream().use(reader)
        override fun write(path: String,beforeCommit: ()->Unit,writer: (OutputStream)->Unit) { beforeCommit();root.resolve(path).toFile().outputStream().use(writer) }
        override fun sameLocation(a: String,b: String)=a==b
    }

    @Test fun rowArchiveCarriesDryLayerThroughRebateAndPreview() = runBlocking {
        val recipe = mapOf("film" to mapOf("relief_response" to response(.75)),
            "develop" to RecipeDrafts.process(develop), "film_border" to FilmEdgeSettings.create("135", true, "FF"),
            PhoneProcessModels.OPTION to PhoneProcessModels.CURRENT)
        val facade = DefaultWorkflowFacade()
        val input = WorkflowRequests.expose("frame.darkroom_latent.npz", recipe, w, h, pixels, rowIo = io)
        facade.run(input)
        val output = "film.darkroom_negative.npz"
        facade.run(WorkflowRequests.developLatent(input.output.path, output, recipe, rowIo = io).copy(rowBlockPixels = 6 * w))
        val bytes = Files.readAllBytes(root.resolve(output))
        val master = codec.readDevelopedOptical(bytes)
        val size = codec.inspect(bytes.inputStream(), false)
        assertTrue(size.height > h)
        assertArrayEquals(intArrayOf(size.height, size.width, 2), master.emulsionGeometry!!.shape)
        RowArchiveSpool.readForStaticScan(bytes.inputStream(), io.scratchRoot).use { scan ->
            val rows = scan.opticalRows(0, size.height)
            assertNull(rows.emulsionGeometry)
            assertArrayEquals(master.opticalDensityRgb.values, rows.opticalDensityRgb.values, 0f)
        }
        RowArchiveSpool.readOptical(bytes.inputStream(), io.scratchRoot).use { full ->
            assertArrayEquals(master.emulsionGeometry!!.values, full.opticalRows(0, size.height).emulsionGeometry!!.values, 0f)
            assertNull(full.opticalRows(0, 1, includeGeometry = false).emulsionGeometry)
        }
        val preview = readOpticalPreview(bytes.inputStream(), 48)
        val cached = readCachedOpticalPreview(codec.writeDevelopedOptical(preview.archive).inputStream(),
            size.width, size.height, preview.stride, 48)
        val view = ReliefViewing(cached)
        assertTrue(view.recorded)
        assertEquals(.75, view.retention)
        val frame = IntArray(view.width * view.height)
        view.renderArgb(PlateOrientation().manual(10.0), frame)
        assertTrue(frame.any { it != frame.first() })
    }
}
