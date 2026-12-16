package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.graphics.Bitmap
import android.widget.*
import androidx.activity.ComponentActivity
import com.filmfoundry.workflow.PeelNegative
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicInteger

/** Preview settings apply only to scanning. Re-exposure always reads the cleared donor. */
internal class PeelNegativeDialog(private val activity: ComponentActivity,private val shell: MobileShell,
                                  private val worker: Executor) {
    private fun t(zh: String,en: String)=shell.copy(zh,en)

    fun show(name: String,load: (()->Unit)->PeelNegative,transfer: (()->Unit)?,save: (Double,Boolean)->Unit) {
        val panel=LinearLayout(activity).apply {
            orientation=LinearLayout.VERTICAL
            setPadding(shell.dp(16),shell.dp(8),shell.dp(16),shell.dp(12))
        }
        val status=shell.note(panel,"读取回收负片…","Opening recovered film…").apply { reserveLines(2,name) }
        val preview=ImageView(activity).apply {
            scaleType=ImageView.ScaleType.FIT_CENTER
            contentDescription=t("银负片透射预览","Silver negative transmission proof")
            panel.addView(this,LinearLayout.LayoutParams(-1,shell.dp(200)))
        }
        val invert=CheckBox(activity).apply {
            text=t("扫描转正像","Scan as positive")
            minHeight=shell.dp(48)
            isEnabled=false
            panel.addView(this)
        }
        val label=shell.note(panel,"","").apply { reserveLines(1) }
        val ruler=shell.parameterRuler().apply {
            max=48;progress=24;bipolar=true;isEnabled=false
            contentDescription=t("扫描增益","Scan gain")
            panel.addView(this,LinearLayout.LayoutParams(-1,shell.dp(52)))
        }
        val dialog=AlertDialog.Builder(activity).setTitle(t("回收银负片","Recovered silver negative"))
            .setView(ScrollView(activity).apply { addView(panel) })
            .setNegativeButton(t("取消","Cancel"),null)
            .setPositiveButton(t("保存扫描","Save scan"),null).create()
        val relay=transfer?.let { action ->
            shell.action(panel,"用原负片再曝光","Re-expose from original") { dialog.dismiss();action() }
                .apply { isEnabled=false }
        }
        if(transfer==null) shell.note(panel,"已达转印层数上限。","Print limit reached.")
        shell.decorate(panel)
        dialog.show()
        val commit=dialog.getButton(AlertDialog.BUTTON_POSITIVE)
        val revision=AtomicInteger()
        var donor: PeelNegative?=null
        var bitmap: Bitmap?=null
        fun ev()=(ruler.progress-24)*.25
        fun updateLabel() {
            label.text=t("扫描增益  ","Scan gain  ")+String.format(java.util.Locale.ROOT,"%+.2f EV",ev())
        }
        fun refresh() {
            val version=revision.incrementAndGet()
            val exposure=ev()
            val positive=invert.isChecked
            val cached=donor
            commit.isEnabled=false
            worker.execute {
                val check={ check(version==revision.get()) }
                val output=runCatching {
                    check()
                    val source=cached ?: load(check)
                    source to materialPictureBitmap(source.proof(exposure,positive,check))
                }
                activity.runOnUiThread {
                    if(version!=revision.get() || activity.isDestroyed || !dialog.isShowing) {
                        output.getOrNull()?.second?.recycle()
                        return@runOnUiThread
                    }
                    output.onSuccess { (source,picture) ->
                        donor=source
                        preview.setImageBitmap(picture)
                        bitmap?.recycle();bitmap=picture
                        status.text=name+"\n"+t("已清洗 · 透射","Cleared · Transmission")
                        ruler.isEnabled=true;invert.isEnabled=true;relay?.isEnabled=true
                        commit.isEnabled=true
                    }.onFailure { status.text=t("无法读取银负片，请检查原材料。","Cannot read the silver negative. Check its source.") }
                }
            }
        }
        commit.setOnClickListener { dialog.dismiss();save(ev(),invert.isChecked) }
        invert.setOnCheckedChangeListener { _,_-> refresh() }
        ruler.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onStartTrackingTouch(bar: SeekBar) {}
            override fun onProgressChanged(bar: SeekBar,n: Int,user: Boolean) {
                updateLabel()
                if(user) refresh()
            }
            override fun onStopTrackingTouch(bar: SeekBar) {}
        })
        ruler.resetValue={ ruler.progress=24;refresh() }
        dialog.setOnDismissListener {
            revision.incrementAndGet()
            preview.setImageDrawable(null);bitmap?.recycle();bitmap=null;donor=null
        }
        updateLabel();refresh()
    }
}
