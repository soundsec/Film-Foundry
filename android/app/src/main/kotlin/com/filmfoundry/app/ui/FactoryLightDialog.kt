package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.graphics.*
import android.view.*
import android.widget.*
import androidx.activity.ComponentActivity
import com.filmfoundry.workflow.FactoryLightDraft
import com.filmfoundry.workflow.FactoryLightDraft.Layout
import java.util.Locale
import kotlin.math.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.asExecutor
import com.filmfoundry.workflow.ReflectionLightDraft

internal fun editFactoryLights(activity: ComponentActivity,shell: MobileShell,film: Map<String,Any?>,
                               save: (Map<String,Any?>)->Unit) =
    editLightLayout(activity,shell,film,null,save)

internal fun editReflectionLights(activity: ComponentActivity,shell: MobileShell,film: Map<String,Any?>,
                                  scanner: Map<String,Any?>,save: (Map<String,Any?>)->Unit) =
    editLightLayout(activity,shell,film,ReflectionLightDraft(scanner,film),save)

/** The map and gestures are common. Only Apply sends an edit to the owning stage. */
private fun editLightLayout(activity: ComponentActivity,shell: MobileShell,film: Map<String,Any?>,
                            scan: ReflectionLightDraft?,save: (Map<String,Any?>)->Unit) {
    val draft=FactoryLightDraft(film)
    val saved=if(scan==null) draft.editable() else scan.editable()
    val panel=LinearLayout(activity).apply {
        orientation=LinearLayout.VERTICAL
        setPadding(shell.dp(18),0,shell.dp(18),shell.dp(8))
    }
    val options=LinearLayout(activity).apply { orientation=LinearLayout.VERTICAL;panel.addView(this) }
    val hint=shell.note(panel,"","")
    val controls=LinearLayout(activity).apply { orientation=LinearLayout.VERTICAL;panel.addView(this) }
    val preview=LightMap(activity)
    controls.addView(preview,LinearLayout.LayoutParams(-1,-2))
    val location=shell.note(controls,"","")
    val stock=LinearLayout(activity).apply {
        orientation=LinearLayout.VERTICAL
        if(scan==null) controls.addView(this)
    }
    val exposure=shell.note(stock,"","")
    val ev=shell.parameterRuler().apply { max=40;progress=saved?.let { ((it.ev+10)*4).toInt() } ?: 16;stock.addView(this) }
    val color=shell.note(stock,"","")
    val kelvin=shell.parameterRuler().apply { max=100;progress=saved?.let { (it.kelvin-2000)/100 } ?: 35;stock.addView(this) }
    val buttons=mutableListOf<Pair<Button,Int>>()
    val keep=-1; val toggle=-2; val copyStock=-3
    val hasPrevious=scan?.canResume ?: draft.hasGroup
    var selection=saved?.layout?.ordinal ?: if(hasPrevious) keep else Layout.POINT.ordinal
    if(saved!=null) preview.moveTo(saved.x,saved.y)
    fun selected()=Layout.entries.getOrNull(selection)
    fun stops()=ev.progress*.25-10.0
    fun temperature()=2000+kelvin.progress*100
    fun refresh() {
        for((button,index) in buttons) button.isSelected=index==selection
        val layout=selected()
        controls.visibility=if(layout==null) View.GONE else View.VISIBLE
        hint.text=when {
            selection==copyStock -> shell.copy("复制材料里的灯位和单灯设置。反射曝光与接收角沿用扫描面板。","Copy the stock lamps and their individual settings. Exposure and viewing angle stay with the scanner.")
            selection==keep -> shell.copy("保留已有灯位。选下方模板可重新布光。","Keep the existing layout or choose a template to replace it.")
            selection==toggle -> shell.copy("只改变灯组开关，保留原有灯位。","Toggle the lamps and keep their positions.")
            scan!=null -> shell.copy("拖动灯组。图示为 36 × 24 mm 入射光参考。近灯模板已降 3 EV，扫描亮度在反射面板调节。",
                "Drag the lamps on a 36 × 24 mm incident light guide. Templates use −3 EV for close lighting. Set exposure on the scan panel.")
            else -> shell.copy("拖动灯组。下图显示 135 首格入射光，成片还取决于材料和冲洗。","Drag the group. This shows incident light on the first 135 frame, before stock response.")
        }
        if(layout==null) return
        val position=String.format(Locale.ROOT,"X %+.1f    Y %+.1f mm",preview.xMm,preview.yMm)
        location.text=position
        preview.contentDescription=shell.copy("灯组位置 ","Lamp position ")+position
        if(scan==null) {
            exposure.text=shell.copy("预曝光量   ","Pre-exposure   ")+String.format(Locale.ROOT,"%.2f EV",stops())
            color.text=shell.copy("灯组色温   ","Lamp temperature   ")+temperature()+" K"
            ev.contentDescription=exposure.text
            kelvin.contentDescription=color.text
        }
        val x=preview.xMm;val y=preview.yMm
        val power=stops();val k=temperature()
        preview.update { w,h ->
            scan?.preview(layout,x,y,w,h) ?: draft.preview(layout,x,y,power,k,w,h)
        }
    }
    fun row()=LinearLayout(activity).apply { orientation=LinearLayout.HORIZONTAL;options.addView(this) }
    fun option(parent: LinearLayout,id: Int,zh: String,en: String) {
        val button=shell.editorTab(parent,zh,en) { selection=id;refresh() }
        button.minHeight=shell.dp(48)
        button.layoutParams=LinearLayout.LayoutParams(0,-2,1f).apply { marginEnd=shell.dp(4) }
        buttons.add(button to id)
    }
    if(hasPrevious || scan?.canCopy==true) {
        val shared=row()
        if(hasPrevious) option(shared,keep,"沿用原灯位","Keep layout")
        if(scan==null) {
            if(draft.enabled) option(shared,toggle,"关闭灯组","Disable lamps")
            else option(shared,toggle,"启用灯组","Enable lamps")
        } else if(scan.canCopy) option(shared,copyStock,"复制预曝光灯位","Copy stock lamps")
    }
    row().also { option(it,Layout.POINT.ordinal,"点灯","Point");option(it,Layout.PAIR.ordinal,"双点灯","Two points") }
    row().also { option(it,Layout.HORIZONTAL.ordinal,"横条灯","Horizontal");option(it,Layout.VERTICAL.ordinal,"竖条灯","Vertical") }
    preview.moved=::refresh
    shell.action(controls,"灯组回正","Center lamps") { preview.moveTo(0.0,0.0) }
    val listener=object: SeekBar.OnSeekBarChangeListener {
        override fun onProgressChanged(bar: SeekBar,value: Int,user: Boolean)=refresh()
        override fun onStartTrackingTouch(bar: SeekBar) {}
        override fun onStopTrackingTouch(bar: SeekBar) {}
    }
    ev.setOnSeekBarChangeListener(listener)
    kelvin.setOnSeekBarChangeListener(listener)
    shell.decorate(panel)
    refresh()
    val title=if(scan==null) shell.copy("材料预曝光","Stock pre-exposure") else shell.copy("反射自由布光","Reflection layout")
    val dialog=AlertDialog.Builder(activity).setTitle(title)
        .setView(ScrollView(activity).apply { addView(panel) })
        .setNegativeButton(shell.copy("取消","Cancel"),null)
        .setPositiveButton(shell.copy("应用","Apply"),null).create()
    dialog.setOnShowListener {
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            runCatching {
                val layout=selected()
                val changed=when {
                    scan!=null && layout!=null -> scan.place(layout,preview.xMm,preview.yMm)
                    scan!=null && selection==copyStock -> scan.copyStock()
                    scan!=null -> scan.resume()
                    layout!=null -> draft.place(layout,preview.xMm,preview.yMm,stops(),temperature())
                    selection==toggle -> draft.switchGroup(!draft.enabled)
                    else -> film
                }
                save(changed)
                dialog.dismiss()
            }.onFailure {
                Toast.makeText(activity,shell.copy("无法应用灯位，已保留当前设置。","Cannot apply this layout. Current settings kept."),Toast.LENGTH_LONG).show()
            }
        }
    }
    dialog.show()
}

private class LightMap(activity: ComponentActivity): View(activity) {
    private val bitmap=Bitmap.createBitmap(72,48,Bitmap.Config.ARGB_8888)
    private val pixels=IntArray(bitmap.width*bitmap.height)
    private val paint=Paint(Paint.FILTER_BITMAP_FLAG or Paint.ANTI_ALIAS_FLAG)
    private val bounds=Rect()
    private var pending: ((Int,Int)->FloatArray)?=null
    private val worker=Dispatchers.Default.asExecutor()
    private val main=android.os.Handler(android.os.Looper.getMainLooper())
    private var sampling=false
    var moved: ()->Unit={}
    var xMm=0.0
        private set
    var yMm=0.0
        private set
    init { isFocusable=true; isClickable=true }
    fun moveTo(x: Double,y: Double) {
        xMm=x.coerceIn(-18.0,18.0);yMm=y.coerceIn(-12.0,12.0)
        moved()
    }
    fun update(sample: (Int,Int)->FloatArray) {
        pending=sample
        postInvalidateOnAnimation()
    }
    override fun onMeasure(w: Int,h: Int) {
        val width=MeasureSpec.getSize(w)
        setMeasuredDimension(width,resolveSize(width*2/3,h))
    }
    private var pointer=-1
    private var originX=0.0
    private var originY=0.0
    private var offsetX=0.0
    private var offsetY=0.0
    override fun onTouchEvent(event: MotionEvent): Boolean {
        if(width<=0 || height<=0) return false
        when(event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent.requestDisallowInterceptTouchEvent(true)
                pointer=event.getPointerId(0)
                originX=xMm;originY=yMm
                val dx=event.x-(xMm+18)*width/36
                val dy=event.y-(yMm+12)*height/24
                // Preserve the grab offset within a 48 dp target.
                val grab=hypot(dx,dy)<=24*resources.displayMetrics.density
                offsetX=if(grab) dx else 0.0
                offsetY=if(grab) dy else 0.0
            }
            MotionEvent.ACTION_CANCEL,MotionEvent.ACTION_POINTER_DOWN -> {
                if(pointer!=-1) moveTo(originX,originY)
                pointer=-1
                parent.requestDisallowInterceptTouchEvent(false)
                return true
            }
            MotionEvent.ACTION_MOVE,MotionEvent.ACTION_UP -> Unit
            else -> return true
        }
        if(pointer<0) return true
        val index=event.findPointerIndex(pointer)
        if(index<0) return true
        moveTo((event.getX(index)-offsetX)*36/width-18,(event.getY(index)-offsetY)*24/height-12)
        if(event.actionMasked==MotionEvent.ACTION_UP) {
            pointer=-1
            parent.requestDisallowInterceptTouchEvent(false)
            performClick()
        }
        return true
    }
    override fun performClick(): Boolean { super.performClick();return true }
    override fun onKeyDown(keyCode: Int,event: KeyEvent): Boolean {
        when(keyCode) {
            KeyEvent.KEYCODE_DPAD_LEFT -> moveTo(xMm-.5,yMm)
            KeyEvent.KEYCODE_DPAD_RIGHT -> moveTo(xMm+.5,yMm)
            KeyEvent.KEYCODE_DPAD_UP -> moveTo(xMm,yMm-.5)
            KeyEvent.KEYCODE_DPAD_DOWN -> moveTo(xMm,yMm+.5)
            else -> return super.onKeyDown(keyCode,event)
        }
        return true
    }
    // One worker at a time. During a drag retain only the latest requested position.
    private fun sampleNext() {
        if(sampling) return
        val sample=pending ?: return
        pending=null
        sampling=true
        val w=bitmap.width;val h=bitmap.height
        worker.execute {
            val rgb=sample(w,h)
            fun channel(v: Float)=(sqrt(v/(v+.18f))*255).roundToInt()
            for(i in pixels.indices) pixels[i]=Color.rgb(channel(rgb[i*3]),channel(rgb[i*3+1]),channel(rgb[i*3+2]))
            main.post {
                sampling=false
                if(isAttachedToWindow) {
                    bitmap.setPixels(pixels,0,w,0,0,w,h)
                    postInvalidateOnAnimation()
                }
            }
        }
    }
    override fun onDraw(canvas: Canvas) {
        sampleNext()
        bounds.set(0,0,width,height)
        paint.style=Paint.Style.FILL
        canvas.drawBitmap(bitmap,null,bounds,paint)
        val x=((xMm+18)*width/36).toFloat()
        val y=((yMm+12)*height/24).toFloat()
        val dp=resources.displayMetrics.density
        paint.style=Paint.Style.STROKE
        paint.color=Color.BLACK;paint.strokeWidth=3*dp;canvas.drawCircle(x,y,7*dp,paint)
        paint.color=Color.WHITE;paint.strokeWidth=1.5f*dp;canvas.drawCircle(x,y,7*dp,paint)
    }
}
