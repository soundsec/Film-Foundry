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

    fun encode(items: List<Entry>): String {
        require(items.size in 1..64) { "Select 1–64 presets" }
        items.forEach(::validate)
        return RecipeShareCodec.encodeDocument(mapOf("kind" to KIND, "version" to 1, "items" to items.map(Entry::record)))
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
