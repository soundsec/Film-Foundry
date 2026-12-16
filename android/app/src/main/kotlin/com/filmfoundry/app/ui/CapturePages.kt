package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.Context
import android.graphics.Rect
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.widget.*
import com.filmfoundry.workflow.ExperimentalMaterialShot as Sheets
import com.filmfoundry.app.session.SheetProcessing
import kotlin.math.abs

/** Ignore multi-touch, vertical drags and short movements used to focus. */
internal class CameraSwipe(context: Context,private val move: (Int)->Unit) {
    private val slop=ViewConfiguration.get(context).scaledTouchSlop
    private val distance=maxOf(3f*slop,52f*context.resources.displayMetrics.density)
    private var x=0f
    private var y=0f
    private var tracking=false
    fun track(e: MotionEvent,enabled: Boolean=true): Boolean {
        if(e.actionMasked==MotionEvent.ACTION_DOWN) {
            tracking=enabled;x=e.rawX;y=e.rawY
            return false
        }
        if(!enabled || e.pointerCount!=1 || e.actionMasked==MotionEvent.ACTION_CANCEL) tracking=false
        if(!tracking) return false
        val dx=e.rawX-x;val dy=abs(e.rawY-y)
        if(dy>slop && dy>=abs(dx)) tracking=false
        val horizontal=tracking && abs(dx)>slop && abs(dx)>dy*1.6f
        if(e.actionMasked==MotionEvent.ACTION_UP) {
            tracking=false
            if(horizontal && abs(dx)>=distance) move(if(dx<0f) 1 else -1)
        }
        return horizontal
    }
}

/** Shared selection only. The roll, source photograph and shutter state have different owners. */
internal class SheetSelection(private val context: Context) {
    private val prefs=context.getSharedPreferences("camera_pages",Context.MODE_PRIVATE)
    private val inversion="negative_initial_inverted"
    init {
        // Preserve the active stock's old setting. A positive stock never changes the shared preference.
        if(!prefs.contains(inversion)) {
            val current=prefs.getString("current",null)
            val legacy=Sheets.choices.filter { it.negativeResponse && prefs.contains("invert:"+it.id) }
            val prior=legacy.firstOrNull { it.id==current } ?: legacy.firstOrNull()
            if(prior!=null) prefs.edit().putBoolean(inversion,prefs.getBoolean("invert:"+prior.id,true)).apply()
        }
    }
    val page get()=Sheets.pageOf(prefs.getString("current",null))
    private fun backgroundKey(choice:Sheets.Choice) =
        if(choice.usesPack) "background_print:"+choice.familyId else "background_print"
    fun background(choice:Sheets.Choice)=prefs.getBoolean(backgroundKey(choice),prefs.getBoolean("background_print",false))
    fun background(choice:Sheets.Choice,value:Boolean) {
        prefs.edit().putBoolean(backgroundKey(choice),value).apply()
    }
    fun choice(page: Int): Sheets.Choice {
        val group=Sheets.families[page-1]
        val last=SheetBox.active(context,group.first())?.pack?.choiceId ?: prefs.getString(group.first().familyId,null)
        return group.firstOrNull { it.id==last } ?: group.first()
    }
    fun inverted(choice: Sheets.Choice)=choice.negativeResponse && prefs.getBoolean(inversion,true)
    fun inverted(choice: Sheets.Choice,value: Boolean) {
        if(choice.negativeResponse) prefs.edit().putBoolean(inversion,value).apply()
    }
    fun select(choice: Sheets.Choice?) {
        val edit=prefs.edit().putString("current",choice?.id)
        if(choice!=null) edit.putString(choice.familyId,choice.id)
        edit.apply()
    }
}

internal class CapturePages(context: Context,private val shell: MobileShell,roll: LinearLayout): LinearLayout(context) {
    private val selection=SheetSelection(context)
    private val film=ScrollView(context).apply { isFillViewport=true;addView(roll) }
    private val stocks=LinearLayout(context).apply { orientation=VERTICAL }
    private val sheets=ScrollView(context).apply { addView(stocks) }
    private val titles=listOf(shell.copy("胶卷","Roll film"))+Sheets.families.map {
        shell.copy(it.first().familyName(true),it.first().familyName(false))
    }
    private val title=Button(context).apply {
        tag="detail_toggle";shell.styleButton(this)
        textSize=17f;setTextColor(shell.ink);gravity=android.view.Gravity.CENTER
        reserveLines(1);setAutoSizeTextTypeUniformWithConfiguration(11,17,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        setOnClickListener {
            AlertDialog.Builder(context).setTitle(shell.copy("切换拍摄页","Switch camera page"))
                .setSingleChoiceItems(titles.toTypedArray(),index) { dialog,page ->
                    dialog.dismiss()
                    if(page!=index) showPage(page)
                }.show()
        }
    }
    private val previous=Button(context)
    private val next=Button(context)
    private var index=0
    var openSheet: (String)->Unit={}
    private val swipe=CameraSwipe(context) { showPage(index+it) }
    private var paging=false
    private val hit=Rect()
    private val retryRow=LinearLayout(context)
    private val queueLine=LinearLayout(context).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
    private val chooser=SheetChooser(context)
    val setup=SheetSetupPanel(context,shell)
    fun confirm(choice:Sheets.Choice,start:(SheetCameraSetup,SheetBox?,Int,Boolean)->Unit) {
        if(index>0 && choice.id==selection.choice(index).id) setup.confirm(choice,selection,start)
    }
    private val stockButton=Button(context)
    private val unload=Button(context)
    private val helpButton=Button(context)
    private val variants=LinearLayout(context).apply { orientation=VERTICAL }
    private val inverse=CheckBox(context)
    private val backgroundPrint=CheckBox(context)
    private var shootButton: Button?=null
    private val queueStatus=TextView(context).apply {
        gravity=android.view.Gravity.CENTER
        setTextColor(shell.ink)
        setPadding(0,shell.dp(4),0,shell.dp(4))
        reserveLines(1,shell.copy("出片队列","Print queue"))
    }

    fun updateProcessing() {
        queueLine.visibility=if(SheetProcessing.retryable) VISIBLE else GONE
        shootButton?.isEnabled=SheetProcessing.cameraAllowed
        val count=SheetProcessing.count
        val state=if(SheetProcessing.active) shell.copy("出片中","Printing") else shell.copy("待处理","Pending")
        val label="${index+1} / ${titles.size}   ${titles[index]}"+
            if(count>0 && !SheetProcessing.retryable) "  ·  $state $count" else ""
        title.text="$label  ▾"
        title.contentDescription=shell.copy("切换拍摄页","Switch camera page")+" · "+label
        if(SheetProcessing.retryable) queueStatus.text="$state · $count  ${SheetProcessing.message}"
    }

    init {
        orientation=VERTICAL
        val pad=shell.dp(16)
        val bar=LinearLayout(context).apply {
            gravity=android.view.Gravity.CENTER_VERTICAL
            setPadding(pad,shell.dp(4),pad,shell.dp(4))
        }
        for(button in listOf(previous,next)) {
            button.tag="pager_arrow"
            shell.styleButton(button)
        }
        bar.addView(previous,LayoutParams(shell.dp(48),shell.dp(48)))
        bar.addView(title,LayoutParams(0,shell.dp(48),1f).apply { marginStart=shell.dp(6);marginEnd=marginStart })
        bar.addView(next,LayoutParams(shell.dp(48),shell.dp(48)))
        bar.addView(helpButton.apply {
            text="?";tag="page_help";shell.styleButton(this)
        },LayoutParams(shell.dp(48),shell.dp(48)).apply { marginStart=shell.dp(6) })
        previous.text="‹";next.text="›"
        previous.setOnClickListener { showPage(index-1) }
        next.setOnClickListener { showPage(index+1) }
        shell.decorate(queueStatus)
        queueLine.addView(queueStatus,LayoutParams(0,-1,1f))
        shell.action(retryRow,"继续队列","Resume queue",true) {
            if(SheetProcessing.retryable) SheetProcessing.retry(context)
        }.layoutParams=LayoutParams(0,-1,1f)
        shell.action(retryRow,"放弃第一张","Discard first") {
            AlertDialog.Builder(context).setMessage(shell.copy("删除队列中第一张未保存的原件？","Discard the first queued original?"))
                .setNegativeButton(shell.copy("取消","Cancel"),null)
                .setPositiveButton(shell.copy("放弃","Discard")) { _,_ ->
                    SheetProcessing.discard(context)
                }.show()
        }.layoutParams=LayoutParams(0,-1,1f)
        for(i in 0 until retryRow.childCount) (retryRow.getChildAt(i) as Button).apply {
            maxLines=2;setPadding(shell.dp(7),shell.dp(4),shell.dp(7),shell.dp(4))
            setAutoSizeTextTypeUniformWithConfiguration(10,14,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        }
        queueLine.addView(retryRow,LayoutParams(0,-1,3f))
        addView(queueLine,LayoutParams(-1,shell.dp(52)).apply { marginStart=pad;marginEnd=pad })
        addView(bar)
        addView(film,LayoutParams(-1,0,1f))
        stocks.setPadding(pad,shell.dp(4),pad,pad)
        shell.styleButton(stockButton)
        stockButton.sheetIcon(SheetIcon.STOCK)
        shell.fitFinderText(stockButton,16f)
        val stockRow=LinearLayout(context)
        stockRow.addView(stockButton,LayoutParams(0,shell.dp(52),1f))
        unload.text=shell.copy("卸盒","Unload")
        shell.styleButton(unload)
        shell.fitFinderText(unload,15f)
        stockRow.addView(unload,LayoutParams(shell.dp(90),shell.dp(52)).apply { marginStart=shell.dp(6) })
        stocks.addView(stockRow,LayoutParams(-1,-2))
        stocks.addView(variants,LayoutParams(-1,-2))
        stocks.addView(setup,LayoutParams(-1,-2))
        val switches=LinearLayout(context).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        stocks.addView(switches,LayoutParams(-1,-2))
        inverse.text=shell.copy("初始曝光反相","Invert exposure")
        backgroundPrint.text=shell.copy("后台处理","Background print")
        backgroundPrint.setOnClickListener {
            if(index>0) selection.background(selection.choice(index),backgroundPrint.isChecked)
        }
        for(item in listOf(inverse,backgroundPrint)) switches.addView(item,LayoutParams(0,-1,1f))
        shell.decorate(switches)
        shootButton=shell.action(stocks,"拍摄","Shoot",true) {
            if(index>0) openSheet(selection.choice(index).id)
        }.apply { sheetIcon(SheetIcon.CAMERA);layoutParams=LayoutParams(-1,-2) }
        addView(sheets,LayoutParams(-1,0,1f))
        restoreSelection()
    }

    private fun ownsDrag(v: View,x: Int,y: Int): Boolean {
        if(!v.getGlobalVisibleRect(hit) || !hit.contains(x,y)) return false
        if(v is SeekBar || v is HorizontalScrollView || v is EditText) return true
        return v is ViewGroup && (0 until v.childCount).any { ownsDrag(v.getChildAt(it),x,y) }
    }
    override fun dispatchTouchEvent(e: MotionEvent): Boolean {
        val down=e.actionMasked==MotionEvent.ACTION_DOWN
        if(down) paging=false
        val horizontal=swipe.track(e,!down || !ownsDrag(if(index==0) film else sheets,e.rawX.toInt(),e.rawY.toInt()))
        if(horizontal && !paging) {
            paging=true
            val cancel=MotionEvent.obtain(e)
            try { cancel.action=MotionEvent.ACTION_CANCEL;super.dispatchTouchEvent(cancel) } finally { cancel.recycle() }
        }
        return paging || super.dispatchTouchEvent(e) || down
    }
    fun scrollHome()=(if(index==0) film else sheets).scrollTo(0,0)
    fun restoreSelection()=showPage(selection.page)
    fun showPage(page: Int) {
        if(page !in titles.indices) return
        val old=index
        index=page
        val choice=if(page==0) null else selection.choice(page)
        selection.select(choice)
        previous.isEnabled=page>0;next.isEnabled=page<titles.lastIndex
        previous.contentDescription=titles.getOrNull(page-1) ?: shell.copy("第一页","First page")
        next.contentDescription=titles.getOrNull(page+1) ?: shell.copy("最后一页","Last page")
        film.visibility=if(page==0) VISIBLE else GONE
        sheets.visibility=if(page==0) GONE else VISIBLE
        if(choice!=null) {
            // Changing a stock should not recreate the page or reset its scroll position.
            bindStock(choice)
            if(old!=index) sheets.scrollTo(0,0)
        } else {
            helpButton.contentDescription=shell.copy("查看本页帮助","Help for this page")
            helpButton.setOnClickListener { shell.openGuide() }
        }
        updateProcessing()
        if(old!=index) {
            val visible=if(page==0) film else sheets
            visible.animate().cancel()
            visible.translationX=shell.dp(if(page>old) 32 else -32).toFloat()
            visible.animate().translationX(0f).setDuration(140).start()
        }
    }

    private fun bindStock(choice: Sheets.Choice) {
        helpButton.contentDescription=shell.copy(choice.zh,choice.en)+" · "+shell.copy("帮助","Help")
        helpButton.setOnClickListener {
            AlertDialog.Builder(context).setTitle(shell.copy(choice.zh,choice.en))
                .setMessage(sheetHelp(context,choice)).setPositiveButton(android.R.string.ok,null).show()
        }
        val box=SheetBox.active(context,choice)
        setup.bind(choice,box)
        val pack=box?.pack
        unload.visibility=if(box==null) GONE else VISIBLE
        if(pack==null) {
            unload.setOnClickListener(null)
            chooser.bind(stockButton,variants,choice) { item -> selection.select(item);bindStock(item) }
        } else {
            variants.removeAllViews();variants.visibility=GONE
            stockButton.text=shell.copy(choice.zh,choice.en)+" · ${pack.remaining}/${pack.capacity}"
            stockButton.setOnClickListener(null);stockButton.isClickable=false
            unload.setOnClickListener { confirmUnload(choice,box) }
        }
        inverse.visibility=if(choice.negativeResponse) VISIBLE else GONE
        inverse.isChecked=selection.inverted(choice)
        inverse.setOnClickListener { selection.inverted(choice,inverse.isChecked);bindStock(choice) }
        backgroundPrint.isChecked=selection.background(choice)
    }

    private fun confirmUnload(choice: Sheets.Choice,box: SheetBox) {
        val page=index
        val remaining=box.pack.remaining
        AlertDialog.Builder(context).setTitle(shell.copy(choice.zh,choice.en))
            .setMessage(shell.words.message("mobile.sheet.discard_pack","卸盒后剩余 {n} 张将作废。",
                "Discard the {n} unused sheets in this pack?","n" to remaining.toString()))
            .setNegativeButton(android.R.string.cancel,null)
            .setPositiveButton(shell.copy("卸盒换款","Unload pack")) { _,_ ->
                if(index!=page) return@setPositiveButton
                val discarded=box.discard(context,choice)
                bindStock(selection.choice(page))
                if(discarded) stockButton.performClick()
                else Toast.makeText(context,shell.copy("片盒已变化，请重新确认","Pack changed. Check again."),Toast.LENGTH_SHORT).show()
            }.show()
    }
}
