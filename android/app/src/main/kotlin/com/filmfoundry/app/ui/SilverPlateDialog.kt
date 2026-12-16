package com.filmfoundry.app.ui

import android.app.Dialog
import android.graphics.Bitmap
import android.graphics.Color
import android.view.Gravity
import android.view.MotionEvent
import android.view.Surface
import android.view.View
import android.view.Window
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import com.filmfoundry.interchange.MaterialProducts
import com.filmfoundry.platform.PlatePoseSensor
import com.filmfoundry.workflow.PlateOrientation
import com.filmfoundry.workflow.PlatePose
import com.filmfoundry.workflow.SilverViewing
import com.filmfoundry.workflow.ReliefViewing
import com.filmfoundry.workflow.SurfaceViewing
import kotlin.math.roundToInt
import java.util.concurrent.Executors

internal class SilverPlateDialog(private val host: ComponentActivity, private val rotation: Int = 0) {
    fun show(load: () -> MaterialProducts) = SurfaceViewDialog(host, rotation).show { check ->
        SilverViewing(load(), rotation, check)
    }
}

/** Shared gestures and sensor lifecycle. The material session provides the image. */
internal class SurfaceViewDialog(private val host: ComponentActivity, rotation: Int, private val relief: Boolean = false) {
    private val words=MobileLanguages.forContext(host)
    private fun label(zh: String,en: String)=words.text(zh,en)
    private val dialog=Dialog(host,android.R.style.Theme_DeviceDefault_NoActionBar)
    private val image=ImageView(host).apply { scaleType=ImageView.ScaleType.FIT_CENTER }
    private val hint=TextView(host).apply { setTextColor(Color.WHITE);gravity=Gravity.CENTER }
    private val toggle=Button(host)
    private val enhance = CheckBox(host).apply {
        text = label("放大起伏 ×8 · 仅观片", "Enhance slopes ×8 · View only")
        setTextColor(Color.WHITE)
        isEnabled = false
        setOnClickListener {
            val viewer = session as? ReliefViewing ?: return@setOnClickListener
            viewer.enhanced = isChecked
            val pose = pending ?: previous ?: orientation.manual(horizontal, vertical)
            previous = null
            request(pose)
        }
    }
    private val orientation=PlateOrientation(rotation)
    private val sensor=PlatePoseSensor(host,{ image.display?.rotation ?: Surface.ROTATION_0 }) { matrix ->
        orientation.sensor(matrix)?.let(::request)
    }
    private val worker=Executors.newSingleThreadExecutor()
    private var session: SurfaceViewing? = null
    private lateinit var bitmap: Bitmap
    private lateinit var pixels: IntArray
    private var automatic=true
    private var horizontal=0.0
    private var vertical=0.0
    private var active=false
    @Volatile private var closed=false
    private var rendering=false
    private var pending: PlatePose?=null
    private var previous: PlatePose?=null
    private val lifecycle=LifecycleEventObserver { _,event ->
        when(event) {
            Lifecycle.Event.ON_RESUME -> { active=true;startMode() }
            Lifecycle.Event.ON_PAUSE -> { active=false;sensor.close();pending=null }
            Lifecycle.Event.ON_DESTROY -> dialog.dismiss()
            else -> Unit
        }
    }

    fun show(load: (() -> Unit) -> SurfaceViewing) {
        if(host.isFinishing || host.isDestroyed) return
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
        val inset=(12*host.resources.displayMetrics.density).toInt()
        val root=LinearLayout(host).apply {
            orientation=LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
            setPadding(inset,inset,inset,inset)
            fitsSystemWindows=true
        }
        val controls=LinearLayout(host)
        hint.text = if (relief) label("正在准备乳剂表面…", "Preparing emulsion surface…")
            else label("正在读取银版表面…", "Reading silver surface…")
        root.addView(hint,LinearLayout.LayoutParams(-1,-2))
        root.addView(image,LinearLayout.LayoutParams(-1,0,1f))
        if (relief) root.addView(enhance)
        toggle.text=label("倾斜联动","Tilt")
        toggle.isEnabled=false
        toggle.setOnClickListener { automatic=!automatic;reset() }
        val reset=Button(host).apply {
            text=label("回正","Recenter")
            setOnClickListener { reset() }
        }
        val close=Button(host).apply {
            text=label("关闭","Close")
            setOnClickListener { dialog.dismiss() }
        }
        for(button in listOf(toggle,reset,close)) {
            button.isAllCaps=false
            controls.addView(button,LinearLayout.LayoutParams(0,-2,1f))
        }
        root.addView(controls)
        var startX=0f;var startY=0f;var x=0.0;var y=0.0
        image.setOnTouchListener { view,e ->
            if(automatic || session==null) return@setOnTouchListener false
            when(e.actionMasked) {
                MotionEvent.ACTION_DOWN -> { startX=e.x;startY=e.y;x=horizontal;y=vertical }
                MotionEvent.ACTION_MOVE -> {
                    val span=minOf(view.width,view.height).coerceAtLeast(1)
                    horizontal=(x+(e.x-startX)*65.0/span).coerceIn(-40.0,40.0)
                    vertical=(y+(startY-e.y)*65.0/span).coerceIn(-40.0,40.0)
                    request(orientation.manual(horizontal,vertical))
                }
            }
            true
        }
        dialog.setContentView(root)
        dialog.setOnDismissListener {
            closed=true;active=false
            host.lifecycle.removeObserver(lifecycle)
            sensor.close();worker.shutdownNow()
            image.setImageDrawable(null);session=null
        }
        dialog.show()
        host.lifecycle.addObserver(lifecycle)
        worker.execute {
            val result = runCatching { load(::checkOpen) }
            host.runOnUiThread {
                if(closed) return@runOnUiThread
                result.onSuccess {
                    session=it
                    enhance.isEnabled = it is ReliefViewing && it.retention > 0
                    bitmap=Bitmap.createBitmap(it.width,it.height,Bitmap.Config.ARGB_8888)
                    pixels=IntArray(it.width*it.height)
                    image.setImageBitmap(bitmap)
                    startMode()
                }.onFailure { failed() }
            }
        }
    }

    private fun reset() {
        horizontal=0.0;vertical=0.0
        startMode()
    }
    private fun startMode() {
        if(!active || closed || session==null) return
        sensor.close();orientation.reset();previous=null
        val unavailable=automatic && !sensor.start()
        if(unavailable) automatic=false
        toggle.isEnabled=true
        toggle.text=if(automatic) label("手动拖动","Manual") else label("倾斜联动","Tilt")
        val surface = session as? ReliefViewing
        val title = if (surface == null) label("银版", "Silver plate") else {
            val source = if (surface.recorded) label("干层几何", "Dry geometry") else label("净密度估算", "Density estimate")
            val size = if (surface.assumedSize) label(" · 假定长边 36 mm", " · Assumed 36 mm") else ""
            val rate = (surface.retention * 100).roundToInt()
            source + label(" · 保留率 $rate%", " · Retention $rate%") + size
        }
        hint.text = title + "\n" + when {
            automatic -> label("缓慢倾斜手机，回正可重设起点", "Tilt slowly. Recenter sets a new starting pose.")
            unavailable -> label("姿态传感器不可用，拖动改变角度", "Motion unavailable. Drag to change the angle.")
            else -> label("上下左右拖动改变角度", "Drag to change the angle.")
        }
        request(orientation.manual(horizontal,vertical))
    }

    private fun checkOpen() { if(closed || Thread.currentThread().isInterrupted) throw InterruptedException() }
    private fun failed() {
        sensor.close();session=null;toggle.isEnabled=false
        enhance.isEnabled = false
        hint.text = if (relief) label("无法读取乳剂表面，仍可使用灯台观片", "Surface unavailable. Try the light table.")
            else label("无法读取银版表面，原照片仍可查看", "Surface unavailable. The saved photo remains available.")
    }

    // The UI owns scheduling. A single Float workspace, packed buffer and
    // bitmap serve the session. Busy frames replace only the pending pose.
    private fun request(pose: PlatePose) {
        if(!active || closed || session==null) return
        pending=pose
        if(rendering) return
        rendering=true
        image.postOnAnimation {
            val latest=pending;pending=null
            val viewer=session
            if(!active || closed || viewer==null || latest==null || previous?.near(latest)==true) {
                rendering=false
                return@postOnAnimation
            }
            previous=latest
            worker.execute {
                val result=runCatching { viewer.renderArgb(latest,pixels,::checkOpen) }
                host.runOnUiThread {
                    rendering=false
                    if(closed || !active) return@runOnUiThread
                    if(result.isFailure) { failed();return@runOnUiThread }
                    bitmap.setPixels(pixels,0,viewer.width,0,0,viewer.width,viewer.height)
                    image.invalidate()
                    pending?.let(::request)
                }
            }
        }
    }
}
