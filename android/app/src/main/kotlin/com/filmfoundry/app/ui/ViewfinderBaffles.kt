package com.filmfoundry.app.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Color
import android.view.View
import android.widget.FrameLayout
import android.view.Gravity
import com.filmfoundry.interchange.StillFrameFormat

/** Fit the exposed film gate rather than the unused sensor margins. The preview,
 * guides and metering surface share one coordinate system inside this clip. */
internal class FilmViewport(context:Context,private val surface:FrameLayout):FrameLayout(context) {
    init { addView(surface,LayoutParams(-1,-1,Gravity.CENTER)) }
    override fun onMeasure(widthMeasureSpec:Int,heightMeasureSpec:Int) {
        val w=MeasureSpec.getSize(widthMeasureSpec)
        val h=MeasureSpec.getSize(heightMeasureSpec)
        var gate:StillFrameFormat?=null
        for(i in 0 until surface.childCount) {
            val baffles=surface.getChildAt(i) as? ViewfinderBaffles ?: continue
            gate=baffles.sensorGate()
            break
        }
        val margin=resources.displayMetrics.density*2
        val scale=if(gate==null) 0f else minOf((w-margin)/gate.width,(h-margin)/gate.height)
        val sw=if(gate==null) w else maxOf(w,(scale*gate.sourceWidth).toInt())
        val sh=if(gate==null) h else maxOf(h,(scale*gate.sourceHeight).toInt())
        surface.measure(MeasureSpec.makeMeasureSpec(sw,MeasureSpec.EXACTLY),MeasureSpec.makeMeasureSpec(sh,MeasureSpec.EXACTLY))
        setMeasuredDimension(w,h)
    }
}

/** Film aperture and opaque panorama leaves; never changes zoom or camera crop. */
class ViewfinderBaffles(context: Context,private val fullSensor: Boolean=false): View(context) {
    var closed=false
        set(value) { if(field!=value) { field=value;invalidate() } }
    private val paint=Paint(Paint.ANTI_ALIAS_FLAG).apply { color=Color.BLACK }
    private var projection: FrameGateProjection.Gate?=null
    private var projectionKey=""
    private var marks=emptyList<OpticalFinderGeometry.Line>()
    var frameStyle="line"
        set(value) { val next=value.takeIf { it in OpticalFinderGeometry.styles } ?: "line";if(field!=next) { field=next;invalidate() } }
    var filmFormat="135"
        set(value) { if(field!=value) { field=value;requestLayout();invalidate() } }
    var gateModel=StillFrameFormat.MODEL
        set(value) { if(field!=value) { field=value;requestLayout();invalidate() } }
    private var sensorWidth=0
    private var sensorHeight=0
    internal fun sensorGate()=if(fullSensor || sensorWidth<=0 || sensorHeight<=0) null
        else StillFrameFormat.create(filmFormat,false,sensorWidth,sensorHeight,gateModel)
    fun geometry(width: Int,height: Int) { if(sensorWidth!=width || sensorHeight!=height) { sensorWidth=width;sensorHeight=height;requestLayout();invalidate() } }
    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if(sensorWidth<=0 || sensorHeight<=0 || width<=0 || height<=0) return
        val key="$filmFormat:$closed:$sensorWidth:$sensorHeight:$width:$height:$gateModel"
        if(key!=projectionKey) {
            projectionKey=key
            projection=if(fullSensor) {
                val scale=minOf(width.toFloat()/sensorWidth,height.toFloat()/sensorHeight)
                val x=(width-sensorWidth*scale)/2
                val y=(height-sensorHeight*scale)/2
                val full=FrameGateProjection.Box(x,y,width-x,height-y)
                FrameGateProjection.Gate(full,full)
            } else FrameGateProjection.project(filmFormat,closed && filmFormat=="135",sensorWidth,sensorHeight,width,height,gateModel)
            marks=OpticalFinderGeometry.centerMarks(checkNotNull(projection).exposed)
        }
        val gate=checkNotNull(projection)
        val film=gate.film;val exposed=gate.exposed
        paint.style=Paint.Style.FILL;paint.color=Color.argb(160,0,0,0)
        canvas.drawRect(0f,0f,width.toFloat(),film.top,paint)
        canvas.drawRect(0f,film.bottom,width.toFloat(),height.toFloat(),paint)
        canvas.drawRect(0f,film.top,film.left,film.bottom,paint)
        canvas.drawRect(film.right,film.top,width.toFloat(),film.bottom,paint)
        paint.color=Color.BLACK
        canvas.drawRect(film.left,film.top,film.right,exposed.top,paint)
        canvas.drawRect(film.left,exposed.bottom,film.right,film.bottom,paint)
        paint.style=Paint.Style.STROKE;paint.strokeWidth=resources.displayMetrics.density;paint.color=Color.argb(220,242,243,230)
        fun frame(box: FrameGateProjection.Box) {
            canvas.drawRect(box.left,box.top,box.right,box.bottom,paint)
        }
        frame(film)
        if(closed && filmFormat=="135") {
            canvas.drawLine(exposed.left,exposed.top,exposed.right,exposed.top,paint)
            canvas.drawLine(exposed.left,exposed.bottom,exposed.right,exposed.bottom,paint)
        }
        if(frameStyle=="center") for(line in marks) canvas.drawLine(line.x0,line.y0,line.x1,line.y1,paint)
        OpticalFinderGeometry.gridInset(frameStyle)?.let { inset ->
            paint.color=Color.argb(155,242,243,230)
            for(i in 0..1) {
                val fraction=if(i==0) inset else 1f-inset
                val x=exposed.left+(exposed.right-exposed.left)*fraction
                val y=exposed.top+(exposed.bottom-exposed.top)*fraction
                canvas.drawLine(x,exposed.top,x,exposed.bottom,paint)
                canvas.drawLine(exposed.left,y,exposed.right,y,paint)
            }
        }
    }
}
