package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import com.filmfoundry.interchange.CoatingStack

/** Compose rows in stock order; each row retains the same fields as the desktop layer table. */
internal fun editCoatingStack(activity: ComponentActivity, shell: MobileShell, existing: Any?, monochrome: Boolean,
                              apply: (Map<String, Any?>?) -> Unit) {
    fun copy(zh: String, en: String) = shell.copy(zh, en)
    fun layer(id: String, kind: String) = buildMap<String, Any?> {
        put("id", id)
        put("kind", kind)
        put("density_rgb", listOf(0.0, 0.0, 0.0))
        if (kind == "emulsion") {
            put("record", if (monochrome) "G" else "B")
            put("speed_ev", 0.0)
            put("amount", 1.0)
            put("development_rate", 1.0)
            put("coupler_fraction", 1.0)
        }
    }
    var header = CoatingStack.read(existing).orEmpty() - "layers"
    if (header.isEmpty()) header = mapOf("model" to CoatingStack.MODEL)
    val rows: MutableList<Any?> = (CoatingStack.read(existing)?.get("layers") as? List<*>)?.let { mutableListOf<Any?>().apply { addAll(it) } }
        ?: (if (monochrome) listOf("G") else listOf("B", "G", "R")).map { channel ->
            layer("$channel-1", "emulsion") + ("record" to channel)
        }.toMutableList<Any?>()
    val panel = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; setPadding(shell.dp(16), 0, shell.dp(16), 0) }
    val list = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL }
    val error = TextView(activity)
    shell.note(panel, "按乳剂面至片基方向排布。手机使用材料的等效成像记录。", "Order rows from the emulsion side toward the support. Phone uses the stock’s effective imaging records.")
    panel.addView(list)
    lateinit var refresh: () -> Unit
    fun stack() = header + ("layers" to rows.toList())
    fun add(kind: String) {
        val used = rows.map { (it as? Map<*, *>)?.get("id") }.toSet()
        val id = generateSequence(1) { it + 1 }.map { "$kind-$it" }.first { it !in used }
        rows.add(layer(id, kind))
        refresh()
    }
    refresh = {
        list.removeAllViews()
        rows.forEachIndexed { index, value ->
            val row = value as Map<*, *>
            val kind = when (row["kind"]) {
                "emulsion" -> copy("乳剂", "Emulsion") + " ${row["record"]}"
                "filter" -> copy("夹层", "Filter")
                else -> copy("片基", "Support")
            }
            shell.action(list, "${row["id"]} · $kind", "${row["id"]} · $kind") {
                val actions = listOf(copy("编辑参数", "Edit fields"), copy("上移", "Move up"), copy("下移", "Move down"), copy("移除", "Remove"))
                AlertDialog.Builder(activity).setTitle(row["id"].toString()).setItems(actions.toTypedArray()) { _, option ->
                    when (option) {
                        0 -> editConfigurationJson(activity, shell, copy("涂层参数", "Coating fields"), row) { updated ->
                            val candidate = rows.toMutableList().apply { set(index, updated) }
                            CoatingStack.read(header + ("layers" to candidate))
                            rows[index] = updated
                            refresh()
                        }
                        1, 2 -> {
                            val next = index + if (option == 1) -1 else 1
                            if (next in rows.indices) rows.add(next, rows.removeAt(index))
                            refresh()
                        }
                        3 -> { rows.removeAt(index); refresh() }
                    }
                }.show()
            }
        }
    }
    refresh()
    shell.action(panel, "添加乳剂", "Add emulsion") { add("emulsion") }
    shell.action(panel, "添加滤光夹层", "Add filter") { add("filter") }
    shell.action(panel, "定位片基", "Place support") { add("support") }
    shell.action(panel, "编辑完整层表 JSON", "Edit full coating JSON") {
        editConfigurationJson(activity, shell, copy("完整层表", "Full coating stack"), stack()) { updated ->
            val checked = requireNotNull(CoatingStack.read(updated))
            header = checked - "layers"
            rows.clear()
            rows.addAll(checked.getValue("layers") as List<*>)
            refresh()
        }
    }
    panel.addView(error)
    val dialog = AlertDialog.Builder(activity).setTitle(copy("胶片层结构", "Film coating stack"))
        .setView(ScrollView(activity).apply { addView(panel) })
        .setNegativeButton(copy("取消", "Cancel"), null)
        .setNeutralButton(copy("移除层表", "Remove stack")) { _, _ -> apply(null) }
        .setPositiveButton(copy("应用", "Apply"), null).create()
    dialog.setOnShowListener {
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            runCatching { CoatingStack.read(stack()) }.onSuccess { apply(it); dialog.dismiss() }.onFailure { error.text = it.message }
        }
    }
    shell.decorate(panel)
    dialog.show()
}
