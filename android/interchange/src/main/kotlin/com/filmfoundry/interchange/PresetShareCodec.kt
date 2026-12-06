package com.filmfoundry.interchange

/** The desktop selective FFC2 envelope. Entry order and nested reaction parameters are preserved. */
object PresetShareCodec {
    const val KIND = "film_foundry_preset_collection"
    data class Entry(val kind: String, val name: String, val payload: Map<String, Any?>) {
        fun record() = mapOf("kind" to kind, "name" to name, "payload" to payload)
    }
    private val fields = mapOf(
        "film" to setOf("film", "mode", "medium"),
        "develop" to setOf("develop", "look", "enable_grain", "enable_halation", "enable_mtf", "process_control_mode"),
        "scanner" to setOf("scanner", "look", "enable_subtractive"),
        "capture" to setOf("exposure", "film_border"),
    )
    private val scanLook = setOf("print_contrast", "print_exposure_ev")
    private val processLook = setOf("exposure_ev", "negative_contrast", "saturation_multiplier", "halation_multiplier",
        "halation_sensitivity", "grain_multiplier", "grain_size_multiplier", "look_strength", "emulsion_mtf_strength",
        "digital_artifact_suppression", "halation_edge_compensation")

    /** Null denotes the original single-recipe envelope. */
    fun readCollection(code: String): List<Entry>? {
        val document = RecipeShareCodec.decodeDocument(code)
        if (document["kind"] == DataKernel.CONFIG_SHARE_KIND) {
            RecipeShareCodec.configFromDocument(document)
            return null
        }
        require(document.keys == setOf("kind", "version", "items") && document["kind"] == KIND && (document["version"] as? Number)?.toDouble() == 1.0) {
            "Unsupported FFC2 preset collection"
        }
        val items = document["items"] as? List<*> ?: error("Expected preset entries")
        require(items.size in 1..64) { "Select 1–64 presets" }
        return items.map { item ->
            require(item is Map<*, *> && item.keys == setOf("kind", "name", "payload"))
            Entry(item["kind"] as? String ?: error("Missing preset type"), item["name"] as? String ?: error("Missing preset name"),
                objectFields(item["payload"])).also(::validate)
        }
    }

    fun encode(items: List<Entry>): String = encodeEntries(items, false)

    private fun encodeEntries(items: List<Entry>, compactExponent: Boolean): String {
        require(items.size in 1..64) { "Select 1–64 presets" }
        items.forEach(::validate)
        return RecipeShareCodec.encodeDocument(mapOf("kind" to KIND, "version" to 1, "items" to items.map(Entry::record)), compactExponent)
    }

    data class SocialShare(val stage: String, val short: String, val full: String) {
        val fits get() = short.length <= 400
    }

    fun socialShares(code: String): List<SocialShare> {
        val short = RecipeShareCodec.offlineCode(code)
        if (short.length <= 400) return listOf(SocialShare("all", short, code))
        val entries = readCollection(code) ?: recipeEntries(RecipeShareCodec.decode(code))
        val groups = linkedMapOf("film" to setOf("film", "capture"),
            "develop" to setOf("develop", "solution"), "scanner" to setOf("scanner"))
        return groups.mapNotNull { (stage, kinds) ->
            val selected = entries.filter { it.kind in kinds }
            if (selected.isEmpty()) null else {
                val full = encodeEntries(selected, true)
                SocialShare(stage, RecipeShareCodec.offlineCode(full), full)
            }
        }.also { require(it.isNotEmpty()) { "No shareable stage" } }
    }

    private fun recipeEntries(config: Map<String, Any?>): List<Entry> {
        val look = config["look"]?.let(::objectFields).orEmpty()
        require(look.keys.all { it in scanLook || it in processLook }) { "Unknown look parameter in recipe" }
        val film = config["film"]?.let(::objectFields).orEmpty()
        return fields.mapNotNull { (kind, keys) ->
            val values = config.filterKeys { it in keys && it != "look" }.toMutableMap()
            val ownedLook = when (kind) {
                "scanner" -> look.filterKeys { it in scanLook }
                "develop" -> look.filterKeys { it in processLook }
                else -> emptyMap()
            }
            if (ownedLook.isNotEmpty()) values["look"] = ownedLook
            if (values.isEmpty()) return@mapNotNull null
            val develop = values["develop"]?.let(::objectFields)
            if (develop != null && ("film" in config || "mode" in config) &&
                (develop["program_key"] ?: "auto") == "auto" && develop["process_steps"] == null && develop["coating_program"] == null) {
                val mode = config["mode"]?.toString().orEmpty()
                val mono = mode in setOf("bw", "bw_negative", "bw_positive", "monochrome")
                val reversal = film["medium_process"] in setOf("slide", "reversal", "positive") || "reversal" in mode
                values["develop"] = develop + ("program_key" to
                    ((if (mono) "bw_" else "color_") + if (reversal) "reversal" else "negative"))
            }
            val name = (if (kind == "film") film["name"] else develop?.get("developer_name")) as? String
            Entry(kind, name?.takeIf { it.isNotBlank() }?.take(120) ?: "Shared", values)
        }
    }

    fun apply(base: Map<String, Any?>, items: List<Entry>): Map<String, Any?> {
        require(items.map { it.kind }.distinct().size == items.size && items.none { it.kind == "solution" })
        return items.fold(base) { draft, item -> validate(item); merge(draft, item.payload) }
    }

    private fun merge(base: Map<String, Any?>, patch: Map<String, Any?>): Map<String, Any?> {
        return base + patch.mapValues { (key, value) ->
            val existing = base[key]
            if (key !in setOf("coating_stack", "factory_composition") && existing is Map<*, *> && value is Map<*, *>)
                merge(objectFields(existing), objectFields(value)) else value
        }
    }

    private fun validate(entry: Entry) {
        require(entry.name.isNotBlank() && entry.name.length <= 120 && entry.name.none { it.code < 32 }) { "Invalid preset name" }
        val payload = entry.payload
        if (entry.kind == "solution") {
            BathSolutionShare.read(payload)
            return
        }
        require(payload.isNotEmpty() && payload.keys.all { it in fields[entry.kind].orEmpty() }) { "Invalid preset category fields" }
        payload["look"]?.let {
            val allowed = if (entry.kind == "develop") processLook else scanLook
            require(objectFields(it).keys.all { key -> key in allowed }) { "Look parameters belong to another preset category" }
        }
        if ("film" in payload) CoatingStack.read(objectFields(payload["film"])["coating_stack"])
        if ("develop" in payload) {
            val develop = objectFields(payload["develop"])
            require(develop["light_leak_mask_path"].let { it == null || it == "" }) { "FFC2 cannot carry external leak masks" }
            ProcessSteps.validate(develop)
        }
        if ("film_border" in payload) EdgeComposition.parse(objectFields(payload["film_border"])["factory_composition"])
    }

    private fun objectFields(raw: Any?): Map<String, Any?> {
        val data = raw as? Map<*, *> ?: error("Expected preset parameters")
        return data.entries.associate { it.key.toString() to it.value }
    }
}
