package com.filmfoundry.app.ui

import android.hardware.camera2.CameraCharacteristics
import android.view.MotionEvent
import android.view.Surface
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import androidx.activity.ComponentActivity
import androidx.camera.view.PreviewView
import com.filmfoundry.platform.NativeCameraCatalog
import com.filmfoundry.platform.NativeCaptureSettings
import com.filmfoundry.platform.SingleStillCamera

/** Portrait layout of the film finder. Camera requests belong to this sheet session. */
internal class SheetFinder(private val activity: ComponentActivity,private val camera: SingleStillCamera,
                           private val canUse: ()->Boolean,private val message: (String)->Unit,
                           private val pending: (Boolean)->Unit,private val help: ()->Unit,private val setup: SheetCameraSetup) : FrameLayout(activity),FinderPanel {
    override val root: View get()=this
    override val captureHud: View? get()=null
    override var onCaptureTouchDown: (Float,Float)->Unit={_,_->}
    override val quickControls by lazy { FinderQuickControls(this) }
    private val words=MobileLanguages.forContext(context)
    override fun copy(zh: String,en: String)=words.text(zh,en)
    override fun dp(value: Int)=(value*resources.displayMetrics.density).toInt()
    lateinit var options: View
        private set
    override fun mountFinderBars(header: View?,controls: View,options: View,updateEv: ()->Unit) {
        this.options=options
        top.addView(requireNotNull(header),LayoutParams(-1,-1))
        bar.addView(controls,LayoutParams(-1,dp(48),android.view.Gravity.TOP))
        updateExposure=updateEv
    }
    fun mountShutter(button: Button) {
        shutterStyle(button)
        bar.addView(button,LayoutParams(dp(72),dp(72),android.view.Gravity.BOTTOM or android.view.Gravity.CENTER_HORIZONTAL)
            .apply { bottomMargin=dp(6) })
    }
    override fun finderHelp()=help()
    override fun applyFrame(style: String) { guides.frameStyle=style }
    override fun requestCompensation(index: Int) {
        if(!allowed()) return
        val adapter=camera.adapter ?: return
        val state=adapter.nativeExposure()
        if(!state.supported) return
        wanted=index.coerceIn(state.lower,state.upper)
        if(!adjusting) sendCompensation()
    }
    private fun sendCompensation() {
        val session=camera.adapter ?: return
        val value=wanted
        val token=generation
        adjusting=true;pending(true)
        session.adjustExposureCompensation(value) { error ->
            if(token!=generation || session!==camera.adapter) return@adjustExposureCompensation
            if(error==null && value!=wanted && allowed()) sendCompensation()
            else {
                adjusting=false;pending(false)
                updateExposure();refreshQuickControls()
                if(error!=null) { closeQuickControl("ev");message(copy("补偿未生效","EV was not applied")) }
            }
        }
    }
    override fun mountQuickControls(view: View) { addView(view,LayoutParams(-1,-1)) }
    override fun closeQuickControls(): Boolean {
        val opened=quickControls.isOpen
        quickControls.dismiss()
        return opened
    }
    override fun closeQuickControl(key: String) { quickControls.dismissIf(key) }
    override fun refreshQuickControls() { quickControls.refreshConfirmed() }
    override fun styleButton(button: Button,primary: Boolean) {
        button.finderButton(primary)
        if(button.tag=="camera_action") {
            button.setPadding(dp(7),dp(3),dp(7),dp(3))
            button.setSingleLine(true)
            button.setHorizontallyScrolling(false)
            button.setAutoSizeTextTypeUniformWithConfiguration(10,14,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        }
    }
    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        if(event.actionMasked==MotionEvent.ACTION_DOWN) onCaptureTouchDown(event.rawX,event.rawY)
        return super.dispatchTouchEvent(event)
    }

    private val preview=PreviewView(context).apply {
        implementationMode=PreviewView.ImplementationMode.COMPATIBLE
        scaleType=PreviewView.ScaleType.FILL_CENTER
        contentDescription=copy("相机实时取景","Live camera viewfinder")
    }
    private val guides=ViewfinderBaffles(context,fullSensor=true)
    private val top=FrameLayout(context)
    private var updateExposure: ()->Unit={}
    private var wanted=0
    private var adjusting=false
    private val bar=FrameLayout(context)
    private val controls: CameraTouchControls
    private var lenses=emptyList<NativeCameraCatalog.Lens>()
    private var lens: NativeCameraCatalog.Lens?=null
    private var settings=NativeCaptureSettings(format=setup.format)
    private var lockedSize=setup.size
    fun currentSetup()=setup.copy(lensKey=lens?.key ?: setup.lensKey,format=settings.format,size=lockedSize)
    fun stock(name: String)=controls.stock(name,if(setup.aspect==com.filmfoundry.workflow.SheetAspect.ORIGINAL)
        copy("原幅","Full") else setup.aspect.id)

    // One centered viewport for preview, metering coordinates and guides. Tool drawers never measure it.
    private var aperture=setup.aspect.crop(minOf(setup.size.first,setup.size.second),maxOf(setup.size.first,setup.size.second))
    private val viewport=object: FrameLayout(context) {
        override fun onMeasure(widthMeasureSpec: Int,heightMeasureSpec: Int) {
            val w=MeasureSpec.getSize(widthMeasureSpec)
            val h=MeasureSpec.getSize(heightMeasureSpec)
            val scale=minOf(w.toDouble()/aperture.width,h.toDouble()/aperture.height)
            getChildAt(0).layoutParams.apply {
                width=kotlin.math.round(scale*aperture.width).toInt()
                height=kotlin.math.round(scale*aperture.height).toInt()
            }
            super.onMeasure(widthMeasureSpec,heightMeasureSpec)
        }
    }
    private var generation=0
    private var binding=false
    var ready=false
        private set
    val format get()=settings.format
    private fun allowed()=canUse() && ready && !binding
    private fun flash()=lens?.characteristics?.get(CameraCharacteristics.FLASH_INFO_AVAILABLE)==true
    private fun formats()=lens?.compatibleFormats(lockedSize).orEmpty()
    init {
        val column=LinearLayout(context).apply { orientation=LinearLayout.VERTICAL }
        column.addView(top,LinearLayout.LayoutParams(-1,dp(48)).apply { setMargins(dp(58),dp(4),dp(6),dp(4)) })
        val scene=FrameLayout(context)
        scene.addView(preview,LayoutParams(-1,-1))
        scene.addView(guides,LayoutParams(-1,-1))
        viewport.addView(scene,LayoutParams(-1,-1,android.view.Gravity.CENTER))
        column.addView(viewport,LinearLayout.LayoutParams(-1,0,1f))
        column.addView(bar,LinearLayout.LayoutParams(-1,dp(132)).apply { marginStart=dp(10);marginEnd=dp(10) })
        addView(column,LayoutParams(-1,-1))
        controls=CameraTouchControls(preview,this,::allowed,message,::chooseLens,::chooseFlash,::flash,::formats) {
            change(lens,settings.copy(format=it))
        }
        scene.addView(controls,LayoutParams(-1,-1))
        controls.bind(null)
    }

    private fun chooseLens(anchor: View) {
        if(adjusting || lenses.isEmpty()) return
        quickControls.choices("lens",anchor,copy("镜头","Lens"),"",lenses.map { it.label(words.chineseFallback) },
            lenses.indexOfFirst { it.key==lens?.key }) { index ->
            val next=lenses[index]
            if(allowed() && next.key!=lens?.key) {
                change(next,NativeCaptureSettings(format=settings.format))
            }
        }
    }
    private fun chooseFlash(anchor: View) {
        val options=settings.illuminationChoices(flash())
        val labels=options.map { when(it) {
            "auto" -> copy("自动闪光","Auto flash")
            "on" -> copy("强制闪光","Flash on")
            "torch" -> copy("常亮补光","Torch")
            else -> copy("闪光关闭","Flash off")
        } }
        quickControls.choices("flash",anchor,copy("闪光与补光","Flash and torch"),"",labels,
            options.indexOf(if(settings.torch) "torch" else settings.flash)) { index ->
            if(adjusting || !allowed()) return@choices
            applyControls(settings.withIllumination(options[index]))
        }
    }

    private fun applyControls(next: NativeCaptureSettings) {
        if(!allowed() || next==settings) return
        val session=camera.adapter ?: return
        val token=generation
        binding=true;pending(true)
        fun current()=token==generation && session===camera.adapter
        fun finish() {
            binding=false;pending(false)
            controls.bind(session)
        }
        session.applyNativeSettings(next) { error ->
            if(!current()) return@applyNativeSettings
            if(error==null) { settings=next;finish() }
            else session.applyNativeSettings(settings) { restored ->
                if(current()) {
                    if(restored==null) finish() else { release();bind() }
                    message(copy("相机参数未应用","Camera controls were not applied"))
                }
            }
        }
    }

    fun bind() {
        if(!canUse() || binding || ready) return
        if(lenses.isNotEmpty() && lens!=null) return change(lens,settings)
        val token=++generation
        binding=true;pending(true)
        NativeCameraCatalog.load(activity) { result ->
            if(token!=generation) return@load
            binding=false
            if(!canUse()) { pending(false);return@load }
            val snapshot=result.getOrNull()
            lenses=snapshot?.lenses.orEmpty()
            change(lenses.firstOrNull { it.key==setup.lensKey },settings)
        }
    }

    private fun change(next: NativeCameraCatalog.Lens?,requests: NativeCaptureSettings) {
        if(!canUse() || binding || adjusting) return
        val size=next?.let {
            val follow=setup.automatic && it.key!=(lens?.key ?: setup.lensKey)
            runCatching { com.filmfoundry.workflow.StillResolutionPlan.forLens(lockedSize,it.outputs(requests.format),null,follow) }.getOrNull()
        }
        if(size==null) {
            pending(false)
            message(copy("此镜头不支持所选格式或尺寸","This lens cannot provide the selected format or size"))
            return
        }
        val rollback=ready
        val token=++generation
        ready=false;binding=true;pending(true)
        controls.bind(null)
        camera.bind(preview.surfaceProvider,preview.display?.rotation ?: Surface.ROTATION_0,next,requests,size) { error ->
            if(token!=generation) return@bind
            binding=false
            if(error!=null && rollback) {
                message(copy("切换失败，恢复原镜头","Restoring the previous camera"))
                change(lens,settings)
                return@bind
            }
            ready=error==null
            if(ready) {
                lens=next;settings=requests;lockedSize=size
                camera.adapter?.stillGeometry()?.let { (w,h,degrees) ->
                    aperture=if(degrees%180==0) setup.aspect.crop(w,h) else setup.aspect.crop(h,w)
                    guides.geometry(aperture.width,aperture.height)
                    viewport.requestLayout()
                }
            }
            controls.bind(camera.adapter)
            pending(false)
            message(if(ready) "" else copy("相机未就绪，点快门重试","Camera unavailable. Tap shutter to retry."))
        }
    }
    fun release() {
        generation++;binding=false;ready=false;adjusting=false
        controls.bind(null)
        camera.unbind()
    }
}
