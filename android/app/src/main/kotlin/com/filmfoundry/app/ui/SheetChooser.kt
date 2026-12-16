package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.Context
import android.graphics.Bitmap
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.widget.*
import com.filmfoundry.platform.TransferFunctions
import com.filmfoundry.workflow.ExperimentalMaterialShot as Sheets
import com.filmfoundry.workflow.StillPixels
import java.lang.ref.WeakReference
import java.util.concurrent.Executors

/** Material samples use the selected scene and a fixed seed, with no live camera input. */
private object SheetSamples {
    private val main=Handler(Looper.getMainLooper())
    private val worker=Executors.newSingleThreadExecutor { task ->
        Thread({ android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);task.run() },
            "FilmFoundry-sheet-samples")
    }
    private val cache=object: android.util.LruCache<String,Bitmap>(2*1024*1024) {
        override fun sizeOf(key: String,value: Bitmap)=value.allocationByteCount
    }
    // All source pixels stay on the sample worker. Only keep the current scene.
    private var sceneId=""
    private lateinit var scene: StillPixels
    private fun pixels(context: Context,id: String): StillPixels {
        if(sceneId!=id) {
            val image=SheetPreviewSources.bitmap(context,id)
            try {
                val pixels=IntArray(image.width*image.height)
                image.getPixels(pixels,0,image.width,0,0,image.width,image.height)
                val source=Sheets.fitArgb(image.width,image.height,324) { y,count,out ->
                    pixels.copyInto(out,0,y*image.width,(y+count)*image.width)
                }.also { TransferFunctions.srgbToLinearInPlace(it.values) }
                scene=Sheets.fit(source.width,source.height,source.values,144)
                sceneId=id
            } finally { image.recycle() }
        }
        return scene
    }
    private class Sample(val render: ()->Bitmap) {
        val receivers=mutableListOf<WeakReference<ImageView>>()
    }
    private val waiting=linkedMapOf<String,Sample>()
    private var rendering=false

    fun bind(target: ImageView,item: Sheets.Choice,invert: Boolean) {
        val context=target.context.applicationContext
        val id=SheetPreviewSources.current(context)
        val key="$id/${item.id}/$invert"
        target.tag=key
        cache.get(key)?.let { target.setImageBitmap(it);return }
        // Leave the previous sample visible until its replacement is ready.
        target.post {
            if(target.tag!=key || !target.isAttachedToWindow) return@post
            cache.get(key)?.let { target.setImageBitmap(it);return@post }
            val sample=waiting.getOrPut(key) {
                Sample {
                    materialPictureBitmap(Sheets.develop(pixels(context,id),item.id,1L,invert).image)
                }
            }
            sample.receivers.add(WeakReference(target))
            renderNext()
        }
    }

    // Check attachment on the UI thread just before dispatch. A swipe drops unstarted thumbnails.
    private fun renderNext() {
        if(rendering) return
        while(waiting.isNotEmpty()) {
            val (key,sample)=waiting.entries.first()
            fun visible(ref: WeakReference<ImageView>)=ref.get()?.takeIf { it.tag==key && it.isAttachedToWindow }
            if(sample.receivers.none { visible(it)!=null }) {
                waiting.remove(key)
                continue
            }
            rendering=true
            worker.execute {
                val bitmap=runCatching(sample.render).getOrNull()
                main.post {
                    if(bitmap!=null) cache.put(key,bitmap)
                    waiting.remove(key)
                    sample.receivers.forEach { ref ->
                        visible(ref)?.let { view ->
                            if(bitmap!=null) view.setImageBitmap(bitmap)
                            else view.setImageResource(android.R.drawable.ic_menu_report_image)
                        }
                    }
                    rendering=false
                    renderNext()
                }
            }
            return
        }
    }
}

internal class SheetChooser(private val context: Context) {
    private val words=MobileLanguages.forContext(context)
    private fun t(zh: String,en: String)=words.text(zh,en)
    private fun dp(n: Int)=(n*context.resources.displayMetrics.density).toInt()
    private fun label(item: Sheets.Choice)=t(item.zh,item.en)
    private val selection=SheetSelection(context)

    fun showStrip(variants: LinearLayout,current: Sheets.Choice,choose: (Sheets.Choice)->Unit) {
        variants.removeAllViews()
        populate(variants,Sheets.pageOf(current.id)-1,current,false,choose)
    }

    /** Each selector belongs to the displayed stock family. Build the strip only while expanded. */
    fun bind(button: Button,variants: LinearLayout,current: Sheets.Choice,onOpen: ()->Unit={},choose: (Sheets.Choice)->Unit) {
        val page=Sheets.pageOf(current.id)-1
        fun collapse() {
            variants.removeAllViews()
            variants.visibility=View.GONE
            button.text=label(current)+"  ▾"
        }
        collapse()
        button.setOnClickListener {
            if(variants.visibility==View.VISIBLE) collapse()
            else {
                onOpen()
                button.text=label(current)+"  ▴"
                variants.visibility=View.VISIBLE
                populate(variants,page,current,false) { item -> collapse();choose(item) }
            }
        }
    }

    private fun populate(variants: LinearLayout,page: Int,current: Sheets.Choice,transfer: Boolean,
                         choose: (Sheets.Choice)->Unit) {
        val strip=LinearLayout(context)
        val scroller=HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled=true
            addView(strip)
        }
        variants.addView(scroller,LinearLayout.LayoutParams(-1,-2))
        for(item in Sheets.families[page]) {
            val active=item.id==current.id
            val row=LinearLayout(context).apply {
                orientation=LinearLayout.VERTICAL
                gravity=Gravity.CENTER_HORIZONTAL
                setPadding(dp(4),dp(4),dp(4),dp(4))
                background=GradientDrawable().apply {
                    setColor(if(active) 0xFF3B3427.toInt() else 0xFF1C2320.toInt())
                    setStroke(dp(1),if(active) 0xFFE5C28A.toInt() else 0xFF48534C.toInt())
                    cornerRadius=dp(10).toFloat()
                }
                isSelected=active;isFocusable=true
                contentDescription=label(item)+if(active) t(" · 已选"," · Selected") else ""
                setOnClickListener { choose(item) }
            }
            val image=ImageView(context).apply { scaleType=ImageView.ScaleType.CENTER_CROP }
            row.addView(image,LinearLayout.LayoutParams(-1,dp(54)))
            // The transfer proof itself is recalculated from the source after selection.
            SheetSamples.bind(image,item,if(transfer) false else selection.inverted(item))
            row.addView(TextView(context).apply {
                text=label(item);tooltipText=text
                textSize=12f;setTextColor(if(active) 0xFFFFDB9D.toInt() else 0xFFF2F2EC.toInt())
                reserveLines(2);gravity=Gravity.CENTER
                setPadding(0,dp(2),0,0)
            },LinearLayout.LayoutParams(-1,-2))
            strip.addView(row,LinearLayout.LayoutParams(dp(108),-2).apply { setMargins(dp(3),dp(3),dp(3),dp(3)) })
            if(active) scroller.addOnLayoutChangeListener(object: View.OnLayoutChangeListener {
                override fun onLayoutChange(view: View,l: Int,t: Int,r: Int,b: Int,ol: Int,ot: Int,or: Int,ob: Int) {
                    view.removeOnLayoutChangeListener(this)
                    scroller.scrollTo(row.left+(row.width-scroller.width)/2,0)
                }
            })
        }
    }

    /** Transfer has no capture page of its own. Keep one receiver family on screen and page with arrows. */
    fun showReceiver(current: Sheets.Choice,choose: (Sheets.Choice)->Unit) {
        val panel=LinearLayout(context).apply { orientation=LinearLayout.VERTICAL;setPadding(dp(12),dp(8),dp(12),dp(8)) }
        val bar=LinearLayout(context).apply { gravity=Gravity.CENTER_VERTICAL }
        val title=TextView(context).apply { gravity=Gravity.CENTER;textSize=16f }
        val previous=Button(context).apply { finderButton();text="‹";contentDescription=t("上一类","Previous family") }
        val next=Button(context).apply { finderButton();text="›";contentDescription=t("下一类","Next family") }
        bar.addView(previous,LinearLayout.LayoutParams(dp(52),dp(48)))
        bar.addView(title,LinearLayout.LayoutParams(0,-2,1f))
        bar.addView(next,LinearLayout.LayoutParams(dp(52),dp(48)))
        panel.addView(bar)
        val variants=LinearLayout(context).apply { orientation=LinearLayout.VERTICAL }
        val scroll=ScrollView(context).apply { addView(variants) }
        panel.addView(scroll,LinearLayout.LayoutParams(-1,-2,1f))
        val dialog=AlertDialog.Builder(context).setTitle(t("接收材料","Receiving material"))
            .setView(panel).setNegativeButton(t("取消","Cancel"),null).create()
        var page=Sheets.pageOf(current.id)-1
        fun show(index: Int) {
            if(index !in Sheets.families.indices) return
            page=index
            val first=Sheets.families[index].first()
            title.text="${index+1} / ${Sheets.families.size}   "+t(first.familyName(true),first.familyName(false))
            previous.isEnabled=index>0
            next.isEnabled=index<Sheets.families.lastIndex
            variants.removeAllViews()
            populate(variants,index,current,true) { dialog.dismiss();choose(it) }
            scroll.scrollTo(0,0)
        }
        previous.setOnClickListener { show(page-1) }
        next.setOnClickListener { show(page+1) }
        show(page)
        dialog.show()
    }
}

internal fun sheetHelp(context: Context,choice: Sheets.Choice): String {
    val words=MobileLanguages.forContext(context)
    fun t(zh: String,en: String)=words.text(zh,en)
    val response=when {
        choice.pairedNegative -> t("保留母版后，在图库的「底片与材料」页点「回收负片」，可透射扫描或再曝光。","Keep the master and open Library → Film & sheets → Recovered to scan or print from the negative.")
        choice.glassNegative -> t("玻璃负片可透射观看，也可转印到相纸。","View the glass negative by transmission or print onto paper.")
        choice.negativeResponse -> t("这种材料受光后形成负像。","This stock gives a negative image.")
        else -> t("这种材料可直接形成正像。","This stock gives a positive image.")
    }
    return listOfNotNull(response, if(choice.negativeResponse)
        t("初始曝光反相只改变第一次受光，取景保持正常。开启可直接出正像，关闭后可从图库转印。","Initial inversion leaves the finder unchanged. Turn it on for a positive, or off to print a negative later.") else null,
        when {
            choice.usesPack -> t("拍立得和撕拉片各用一盒。拍完或在拍摄页卸盒后可换款。每次拍摄成功消耗一张，试印和保存不扣张。","Instant and peel-apart films have separate packs. Finish or unload a pack on the Camera page to change stock. Each successful capture uses one sheet. Proofs and saves do not use more.")
            choice.canChangeWhileShooting -> t("点快门左侧的叠片图标，横滑样张切换本类款式。","Tap the stacked sheets left of the shutter and scroll the strip to switch within this family.")
            else -> t("先选款再进入取景。需要换款时点返回。","Choose stock before shooting. Go back to switch stock.")
        },
        t("在拍摄页设置采集与出片选项，点「拍摄」核对。最大尺寸跟随镜头，指定尺寸保持不变。取景时在快门上方调 EV 和倍率，右侧滑钮切换框线。","Choose capture and print options on the Camera page. Tap Shoot to review. Maximum size follows the lens. Specific dimensions stay fixed. Adjust EV and zoom above the shutter and change guides on the right."),
        t("默认先试印，再用原件正式出片。开启后台处理后，按快门直接排队，原件存好即可继续拍摄。每张按拍摄时的设置依次存入应用图库。","Normally you proof before saving. With background printing on, the shutter queues a print. Shoot again once the original is stored. Prints use their own settings in capture order."),
        t("可以离开相机。暂停或中断后，在拍摄页继续队列。","You can leave the camera. Resume paused or interrupted prints from the Camera page."),
        t("保留母版可继续转印、导出材料或倾斜观片。","Keep the master for further printing, material export or tilt viewing.")
    ).joinToString("\n\n")
}
