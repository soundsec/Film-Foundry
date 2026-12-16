package com.filmfoundry.app.ui

import android.content.Context
import com.filmfoundry.workflow.ExperimentalMaterialShot.Choice
import com.filmfoundry.workflow.SheetPack
import com.filmfoundry.workflow.SheetAspect
import org.json.JSONObject

/** One loaded pack per family. Keep the acquisition plan across activity and process restarts. */
internal data class SheetBox(val pack: SheetPack,val setup: SheetCameraSetup,val id: String) {
    private fun save(context: Context,stock: Choice) {
        val entry=JSONObject().put("id",id).put("stock",pack.choiceId)
            .put("capacity",pack.capacity).put("remaining",pack.remaining)
            .put("lens",setup.lensKey).put("format",setup.format).put("auto",setup.automatic)
            .put("width",setup.size.first).put("height",setup.size.second)
            .put(SheetAspect.KEY,setup.aspect.id)
        prefs(context).edit().putString(stock.familyId,entry.toString()).apply()
    }

    fun expose(context: Context,stock: Choice,current: SheetCameraSetup): SheetBox = synchronized(Companion) {
        check(active(context,stock)==this) { "The loaded pack has changed" }
        copy(pack=pack.expose(stock),setup=current).also { it.save(context,stock) }
    }

    /** An old dialog must never discard a replacement pack or a newly exposed sheet. */
    fun discard(context: Context, stock: Choice): Boolean = synchronized(Companion) {
        if (stock.id != pack.choiceId || active(context,stock) != this) return@synchronized false
        prefs(context).edit().remove(stock.familyId).apply()
        true
    }

    companion object {
        private fun prefs(context: Context)=context.getSharedPreferences("sheet_boxes_v1",Context.MODE_PRIVATE)

        @Synchronized fun active(context: Context,stock: Choice): SheetBox? {
            if(!stock.usesPack) return null
            val raw=prefs(context).getString(stock.familyId,null) ?: return null
            val entry=JSONObject(raw)
            if(entry.getInt("remaining")==0) return null
            val pack=SheetPack(entry.getString("stock"),entry.getInt("capacity"),entry.getInt("remaining"))
            val setup=SheetCameraSetup(entry.getString("lens"),entry.getString("format"),
                entry.getInt("width") to entry.getInt("height"),entry.getBoolean("auto"),
                SheetAspect.stored(entry.optString(SheetAspect.KEY)))
            return SheetBox(pack,setup,entry.getString("id"))
        }

        @Synchronized fun prepare(context: Context,stock: Choice,setup: SheetCameraSetup,
                                  expected: SheetBox?,capacity: Int?): SheetBox? {
            if (!stock.usesPack || active(context,stock) != expected) return null
            val next = when {
                expected == null -> SheetBox(SheetPack(stock.id,capacity ?: return null),setup,java.util.UUID.randomUUID().toString())
                expected.pack.choiceId != stock.id -> return null
                else -> expected.copy(setup=setup)
            }
            if (next != expected) next.save(context,stock)
            return next
        }
    }
}
