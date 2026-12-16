package com.filmfoundry.app.ui

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.*
import android.widget.SeekBar
import android.view.MotionEvent
import android.view.ViewConfiguration
import kotlin.math.*

/** The engraving rotates under stationary light. Rebuild geometry only when the dial is resized. */
internal class CommandWheel(private val g: FinderArcGeometry) {
    private val r=g.radius
    private val ink=Paint(Paint.ANTI_ALIAS_FLAG)
    private val rim=SweepGradient(0f,0f,intArrayOf(0xff383a39.toInt(),0xff101112.toInt(),0xff656969.toInt(),
        0xff191b1d.toInt(),0xff979899.toInt(),0xff383a39.toInt()),floatArrayOf(0f,.22f,.41f,.56f,.72f,1f))
    private val face=RadialGradient(-.31f*r,-.49f*r,r*1.45f,
        intArrayOf(0xff373a3b.toInt(),0xff202224.toInt(),0xff0c0d0e.toInt()),null,Shader.TileMode.CLAMP)
    private val grooves=FloatArray(144*4).also { a ->
        for(i in 0 until 144) {
            val angle=i*PI/72
            val x=cos(angle).toFloat()*r;val y=sin(angle).toFloat()*r
            a[4*i]=x*.884f;a[4*i+1]=y*.884f;a[4*i+2]=x*.981f;a[4*i+3]=y*.981f
        }
    }
    fun draw(c: Canvas,rotation: Float) {
        c.save();c.translate(g.x,g.y)
        ink.style=Paint.Style.FILL;ink.color=0x73000000
        c.drawCircle(0f,r*.017f,r*1.026f,ink)
        ink.shader=rim;c.drawCircle(0f,0f,r,ink);ink.shader=null
        c.save();c.rotate(rotation)
        ink.strokeWidth=r*.019f;ink.color=0xdf070809.toInt();c.drawLines(grooves,ink)
        c.rotate(.72f)
        ink.strokeWidth=r*.0045f;ink.color=0x80d6d4ce.toInt();c.drawLines(grooves,ink)
        c.restore()
        ink.color=0xff090a0a.toInt();c.drawCircle(0f,0f,r*.89f,ink)
        ink.shader=face;c.drawCircle(0f,0f,r*.862f,ink);ink.shader=null
        ink.style=Paint.Style.STROKE
        ink.strokeWidth=r*.009f;ink.shader=rim;c.drawCircle(0f,0f,r*.862f,ink);ink.shader=null
        ink.color=0x34000000;ink.strokeWidth=r*.005f
        c.drawCircle(0f,0f,r*.278f,ink)
        ink.color=0x31ffffff;c.drawCircle(0f,0f,r*.27f,ink)
        // The barrel's datum is fixed to the camera body, outside the turning rim.
        c.rotate(g.axis)
        ink.color=0xff141516.toInt();ink.strokeWidth=r*.065f
        c.drawLine(.974f*r,0f,1.075f*r,0f,ink)
        ink.color=0xffffad53.toInt();ink.strokeWidth=r*.025f
        c.drawLine(.98f*r,0f,1.065f*r,0f,ink)
        c.restore()
    }
}

/** Fine focus ring with a fixed index. Keep the native seek bar's touch and accessibility handling. */
@SuppressLint("AppCompatCustomView")
class FocusRingBar(context: Context): SeekBar(context) {
    private val unit=resources.displayMetrics.density
    private val ink=Paint(Paint.ANTI_ALIAS_FLAG)
    private val track=RectF()
    private var shade: Shader?=null
    private var edge: Shader?=null
    private val clip=Path()
    init {
        thumb=null;progressDrawable=null;background=null
        setPadding((10*unit).roundToInt(),0,(10*unit).roundToInt(),0)
        layoutDirection=LAYOUT_DIRECTION_LTR
    }
    override fun onSizeChanged(width: Int,height: Int,oldw: Int,oldh: Int) {
        super.onSizeChanged(width,height,oldw,oldh)
        val w=max(width,height);val h=min(width,height)
        if(w<=0 || h<=0) return
        val half=min(10f*unit,h*.32f)
        track.set(paddingLeft.toFloat(),h*.5f-half,(w-paddingRight).toFloat(),h*.5f+half)
        clip.rewind();clip.addRoundRect(track,3*unit,3*unit,Path.Direction.CW)
        shade=LinearGradient(0f,track.top,0f,track.bottom,intArrayOf(0xff0a0b0b.toInt(),0xff626564.toInt(),
            0xff333635.toInt(),0xff141514.toInt(),0xff070807.toInt()),floatArrayOf(0f,.17f,.44f,.9f,1f),Shader.TileMode.CLAMP)
        edge=LinearGradient(track.left,0f,track.right,0f,intArrayOf(0xc0000000.toInt(),0,0,0xc0000000.toInt()),
            floatArrayOf(0f,.15f,.85f,1f),Shader.TileMode.CLAMP)
    }
    internal var held: (Boolean)->Unit={}
    internal var changing: ()->Unit={}
    internal var finish: (Boolean)->Unit={}
    private val slop=ViewConfiguration.get(context).scaledTouchSlop
    private var startY=0f
    private var startValue=0
    private var tracking=false
    private var pointer=-1
    internal fun startAnchor(y: Float) { startY=y;startValue=progress }
    internal fun moveAnchor(y: Float) {
        val delta=startY-y
        if(!tracking && abs(delta)<=slop) return
        val travel=150f*unit
        track(startValue+(delta*max/travel).roundToInt())
    }
    private fun track(value: Int) {
        if(!tracking) { tracking=true;held(true);changing() }
        progress=value.coerceIn(0,max)
    }
    internal fun endDrag(cancelled: Boolean) {
        if(!tracking) return
        tracking=false;pointer=-1
        parent?.requestDisallowInterceptTouchEvent(false)
        if(cancelled) progress=startValue
        held(false);finish(cancelled)
    }
    private fun seek(y: Float) {
        val position=(height-paddingLeft-y)/maxOf(1,height-2*paddingLeft)
        track((position*max).roundToInt())
    }
    override fun onTouchEvent(e: MotionEvent): Boolean {
        if(!isEnabled) return false
        when(e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                pointer=e.getPointerId(0);startValue=progress
                parent?.requestDisallowInterceptTouchEvent(true)
                seek(e.y)
            }
            MotionEvent.ACTION_MOVE -> {
                val i=e.findPointerIndex(pointer)
                if(i>=0) seek(e.getY(i))
            }
            MotionEvent.ACTION_UP -> if(pointer!=-1) { seek(e.y);endDrag(false);performClick() }
            MotionEvent.ACTION_CANCEL,MotionEvent.ACTION_POINTER_DOWN -> endDrag(true)
        }
        return true
    }
    override fun performClick(): Boolean { super.performClick();return true }
    override fun onDetachedFromWindow() {
        endDrag(true)
        super.onDetachedFromWindow()
    }
    @Synchronized override fun onDraw(canvas: Canvas) {
        if(track.isEmpty) return
        canvas.save()
        if(height>width) { canvas.translate(0f,height.toFloat());canvas.rotate(-90f) }
        canvas.save();canvas.clipPath(clip)
        ink.shader=shade;canvas.drawRect(track,ink);ink.shader=null
        val pos=progress.toFloat()/max.coerceAtLeast(1)
        val step=track.width()/100
        val center=track.centerX()
        // The ridges move opposite the finger like a translating scale under a fixed witness mark.
        for(i in -52..152) {
            val x=center+(i-100*pos)*step
            if(x<track.left-step || x>track.right) continue
            ink.color=0xc5090a0a.toInt();ink.strokeWidth=step*.44f
            canvas.drawLine(x,track.top,x,track.bottom,ink)
            ink.color=0x92aaadab.toInt();ink.strokeWidth=step*.12f
            canvas.drawLine(x+step*.29f,track.top+unit,x+step*.29f,track.bottom-unit,ink)
            if(i in 0..100 && i%5==0) {
                ink.color=0xffe0dfd5.toInt();ink.strokeWidth=unit
                canvas.drawLine(x,track.top,x,track.top+unit*(if(i%10==0) 7 else 3),ink)
            }
        }
        ink.shader=edge;canvas.drawRect(track,ink);ink.shader=null
        canvas.restore()
        ink.strokeWidth=unit*3;ink.color=0xff101010.toInt()
        canvas.drawLine(center,track.top-unit*2,center,track.bottom+unit*2,ink)
        ink.strokeWidth=unit*1.5f;ink.color=0xffffac4d.toInt()
        canvas.drawLine(center,track.top-unit*2,center,track.bottom+unit*2,ink)
        canvas.restore()
    }
}
