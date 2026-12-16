package com.filmfoundry.interchange

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class RecipeShareCodecTest {
    @Test fun materialFragmentsPreserveDesktopBytesAndCustomLayers() {
        val desktop = "FFS2:9ArHjd5QjOL_uW6lQklpcgnWWffT6WjIvYR29cG_0wr3RC_dGL9yj6MK90XtjRsS9MaPHXg-nY69Hz-ccfoeujp73hxQaoEXww_i8v9GzTEbGWSaWOqO7pIf_Lmly9mBijouMbsocGpsyR3cuDZadS_TbnQMA"
        val film = PresetShareCodec.readCollection(desktop)!!.single().payload["film"] as Map<*, *>
        assertEquals("My test", film["name"])
        assertEquals(.044, (film["grain_strength"] as Number).toDouble())
        val forwarded = PresetShareCodec.socialShares(desktop).single()
        assertTrue(forwarded.full.startsWith("FFC2:") && requireNotNull(forwarded.short).length <= 200)
        assertTrue(ShortShare.decode(desktop).contentEquals(ShortShare.decode(requireNotNull(forwarded.short))))
        assertThrows(IllegalArgumentException::class.java) { ShortShare.decode(desktop.dropLast(2)) }
        assertThrows(IllegalArgumentException::class.java) { ShortShare.decode("FFS2:!" + desktop.drop(6)) }

        val layers = (1..15).map { i -> mapOf("id" to "层-$i", "kind" to "emulsion",
            "record" to "BGR"[(i-1) % 3].toString(), "amount" to .2,
            "speed_ev" to (i*13 % 27)/8.77 - 1.5, "development_rate" to .7 + .25*(i*83 % 178)/99,
            "density_rgb" to (1..3).map { .01 + .002*(i*it*29 % 17) }) }
        val stack = mapOf("model" to CoatingStack.MODEL, "layers" to layers)
        val entry = PresetShareCodec.Entry("film", "Hand laid", mapOf("film" to mapOf("coating_stack" to stack)))
        val code = PresetShareCodec.encode(listOf(entry))
        val part = PresetShareCodec.socialShares(code).single()
        assertFalse(part.fits)
        assertEquals(code, part.full)
        assertEquals(null, part.short)
        assertThrows(ConfigShareException::class.java) { RecipeShareCodec.offlineCode(code) }
        val raw = java.util.zip.InflaterInputStream(
            java.util.Base64.getUrlDecoder().decode(code.substringAfter(':')).inputStream()).use { it.readBytes() }
        val historical = ShortShare.encode(raw)
        assertEquals(code, RecipeShareCodec.fullCode(historical))
        assertEquals(null, PresetShareCodec.socialShare(historical).short)
        val packed = LayerColumns.pack(raw.toString(Charsets.ISO_8859_1), 262144)!!
        assertTrue(raw.contentEquals(LayerColumns.expand(packed, 262144)))
        assertThrows(IllegalArgumentException::class.java) { LayerColumns.expand(packed, raw.size - 1) }
        val mixed = PresetShareCodec.encode(listOf(entry, PresetShareCodec.Entry(
            "scanner", "Lamp", mapOf("scanner" to mapOf("scan_saturation" to 1.15)))))
        val fileOnly = PresetShareCodec.socialShares(mixed).single()
        assertEquals(null, fileOnly.short)
        assertEquals(mixed, fileOnly.full)
    }

    @Test fun desktopCoatingsAndDyeBleachSurviveBothTransportsWithoutRunningOnPhone() {
        val layer = mapOf("id" to "red", "kind" to "emulsion", "record" to "R",
            "preloaded_dyes" to mapOf("c" to mapOf("equivalents_per_unit" to .75, "density_rgb" to listOf(1,0,0))))
        val paper = mapOf("id" to "paper", "kind" to "support", "reflectance_rgb" to listOf(1,1,1))
        val stack = mapOf("model" to CoatingStack.MODEL, "layers" to listOf(layer, paper))
        val solution = mapOf("model" to "bath_solution_v4", "reagent" to "iodizing_dye_bleach")
        val bath = mapOf("bath" to 2, "action" to "silver_dye_bleach", "solution" to solution)
        val process = mapOf("bath_overrides" to listOf(bath))
        val film = mapOf("coating_stack" to stack)
        val entries = listOf(PresetShareCodec.Entry("film", "Paper", mapOf("film" to film)),
            PresetShareCodec.Entry("develop", "Bleach", mapOf("develop" to process)),
            PresetShareCodec.Entry("solution", "Bath 2", solution))
        val offline = RecipeShareCodec.offlineCode(PresetShareCodec.encode(entries))
        val imported = PresetShareCodec.readCollection(offline)!!
        val active = PresetShareCodec.apply(emptyMap(), imported.filter { it.kind != "solution" })
        assertTrue(RecipeJson.equivalent(entries.map { it.record() }, imported.map { it.record() }))
        assertTrue(RecipeJson.equivalent(mapOf("film" to film, "develop" to process), RecipeShareCodec.decode(RecipeShareCodec.encode(active))))
        assertThrows(IllegalArgumentException::class.java) { CoatingStack.effectiveFilm(film) }
        assertThrows(IllegalArgumentException::class.java) { ProcessSteps.validate(process) }
        assertThrows(IllegalArgumentException::class.java) { CoatingStack.read(stack + ("layers" to listOf(paper, layer))) }
        assertThrows(IllegalArgumentException::class.java) { CoatingStack.read(stack + ("layers" to listOf(layer + ("unknown" to 1)))) }
    }

    @Test fun selectedFilmAndProcessReplaceOnlyDeclaredConventions() {
        val base = mapOf("film" to mapOf("monochrome_exposure_model" to "rgb_layer_projection_v1"),
            "develop" to mapOf("coating_program" to mapOf("output_polarity" to "positive")))
        val stock = PresetShareCodec.Entry("film", "Tri-X", mapOf("film" to mapOf("color_process" to "bw")))
        val bath = PresetShareCodec.Entry("develop", "D-76", mapOf("develop" to mapOf("program_key" to "bw_negative")))
        val applied = PresetShareCodec.apply(base, listOf(stock, bath))
        assertFalse("monochrome_exposure_model" in (applied["film"] as Map<*,*>))
        assertFalse("coating_program" in (applied["develop"] as Map<*,*>))
        val sparse = stock.copy(payload = mapOf("film" to mapOf("name" to "Shared")))
        assertTrue("monochrome_exposure_model" in (PresetShareCodec.apply(base, listOf(sparse))["film"] as Map<*,*>))
    }

    @Test fun offlineV1VectorsRestoreThePinnedRecipeAndCollection() {
        val edited = "FFS1:D一债嘀佱橉册蛆"
        val scanner = RecipeShareCodec.decode(edited)["scanner"] as Map<*, *>
        assertEquals(1.15, (scanner["scan_saturation"] as Number).toDouble())
        assertEquals(listOf("film","develop","scanner","capture"),
            PresetShareCodec.readCollection("FFS1:P4F")!!.map { it.kind })
        assertThrows(IllegalArgumentException::class.java) { RecipeShareCodec.decode(edited.dropLast(1)) }
    }
    @Test fun desktopExposureTransportIsPreservedWithoutClaimingExecution() {
        val code=javaClass.getResource("/ffc2_desktop_exposure_sample.txt")!!.readText().trim()
        val decoded=RecipeShareCodec.decode(code)
        assertEquals(12.5,((decoded["exposure"] as Map<*,*>)["duration_seconds"] as Number).toDouble())
        assertEquals(decoded,RecipeShareCodec.decode(RecipeShareCodec.encode(decoded)))
        assertThrows(ConfigShareException::class.java) { RecipeShareCodec.encode(mapOf("exposure" to 3)) }
    }
    private val sample = mapOf(
        "film" to mapOf(
            "name" to "Pocket Custom",
            "contrast" to 1.37,
        ),
        "look" to mapOf(
            "exposure_ev" to -0.4,
        ),
    )

    @Test
    fun roundTripKeepsCustomValues() {
        val code = RecipeShareCodec.encode(sample)
        assertTrue(code.startsWith(DataKernel.CONFIG_SHARE_PREFIX))
        assertFalse(code.substring(DataKernel.CONFIG_SHARE_PREFIX.length).contains("/"))
        val decoded = RecipeShareCodec.decode("\uFEFF $code \n")
        val film = decoded["film"] as Map<*, *>
        val look = decoded["look"] as Map<*, *>
        assertEquals("Pocket Custom", film["name"])
        assertEquals(1.37, (film["contrast"] as Number).toDouble(), 1e-12)
        assertEquals(-0.4, (look["exposure_ev"] as Number).toDouble(), 1e-12)
    }

    @Test fun rejectsOversizedInputAndNeverEmitsAnUnreadableOversizedCode() {
        assertThrows(ConfigShareException::class.java) { RecipeShareCodec.decode("FFC2:"+"A".repeat(524289)) }
        assertThrows(ConfigShareException::class.java) { RecipeShareCodec.encode(mapOf("film" to mapOf("name" to "x".repeat(262145)))) }
    }
    @Test
    fun chemistryAliasBecomesDevelop() {
        val code = RecipeShareCodec.encode(
            mapOf("chemistry" to mapOf("time_min" to 7.25)),
        )
        val decoded = RecipeShareCodec.decode(code)
        assertFalse(decoded.containsKey("chemistry"))
        val develop = decoded["develop"] as Map<*, *>
        assertEquals(7.25, (develop["time_min"] as Number).toDouble(), 1e-12)
    }

    @Test
    fun rejectsPresetNameCodes() {
        assertThrows(ConfigShareException::class.java) {
            RecipeShareCodec.decode(
                "FFC1:clear_modern_negative/standard_color_negative/neutral_scan",
            )
        }
        assertThrows(ConfigShareException::class.java) {
            RecipeShareCodec.encode(
                mapOf(
                    "film" to "clear_modern_negative",
                    "develop" to "standard_color_negative",
                    "scanner" to "neutral_scan",
                ),
            )
        }
    }

    @Test
    fun decodesDesktopPythonFixture() {
        val code = javaClass.getResource("/ffc2_python_sample.txt")!!.readText().trim()
        val decoded = RecipeShareCodec.decode(code)
        val film = decoded["film"] as Map<*, *>
        val look = decoded["look"] as Map<*, *>
        assertEquals("Pocket Custom", film["name"])
        assertEquals(1.37, (film["contrast"] as Number).toDouble(), 1e-12)
        assertEquals(-0.4, (look["exposure_ev"] as Number).toDouble(), 1e-12)
    }
}
