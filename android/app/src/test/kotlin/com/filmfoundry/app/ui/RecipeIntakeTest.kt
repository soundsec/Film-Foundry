package com.filmfoundry.app.ui

import com.filmfoundry.interchange.RecipeShareCodec
import com.filmfoundry.interchange.PresetShareCodec
import com.filmfoundry.app.session.AppliedRecipe
import com.filmfoundry.workflow.PhoneRecipeCapabilities
import com.filmfoundry.workflow.FilmLibrary
import com.filmfoundry.workflow.RecipeCatalog
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class RecipeIntakeTest {
    @Test
    fun unknownOperatorCanTravelAsTextButCannotRun() {
        val future = RecipeShareCodec.encode(mapOf("develop" to mapOf("process_steps" to
            listOf(mapOf("action" to "future_reaction_v19", "time_min" to 2)))))
        for (transport in listOf(future, RecipeShareCodec.offlineCode(future))) {
            assertEquals(transport, AppliedRecipe.file(transport.reader()))
            assertThrows(IllegalArgumentException::class.java) { AppliedRecipe.read(transport) }
        }
        assertThrows(IllegalArgumentException::class.java) { AppliedRecipe.file("FFC2:invalid".reader()) }
    }

    @Test
    fun developmentChecksTheRollCoatingAndOnlyTheChosenProcess() {
        val patterned = mapOf("film" to mapOf("halide_pattern" to mapOf("model" to "diagonal_halide_v1")))
        val plain = mapOf("film" to mapOf("name" to "Ordinary"))
        fun blocked(stock: Map<String, Any?>, selected: Map<String, Any?>): List<String> {
            val roll = RecipeIntake.rollFromShareCode("roll", RecipeShareCodec.encode(stock), 12)
            return unsupportedSettings(developmentInputs(roll, selected), PhoneRecipeCapabilities.Stage.DEVELOP)
                .map { it.path }
        }
        assertTrue("film.halide_pattern" in blocked(patterned, plain))
        assertTrue(blocked(plain, patterned).isEmpty())
        val desktop = mapOf("develop" to mapOf("coating_program" to mapOf("steps" to emptyList<String>())))
        assertTrue("develop.coating_program" in blocked(plain, desktop))
    }

    @Test
    fun pastedAndFileDraftsDoNotReplaceAppliedBanksUntilSelected() {
        val code = RecipeShareCodec.encode(mapOf("film" to mapOf("name" to "Initial"),
            "develop" to mapOf("time_min" to 8), "scanner" to mapOf("print_gamma" to .93)))
        val full = PresetShareCodec.encode(listOf(
            PresetShareCodec.Entry("film", "Alternate", mapOf("film" to mapOf("name" to "Alternate"))),
            PresetShareCodec.Entry("scanner", "Desktop", mapOf("scanner" to mapOf("capture_geometry" to "reflection")))))
        val restored = AppliedRecipe.restore(null, RecipeShareCodec.offlineCode(code))
        assertNull(PresetShareCodec.readSelection(code))
        val scanOnly = RecipeShareCodec.encode(mapOf("scanner" to mapOf("print_gamma" to 1.2)))
        assertNull(PresetShareCodec.readCollection(scanOnly))
        val partial = requireNotNull(PresetShareCodec.readSelection(RecipeShareCodec.offlineCode(scanOnly)))
        assertEquals("scanner", partial.single().kind)
        val merged = restored.select(partial)
        assertEquals(restored.values["film"], merged.values["film"])
        assertEquals(restored.values["develop"], merged.values["develop"])
        assertEquals(1.2, ((merged.values["scanner"] as Map<*, *>)["print_gamma"] as Number).toDouble())
        val pending = AppliedRecipe.file(("\uFEFF"+full+"\r\n").reader())
        val entries = requireNotNull(PresetShareCodec.readCollection(pending))
        assertThrows(IllegalArgumentException::class.java) { AppliedRecipe.read(pending) }
        assertEquals(restored.values, AppliedRecipe.restore(restored.code, pending).values)
        val selected = restored.select(entries.filter { it.kind == "scanner" })
        assertEquals(restored.values["film"], selected.values["film"])
        assertEquals(restored.values["develop"], selected.values["develop"])
        assertEquals(.93, ((selected.values["scanner"] as Map<*, *>)["print_gamma"] as Number).toDouble())
        assertEquals("reflection",(selected.values["scanner"] as Map<*,*>)["capture_geometry"])
        assertTrue(unsupportedSettings(selected.values, PhoneRecipeCapabilities.Stage.SCAN).isEmpty())
        assertEquals(selected.values, RecipeShareCodec.decode(selected.code))
        assertEquals(selected.values, AppliedRecipe.restore(selected.code, "FFC2:invalid").values)
        assertTrue(AppliedRecipe.restore("", code).values.isEmpty())
        assertThrows(IllegalArgumentException::class.java) { AppliedRecipe.file("X".repeat(AppliedRecipe.MAX_CHARS + 1).reader()) }
    }

    @Test
    fun savedFilmStockLoadsARoll() {
        val catalog = RecipeCatalog()
        val code = RecipeShareCodec.encode(
            mapOf(
                "film" to mapOf("name" to "Pocket Custom", "contrast" to 1.2),
                "scanner" to mapOf("remove_base_mask" to true),
            ),
        )
        RecipeIntake.saveFromShareCode(catalog, "pocket-neg", "film", code, label = "Pocket")
        RecipeIntake.saveFromShareCode(catalog, "neutral", "scanner", code, label = "Neutral")
        val library = FilmLibrary()
        val roll = RecipeIntake.loadRollFromCatalog(
            library,
            catalog,
            rollId = "roll-a",
            filmId = "pocket-neg",
            capacity = 12,
            scannerId = "neutral",
        )
        assertEquals("Pocket Custom", roll.filmRecipe["name"])
        assertEquals(true, roll.scannerRecipe["remove_base_mask"])
        assertEquals("Pocket", roll.label)
    }
}
