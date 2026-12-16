package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import com.filmfoundry.interchange.FreeEdgePlate

internal fun editFreeEdgePlate(activity: ComponentActivity, shell: MobileShell, initial: FreeEdgePlate,
                               save: (Map<String, Any>?) -> Unit) {
    fun c(zh: String, en: String) = shell.copy(zh, en)
    val clipboard = activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    var draft = initial
    val panel = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; setPadding(shell.dp(16), 0, shell.dp(16), 0) }
    val list = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL }
    val error = TextView(activity)
    val fields=com.filmfoundry.interchange.FrameExposure.fields
    shell.note(panel, "坐标按 1000 单位片宽和片边高填写。条码可另设重复周期。", "Use 1000 units for one factory pitch and rebate height. Barcode repeat is independent.")
    panel.addView(list)
    lateinit var render: () -> Unit
    fun update(side: String, index: Int?, component: Any?) {
        val row = (if (side == "top") draft.top else draft.bottom).map { it.record() as Any? }.toMutableList()
        if (index == null) row.add(component) else if (component == null) row.removeAt(index) else row[index] = component
        draft = FreeEdgePlate.read(draft.record() + (side to row))
        render()
    }
    fun componentEditor(side: String, index: Int?, row: List<Any>) {
        editConfigurationJson(activity, shell, c("组件：类型、X、Y、宽、高、选项、可选周期", "Component: kind, X, Y, width, height, option, optional repeat"), row) {
            require(it is List<*>) { "Expected a component array" }
            update(side, index, it)
        }
    }
    render = {
        error.text = ""
        list.removeAllViews()
        for ((side, components) in listOf("top" to draft.top, "bottom" to draft.bottom)) {
            shell.note(list, if (side == "top") "上边" else "下边", if (side == "top") "Top" else "Bottom")
            components.forEachIndexed { index, item ->
                val label = (if(item.kind=="field") item.option else item.kind)+" · ${item.x}, ${item.y} · ${item.width} × ${item.height}"
                shell.action(list, label, label) {
                    AlertDialog.Builder(activity).setTitle(label)
                        .setItems(arrayOf(c("编辑", "Edit"), c("移除", "Remove"))) { _, which ->
                            if (which == 0) componentEditor(side, index, item.record()) else update(side, index, null)
                        }.show()
                }
            }
            if (components.size < 40) shell.action(list, "添加组件…", "Add component…") {
                val options = listOf("text" to "", "number" to "plain", "direction" to "arrow", "barcode" to "code128c", "stencil" to "FFEM1:1x1:80")
                val extras=arrayOf(c("光圈","Aperture"),c("快门","Shutter"),c("焦距","Focal length"),"ISO",c("底片尺寸","Film size"))
                AlertDialog.Builder(activity).setTitle(c("添加组件", "Add component"))
                    .setItems(arrayOf(c("文字", "Text"), c("片号", "Number"), c("方向", "Direction"), c("条码", "Barcode"), c("点阵", "Stencil"))+extras) { _, which ->
                        val (kind, option) = options.getOrNull(which) ?: ("field" to fields[which-options.size])
                        val row = listOf(kind, 40, if(side=="top") 40 else 740, 300, 220, option)
                        componentEditor(side, null, if (kind == "barcode") row + 1000 else row)
                    }.show()
            }
        }
    }
    render()
    shell.action(panel, "选择字形", "Choose typeface") {
        val fonts = listOf("grid", "rounded", "sans","print_sans")
        AlertDialog.Builder(activity).setItems(arrayOf(c("方格体", "Square grid"), c("圆笔黑体", "Rounded sans"), c("细线印刷体", "Light sans"),c("印刷黑体","Print sans"))) { _, which ->
            draft = FreeEdgePlate.read(draft.record() + ("font" to fonts[which]))
            render()
        }.show()
    }
    shell.action(panel, "复制 FFPL2", "Copy FFPL2") {
        clipboard.setPrimaryClip(ClipData.newPlainText("Film Foundry FFPL2", draft.encode()))
        error.text = c("边字排版码已复制", "Plate code copied")
    }
    shell.action(panel, "导入 FFPL2…", "Import FFPL2…") {
        val field = EditText(activity).apply { setText(clipboard.primaryClip?.getItemAt(0)?.coerceToText(activity)?.toString().orEmpty()); minLines = 3 }
        val incoming = AlertDialog.Builder(activity).setTitle("FFPL2").setView(field)
            .setNegativeButton(c("取消", "Cancel"), null).setPositiveButton(c("导入", "Import"), null).create()
        incoming.setOnShowListener {
            incoming.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                runCatching { FreeEdgePlate.decode(field.text.toString()) }.onSuccess {
                    draft = it; render(); incoming.dismiss()
                }.onFailure { field.error = it.message }
            }
        }
        incoming.show()
    }
    panel.addView(error)
    shell.decorate(panel)
    val dialog = AlertDialog.Builder(activity).setTitle(c("自由边字排版", "Free edge plate"))
        .setView(ScrollView(activity).apply { addView(panel) }).setNegativeButton(c("取消", "Cancel"), null)
        .setNeutralButton(c("清除排版", "Clear plate")) { _, _ -> save(null) }
        .setPositiveButton(c("应用", "Apply"), null).create()
    dialog.setOnShowListener {
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            save(draft.record())
            dialog.dismiss()
        }
    }
    dialog.show()
}
