package com.filmfoundry.app.session

import com.filmfoundry.interchange.CoatingStack
import com.filmfoundry.interchange.PresetShareCodec
import com.filmfoundry.interchange.ProcessSteps
import com.filmfoundry.interchange.RecipeShareCodec
import com.filmfoundry.workflow.RecipeInput
import com.filmfoundry.workflow.PhoneRecipeCapabilities
import com.filmfoundry.interchange.SpecialStockPairs
import java.io.Reader

/** An editor draft can be incomplete or contain a collection. Only an applied recipe drives work. */
internal class AppliedRecipe private constructor(val code: String, val values: Map<String, Any?>) {
    fun select(entries: List<PresetShareCodec.Entry>): AppliedRecipe {
        require(entries.isNotEmpty())
        return read(RecipeShareCodec.encode(PresetShareCodec.apply(values, entries)))
    }

    /** Pure inspection. No preference writes or stage resets before the complete selection passes. */
    fun preflight(kinds: Set<String>): List<PhoneRecipeCapabilities.Entry> {
        val film = values["film"] as? Map<*,*> ?: emptyMap<String,Any?>()
        val develop = values["develop"] as? Map<*,*>
        val changingPair = "film" in kinds || "develop" in kinds
        val paired = SpecialStockPairs.external(film) || develop?.get("coating_program") != null
        if (changingPair && paired && !kinds.containsAll(setOf("film","develop"))) {
            error("请在同一份配方中同时选择材料和专用工艺，原码仍可转发。 / Select stock and process together. You can forward the original.")
        }
        val stages = buildList {
            if ("film" in kinds || "capture" in kinds) add(PhoneRecipeCapabilities.Stage.CAPTURE)
            if (changingPair || "capture" in kinds) add(PhoneRecipeCapabilities.Stage.DEVELOP)
            if ("scanner" in kinds) add(PhoneRecipeCapabilities.Stage.SCAN)
        }
        return stages.flatMap { PhoneRecipeCapabilities.inspect(values,it).entries }
            .filter { it.status == PhoneRecipeCapabilities.Status.UNSUPPORTED }.distinct()
    }

    companion object {
        const val MAX_CHARS = 524288

        fun file(reader: Reader): String {
            val output = StringBuilder()
            val buffer = CharArray(4096)
            while (true) {
                val length = reader.read(buffer)
                if (length < 0) break
                require(output.length + length <= MAX_CHARS) { "Recipe file too large" }
                output.append(buffer, 0, length)
            }
            return output.toString().trim().also(PresetShareCodec::checkForForwarding)
        }

        fun read(text: String): AppliedRecipe {
            val code = text.trim()
            val values = RecipeInput().read(code)
            CoatingStack.read((values["film"] as? Map<*, *>)?.get("coating_stack"))
            val develop = (values["develop"] as? Map<*, *>)?.entries?.associate { it.key.toString() to it.value }.orEmpty()
            ProcessSteps.validateShared(develop)
            require(develop["light_leak_mask_path"].let { it == null || it == "" }) { "FFC2 cannot carry external leak masks" }
            return AppliedRecipe(code, values)
        }

        // Older installs used a single key. Never treat a new, pending draft as applied.
        fun restore(applied: String?, draft: String) =
            runCatching { read(applied ?: draft) }.getOrElse { read("") }
    }
}
