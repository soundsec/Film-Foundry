package com.filmfoundry.app.session

/** Failed restores must survive automatic saves. Only a user edit may replace the live slot.
 * Its original bytes remain in a separate recovery slot, even after that edit. */
internal class RecipeRecovery {
    private val failed = mutableMapOf<String, String>()
    val protectedKeys get() = failed.keys.toSet()

    fun <T> read(key: String, raw: String?, fallback: () -> T, decode: (String) -> T): T {
        if (raw.isNullOrBlank()) return fallback()
        return try { decode(raw) } catch (_: Exception) {
            failed[key] = raw
            fallback()
        }
    }

    fun write(key: String, value: String, edited: Boolean, put: (String, String) -> Unit) {
        val original = failed[key]
        if (original != null) {
            put("recovery_$key", original)
            if (!edited) return
            failed.remove(key)
        }
        put(key, value)
    }
}
