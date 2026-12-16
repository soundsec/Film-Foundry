package com.filmfoundry.app.ui

import com.filmfoundry.app.session.AppliedRecipe
import com.filmfoundry.app.session.RecipeRecovery
import com.filmfoundry.interchange.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class SpecialPairsTest {
    private val kinds = setOf("film","develop")
    private val pairs get() = SpecialStockPairs.entries
    private val initial get() = AppliedRecipe.Companion.read("")

    @Test fun pairBeforeApplying() {
        for (pair in pairs) assertTrue(initial.select(pair.items).preflight(kinds).isEmpty(),pair.name)
        val k = pairs.first { it.name.startsWith("Kodachrome 64 ·") }
        val c = pairs.first { it.name.startsWith("Ilfochrome") }
        val stock = k.items.single { it.kind=="film" }
        val process = c.items.single { it.kind=="develop" }
        val pairedProcess = (process.payload["develop"] as Map<*,*>).entries.associate { it.key.toString() to it.value }
        assertTrue(SpecialStockPairs.forNewRoll(mapOf("medium_process" to "negative"),pairedProcess).isEmpty())
        assertSame(pairedProcess,SpecialStockPairs.forNewRoll(c.items.single { it.kind=="film" }.payload["film"] as Map<*,*>,pairedProcess))
        assertThrows(IllegalStateException::class.java) { initial.select(listOf(stock)).preflight(setOf("film")) }
        assertTrue(initial.select(listOf(stock,process)).preflight(kinds).isNotEmpty())
        assertNotNull(SpecialStockPairs.companionFor(listOf(stock)))
        val edited = (stock.payload["film"] as Map<*,*>).entries.associate { it.key.toString() to it.value } + ("recommended_ei" to 80)
        assertNull(SpecialStockPairs.companionFor(listOf(stock.copy(payload=mapOf("film" to edited)))))
        val future=process.copy(payload=mapOf("develop" to mapOf("coating_program" to mapOf("model" to "future"))))
        assertTrue(initial.select(listOf(stock,future)).preflight(kinds).isNotEmpty())
        val old=initial.select(c.items)
        val selected=old.select(k.items)
        assertTrue(selected.preflight(kinds).isEmpty())
        assertNull((selected.values["develop"] as Map<*,*>)["bath_overrides"])
        assertEquals("paper",(old.values["film"] as Map<*,*>)["medium_family"])
    }

    @Test fun protectedOriginalSurvivesAutomaticSave() {
        val slots=mutableMapOf("recipe_applied" to "FFS2:broken")
        val recovery=RecipeRecovery()
        val key="recipe_applied"
        val fallback=recovery.read(key,slots[key],{ initial },AppliedRecipe::read)
        recovery.write(key,fallback.code,false) { k,v -> slots[k]=v }
        assertEquals("FFS2:broken",slots[key])
        recovery.write(key,"replacement",true) { k,v -> slots[k]=v }
        assertEquals("replacement",slots[key])
        assertEquals("FFS2:broken",slots["recovery_$key"])
    }

}
