package com.filmfoundry.app.ui

import com.filmfoundry.interchange.ProcessSteps
import com.filmfoundry.interchange.RecipeJson
import com.filmfoundry.workflow.RecipeDrafts
import com.filmfoundry.workflow.frozenRecipe

/** Detached processing draft. Navigating baths does not apply a recipe or touch a material. */
class ProcessProgramDraft(source: Map<String,Any?>,resolvedProgram: String?=null) {
    private val source=frozenRecipe(source)
    private val originalRows=(ProcessSteps.read(this.source["process_steps"]) ?: this.source["program_key"]?.toString()
        ?.takeIf { it !in listOf("auto","custom") }?.let(ProcessSteps::template)
        ?: resolvedProgram?.let(ProcessSteps::template)).orEmpty()
    private val overrides = (this.source["bath_overrides"] as? List<*>)?.map { row ->
        (row as Map<*, *>).entries.associate { it.key.toString() to it.value }
    }.orEmpty()
    private val mergedRows = attachOverrides(originalRows)
    private val rows = (mergedRows ?: originalRows).map(::frozenRecipe).toMutableList()
    private fun attachOverrides(base: List<Map<String, Any?>>): List<Map<String, Any?>>? {
        val copy = base.toMutableList()
        for (override in overrides) {
            val index = (override["bath"] as Number).toInt() - 1
            val bath = copy.getOrNull(index) ?: return null
            if (bath["action"] != override["action"]) return null
            copy[index] = bath + (override - "bath")
        }
        return copy
    }
    val steps get()=rows.toList()
    var free=this.source["process_steps"]!=null || this.source["program_key"]=="custom";private set
    private val initialFree=free
    private val initialRows=rows.toList()
    var selected=if(rows.isEmpty()) -1 else 0;private set
    fun select(index: Int) { require(index in rows.indices);selected=index }
    /** Refresh a native program's presentation after a chemistry change; keep it native. */
    fun refreshResolved(program: String) {
        if(free) return
        val template=ProcessSteps.template(program)
        val resolved=(attachOverrides(template) ?: template).map(::frozenRecipe)
        rows.clear();rows.addAll(resolved);selected=selected.coerceIn(0,rows.lastIndex)
    }
    fun setFree(enabled: Boolean,template: String) {
        if(enabled && rows.isEmpty()) fill(template)
        free=enabled
    }
    fun fill(template: String) { rows.clear();rows.addAll(ProcessSteps.template(template).map(::frozenRecipe));selected=0 }
    fun add(action: String) {
        require(rows.size<32)
        rows+=ProcessSteps.read(listOf(mapOf("action" to action,"strength" to 1.0)))!!.single()
        selected=rows.lastIndex
    }
    fun replace(index: Int,step: Map<String,Any?>) {
        require(index in rows.indices);rows[index]=frozenRecipe(ProcessSteps.read(listOf(step))!!.single());selected=index
    }
    /** Opening/canceling or accepting an unchanged bath must keep the selected native program. */
    fun edit(index: Int,step: Map<String,Any?>): Boolean {
        require(index in rows.indices)
        val checked=frozenRecipe(ProcessSteps.read(listOf(step))!!.single())
        if(RecipeJson.equivalent(rows[index],checked)) return false
        rows[index]=checked;selected=index;free=true;return true
    }
    fun move(delta: Int) {
        val next=selected+delta;require(selected in rows.indices && next in rows.indices)
        val row=rows.removeAt(selected);rows.add(next,row);selected=next
    }
    fun remove() {
        require(selected in rows.indices);rows.removeAt(selected);selected=if(rows.isEmpty()) -1 else selected.coerceAtMost(rows.lastIndex)
    }
    /** Compare raw controls too: invalid or blank input must not disappear on Back.
     * Bath selection and unused native rows are presentation, not pending changes. */
    fun hasChanges(initialControls: Map<String,Any?>,currentControls: Map<String,Any?>): Boolean =
        free!=initialFree || (free && !RecipeJson.equivalent(initialRows,rows)) ||
            !RecipeJson.equivalent(initialControls,currentControls)
    fun build(edits: Map<String,Any?>): Map<String,Any?> {
        val values=source.toMutableMap()
        edits.forEach { (key,value)->if(value==null) values.remove(key) else values[key]=value }
        values["program_key"]=if(free) "custom" else source["program_key"]?.takeIf { it!="custom" } ?: "auto"
        if (free && (!initialFree || !RecipeJson.equivalent(initialRows, rows))) {
            require(mergedRows != null) { "Imported bath overrides do not match the source steps" }
            values.remove("bath_overrides")
            values["process_steps"] = rows.map(::frozenRecipe)
        } else if (!free) values.remove("process_steps")
        return RecipeDrafts.process(values)
    }
}
