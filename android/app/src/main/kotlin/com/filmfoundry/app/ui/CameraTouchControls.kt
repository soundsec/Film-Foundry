package com.filmfoundry.app.ui

import android.annotation.SuppressLint
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.widget.LinearLayout
import android.widget.Button
import android.widget.FrameLayout
import androidx.camera.view.PreviewView
import com.filmfoundry.platform.CameraXCameraAdapter

/** Camera controls only: CameraX owns zoom, AF and AE; no synthetic exposure gain. */
@SuppressLint("ClickableViewAccessibility")
class CameraTouchControls(private val preview: PreviewView,private val shell: FinderPanel,
    private val allowed: ()->Boolean,private val message: (String)->Unit,private val selectLens: (View)->Unit={},
    private val selectFlash: (View)->Unit, private val flashAvailable: ()->Boolean,
    private val formatOptions: ()->List<String>, private val selectFormat: (String)->Unit): FrameLayout(preview.context) {
    private val sheet=shell.captureHud==null
    private var camera: CameraXCameraAdapter?=null
    internal var applyManual: ((com.filmfoundry.platform.NativeCaptureSettings,Boolean)->Unit)?=null
    internal val manual by lazy { ManualCaptureControls(shell,{ camera?.takeIf { allowed() && applyManual!=null } }) { next,exposure ->
        applyManual?.invoke(next,exposure)
    } }
    private var ratio=1f
    private var focusSerial=0
    private var scaleSequence=false
    private var zoomPosted=false
    private var zoomSerial=0
    private var zoomRequest=0
    private var zoomConfirmLabel=false
    private val ink=Paint(Paint.ANTI_ALIAS_FLAG).apply { style=Paint.Style.STROKE;strokeWidth=shell.dp(2).toFloat();color=Color.WHITE }
    private var pointX=0f;private var pointY=0f;private var showPoint=false
    private val marker=object: View(context) {
        override fun onDraw(canvas: Canvas) {
            if(showPoint) { val r=shell.dp(24).toFloat();canvas.drawRoundRect(pointX-r,pointY-r,pointX+r,pointY+r,8f,8f,ink) }
        }
    }
    private val zoom=Button(context).apply {
        id=com.filmfoundry.mobile.R.id.finder_zoom
        tag="camera_action";text="1.0×";contentDescription=shell.copy("缩放倍率；按住左右滑动，双击恢复1倍；取景内可双指缩放","Zoom ratio; press and slide horizontally, double tap to reset to 1x; or pinch in the viewfinder")
        setOnClickListener {
            val state=camera?.nativeZoom()
            if(allowed() && state!=null) {
                val steps=kotlin.math.ceil((state.maximum-state.minimum)*10).toInt().coerceAtLeast(1)
                shell.quickControls.dial("zoom",this,shell.copy("原生缩放","Native zoom"),shell.copy("左右滑动调整倍率。","Slide horizontally to zoom."),0,steps,
                    kotlin.math.round((ratio-state.minimum)*10).toInt(),
                    { String.format(java.util.Locale.ROOT,"%.1f×",(state.minimum+it/10f).coerceAtMost(state.maximum)) },
                    { if(allowed()) requestZoom((state.minimum+it/10f).coerceAtMost(state.maximum)) },
                    { shell.copy("相机倍率 ","Camera zoom ")+String.format(java.util.Locale.ROOT,"%.1f×",camera?.nativeZoom()?.ratio ?: ratio) })
            }
        }
    }
    private val lens=Button(context).apply { tag="camera_action";text=shell.copy("镜头","Lenses");contentDescription=shell.copy("快捷选择原生镜头","Quick native lens selection");setOnClickListener { if(allowed()) selectLens(this) } }
    private val flash=Button(context).apply { tag="camera_action";text=shell.copy("闪光 --","Flash --");setOnClickListener { if(allowed()) selectFlash(this) } }
    private val preferences=context.getSharedPreferences("capture_conditions",0)
    private fun frame(): String {
        val fallback=if(sheet) "golden" else "line"
        return preferences.getString("viewfinder_style",fallback).takeIf { it in OpticalFinderGeometry.styles } ?: fallback
    }
    private val help=Button(context).apply {
        tag="camera_action";text="?"
        contentDescription=shell.copy("取景与拍摄说明","Viewfinder help")
        setOnClickListener { shell.closeQuickControls();shell.finderHelp() }
    }
    private val info=android.widget.TextView(context).apply {
        setTextColor(0xFFDFE2DB.toInt());gravity=if(sheet) android.view.Gravity.START or android.view.Gravity.CENTER_VERTICAL else android.view.Gravity.CENTER
        setLines(2);includeFontPadding=false;ellipsize=android.text.TextUtils.TruncateAt.END
        setAutoSizeTextTypeUniformWithConfiguration(9,13,1,android.util.TypedValue.COMPLEX_UNIT_SP)
    }
    private var stockLabel=""
    private var aspectLabel=""
    fun stock(name: String,aspect: String) {
        stockLabel=name
        aspectLabel=aspect
        updateInfo()
    }
    private fun updateInfo() {
        val adapter=camera
        val size=adapter?.stillGeometry()?.let { "${it[0]}×${it[1]}" }
        val format=adapter?.nativeRequests()?.let {
            shortFormat(it.format)+(if(it.focusDiopters!=null) " · MF" else "")
        }
        val details=listOfNotNull(size,format,aspectLabel.takeIf { it.isNotBlank() }).joinToString(" · ")
        info.text=if(sheet) "$stockLabel\n$details" else listOfNotNull(size,format).joinToString("\n")
        info.tooltipText=info.text
    }
    private val formats=CaptureFormatBar(context) { next ->
        if(camera!=null && allowed() && next in formatOptions()) selectFormat(next)
    }
    internal var meterChanged: ()->Unit={}
    private val meterModes=listOf("global","center","spot")
    private val meterLabels=listOf(shell.copy("全局","Global"),shell.copy("中心","Center"),shell.copy("点测","Spot"))
    private var selectedMeter=preferences.getString("meter_pattern","spot").takeIf { it in meterModes } ?: "spot"
    private val effectiveMeter get()=if(camera?.controlLimits?.aeRegion==true) selectedMeter else "global"
    internal val meterName get()=meterLabels[meterModes.indexOf(effectiveMeter)]
    private var spotX=.5f
    private var spotY=.5f
    private val meterRow=LinearLayout(context).apply {
        if(!sheet) meterLabels.forEachIndexed { i,name ->
            addView(Button(context).apply {
                tag="camera_action";shell.styleButton(this);text=name
                contentDescription=shell.copy("测光","Metering")+" · "+name
                setOnClickListener { chooseMeter(i) }
            },LinearLayout.LayoutParams(0,shell.dp(48),1f))
        }
    }
    private fun updateMeterRow() {
        if(sheet) return
        val enabled=camera?.controlLimits?.aeRegion==true && camera?.nativeRequests()?.let { it.iso==null && !it.lockAe }==true
        for(i in 0 until meterRow.childCount) meterRow.getChildAt(i).apply {
            isSelected=meterModes[i]==effectiveMeter
            isEnabled=enabled
        }
    }
    internal fun meterMenu() {
        if(!allowed() || camera?.controlLimits?.aeRegion!=true) return
        shell.closeQuickControls()
        android.app.AlertDialog.Builder(context).setTitle(shell.copy("测光","Metering"))
            .setSingleChoiceItems(meterLabels.toTypedArray(),meterModes.indexOf(effectiveMeter)) { d,i ->
                d.dismiss();chooseMeter(i)
            }.show()
    }
    private fun chooseMeter(index: Int) {
        if(!allowed() || camera?.controlLimits?.aeRegion!=true) return
        selectedMeter=meterModes[index]
        preferences.edit().putString("meter_pattern",selectedMeter).apply()
        spotX=.5f;spotY=.5f
        updateMeterRow();meterChanged();requestMeter(false)
    }
    private val restoreMeter=Runnable { if(camera!=null && !sheet) requestMeter(false) }
    private fun requestMeter(tap: Boolean) {
        val adapter=camera ?: return
        removeCallbacks(restoreMeter)
        if(preview.outputTransform==null || preview.width<=0 || preview.height<=0) return
        val factory=preview.meteringPointFactory
        val focus=if(tap) factory.createPoint(pointX,pointY) else null
        val exposure=when {
            sheet -> focus
            effectiveMeter=="center" -> factory.createPoint(preview.width*.5f,preview.height*.5f,.4f)
            effectiveMeter=="spot" -> factory.createPoint(preview.width*spotX,preview.height*spotY,.10f)
            else -> null
        }
        val serial=++focusSerial
        showPoint=tap;ink.color=Color.WHITE;marker.invalidate()
        adapter.meterAt(focus,exposure) { focused,error ->
            if(serial!=focusSerial || camera!==adapter) return@meterAt
            if(error!=null) message(shell.copy("当前测光区域不可用","Metering region unavailable"))
            if(tap) {
                ink.color=if(error==null) Color.rgb(224,192,128) else Color.LTGRAY;marker.invalidate()
                if(error==null && focused) message(shell.copy("已对焦","Focused"))
                marker.postDelayed({ if(serial==focusSerial) { showPoint=false;marker.invalidate() } },1200)
            }
        }
        // CameraX clears all regions together after a tap. Keep the requested AE area
        // while returning to continuous AF, without analysing or saving preview pixels.
        if(tap && !sheet && exposure!=null && adapter.controlLimits.afRegion && adapter.nativeRequests().focusDiopters==null)
            postDelayed(restoreMeter,4100)
    }
    private fun menu(): LinearLayout=LinearLayout(context).apply {
        orientation=LinearLayout.VERTICAL
        if(!sheet) addView(formats)
        if(!sheet) addView(meterRow)
        val guides=LinearLayout(context)
        val names=listOf(shell.copy("简洁","Simple"),shell.copy("中心","Center"),shell.copy("黄金","Golden"),shell.copy("三分","Thirds"))
        OpticalFinderGeometry.styles.forEachIndexed { i,style ->
            guides.addView(Button(context).apply {
                tag="camera_action";shell.styleButton(this);text=names[i]
                contentDescription=shell.copy("框线","Guides")+" · "+if(style=="golden") shell.copy("黄金分割","Golden ratio") else names[i]
                isSelected=style==frame()
                setOnClickListener {
                    preferences.edit().putString("viewfinder_style",style).apply()
                    for(j in 0 until guides.childCount) guides.getChildAt(j).isSelected=j==i
                    shell.applyFrame(style)
                }
            },LinearLayout.LayoutParams(0,shell.dp(48),1f))
        }
        addView(guides)
        if(!sheet) {
            help.text=shell.copy("取景帮助","Finder help")
            addView(help,LinearLayout.LayoutParams(-1,shell.dp(48)))
        }
    }
    private val exposure=if(!sheet) null else Button(context).apply {
        tag="camera_action";text="EV —"
        contentDescription=shell.copy("曝光补偿，按住左右滑动，双击归零","EV compensation. Hold and slide horizontally. Double tap to reset.")
        setOnClickListener {
            val adapter=camera ?: return@setOnClickListener
            val state=adapter.nativeExposure()
            if(!allowed() || !state.supported) return@setOnClickListener
            fun value(index: Int)=String.format(java.util.Locale.ROOT,"%+.2f EV",index*state.stepEv)
            shell.quickControls.dial("ev",this,shell.copy("曝光补偿","Exposure compensation"),"",
                state.lower,state.upper,state.index,::value,
                { if(camera===adapter && allowed()) shell.requestCompensation(it) },
                { value(adapter.nativeExposure().index) })
        }
    }
    private fun updateExposure() {
        val exposure=exposure ?: return
        val ev=camera?.nativeExposure()
        val enabled=ev?.supported==true
        val label=if(ev!=null && enabled) String.format(java.util.Locale.ROOT,"%+.2f EV",ev.index*ev.stepEv) else "EV —"
        if(exposure.text!=label) exposure.text=label
        exposure.isEnabled=enabled
    }
    private val scale=ScaleGestureDetector(context,object: ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScaleBegin(detector: ScaleGestureDetector): Boolean { scaleSequence=true;return allowed() && camera != null }
        override fun onScale(detector: ScaleGestureDetector): Boolean { if(allowed()) requestZoom(ratio*detector.scaleFactor);return true }
    })
    private val taps=GestureDetector(context,object: GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent)=true
        override fun onSingleTapUp(e: MotionEvent): Boolean {
            if(scaleSequence || !allowed()) return false
            val adapter=camera ?: return false
            // The preview's factory owns letterboxing, rotation, crop and zoom mapping.
            if(preview.outputTransform == null) return false
            pointX=e.x;pointY=e.y
            if(!sheet && effectiveMeter=="spot") {
                spotX=(e.x/preview.width).coerceIn(0f,1f)
                spotY=(e.y/preview.height).coerceIn(0f,1f)
            }
            requestMeter(true)
            return true
        }
    })
    init {
        if(!sheet) (context as? androidx.lifecycle.LifecycleOwner)?.let { owner ->
            preview.previewStreamState.observe(owner) { state ->
                if(state==PreviewView.StreamState.STREAMING && camera!=null) post(restoreMeter)
            }
        }
        addView(marker,LayoutParams(-1,-1))
        val rail=LinearLayout(context).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        fun fixed(dp: Int)=LinearLayout.LayoutParams(shell.dp(dp),shell.dp(48))
        fun stretch(weight: Float=1f)=LinearLayout.LayoutParams(0,shell.dp(48),weight)
        for(button in listOfNotNull(zoom,lens,flash,help,exposure)) {
            shell.styleButton(button)
            button.setSingleLine(false);button.maxLines=1
            button.ellipsize=android.text.TextUtils.TruncateAt.END
        }
        rail.addView(info,stretch(1.1f))
        val header=if(sheet) LinearLayout(context).apply {
            addView(FrameLayout(context).apply {
                lens.maxWidth=shell.dp(164)
                lens.setPadding(shell.dp(12),0,shell.dp(12),0)
                addView(lens,FrameLayout.LayoutParams(-2,-1,android.view.Gravity.CENTER))
            },stretch())
            addView(flash,fixed(76))
            addView(help,fixed(48))
        } else null
        if(exposure!=null) {
            rail.addView(exposure,fixed(86))
            shell.quickControls.bindPress(exposure) { if(allowed()) shell.requestCompensation(0) }
        } else rail.addView(lens,stretch())
        rail.addView(zoom,fixed(64))
        if(!sheet) rail.addView(flash,fixed(72))
        shell.mountFinderBars(header,rail,menu(),::updateExposure)
        shell.quickControls.bindPress(zoom) {
            val range=camera?.nativeZoom()
            if(allowed() && range!=null) requestZoom(1f.coerceIn(range.minimum,range.maximum),true)
        }
        preview.setOnTouchListener { _,event ->
            if(event.actionMasked == MotionEvent.ACTION_DOWN) scaleSequence=false
            if(event.pointerCount>1) scaleSequence=true
            scale.onTouchEvent(event);taps.onTouchEvent(event);true
        }
    }
    fun bind(adapter: CameraXCameraAdapter?) {
        removeCallbacks(restoreMeter)
        if(camera !== adapter) {
            spotX=.5f;spotY=.5f
            shell.closeQuickControls();zoomSerial++;zoomPosted=false;focusSerial++;showPoint=false;marker.invalidate()
        }
        camera=adapter
        updateMeterRow()
        if(!sheet && adapter!=null && preview.previewStreamState.value==PreviewView.StreamState.STREAMING) post(restoreMeter)
        ratio=adapter?.nativeZoom()?.ratio ?: 1f;updateLabel();zoom.isEnabled=adapter?.nativeZoom()?.let { it.maximum>it.minimum } == true
        updateExposure()
        shell.applyFrame(frame())
        val settings=adapter?.nativeRequests()
        updateInfo()
        val side=if(!sheet) "" else when(adapter?.finderFrontFacing()) {
            true -> shell.copy("前摄 ","Front ")
            false -> shell.copy("后摄 ","Rear ")
            null -> ""
        }
        lens.text=adapter?.finderLensLabel()?.let { side+it } ?: shell.copy("镜头","Lens")
        lens.isEnabled=adapter!=null
        lens.tooltipText=adapter?.lensLabel(shell.copy("zh","en")=="zh")
        lens.contentDescription=lens.tooltipText?.toString().orEmpty()+shell.copy("，选择镜头",", choose camera")
        formats.bind(if(settings!=null) formatOptions() else emptyList(),settings?.format)
        flash.isEnabled=adapter!=null && flashAvailable()
        flash.text=when { settings==null->shell.copy("闪光 --","Flash --");!flashAvailable()->shell.copy("闪光不可用","No flash");settings.torch->shell.copy("补光开","Torch on");settings.flash=="auto"->shell.copy("闪光自动","Flash auto");settings.flash=="on"->shell.copy("闪光开","Flash on");else->shell.copy("闪光关","Flash off") }
        flash.contentDescription=flash.text.toString()+shell.copy("；点按切换原生闪光或补光","; tap for native flash or torch")
    }
    private fun updateLabel() { zoom.text=String.format(java.util.Locale.ROOT,"%.1f×",ratio) }
    private fun requestZoom(value: Float,confirmBeforeLabel: Boolean=false) {
        val adapter=camera ?: return
        val state=adapter.nativeZoom() ?: return
        ratio=value.coerceIn(state.minimum,state.maximum);zoomConfirmLabel=confirmBeforeLabel;zoomRequest++
        if(!confirmBeforeLabel) updateLabel()
        if(zoomPosted) return
        zoomPosted=true;val serial=zoomSerial
        postOnAnimation {
            if(serial != zoomSerial || camera !== adapter) return@postOnAnimation
            zoomPosted=false
            if(!allowed()) { ratio=adapter.nativeZoom()?.ratio ?: 1f;updateLabel();return@postOnAnimation }
            val request=zoomRequest;val confirm=zoomConfirmLabel
            adapter.zoomTo(ratio) { error ->
                if(serial == zoomSerial && request == zoomRequest) {
                    if(error != null) { ratio=adapter.nativeZoom()?.ratio ?: 1f;updateLabel();shell.closeQuickControl("zoom");message(shell.copy("缩放未完成，请重试","Zoom did not complete; try again")) }
                    else {
                        if(confirm) { ratio=adapter.nativeZoom()?.ratio ?: ratio;updateLabel() }
                        shell.refreshQuickControls()
                        if(!sheet && effectiveMeter!="global") { removeCallbacks(restoreMeter);postDelayed(restoreMeter,180) }
                    }
                }
            }
        }
    }
}
