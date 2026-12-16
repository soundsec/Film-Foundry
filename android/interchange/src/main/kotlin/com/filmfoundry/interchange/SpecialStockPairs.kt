package com.filmfoundry.interchange

/** Factory examples and the offline dictionary share immutable wire documents.
 * Incoming recipes are always decoded independently of this menu. */
object SpecialStockPairs {
    data class Pairing(val name: String, val code: String, val items: List<PresetShareCodec.Entry>)
    val entries: List<Pairing> by lazy {
        val stream = checkNotNull(javaClass.getResourceAsStream("/share_bases_v2.txt"))
        stream.bufferedReader(Charsets.US_ASCII).useLines { lines ->
            lines.map { row ->
                val code = row.substringAfter(' ')
                val items = requireNotNull(PresetShareCodec.readCollection(code))
                val film = items.single { it.kind == "film" }
                val process = items.single { it.kind == "develop" }
                val name = (film.payload["film"] as Map<*, *>)["name"]
                val bath = (process.payload["develop"] as Map<*, *>)["developer_name"]
                Pairing("$name · $bath", code, items)
            }.toList()
        }
    }

    /** Offer only exact, unique matches. A modified stock never implies a factory bath. */
    fun companionFor(items: List<PresetShareCodec.Entry>): PresetShareCodec.Entry? {
        if (items.any { it.kind=="develop" || it.kind=="solution" }) return null
        val stock=items.singleOrNull { it.kind=="film" } ?: return null
        val film=stock.payload["film"] as? Map<*,*> ?: return null
        if (!external(film)) return null
        val matched=entries.singleOrNull { pair ->
            RecipeJson.equivalent(pair.items.single { it.kind=="film" }.payload,stock.payload)
        } ?: return null
        return matched.items.single { it.kind=="develop" }
    }

    fun external(film: Map<*, *>): Boolean {
        val profile = film["reaction_profile"] as? Map<*, *>
        val composition = profile?.get("composition") as? Map<*, *>
        return composition?.get("incorporated_couplers") == "absent" && film["coating_stack"] != null
    }

    fun paper(film: Map<*, *>): Boolean = film["medium_family"] == "paper" && external(film)

    /** Selecting an ordinary roll after a special pair restores the standard process for that roll. */
    fun forNewRoll(film: Map<*, *>, process: Map<String, Any?>): Map<String, Any?> =
        if (!external(film) && process["coating_program"] != null) emptyMap() else process
}
