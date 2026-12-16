package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.graphics.Bitmap
import android.view.View
import android.widget.*
import androidx.activity.ComponentActivity
import com.filmfoundry.workflow.ExperimentalMaterialShot as Sheets
import com.filmfoundry.workflow.SheetExposure
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicInteger

/** Cache the small proof between edits. Reopen the original master only for the final print. */
internal class SheetTransferDialog(private val activity: ComponentActivity,private val shell: MobileShell,
                                   private val worker: Executor) {
    private fun t(zh: String,en: String)=shell.copy(zh,en)
    fun show(name: String,load: (()->Unit)->SheetExposure,
             save: (SheetExposure,String,Double,Long,Boolean)->Unit) {
        val panel=LinearLayout(activity).apply {
            orientation=LinearLayout.VERTICAL
            setPadding(shell.dp(18),shell.dp(8),shell.dp(18),shell.dp(12))
        }
        val revision=AtomicInteger()
        val seed=System.currentTimeMillis() and 0x7fffffff
        var source: SheetExposure?=null
        var target=Sheets.choice("paper")
        var last: Bitmap?=null
        val status=shell.note(panel,"读取材料…","Reading material…").apply { reserveLines(2,t("转印信息","Print details")) }
        val proof=ImageView(activity).apply {
            scaleType=ImageView.ScaleType.FIT_CENTER
            contentDescription=t("转印试样","Exposure proof")
            panel.addView(this,LinearLayout.LayoutParams(-1,shell.dp(172)))
        }
        val receiver=Button(activity).apply {
            isAllCaps=false;minHeight=shell.dp(48);isEnabled=false
            panel.addView(this,LinearLayout.LayoutParams(-1,-2))
        }
        val value=shell.note(panel,"","").apply { reserveLines(1,t("转印信息","Print details")) }
        val ruler=shell.parameterRuler().apply {
            max=48;progress=24;bipolar=true;isEnabled=false
            contentDescription=t("转印曝光","Print exposure")
            panel.addView(this,LinearLayout.LayoutParams(-1,shell.dp(52)))
        }
        val detail=shell.note(panel,"","").apply { reserveLines(1,t("转印信息","Print details")) }
        val output=LinearLayout(activity).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        panel.addView(output)
        val imageOnly=CheckBox(activity).apply {
            minHeight=shell.dp(48)
            text=t("只存成片","Image only")
            output.addView(this,LinearLayout.LayoutParams(0,-2,1f))
        }
        output.addView(shell.help(t("转印说明","About printing"),t(
            "按原片方向试印，初始反相不重复。只存成片会保留来源，无法继续转印、倾斜观片或回收负片。",
            "Proofs follow the original orientation. Initial inversion is not repeated. Image only retains history, but this layer cannot be printed again or viewed with tilt. It cannot retain a paired negative.")),
            LinearLayout.LayoutParams(shell.dp(48),shell.dp(48)))
        val dialog=AlertDialog.Builder(activity).setTitle(t("转印到新材料","Print onto new material"))
            .setView(ScrollView(activity).apply { addView(panel) })
            .setNegativeButton(t("取消","Cancel"),null)
            .setPositiveButton(t("另存新材料","Save new sheet"),null).create()
        fun ev()=(ruler.progress-24)*.25
        fun label() {
            value.text=t("转印曝光  ","Print exposure  ")+String.format(java.util.Locale.ROOT,"%+.2f EV",ev())
        }
        fun active(id: Int)=revision.get()==id && !activity.isDestroyed && dialog.isShowing
        fun printProof() {
            val input=source ?: return
            val item=target
            val gain=ev()
            val request=revision.incrementAndGet()
            val commit=dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            imageOnly.text=if(item.pairedNegative) t("只存正片，不保留银负片","Positive only, discard negative") else t("只存成片","Image only")
            commit.isEnabled=false
            receiver.text=t(item.familyName(true),item.familyName(false))+" · "+t(item.zh,item.en)+" ▾"
            detail.text=t("正在试印…","Preparing proof…")
            proof.alpha=.45f
            worker.execute {
                if(revision.get()!=request) return@execute
                val result=runCatching {
                    val print=input.expose(item.id,gain,seed,true) { check(revision.get()==request) }
                    materialPictureBitmap(print.image)
                }
                activity.runOnUiThread {
                    if(!active(request)) { result.getOrNull()?.recycle();return@runOnUiThread }
                    result.onSuccess {
                        proof.setImageBitmap(it);last?.recycle();last=it;proof.alpha=1f
                        detail.text=if(input.negative xor item.negativeResponse) t("试印 · 负像","Proof · Negative")
                            else t("试印 · 正像","Proof · Positive")
                        commit.isEnabled=true
                    }.onFailure { detail.text=t("试印未完成，请检查材料。","Proof failed. Check the material.") }
                }
            }
        }
        receiver.setOnClickListener {
            SheetChooser(activity).showReceiver(target) { item -> target=item;printProof() }
        }
        ruler.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onStartTrackingTouch(bar: SeekBar) { dialog.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled=false }
            override fun onProgressChanged(bar: SeekBar,n: Int,user: Boolean)=label()
            override fun onStopTrackingTouch(bar: SeekBar)=printProof()
        })
        ruler.resetValue={ ruler.progress=24;printProof() }
        dialog.setOnDismissListener {
            revision.incrementAndGet();source=null;proof.setImageDrawable(null);last?.recycle();last=null
        }
        shell.decorate(panel)
        dialog.show()
        label()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).apply {
            isEnabled=false
            imageOnly.setOnCheckedChangeListener { _,checked ->
                text=if(checked) t("仅存照片","Save image only") else t("另存新材料","Save new sheet")
            }
            setOnClickListener {
                val input=source ?: return@setOnClickListener
                dialog.dismiss()
                save(input,target.id,ev(),seed,!imageOnly.isChecked)
            }
        }
        worker.execute {
            val read=runCatching { load { check(revision.get()==0) } }
            activity.runOnUiThread {
                if(!active(0)) return@runOnUiThread
                read.onSuccess {
                    source=it
                    target=Sheets.choice(if(it.negative) "paper" else "paper-direct_positive")
                    val path=if(it.mode=="transmission") t("透射","Transmission") else t("反射","Reflection")
                    status.text="$name · $path\n"+t("另存尺寸","Print size")+"  ${it.outputSize.width} × ${it.outputSize.height}"
                    receiver.isEnabled=true;ruler.isEnabled=true
                    printProof()
                }.onFailure {
                    status.text=t("无法读取来源材料，请检查归档。","Cannot read the source archive.")
                    proof.visibility=View.GONE
                }
            }
        }
    }
}
