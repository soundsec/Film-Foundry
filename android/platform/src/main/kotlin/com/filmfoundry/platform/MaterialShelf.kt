package com.filmfoundry.platform

/** Lightweight projection of the existing scan metadata. No image files or duplicate archives. */
class MaterialShelf(records: List<SavedScan>) {
    val byId=records.associateBy { it.id }
    val masters=records.filter { it.hasSheet }
    private fun origin(item: SavedScan): String {
        val first=item.sheet?.steps?.firstOrNull()
        val id=first?.sourceId?.takeIf { it.isNotEmpty() } ?: item.donorScan?.source ?: item.id
        return if(first?.role=="film") "film:$id" else "sheet:$id"
    }
    private val groups=masters.groupBy(::origin)
    private val children=records.filter { it.donorScan==null && !it.sheet?.steps.isNullOrEmpty() }
        .groupBy { it.sheet!!.steps.last().sourceId }
    private val scans=records.filter { it.donorScan!=null }.groupBy { it.donorScan!!.source }

    fun family(item: SavedScan)=groups[origin(item)].orEmpty()
    fun prints(id: String,role: String?=null)=children[id].orEmpty().filter {
        role==null || it.sheet!!.steps.last().role==role
    }
    fun scans(id: String)=scans[id].orEmpty()
    fun siblings(item: SavedScan): List<SavedScan> {
        val source=item.sheet?.steps?.lastOrNull() ?: return emptyList()
        return prints(source.sourceId,source.role).filter { it.id!=item.id }
    }

    /** Pick a surviving original when possible. A filter can still surface just its descendants. */
    fun covers(visible: List<SavedScan>): List<SavedScan> = visible.groupBy(::origin).values.map { stack ->
        stack.minBy { it.sheet?.steps?.size ?: 0 }
    }
}
