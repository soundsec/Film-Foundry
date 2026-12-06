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

internal fun showRecipeCollection(activity: ComponentActivity, shell: MobileShell,
                                  entries: List<PresetShareCodec.Entry>, receivedCode: String? = null,
                                  shareSocial: (String) -> Unit,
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
    val clipboard = activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    fun copyItems(items: List<PresetShareCodec.Entry>) {
        clipboard.setPrimaryClip(ClipData.newPlainText("Film Foundry FFC2", PresetShareCodec.encode(items)))
    }
    for (bath in entries.filter { it.kind == "solution" }) {
        shell.action(panel, "复制药液 · ${bath.name}", "Copy bath · ${bath.name}") {
            copyItems(listOf(bath))
            error.text = c("已复制，可在冲洗台选中一浴后粘贴。", "Copied. Paste it into a bath in the process editor.")
        }
    }
    shell.action(panel, "复制完整合集", "Copy complete collection") { copyItems(entries) }
    shell.action(panel, "复制合集离线短码", "Copy offline collection code") {
        runCatching { shareSocial(receivedCode ?: PresetShareCodec.encode(entries)) }
            .onFailure { error.text = it.message }
    }
    panel.addView(error)
    val dialog = AlertDialog.Builder(activity).setTitle(c("选择 FFC2 配方", "Choose FFC2 presets"))
        .setView(ScrollView(activity).apply { addView(panel) }).setNegativeButton(c("关闭", "Close"), null)
        .setPositiveButton(c("应用所选", "Apply selected"), null).create()
    dialog.setOnShowListener {
        val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
        button.isEnabled = groups.isNotEmpty()
        button.setOnClickListener {
            val selected = pickers.mapNotNull { (picker, choices) -> choices.getOrNull(picker.selectedItemPosition - 1) }
            runCatching { require(selected.isNotEmpty()) { c("请选择至少一类配方。", "Select at least one preset.") }; apply(selected) }
                .onSuccess { dialog.dismiss() }.onFailure { error.text = it.message }
        }
    }
    shell.decorate(panel)
    dialog.show()
}

internal fun shareSocialRecipe(activity: ComponentActivity, shell: MobileShell, full: String,
                              saveFile: (PresetShareCodec.SocialShare) -> Unit, status: (String) -> Unit) {
    val parts = PresetShareCodec.socialShares(full)
    val names = mapOf("film" to shell.copy("胶卷", "Film"), "develop" to shell.copy("冲洗", "Process"),
        "scanner" to shell.copy("扫描", "Scan"), "all" to shell.copy("完整配方", "Full recipe"))
    fun send(part: PresetShareCodec.SocialShare) {
        if (part.fits) {
            val clipboard = activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(ClipData.newPlainText(names.getValue(part.stage), part.short))
            status(shell.copy("已复制", "Copied") + " · ${names.getValue(part.stage)} · ${part.short.length}")
        } else saveFile(part)
    }
    if (parts.first().stage == "all") return send(parts.single())
    val labels = parts.map {
        val action = if (it.fits) shell.copy("复制", "Copy") else shell.copy("保存此项文件", "Save stage file")
        "${names.getValue(it.stage)} · ${it.short.length} · $action"
    }
    AlertDialog.Builder(activity).setTitle(shell.copy("超过 400 字符，按工序分享", "Over 400 characters · Share a stage"))
        .setItems(labels.toTypedArray()) { _, index -> send(parts[index]) }
        .setNegativeButton(shell.copy("取消", "Cancel"), null).show()
}
