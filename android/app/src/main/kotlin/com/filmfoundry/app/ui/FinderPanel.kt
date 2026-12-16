package com.filmfoundry.app.ui

import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.InsetDrawable
import android.graphics.drawable.RippleDrawable
import android.view.View
import android.widget.Button

/** Camera gestures and quick controls need only the finder, never roll or gallery state. */
interface FinderPanel {
    val root: View
    val captureHud: View?
    val quickControls: FinderQuickControls
    var onCaptureTouchDown: (Float,Float)->Unit
    fun mountFinderBars(header: View?,controls: View,options: View,updateEv: ()->Unit)
    fun finderHelp()
    fun applyFrame(style: String)
    fun requestCompensation(index: Int) = Unit
    fun mountQuickControls(view: View)
    fun closeQuickControls(): Boolean
    fun closeQuickControl(key: String)
    fun refreshQuickControls()
    fun copy(zh: String,en: String): String
    fun dp(value: Int): Int
    fun styleButton(button: Button,primary: Boolean=false)
}

internal fun FinderPanel.shutterStyle(button: Button) {
    button.foreground=null;button.stateListAnimator=null
    button.text="";button.minWidth=dp(72);button.minHeight=dp(72);button.setPadding(0,0,0,0)
    button.background=android.graphics.drawable.StateListDrawable().apply {
        addState(intArrayOf(-android.R.attr.state_enabled),GradientDrawable().apply { shape=GradientDrawable.OVAL;setColor(0xFF292B27.toInt());setStroke(dp(4),0xFF62665A.toInt()) })
        addState(intArrayOf(android.R.attr.state_pressed),GradientDrawable().apply { shape=GradientDrawable.OVAL;setColor(0xFFB89865.toInt());setStroke(dp(5),0xFFF8EBD3.toInt()) })
        addState(intArrayOf(),GradientDrawable(GradientDrawable.Orientation.TL_BR,intArrayOf(0xFFFFF7E8.toInt(),0xFFD9D6CB.toInt(),0xFFF1EBDE.toInt())).apply { shape=GradientDrawable.OVAL;setStroke(dp(4),0xFF7D8277.toInt()) })
    };button.backgroundTintList=null
}

/** Keep the entire hit area while separating adjacent button faces on both axes. */
internal fun Button.outlined(fill: ColorStateList,stroke: Int,radius: Int=10,gap: Int=3) {
    val unit=resources.displayMetrics.density
    fun face(colors: ColorStateList)=InsetDrawable(GradientDrawable().apply {
        setColor(colors)
        cornerRadius=radius*unit
        setStroke(maxOf(1,unit.toInt()),stroke)
    },(gap*unit).toInt())
    backgroundTintList=null
    stateListAnimator=null
    // InsetDrawable installs its own padding when assigned as the background.
    val left=paddingLeft;val top=paddingTop;val right=paddingRight;val bottom=paddingBottom
    background=face(fill)
    foreground=RippleDrawable(ColorStateList.valueOf(0x32BBBBBB),null,face(ColorStateList.valueOf(Color.WHITE)))
    val horizontal=((gap+4)*unit).toInt()
    val vertical=((gap+1)*unit).toInt()
    setPadding(maxOf(left,horizontal),maxOf(top,vertical),maxOf(right,horizontal),maxOf(bottom,vertical))
}

internal fun Button.finderButton(primary: Boolean=false) {
    val unit=resources.displayMetrics.density
    val states=arrayOf(intArrayOf(-android.R.attr.state_enabled),intArrayOf(android.R.attr.state_selected),
        intArrayOf(android.R.attr.state_pressed),intArrayOf())
    val amber=0xFFE5C28A.toInt()
    isAllCaps=false
    minWidth=0;minimumWidth=0;minHeight=(48*unit).toInt()
    val x=(10*unit).toInt();val y=(8*unit).toInt()
    setPadding(x,y,x,y)
    textSize=14f
    setTextColor(ColorStateList(states,intArrayOf(0xFF969E97.toInt(),Color.BLACK,Color.BLACK,if(primary) Color.BLACK else Color.WHITE)))
    outlined(ColorStateList(states,intArrayOf(0xFF191C1A.toInt(),amber,amber,if(primary) amber else 0xEE202621.toInt())),
        if(primary) amber else 0xFF606C60.toInt())
}

/** Keep a single glyph centered at large font scales without shrinking its touch target. */
internal fun Button.compactGlyph() {
    val density=resources.displayMetrics.density
    minWidth=0;minimumWidth=0;minHeight=(48*density).toInt();minimumHeight=minHeight
    gravity=android.view.Gravity.CENTER
    val pad=(5*density).toInt()
    setPadding(pad,pad,pad,pad)
    includeFontPadding=false;maxLines=1
    setTextSize(android.util.TypedValue.COMPLEX_UNIT_DIP,21f)
    setAutoSizeTextTypeUniformWithConfiguration(13,22,1,android.util.TypedValue.COMPLEX_UNIT_DIP)
}
