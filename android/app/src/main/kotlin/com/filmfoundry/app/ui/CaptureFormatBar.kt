package com.filmfoundry.app.ui

import android.content.Context
import android.util.TypedValue
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import com.filmfoundry.platform.CameraOutputCatalog
import com.filmfoundry.platform.NativeCameraCatalog
import com.filmfoundry.workflow.StillResolutionPlan

internal fun NativeCameraCatalog.Lens.outputs(format: String): List<Pair<Int,Int>> =
    if(format !in captureFormats(this,false)) emptyList()
    else runCatching { sizes(CameraOutputCatalog.streamFormat(format)) }.getOrDefault(emptyList())

internal fun NativeCameraCatalog.Lens.compatibleFormats(size: Pair<Int,Int>?) =
    captureFormats(this,false).filter { format ->
        val advertised=outputs(format)
        if(size==null) advertised.isNotEmpty() else StillResolutionPlan.match(size,advertised)!=null
    }

internal fun shortFormat(id: String)=when(id) {
    "jpeg" -> "JPEG"
    "ultra_hdr" -> "HDR"
    "raw" -> "DNG"
    else -> "—"
}

/** The same three choices are shown before capture and inside the existing camera menu. */
internal class CaptureFormatBar(context: Context,shell: MobileShell?=null,select: (String)->Unit): LinearLayout(context) {
    private val items=listOf("jpeg","ultra_hdr","raw").associateWith { id ->
        Button(context).apply {
            if(shell==null) { tag="camera_action";finderButton() }
            else { tag="editor_tab";shell.styleButton(this) }
            text=shortFormat(id)
            contentDescription=captureFormatLabel(id)
            tooltipText=contentDescription
            gravity=Gravity.CENTER
            val inset=(7*resources.displayMetrics.density).toInt()
            setPadding(inset,0,inset,0);minimumWidth=0;minWidth=0
            setSingleLine(false);maxLines=1
            setAutoSizeTextTypeUniformWithConfiguration(10,14,1,TypedValue.COMPLEX_UNIT_SP)
            setOnClickListener { if(!isSelected) select(id) }
            this@CaptureFormatBar.addView(this,LayoutParams(0,(48*resources.displayMetrics.density).toInt(),1f).apply {
                if(shell!=null && id!="raw") marginEnd=shell.dp(5)
            })
        }
    }
    fun bind(available: List<String>,active: String?) {
        for((id,button) in items) {
            button.isSelected=active==id
            button.isEnabled=id in available || id==active
        }
    }
}
