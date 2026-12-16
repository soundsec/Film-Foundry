package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.graphics.Bitmap
import android.view.MotionEvent
import android.view.View
import android.widget.*
import androidx.activity.ComponentActivity
import com.filmfoundry.platform.SavedScan
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.abs

/** One sheet, multiple faces. Only the currently selected proof is held by the dialog. */
internal class MaterialShelfView(private val activity: ComponentActivity,private val shell: MobileShell,
                                 private val worker: Executor) {
    private fun t(zh: String,en: String)=shell.copy(zh,en)
    fun show(saved: SavedScan,name: String,route: String,initial: String?,roleName: (String)->String,
             preview: (String,()->Unit)->Bitmap,open: (String)->Unit,transfer: ((String)->Unit)?,
             stack: (String)->Unit,more: ()->Unit) {
        val roles=saved.sheetRoles
        if(roles.isEmpty()) return
        var face=roles.indexOf(initial).coerceAtLeast(0)
        val panel=LinearLayout(activity).apply {
            orientation=LinearLayout.VERTICAL
            setPadding(shell.dp(14),shell.dp(6),shell.dp(14),shell.dp(12))
        }
        val dialog=AlertDialog.Builder(activity).setTitle(name)
            .setView(ScrollView(activity).apply { addView(panel) })
            .setNegativeButton(t("关闭","Close"),null).create()
        val tabs=LinearLayout(activity)
        if(roles.size>1) panel.addView(tabs,LinearLayout.LayoutParams(-1,shell.dp(48)))
        val image=ImageView(activity).apply {
            scaleType=ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(0xff141414.toInt())
            panel.addView(this,LinearLayout.LayoutParams(-1,shell.dp(210)).apply { topMargin=shell.dp(6) })
        }
        val status=shell.note(panel,"","").apply { reserveLines(2,name) }
        val operations=LinearLayout(activity)
        panel.addView(operations,LinearLayout.LayoutParams(-1,shell.dp(52)))
        fun cell(row: LinearLayout,label: String,action: ()->Unit)=shell.action(row,label,label,run=action).apply {
            layoutParams=LinearLayout.LayoutParams(0,-1,1f).apply { setMargins(shell.dp(2),0,shell.dp(2),0) }
            setPadding(shell.dp(4),0,shell.dp(4),0)
            maxLines=2
            setAutoSizeTextTypeUniformWithConfiguration(10,15,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        }
        val view=cell(operations,"") { dialog.dismiss();open(roles[face]) }
        val print=transfer?.let { run ->
            cell(operations,t("转印","Print")) { dialog.dismiss();run(roles[face]) }
        }
        val path=LinearLayout(activity)
        panel.addView(path,LinearLayout.LayoutParams(-1,shell.dp(52)).apply { topMargin=shell.dp(5) })
        cell(path,t("材料堆叠","Stack")) { dialog.dismiss();stack(roles[face]) }
        cell(path,t("更多…","More…")) { dialog.dismiss();more() }
        val serial=AtomicInteger()
        var bitmap: Bitmap?=null
        fun select(i: Int) {
            face=i
            val role=roles[i]
            val revision=serial.incrementAndGet()
            for(n in 0 until tabs.childCount) {
                val tab=tabs.getChildAt(n) as Button
                tab.isSelected=n==i
            }
            view.text=when {
                role=="silver_negative" -> t("透射扫描","Scan")
                role=="silver_plate" -> t("倾斜观片","Tilt view")
                saved.materialOnly -> t("重新出片","Save photo")
                else -> t("查看成片","View photo")
            }
            view.visibility=if(role=="donor_residue") View.GONE else View.VISIBLE
            view.isEnabled=false;print?.isEnabled=false
            image.contentDescription=roleName(role)
            image.setImageDrawable(null);bitmap?.recycle();bitmap=null
            status.text=t("正在读取材料…","Loading material…")
            worker.execute {
                val check={ check(serial.get()==revision) }
                val result=runCatching { check();preview(role,check) }
                activity.runOnUiThread {
                    if(revision!=serial.get() || activity.isDestroyed || !dialog.isShowing) {
                        result.getOrNull()?.recycle()
                        return@runOnUiThread
                    }
                    result.onSuccess { frame ->
                        bitmap=frame;image.setImageBitmap(frame)
                        status.text=roleName(role)+" · ${saved.width} × ${saved.height}\n"+route
                        print?.isEnabled=true;view.isEnabled=true
                    }.onFailure { status.text=t("材料读取失败，原文件保留。","Cannot read this material. Files retained.") }
                }
            }
        }
        if(roles.size>1) {
            roles.forEachIndexed { i,role ->
                cell(tabs,roleName(role)) { if(i!=face) select(i) }.apply {
                    tag="editor_tab"
                    shell.styleButton(this)
                    setPadding(shell.dp(3),0,shell.dp(3),0)
                }
            }
            var x=0f
            var y=0f
            image.setOnTouchListener { _,event ->
                when(event.actionMasked) {
                    MotionEvent.ACTION_DOWN -> { x=event.x;y=event.y }
                    MotionEvent.ACTION_UP -> {
                        val dx=event.x-x
                        if(abs(dx)>shell.dp(36) && abs(dx)>abs(event.y-y)) {
                            val next=(face+if(dx<0) 1 else -1).coerceIn(roles.indices)
                            if(next!=face) select(next)
                        } else image.performClick()
                    }
                }
                true
            }
        }
        dialog.setOnDismissListener {
            serial.incrementAndGet()
            image.setImageDrawable(null);bitmap?.recycle();bitmap=null
        }
        shell.decorate(panel)
        dialog.show()
        select(face)
    }
}
