package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.SharedPreferences
import android.text.InputType
import android.view.View
import android.widget.*
import com.filmfoundry.platform.NativeCaptureSettings
import com.filmfoundry.platform.NativeControlLimits
import java.math.BigDecimal

internal fun SharedPreferences.exposureDefault(base: NativeCaptureSettings,limits: NativeControlLimits): NativeCaptureSettings {
    val auto=base.automatic()
    val ns=parseShutter(getString("film_shutter_ms",null)) ?: return auto
    if(!limits.manualExposure || limits.exposureNs?.contains(ns)!=true) return auto
    val iso=getInt("film_iso",0)
    return when(getString("film_iso_mode","auto")) {
        "shutter" -> base.priority(ns)
        "manual" -> if(limits.supportsExposure(iso,ns)) base.copy(iso=iso,exposureNs=ns,priorityNs=null,lockAe=false,flash="off") else auto
        else -> auto
    }
}

private fun parseShutter(value: String?)=value?.trim()?.replace(',','.')?.toBigDecimalOrNull()
    ?.let { runCatching { it.movePointRight(6).longValueExact() }.getOrNull() }
private fun ms(ns: Long)=BigDecimal.valueOf(ns,6).stripTrailingZeros().toPlainString()

internal fun SharedPreferences.saveDefault(pro: Boolean,requested: NativeCaptureSettings,manualSupported: Boolean) {
    val edit=edit().putBoolean("pro_controls",pro)
    if(pro && manualSupported) {
        edit.putString("film_iso_mode",when { requested.priorityNs!=null -> "shutter";requested.iso!=null -> "manual";else -> "auto" })
        requested.iso?.let { edit.putInt("film_iso",it) }
        requested.shutterNs?.let { edit.putString("film_shutter_ms",ms(it)) }
    }
    edit.apply()
}

/** A null defaultMode edits the running session only. */
internal fun showExposureModes(shell: FinderPanel,limits: NativeControlLimits,base: NativeCaptureSettings,
                               defaultMode: Boolean?,seedIso: Int?,seedNs: Long?,
                               save: (Boolean,NativeCaptureSettings)->Unit) {
    val context=shell.root.context
    fun label(zh: String,en: String)=shell.copy(zh,en)
    val panel=LinearLayout(context).apply {
        orientation=LinearLayout.VERTICAL
        setPadding(shell.dp(18),shell.dp(8),shell.dp(18),shell.dp(12))
    }
    fun segment(parent: LinearLayout,items: List<String>,selected: Int,change: (Int)->Unit) {
        val row=LinearLayout(context)
        items.forEachIndexed { i,name ->
            val option=Button(context).apply {
                tag="camera_action";shell.styleButton(this)
                text=name;isSelected=i==selected
                setOnClickListener {
                    for(j in 0 until row.childCount) row.getChildAt(j).isSelected=i==j
                    change(i)
                }
            }
            row.addView(option,LinearLayout.LayoutParams(0,shell.dp(48),1f).apply { if(i>0) marginStart=shell.dp(5) })
        }
        parent.addView(row)
    }
    var pro=defaultMode ?: true
    var mode=when { base.iso!=null -> 2;base.priorityNs!=null -> 1;else -> 0 }
    val options=LinearLayout(context).apply { orientation=LinearLayout.VERTICAL }
    val fields=LinearLayout(context).apply { orientation=LinearLayout.VERTICAL }
    fun field(name: String,value: String,decimal: Boolean=false): EditText {
        fields.addView(TextView(context).apply { text=name;setPadding(0,shell.dp(10),0,0) })
        return EditText(context).apply {
            inputType=InputType.TYPE_CLASS_NUMBER or (if(decimal) InputType.TYPE_NUMBER_FLAG_DECIMAL else 0)
            setSingleLine(true);setText(value);setSelectAllOnFocus(true)
            fields.addView(this)
        }
    }
    val isoRange=limits.iso ?: 100..100
    val timeRange=limits.exposureNs ?: 8_000_000L..8_000_000L
    val sensitivity=field("ISO · ${isoRange.first}–${isoRange.last}",(base.iso ?: seedIso ?: 100).coerceIn(isoRange).toString())
    val shutter=field(label("快门时间（毫秒）","Shutter time (milliseconds)"),
        ms((base.shutterNs ?: seedNs ?: 8_000_000L).coerceIn(timeRange)),true)
    fun update() {
        options.visibility=if(pro) View.VISIBLE else View.GONE
        fields.visibility=if(mode==0) View.GONE else View.VISIBLE
        for(i in 0..1) fields.getChildAt(i).visibility=if(mode==2) View.VISIBLE else View.GONE
    }
    if(defaultMode!=null) segment(panel,listOf(label("简易","Simple"),label("专业","Pro")),if(pro) 1 else 0) { pro=it==1;update() }
    panel.addView(options,LinearLayout.LayoutParams(-1,-2).apply { topMargin=shell.dp(10) })
    if(limits.manualExposure) {
        segment(options,listOf("Auto",label("S  快门优先","S  Shutter"),label("M  手动","M  Manual")),mode) { mode=it;update() }
        options.addView(fields)
    } else options.addView(TextView(context).apply { text=label("当前镜头仅支持自动曝光。","Only auto exposure is available on this lens.") })
    update()
    val popup=AlertDialog.Builder(context)
        .setTitle(if(defaultMode!=null) label("默认拍摄模式","Default shooting mode") else label("曝光模式","Exposure mode"))
        .setView(ScrollView(context).apply { addView(panel) })
        .setNegativeButton(label("取消","Cancel"),null)
        .setPositiveButton(if(defaultMode!=null) label("保存","Save") else label("应用","Apply"),null).show()
    popup.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        val next=if(!pro || mode==0 || !limits.manualExposure) base.automatic() else {
            val ns=parseShutter(shutter.text.toString())
            if(ns==null || ns !in timeRange) {
                shutter.error="${ms(timeRange.first)}–${ms(timeRange.last)} ms"
                return@setOnClickListener
            }
            if(mode==1) base.priority(ns) else {
                val iso=sensitivity.text.toString().toIntOrNull()
                if(iso==null || iso !in isoRange) {
                    sensitivity.error="ISO ${isoRange.first}–${isoRange.last}"
                    return@setOnClickListener
                }
                base.copy(iso=iso,exposureNs=ns,priorityNs=null,lockAe=false,flash="off")
            }
        }
        popup.dismiss();save(pro,next)
    }
}
