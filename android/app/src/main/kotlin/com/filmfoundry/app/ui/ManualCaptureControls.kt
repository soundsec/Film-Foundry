package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.text.InputType
import android.view.Gravity
import android.widget.*
import com.filmfoundry.platform.CameraXCameraAdapter
import com.filmfoundry.platform.NativeCaptureSettings

internal fun FinderPanel.wbLabel(mode: Int)=when(mode) {
    2 -> copy("白炽","Incandescent")
    3 -> copy("荧光","Fluorescent")
    4 -> copy("暖荧光","Warm fluorescent")
    5 -> copy("日光","Daylight")
    6 -> copy("阴天","Cloudy")
    7 -> copy("暮光","Twilight")
    8 -> copy("阴影","Shade")
    else -> "AWB"
}

internal fun FinderPanel.wbReading(s: NativeCaptureSettings)=when {
    s.colorTemperatureK!=null -> "${s.colorTemperatureK}K"
    s.lockAwb -> "AWB·L"
    else -> wbLabel(s.whiteBalance)
}

/** Film finder controls. No changes to the preview bounds. */
internal class ManualCaptureControls(
    private val shell: FinderPanel, private val active: ()->CameraXCameraAdapter?,
    private val apply: (NativeCaptureSettings,Boolean)->Unit
) {
    private val context=shell.root.context
    private fun text(zh: String,en: String)=shell.copy(zh,en)
    private fun dialog()=AlertDialog.Builder(context).also { shell.closeQuickControls() }
    private fun unavailable()=Toast.makeText(context,text("本镜头不支持","Unavailable on this lens"),Toast.LENGTH_SHORT).show()

    fun iso() {
        val camera=active() ?: return
        val limits=camera.controlLimits
        if(!limits.manualExposure) return unavailable()
        shell.closeQuickControls()
        showExposureModes(shell,limits,camera.nativeRequests(),null,camera.meteredIso,camera.meteredShutterNs) { _,next ->
            if(active()===camera) apply(next,true)
        }
    }

    fun wb() {
        val camera=active() ?: return
        val limits=camera.controlLimits
        if(!limits.adjustableWb) return unavailable()
        val s=camera.nativeRequests()
        val auto=s.copy(whiteBalance=1,colorTemperatureK=null,lockAwb=false)
        val choices=limits.whiteBalances.filter { it!=1 }.map { shell.wbLabel(it) to auto.copy(whiteBalance=it) }.toMutableList()
        if(limits.lockAwb && s.whiteBalance==1 && s.colorTemperatureK==null)
            choices.add(text("锁定自动白平衡","Lock auto white balance") to auto.copy(lockAwb=true))
        val labels=choices.map { it.first }.toMutableList()
        val range=limits.kelvin
        if(range!=null) labels+=text("色温","Temperature")+" · K"
        val current=if(s.colorTemperatureK!=null) labels.lastIndex else choices.indexOfFirst { it.second==s }
        dialog().setTitle(text("白平衡","White balance"))
            .setNeutralButton("AWB") { _,_ -> if(active()===camera) apply(auto,false) }
            .setSingleChoiceItems(labels.toTypedArray(),current) { d,index ->
                d.dismiss()
                if(active()!==camera) return@setSingleChoiceItems
                if(index<choices.size) apply(choices[index].second,false)
                else if(range!=null) {
                    val value=EditText(context).apply {
                        inputType=InputType.TYPE_CLASS_NUMBER
                        setText((s.colorTemperatureK ?: 5500).coerceIn(range).toString())
                    }
                    val popup=dialog().setTitle("${range.first}–${range.last} K").setView(value)
                        .setNegativeButton(text("取消","Cancel"),null).setPositiveButton(text("应用","Apply"),null).show()
                    popup.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                        val k=value.text.toString().toIntOrNull()
                        if(k==null || k !in range) value.error="${range.first}–${range.last} K"
                        else {
                            popup.dismiss()
                            if(active()===camera) apply(auto.copy(colorTemperatureK=k),false)
                        }
                    }
                }
            }.show()
    }

    fun focus(source: android.view.View,reset: ()->Unit) {
        val camera=active() ?: return
        val limit=camera.controlLimits.focusMax ?: return unavailable()
        (shell as? MobileShell)?.closeCaptureMenu()
        val s=camera.nativeRequests()
        val label=TextView(context).apply { gravity=Gravity.CENTER }
        val slider=FocusRingBar(context).apply {
            max=200
            progress=(((s.focusDiopters ?: camera.currentFocus ?: 0f)/limit)*max).toInt().coerceIn(0,max)
        }
        fun showPosition() {
            val percent=slider.progress*100f/slider.max
            label.text=String.format(java.util.Locale.ROOT,"%.1f%%",percent)
            slider.contentDescription=text("手动对焦，上近下远","Manual focus, up for near, down for far")+" · "+label.text
        }
        // The ring follows every touch event. The camera sees at most one in-flight
        // transition plus the newest position. No queue of intermediate lens moves.
        var startDistance=s.focusDiopters
        var dragging=false
        var busy=false
        var dirty=false
        var posted=false
        fun distance()=limit*(slider.progress.toFloat()/slider.max)
        fun commit(cancelled: Boolean=false) {
            dragging=false;dirty=false
            if(active()===camera) apply(camera.nativeRequests().copy(focusDiopters=if(cancelled) startDistance else distance()),false)
        }
        val pump=object: Runnable {
            fun schedule() {
                if(posted || busy || !dirty || !dragging) return
                posted=true;slider.postOnAnimation(this)
            }
            override fun run() {
                posted=false
                if(!dragging || !dirty || busy || !slider.isAttachedToWindow || active()!==camera) return
                busy=true;dirty=false
                camera.previewFocus(distance()) {
                    busy=false
                    schedule()
                }
            }
        }
        slider.setOnSeekBarChangeListener(object: SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(bar: SeekBar,p: Int,user: Boolean) {
                showPosition()
                if(dragging) { dirty=true;pump.schedule() }
                else if(user) commit() // keyboard or accessibility
            }
            override fun onStartTrackingTouch(bar: SeekBar) { dragging=true }
            override fun onStopTrackingTouch(bar: SeekBar) { commit() }
        })
        slider.changing={ startDistance=camera.nativeRequests().focusDiopters;dragging=true }
        slider.finish=::commit
        showPosition()
        shell.quickControls.focusStrip(source,slider,label,reset)
    }
}
