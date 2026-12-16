package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.ComponentActivity
import com.filmfoundry.interchange.PresetShareCodec
import com.filmfoundry.interchange.RecipeShareCodec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.asExecutor

internal fun showRecipeCollection(activity: ComponentActivity, shell: MobileShell,
                                  entries: List<PresetShareCodec.Entry>, receivedCode: String? = null,
                                  apply: (List<PresetShareCodec.Entry>) -> Unit) {
    fun c(zh: String, en: String) = shell.copy(zh, en)
    val panel = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; setPadding(shell.dp(16), 0, shell.dp(16), 0) }
    val error = TextView(activity)
    val labels = mapOf("film" to c("材料", "Film"), "develop" to c("冲洗工艺", "Process"),
        "scanner" to c("扫描", "Scanner"), "capture" to c("曝光与片边", "Exposure and rebate"))
    val groups = entries.filterNot { it.kind == "solution" }.groupBy { it.kind }
    val pickers = groups.map { (kind, choices) ->
        val label = labels.getValue(kind)
        shell.note(panel, label, label)
        val picker = Spinner(activity)
        picker.adapter = ArrayAdapter(activity, android.R.layout.simple_spinner_dropdown_item,
            listOf(c("保持当前配置", "Keep current")) + choices.map { it.name })
        picker.setSelection(if (choices.size == 1) 1 else 0)
        panel.addView(picker)
        picker to choices
    }
    fun selection() = pickers.mapNotNull { (picker, choices) -> choices.getOrNull(picker.selectedItemPosition - 1) }
        .also { require(it.isNotEmpty()) { c("请选择至少一类配方。", "Select at least one preset.") } }
    fun share(code: () -> String) {
        runCatching { shell.shareRecipe(code()) }.onFailure { error.text = it.message }
    }
    for (bath in entries.filter { it.kind == "solution" }) {
        shell.action(panel, "分享药液 · ${bath.name}", "Share bath · ${bath.name}") {
            share { PresetShareCodec.encode(listOf(bath)) }
        }
    }
    if (groups.isNotEmpty()) shell.action(panel, "分享所选配方", "Share selected presets") {
        share { PresetShareCodec.encode(selection()) }
    }
    shell.action(panel, "分享完整合集", "Share complete collection") {
        share { receivedCode ?: PresetShareCodec.encode(entries) }
    }
    val companion = com.filmfoundry.interchange.SpecialStockPairs.companionFor(entries)
    val complete = companion?.let { bath ->
        android.widget.CheckBox(activity).also { box ->
            box.text=c("补用官方工艺 · ","Add factory process · ")+bath.name
            box.minHeight=shell.dp(48)
            panel.addView(box)
            shell.note(panel,"仅收到原厂材料。勾选会配上官方工艺，无法恢复发送者未提供的修改。",
                "Only the stock was included. The factory process cannot recover unshared edits.")
        }
    }
    panel.addView(error)
    val dialog = AlertDialog.Builder(activity).setTitle(c("选择 FFC2 配方", "Choose FFC2 presets"))
        .setView(ScrollView(activity).apply { addView(panel) }).setNegativeButton(c("关闭", "Close"), null)
        .setPositiveButton(c("应用所选", "Apply selected"), null).create()
    dialog.setOnShowListener {
        val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
        button.isEnabled = groups.isNotEmpty()
        button.setOnClickListener {
            runCatching {
                val items=selection()
                apply(if(complete?.isChecked==true && items.any { it.kind=="film" }) items+requireNotNull(companion) else items)
            }
                .onSuccess { dialog.dismiss() }.onFailure { error.text = it.message }
        }
    }
    shell.decorate(panel)
    dialog.show()
}

/** Only the immutable document crosses threads. The picker and clipboard belong to the activity. */
internal class RecipeSharing(
    private val activity: ComponentActivity,
    private val shell: MobileShell,
    private val saveFile: (String) -> Unit,
    private val status: (String) -> Unit,
) {
    private var running = false

    fun share(code: String, original: Boolean = false, pasted: Boolean = false) {
        if (running) return
        running = true
        Dispatchers.Default.asExecutor().execute {
            val result = runCatching {
                if (original) PresetShareCodec.checkForForwarding(code)
                else if (pasted) PresetShareCodec.readCollection(code)
                PresetShareCodec.socialShare(code)
            }
            activity.runOnUiThread {
                running = false
                if (activity.isFinishing || activity.isDestroyed ||
                    !activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.STARTED)) return@runOnUiThread
                result.mapCatching { part ->
                    val text = if (original) code.takeIf { it.length <= RecipeShareCodec.SOCIAL_LIMIT } else part.short
                    if (text == null || !part.fits) offerFile(part.full) else copy(text)
                }.onFailure { status(it.message.orEmpty()) }
            }
        }
    }

    private fun offerFile(full: String) {
        val message = shell.copy("超过 400 字符，请通过文件分享。", "Over 400 characters. Share as a file.")
        status(message)
        AlertDialog.Builder(activity).setMessage(message)
            .setNegativeButton(shell.copy("取消", "Cancel"), null)
            .setPositiveButton(shell.copy("保存文件…", "Save file…")) { _, _ ->
                runCatching { saveFile(full) }.onFailure { status(it.message.orEmpty()) }
            }.show()
    }

    private fun copy(code: String) {
        val clipboard = activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("Film Foundry", code))
        val message = shell.copy("已复制分享码", "Share code copied") + " · ${code.length}"
        status(message)
        android.widget.Toast.makeText(activity, message, android.widget.Toast.LENGTH_SHORT).show()
    }
}
