package com.filmfoundry.app.ui

import android.content.res.ColorStateList
import android.graphics.*
import android.graphics.drawable.Drawable
import android.widget.Button

/** Keep icons legible across system fonts, display densities and selected states. */
internal enum class SheetIcon { STOCK, OPTIONS, CAMERA }

private class SheetControlIcon(private val icon: SheetIcon,private val colors: ColorStateList): Drawable() {
    private val pen=Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style=Paint.Style.STROKE
        strokeWidth=1.8f
        strokeJoin=Paint.Join.ROUND
        strokeCap=Paint.Cap.ROUND
    }
    private val path=Path()
    override fun isStateful()=colors.isStateful
    override fun onStateChange(state: IntArray): Boolean { invalidateSelf();return true }
    override fun draw(canvas: Canvas) {
        canvas.save()
        canvas.translate(bounds.left.toFloat(),bounds.top.toFloat())
        canvas.scale(bounds.width()/24f,bounds.height()/24f)
        pen.color=colors.getColorForState(state,colors.defaultColor)
        path.rewind()
        when(icon) {
            SheetIcon.STOCK -> {
                path.moveTo(2f,7f);path.lineTo(12f,2f);path.lineTo(22f,7f);path.lineTo(12f,12f);path.close()
                path.moveTo(2f,12f);path.lineTo(12f,17f);path.lineTo(22f,12f)
                path.moveTo(2f,17f);path.lineTo(12f,22f);path.lineTo(22f,17f)
                canvas.drawPath(path,pen)
            }
            SheetIcon.OPTIONS -> {
                for(i in 0..2) {
                    val x=if(i==1) 16f else 8f
                    val y=5f+i*7f
                    canvas.drawLine(2f,y,x-2.5f,y,pen)
                    canvas.drawCircle(x,y,2.5f,pen)
                    canvas.drawLine(x+2.5f,y,22f,y,pen)
                }
            }
            SheetIcon.CAMERA -> {
                path.moveTo(2f,7f);path.lineTo(7f,7f);path.lineTo(9f,4f);path.lineTo(15f,4f);path.lineTo(17f,7f)
                path.lineTo(22f,7f);path.lineTo(22f,20f);path.lineTo(2f,20f);path.close()
                canvas.drawPath(path,pen)
                canvas.drawCircle(12f,13f,4f,pen)
            }
        }
        canvas.restore()
    }
    override fun setAlpha(alpha: Int) { pen.alpha=alpha;invalidateSelf() }
    override fun setColorFilter(filter: ColorFilter?) { pen.colorFilter=filter;invalidateSelf() }
    @Suppress("DEPRECATION","OVERRIDE_DEPRECATION") override fun getOpacity()=PixelFormat.TRANSLUCENT
}

internal fun Button.sheetIcon(icon: SheetIcon,iconOnly: Boolean=false) {
    val dp=resources.displayMetrics.density
    val side=(22*dp).toInt()
    val graphic=SheetControlIcon(icon,textColors).apply { setBounds(0,0,side,side) }
    if(iconOnly || icon==SheetIcon.OPTIONS) {
        val inset=(13*dp).toInt()
        setPadding(inset,0,inset,0)
        compoundDrawablePadding=0
    } else compoundDrawablePadding=(8*dp).toInt()
    setCompoundDrawablesRelative(graphic,null,null,null)
}
