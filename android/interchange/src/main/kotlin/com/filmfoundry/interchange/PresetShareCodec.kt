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

    /** For an inert text draft only. Never use this envelope check to apply or execute a recipe. */
    fun checkForForwarding(code: String) {
        val document = RecipeShareCodec.decodeDocument(code)
        val version = (document["version"] as? Number)?.toDouble()
        when (document["kind"]) {
            DataKernel.CONFIG_SHARE_KIND -> {
                require(document.keys == setOf("kind", "version", "config") &&
                    version == DataKernel.CONFIG_SHARE_VERSION.toDouble() && document["config"] is Map<*, *>) {
                    "Invalid FFC2 recipe envelope"
                }
            }
            KIND -> {
                val items = document["items"] as? List<*>
                require(document.keys == setOf("kind", "version", "items") && version == 1.0 &&
                    items != null && items.size in 1..64 && items.all {
                        it is Map<*, *> && it.keys == setOf("kind", "name", "payload") &&
                            it["kind"] is String && it["name"] is String && it["payload"] is Map<*, *>
                    }) { "Invalid FFC2 collection envelope" }
            }
            else -> throw ConfigShareException("Unsupported FFC2 document")
        }
    }

    /** Null denotes the original single-recipe envelope. */
    fun readCollection(code: String): List<Entry>? = entries(code, splitPartial = false)

    /** A legacy single-code subset must not reset other stages in the receiving editor. */
    fun readSelection(code: String): List<Entry>? = entries(code, splitPartial = true)

    private fun entries(code: String, splitPartial: Boolean): List<Entry>? {
        val document = RecipeShareCodec.decodeDocument(code)
        if (document["kind"] == DataKernel.CONFIG_SHARE_KIND) {
            val config = RecipeShareCodec.configFromDocument(document)
            if (!splitPartial || config.keys.containsAll(listOf("film", "develop", "scanner"))) return null
            return recipeEntries(config).also {
                require(it.isNotEmpty()) { "No selectable presets" }
                it.forEach(::validate)
            }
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

    data class SocialShare(val short: String?, val full: String) {
        val fits get() = short != null && short.length <= RecipeShareCodec.SOCIAL_LIMIT
    }

    /** A single selection is never split or reserialized to make it fit. */
    fun socialShare(code: String): SocialShare {
        val short = RecipeShareCodec.shareText(code)
        val full = if (code.startsWith(DataKernel.CONFIG_SHARE_PREFIX)) code else RecipeShareCodec.fullCode(code)
        return SocialShare(short, full)
    }

    fun socialShares(code: String): List<SocialShare> = listOf(socialShare(code))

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
        return items.fold(base) { draft, item ->
            validate(item)
            val fields = item.payload
            val incoming = fields["film"] as? Map<*, *>
            // A complete unversioned material carries its own exposure convention.
            // Sparse adjustments continue to inherit the receiving film's setting.
            val process = fields["develop"] as? Map<*, *>
            val prior = when {
                incoming != null && draft["film"] is Map<*, *> -> {
                    val stock = if (incoming["medium_process"] != null && incoming["name"] != null &&
                        (incoming["coating_stack"] != null || (draft["film"] as Map<*, *>)["coating_stack"] != null))
                        mutableMapOf() else objectFields(draft["film"]).toMutableMap()
                    if ("color_process" in incoming && "monochrome_exposure_model" !in incoming)
                        stock.remove("monochrome_exposure_model")
                    if ("medium_process" in incoming && "relief_response" !in incoming)
                        stock.remove("relief_response")
                    if ("medium_process" in incoming && "halide_pattern" !in incoming)
                        stock.remove("halide_pattern")
                    draft + ("film" to stock)
                }
                process != null && draft["develop"] is Map<*, *> -> {
                    val current = objectFields(draft["develop"])
                    draft + ("develop" to when {
                        process["coating_program"] != null -> emptyMap()
                        current["coating_program"] != null && ("program_key" in process || process["process_steps"] != null) -> emptyMap()
                        else -> current
                    })
                }
                else -> draft
            }
            merge(prior, fields)
        }
    }

    private fun merge(base: Map<String, Any?>, patch: Map<String, Any?>): Map<String, Any?> {
        return base + patch.mapValues { (key, value) ->
            val existing = base[key]
            if (key !in setOf("coating_stack", "coating_program", "relief_response", "halide_pattern", "factory_composition", "edge_design", "edge_optics", "imprint_optics", "frame_data")
                && existing is Map<*, *> && value is Map<*, *>)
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
            ProcessSteps.validateShared(develop)
        }
        if ("film_border" in payload) EdgeComposition.parse(objectFields(payload["film_border"])["factory_composition"])
    }

    private fun objectFields(raw: Any?): Map<String, Any?> {
        val data = raw as? Map<*, *> ?: error("Expected preset parameters")
        return data.entries.associate { it.key.toString() to it.value }
    }
}
