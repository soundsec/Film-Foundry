package com.filmfoundry.app.ui

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import com.filmfoundry.platform.SheetCapture
import com.filmfoundry.interchange.FrameExposure
import android.graphics.Color
import com.filmfoundry.workflow.SheetSize
import com.filmfoundry.app.session.ProcessingWork
import com.filmfoundry.app.session.SheetProcessing
import com.filmfoundry.platform.SheetQueue
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.app.AlertDialog
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.filmfoundry.app.session.CameraSounds
import com.filmfoundry.platform.SingleStillCamera
import com.filmfoundry.platform.AndroidStorageAdapter
import com.filmfoundry.platform.PrivateScanStore
import com.filmfoundry.workflow.MaterialPicture
import com.filmfoundry.platform.TransferFunctions
import com.filmfoundry.workflow.ExperimentalMaterialShot
import com.filmfoundry.workflow.StillPixels
import java.util.concurrent.Executors

/** Manual proofs and queued stills share the same finder and source-to-print path. */
class ExperimentalMaterialActivity : ComponentActivity() {
    companion object {
        const val CHOICE="sheet_choice"
        const val OUTPUT_EDGE="sheet_output_edge"
        const val KEEP_MASTER="sheet_keep_master"
    }
    private val selection by lazy { SheetSelection(this) }
    override fun attachBaseContext(newBase: android.content.Context) = super.attachBaseContext(MobileLanguages.configured(newBase))
    private val words by lazy { MobileLanguages.forContext(this) }
    private val worker = Executors.newSingleThreadExecutor()
    private val sounds by lazy { CameraSounds.get(this) }
    private lateinit var camera: SingleStillCamera
    private lateinit var finder: SheetFinder
    private lateinit var stillView: ImageView
    private lateinit var peelView: ImageView
    private var peelStart = 0f
    private var peelOrigin = 0f
    private lateinit var shutter: Button
    private lateinit var status: TextView
    private lateinit var choices: Button
    private lateinit var proofHelp: Button
    private lateinit var variants: LinearLayout
    private lateinit var optionsButton: Button
    private lateinit var overlay: android.widget.PopupWindow
    private lateinit var proofDock: LinearLayout
    private lateinit var proofStock: TextView
    private fun expandOptions(open: Boolean,stocks: Boolean=false) {
        if(open) finder.closeQuickControls()
        val settings=open && !stocks
        optionsButton.isSelected=settings
        choices.isSelected=open && stocks
        finder.options.visibility=if(settings && captured==null) View.VISIBLE else View.GONE
        variants.visibility=if(open && stocks) View.VISIBLE else View.GONE
        if(!stocks) variants.removeAllViews()
        if(open) {
            val anchor=optionsButton.parent as View
            val content=overlay.contentView
            content.scrollTo(0,0)
            overlay.width=minOf(dp(480),anchor.width-dp(16))
            // Position by the bottom of the live/proof controls, independent of navigation insets.
            val point=IntArray(2)
            anchor.getLocationInWindow(point)
            // The popup is measured independently of the preview.
            val y=point[1]+anchor.height
            content.measure(View.MeasureSpec.makeMeasureSpec(overlay.width,View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(anchor.height,View.MeasureSpec.AT_MOST))
            overlay.height=content.measuredHeight
            overlay.showAtLocation(anchor,Gravity.TOP or Gravity.CENTER_HORIZONTAL,0,y-overlay.height)
        } else overlay.dismiss()
    }

    private fun openStocks() {
        if(busy) return
        val choice=ExperimentalMaterialShot.choice(selected)
        if(!choice.canChangeWhileShooting) { showSheetHelp();return }
        SheetChooser(this).showStrip(variants,choice) { item ->
            expandOptions(false)
            selectSheet(item)
        }
        expandOptions(true,stocks=true)
    }
    private lateinit var processButton: Button
    private lateinit var retakeButton: Button
    private lateinit var saveButton: Button
    private val gallery by lazy { PrivateScanStore(AndroidStorageAdapter(applicationContext)) }
    private val saving = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() = cancelPrint()
    }
    private var sourcePreview: Bitmap?=null
    private data class Exposure(val choice: String,val seed: Long,val inverted: Boolean)
    private var finishedPhoto: Exposure?=null
    private var original: SheetCapture?=null
    private var observer: (()->Unit)?=null
    private var archived=false
    private val cancelled=java.util.concurrent.atomic.AtomicBoolean()
    private val edge by lazy { intent.getIntExtra(OUTPUT_EDGE,SheetSize.DEFAULT_EDGE)
        .takeIf { it in listOf(1280,SheetSize.DEFAULT_EDGE,SheetSize.MAX_EDGE) } ?: SheetSize.DEFAULT_EDGE }
    private val keepMaster by lazy { intent.getBooleanExtra(KEEP_MASTER,true) }
    private val backgroundPrint by lazy { selection.background(ExperimentalMaterialShot.choice(selected)) }
    private var products: com.filmfoundry.interchange.MaterialProducts?=null
    private var savedPlate: com.filmfoundry.platform.SavedScan?=null
    private lateinit var viewPlate: Button

    private fun clearPlate() {
        products=null;savedPlate=null
        viewPlate.visibility=View.GONE
    }
    private var selected = ExperimentalMaterialShot.choices.first().id
    private var box: SheetBox?=null
    private val exhausted get()=box?.pack?.remaining==0
    private var captured: StillPixels? = null
    private var busy=false
        set(value) {
            field=value
            for(view in listOf(choices,processButton,retakeButton))
                view.isEnabled=!value
            if(!saving.isEnabled) saveButton.isEnabled=!value
        }
    private var resumed = false
    private var permissionRequested=false
    private val retryBind = Runnable { bindCamera() }

    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) bindCamera() else {
            shutter.isEnabled=true
            status.text=text("拍摄需要相机权限，点快门重试","Camera permission needed. Tap the shutter to retry.")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        requestWindowFeature(android.view.Window.FEATURE_NO_TITLE)
        super.onCreate(savedInstanceState)
        selected=intent.getStringExtra(CHOICE)?.takeIf { ExperimentalMaterialShot.pageOf(it)>0 } ?: selected
        val stockChoice=ExperimentalMaterialShot.choice(selected)
        box=SheetBox.active(this,stockChoice)
        val setup=SheetCameraSetup.read(intent)
        if(setup==null || (stockChoice.usesPack && (box?.pack?.choiceId!=selected || box?.id!=intent.getStringExtra("pack_id")))) {
            finish();return
        }
        onBackPressedDispatcher.addCallback(this,object: OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if(busy || finder.closeQuickControls()) return
                if(overlay.isShowing) { expandOptions(false);return }
                confirmLeavingProof { finish() }
            }
        })
        onBackPressedDispatcher.addCallback(this, saving)
        camera = SingleStillCamera(this, this)
        SheetProcessing.initialize(this)
        val root=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setBackgroundColor(Color.BLACK) }
        val picture=FrameLayout(this)
        root.addView(picture,LinearLayout.LayoutParams(-1,0,1f))
        val bottom=LinearLayout(this).apply {
            setBackgroundColor(0xFA131915.toInt());isClickable=true
            orientation=LinearLayout.VERTICAL
            setPadding(dp(12),dp(4),dp(12),dp(8))
        }
        status=TextView(this).apply {
            setTextColor(Color.WHITE);gravity=Gravity.CENTER;textSize=13f;reserveLines(2,text("拍摄状态","Capture status"))
        }
        root.addView(status,LinearLayout.LayoutParams(-1,-2))
        finder=SheetFinder(this,camera,{ resumed && !busy && captured==null && !exhausted && !isDestroyed && !isFinishing },
            { status.text=it.ifEmpty { queueText() } },{ shutter.isEnabled=!it && !busy && !exhausted },::showSheetHelp,setup)
        stillView = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_CENTER; visibility = View.GONE }
        peelView = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER; visibility = View.GONE
            setOnTouchListener { view, event -> peel(view, event) }
        }
        picture.addView(finder,FrameLayout.LayoutParams(-1,-1))
        // Proof tools have their own fixed space. Saving, peeling and viewing never resize the image.
        for(view in listOf(stillView,peelView)) picture.addView(view,FrameLayout.LayoutParams(-1,-1).apply {
            topMargin=dp(56);bottomMargin=dp(222)
        })
        fun action(zh: String,en: String,primary: Boolean=false,run: ()->Unit)=Button(this).apply {
            finderButton(primary)
            text=text(zh,en)
            setOnClickListener { run() }
        }
        val back=action("","") { onBackPressedDispatcher.onBackPressed() }.apply {
            contentDescription=text("返回","Back")
            foreground=android.graphics.drawable.LayerDrawable(arrayOf(
                NavigationIconDrawable(NavigationIcon.BACK,textColors),foreground))
        }
        picture.addView(back,FrameLayout.LayoutParams(dp(48),dp(48),Gravity.START or Gravity.TOP).apply {
            marginStart=dp(6);topMargin=dp(4)
        })
        fun row()=LinearLayout(this).apply {
            gravity=Gravity.CENTER
            bottom.addView(this,LinearLayout.LayoutParams(-1,-2))
        }
        fun LinearLayout.cell(view: View,weight: Float=1f)=addView(view,LinearLayout.LayoutParams(0,-1,weight))
        fun side(button: Button,gravity: Int) {
            picture.addView(button,FrameLayout.LayoutParams(dp(48),dp(48),gravity or Gravity.BOTTOM).apply {
                setMargins(dp(16),0,dp(16),dp(18))
            })
        }
        choices=action("","",run=::openStocks).apply { sheetIcon(SheetIcon.STOCK,iconOnly=true) }
        side(choices,Gravity.START)
        optionsButton=action("","") { if(!busy) expandOptions(true) }.apply {
            sheetIcon(SheetIcon.OPTIONS)
            contentDescription=text("框线","Guides")
            tooltipText=contentDescription
        }
        side(optionsButton,Gravity.END)
        proofHelp=action("?","?",run=::showSheetHelp).apply {
            contentDescription=text("材料与拍摄说明","Material and shooting help")
            visibility=View.GONE
            compactGlyph()
        }
        picture.addView(proofHelp,FrameLayout.LayoutParams(dp(48),dp(48),Gravity.TOP or Gravity.END).apply {
            marginEnd=dp(6);topMargin=dp(4)
        })
        proofStock=TextView(this).apply {
            gravity=Gravity.CENTER;setTextColor(Color.WHITE);visibility=View.GONE
            setLines(2);ellipsize=android.text.TextUtils.TruncateAt.END
            setAutoSizeTextTypeUniformWithConfiguration(10,17,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        }
        picture.addView(proofStock,FrameLayout.LayoutParams(-1,dp(52),Gravity.BOTTOM).apply {
            setMargins(dp(72),0,dp(72),dp(16))
        })
        val close=action("×","×") { expandOptions(false) }.apply {
            compactGlyph()
            contentDescription=text("收起菜单","Close menu")
        }
        val stripRow=row()
        variants=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL }
        stripRow.addView(variants,LinearLayout.LayoutParams(0,-2,1f))
        stripRow.addView(close,LinearLayout.LayoutParams(dp(48),dp(48)))
        bottom.addView(finder.options,LinearLayout.LayoutParams(-1,-2))
        proofDock=LinearLayout(this).apply {
            orientation=LinearLayout.VERTICAL
            visibility=View.GONE
            setPadding(dp(10),0,dp(10),0)
        }
        picture.addView(proofDock,FrameLayout.LayoutParams(-1,dp(150),Gravity.BOTTOM).apply { bottomMargin=dp(72) })
        val actions=LinearLayout(this)
        proofDock.addView(actions,LinearLayout.LayoutParams(-1,dp(50)))
        retakeButton=action("重拍","Retake") { confirmLeavingProof { live() } }.apply { visibility=View.GONE }
        processButton=action("试印","Proof",true) { process() }.apply { visibility=View.GONE }
        shutter=Button(this).apply {
            contentDescription=text("快门","Shutter")
            setOnClickListener { shoot() }
        }
        actions.cell(retakeButton)
        finder.mountShutter(shutter)
        actions.cell(processButton)
        viewPlate=Button(this).apply {
            finderButton()
            text=text("银版观片","View plate")
            visibility=View.GONE
            setOnClickListener {
                if(!busy) {
                    val current=products
                    val saved=savedPlate
                    if(current!=null || saved!=null) SilverPlateDialog(this@ExperimentalMaterialActivity).show {
                        current ?: gallery.readSilverPlate(checkNotNull(saved))
                    }
                }
            }
        }
        proofDock.addView(viewPlate,LinearLayout.LayoutParams(-1,dp(50)))
        saveButton=action("保存到图库","Save to library",true) {
            when {
                saving.isEnabled -> cancelPrint()
                backgroundPrint -> queueProof()
                else -> savePhoto()
            }
        }
        proofDock.addView(saveButton,LinearLayout.LayoutParams(-1,dp(50)))
        for(button in listOf(retakeButton,processButton,viewPlate,saveButton)) {
            button.maxLines=1;button.ellipsize=android.text.TextUtils.TruncateAt.END
            button.setAutoSizeTextTypeUniformWithConfiguration(10,14,1,android.util.TypedValue.COMPLEX_UNIT_SP)
        }
        val tools=android.widget.ScrollView(this).apply {
            addView(bottom)
            isFillViewport=false
        }
        overlay=android.widget.PopupWindow(tools,-2,-2,true).apply {
            isOutsideTouchable=true
            setBackgroundDrawable(android.graphics.drawable.ColorDrawable(Color.TRANSPARENT))
            elevation=dp(8).toFloat()
            setOnDismissListener {
                choices.isSelected=false
                optionsButton.isSelected=false
                variants.removeAllViews()
            }
        }
        expandOptions(false)
        root.setOnApplyWindowInsetsListener { v,insets ->
            @Suppress("DEPRECATION")
            v.setPadding(insets.systemWindowInsetLeft,insets.systemWindowInsetTop,insets.systemWindowInsetRight,insets.systemWindowInsetBottom)
            insets
        }
        setContentView(root)
        paintPrintAction()
        paintChoices()
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if(isFinishing || captured!=null || busy) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) bindCamera()
        else if(!permissionRequested) {
            permissionRequested=true
            permission.launch(Manifest.permission.CAMERA)
        }
        window.decorView.postDelayed(retryBind, 400)
    }

    override fun onPause() {
        resumed = false
        if(::overlay.isInitialized) overlay.dismiss()
        window.decorView.removeCallbacks(retryBind)
        sounds.cancelPending()
        if(::finder.isInitialized) releaseCamera()
        super.onPause()
    }

    override fun onDestroy() {
        cancelled.set(true)
        worker.shutdownNow()
        original?.close()
        original=null
        super.onDestroy()
    }

    private fun releaseCamera()=finder.release()

    private fun bindCamera() {
        if(ContextCompat.checkSelfPermission(this,Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED) finder.bind()
    }

    private fun queueText(): String {
        val count=SheetProcessing.count
        return listOfNotNull(
            if(selection.inverted(ExperimentalMaterialShot.choice(selected))) text("反相","Inverted") else null,
            if(backgroundPrint) text("后台","Background") else null,
            when {
                count==0 -> null
                SheetProcessing.active -> text("剩余 ","Remaining ")+count
                else -> text("已暂停 ","Paused ")+count
            }
        ).joinToString("  ·  ")
    }

    override fun onStart() {
        super.onStart()
        if(isFinishing) return
        observer=ProcessingWork.observe {
            if(!busy) {
                if(captured==null && finder.ready) status.text=queueText()
                paintPrintAction()
            }
        }
    }

    override fun onStop() {
        observer?.invoke()
        observer=null
        super.onStop()
    }

    private fun paintPrintAction() {
        if(saving.isEnabled) return
        val bg=backgroundPrint
        if(finder.ready && captured==null && !busy) status.text=queueText()
        saveButton.text=when {
            bg -> text("加入出片队列","Queue print")
            SheetProcessing.active -> text("等待后台出片","Waiting for queue")
            else -> text("保存到图库","Save to library")
        }
        saveButton.isEnabled=!busy && (bg || !SheetProcessing.active)
        saveButton.visibility=if(!archived && captured!=null && peelView.visibility!=View.VISIBLE &&
            (finishedPhoto!=null || bg)) View.VISIBLE else View.GONE
    }

    private fun exposure()=Exposure(selected,System.currentTimeMillis() and 0x7fffffff,
        selection.inverted(ExperimentalMaterialShot.choice(selected)))

    private fun options(shot: Exposure)=SheetQueue.Options(shot.choice,shot.seed,shot.inverted,edge,keepMaster)

    private fun queueProof() {
        if(busy || archived || peelView.visibility==View.VISIBLE) return
        val source=original ?: return
        val settings=options(finishedPhoto ?: exposure())
        original=null
        busy=true
        enqueue(source,settings)
    }

    private fun enqueue(shot: SheetCapture,settings: SheetQueue.Options) {
        val proof=captured!=null
        SheetProcessing.enqueue(applicationContext,shot,settings) complete@{ error ->
            if(isDestroyed || isFinishing) {
                if(error!=null) shot.close()
                return@complete
            }
            if(error==null) {
                if(proof) live() else {
                    if(exhausted) { finish();return@complete }
                    busy=false
                    shutter.isEnabled=true
                    status.text=queueText()
                    if(resumed && !finder.ready) bindCamera()
                }
            } else if(proof) {
                original=shot
                busy=false
                paintPrintAction()
                status.text=text("未入队，请检查空间后重试","Not queued. Check storage and retry.")
            } else {
                // Retain a failed handoff as a normal foreground proof so it can be retried.
                worker.execute {
                    try { previewShot(shot,true) } catch(problem: Throwable) {
                        shot.close()
                        runOnUiThread { if(!isDestroyed) fail(problem) }
                    }
                }
            }
        }
    }

    private fun previewShot(shot: SheetCapture,retry: Boolean=false) {
        val volume=shot.preview()
        val display=materialPictureBitmap(volume)
        runOnUiThread {
            if(isDestroyed || isFinishing) { shot.close();display.recycle() }
            else {
                original=shot
                showCapture(volume,display)
                if(retry) status.text=text("未入队，请检查空间后重试","Not queued. Check storage and retry.")
            }
        }
    }

    private fun shoot() {
        if(exhausted || busy || captured!=null) return
        if(!finder.ready) {
            if(ContextCompat.checkSelfPermission(this,Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
                permission.launch(Manifest.permission.CAMERA)
            else bindCamera()
            return
        }
        finder.closeQuickControls()
        val request=if(backgroundPrint) options(exposure()) else null
        busy=true
        shutter.isEnabled=false
        sounds.playShutter(null)
        status.text=text("正在拍摄…","Taking the photo…")
        val loaded=box
        val stock=ExperimentalMaterialShot.choice(selected)
        val setup=finder.currentSetup()
        camera.take(worker,setup.aspect,{ shot ->
            if(loaded!=null) {
                val updated=loaded.expose(applicationContext,stock,setup)
                runOnUiThread {
                    box=updated
                    if(!isDestroyed && !isFinishing) paintChoices()
                }
            }
            if(request==null) previewShot(shot)
            else runOnUiThread { enqueue(shot,request) }
        },{ error -> runOnUiThread { if(!isDestroyed) fail(error) } })
    }

    private fun showCapture(volume: StillPixels,display: Bitmap) {
        busy = false
        releaseCamera()
        window.decorView.removeCallbacks(retryBind)
        captured = volume
        archived=false
        expandOptions(false)
        optionsButton.visibility=View.GONE
        proofDock.visibility=View.VISIBLE
        proofStock.visibility=View.VISIBLE
        sourcePreview=display
        stillView.setImageBitmap(display)
        stillView.visibility = View.VISIBLE
        finder.visibility=View.GONE
        proofHelp.visibility=View.VISIBLE
        shutter.visibility = View.GONE
        choices.visibility = View.VISIBLE
        processButton.visibility = View.VISIBLE
        retakeButton.visibility = View.VISIBLE
        status.text=FrameExposure.summary(original?.capture)
        paintPrintAction()
    }

    private fun process() {
        val source = captured ?: return
        if (busy) return
        busy = true
        archived=false
        expandOptions(false)
        status.text = text("正在处理…", "Processing…")
        val choice = selected
        val invert=selection.inverted(ExperimentalMaterialShot.choice(choice))
        finishedPhoto = null
        clearPlate()
        saveButton.visibility = View.GONE
        peelView.animate().cancel()
        peelView.visibility = View.GONE
        val seed = System.currentTimeMillis() and 0x7fffffff
        worker.execute {
            runCatching {
                val result=ExperimentalMaterialShot.develop(source,choice,seed,invert)
                val print=materialPictureBitmap(result.image)
                val cover=result.peelSheet?.let(::materialPictureBitmap)
                runOnUiThread { if(!isDestroyed) showResult(Exposure(choice,seed,invert),result,print,cover) }
            }.onFailure { error -> runOnUiThread { if (!isDestroyed) fail(error) } }
        }
    }

    private fun showResult(exposure: Exposure,result: MaterialPicture,print: Bitmap,cover: Bitmap?) {
        val choice=exposure.choice
        busy = false
        stillView.setImageBitmap(print)
        finishedPhoto=exposure
        products=result.silverPlate
        viewPlate.visibility=if(result.silverPlate!=null) View.VISIBLE else View.GONE
        if (cover != null) {
            peelView.setImageBitmap(cover)
            peelView.translationY = 0f
            peelView.visibility = View.VISIBLE
            status.text = text("按住负片向上揭开", "Drag the negative upward to peel it off")
        } else {
            peelView.visibility = View.GONE
            status.text=if(ExperimentalMaterialShot.choice(choice).negativeResponse && !selection.inverted(ExperimentalMaterialShot.choice(choice)))
                text("负像试印","Negative proof") else text("试印完成","Proof ready")
        }
        paintPrintAction()
    }

    private fun cancelPrint() {
        cancelled.set(true)
        saveButton.isEnabled=false
        status.text=text("正在取消出片…","Cancelling print…")
    }

    private fun savePhoto() {
        val exposure=finishedPhoto ?: return
        val source=original ?: return
        if(busy || archived || SheetProcessing.active || peelView.visibility==View.VISIBLE) return
        val print=source.print(edge,exposure.choice,exposure.seed,exposure.inverted)
        busy = true
        val keep=keepMaster
        cancelled.set(false)
        saving.isEnabled = true
        saveButton.text=text("取消出片","Cancel print")
        status.text=text("按原图正式出片…","Printing from capture…")
        worker.execute {
            val attempt = runCatching {
                var percent=-1
                gallery.savePrint(print,check={
                    if(cancelled.get() || Thread.currentThread().isInterrupted) throw InterruptedException()
                },keepMaster=keep) { value ->
                    if(value!=percent) {
                        percent=value
                        runOnUiThread { if(!isDestroyed && !cancelled.get()) status.text=text("正在出片 ","Printing ")+"$value%" }
                    }
                }
            }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                saving.isEnabled = false
                busy=false
                attempt.onSuccess {
                    archived=true
                    finishedPhoto = null
                    savedPlate=it.takeIf { saved -> saved.hasSilverPlate }
                    products=null
                    if(savedPlate==null) viewPlate.visibility=View.GONE
                    saveButton.visibility=View.GONE
                    setResult(RESULT_OK)
                    status.text=(if(keep) text("已保存成片和母版","Image and master saved")
                        else text("已保存成片和来源","Image and history saved"))+" · ${it.width} × ${it.height}"
                }.onFailure {
                    saveButton.isEnabled = true
                    status.text=if(cancelled.get()) text("已取消，可重新保存。","Cancelled. Ready to save again.")
                    else text("未保存。请检查可用空间，也可调低出片尺寸后重试。","Save failed. Check free space or choose a smaller print and retry.")
                }
                paintPrintAction()
            }
        }
    }

    private fun peel(view: View, event: android.view.MotionEvent): Boolean {
        if (view.visibility != View.VISIBLE) return false
        when (event.actionMasked) {
            android.view.MotionEvent.ACTION_DOWN -> { peelStart = event.rawY; peelOrigin = view.translationY; return true }
            android.view.MotionEvent.ACTION_MOVE -> {
                view.translationY = (peelOrigin + event.rawY - peelStart).coerceAtMost(0f)
                return true
            }
            android.view.MotionEvent.ACTION_UP, android.view.MotionEvent.ACTION_CANCEL -> {
                val off = -view.translationY > view.height * 0.45f
                view.animate().translationY(if (off) -view.height.toFloat() else 0f).setDuration(180).withEndAction {
                    if (off) {
                        view.visibility = View.GONE
                        status.text=text("已揭开","Peeled")
                        paintPrintAction()
                    }
                }
                return true
            }
        }
        return false
    }

    private fun confirmLeavingProof(leave: ()->Unit) {
        if(captured==null || archived) { leave();return }
        AlertDialog.Builder(this).setTitle(text("放弃未保存的照片？","Discard unsaved photo?"))
            .apply { if(box!=null) setMessage(text("已曝光的相纸不会退回盒内。","An exposed sheet cannot be returned to the pack.")) }
            .setNegativeButton(android.R.string.cancel,null)
            .setPositiveButton(text("放弃","Discard")) { _,_->leave() }.show()
    }

    private fun live() {
        if(exhausted) { finish();return }
        busy = false
        captured = null
        original?.close()
        original=null
        archived=false
        sourcePreview=null
        finishedPhoto = null
        clearPlate()
        saveButton.visibility = View.GONE
        peelView.animate().cancel()
        stillView.setImageDrawable(null)
        peelView.setImageDrawable(null)
        stillView.visibility = View.GONE
        peelView.visibility = View.GONE
        peelView.translationY = 0f
        optionsButton.visibility=View.VISIBLE
        proofDock.visibility=View.GONE
        proofStock.visibility=View.GONE
        expandOptions(false)
        finder.visibility=View.VISIBLE
        proofHelp.visibility=View.GONE
        shutter.visibility = View.VISIBLE
        shutter.isEnabled = !exhausted
        choices.visibility = View.VISIBLE
        processButton.visibility = View.GONE
        retakeButton.visibility = View.GONE
        status.text=queueText()
        paintPrintAction()
        bindCamera()
    }

    private fun fail(error: Throwable) {
        busy = false
        shutter.isEnabled = true
        if(!exhausted && resumed && captured==null && !finder.ready) bindCamera()
        paintPrintAction()
        val reason=error.message ?: text("处理没有完成", "Processing did not finish")
        status.text=if(captured==null && finder.format!="jpeg") finder.format+" · "+reason else reason
    }

    private fun showSheetHelp() {
        AlertDialog.Builder(this).setTitle(proofStock.text)
            .setMessage(sheetHelp(this,ExperimentalMaterialShot.choice(selected)))
            .setPositiveButton(android.R.string.ok,null).show()
    }

    private fun selectSheet(item: ExperimentalMaterialShot.Choice) {
        val current=ExperimentalMaterialShot.choice(selected)
        if(!current.canChangeWhileShooting || current.familyId!=item.familyId) return
        if(busy || item.id==selected) return
        selected=item.id
        selection.select(item)
        paintChoices()
        resetResult()
    }

    private fun resetResult() {
        sourcePreview?.let { source ->
            // A newly selected stock has no processed picture yet.
            finishedPhoto=null
            archived=false
            clearPlate()
            saveButton.visibility=View.GONE
            peelView.animate().cancel()
            peelView.setImageDrawable(null)
            peelView.visibility=View.GONE
            stillView.setImageBitmap(source)
            status.text=""
            paintPrintAction()
        }
    }

    private fun paintChoices() {
        val choice = ExperimentalMaterialShot.choices.first { it.id == selected }
        val name=text(choice.zh,choice.en)+box?.pack?.let { " · ${it.remaining}/${it.capacity}" }.orEmpty()
        finder.stock(name)
        proofStock.text=name
        choices.contentDescription=name+if(choice.canChangeWhileShooting) text("，选择款式",", choose stock")
            else text("，材料说明",", stock information")
        choices.tooltipText=choices.contentDescription
        if(box!=null) retakeButton.text=if(exhausted) text("返回选材","Back to stocks") else text("下一张","Next sheet")
        if(finder.ready && captured==null && !busy) status.text=queueText()
    }

    private fun text(zh: String, en: String) = words.text(zh,en)
    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
}

internal fun materialPictureBitmap(volume: StillPixels): Bitmap {
    val pixels = IntArray(volume.width * volume.height)
    val rgb = volume.values
    for (i in pixels.indices) {
        val r = TransferFunctions.sheetByte(rgb[i * 3]); val g = TransferFunctions.sheetByte(rgb[i * 3 + 1]); val b = TransferFunctions.sheetByte(rgb[i * 3 + 2])
        pixels[i] = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
    }
    return Bitmap.createBitmap(pixels, volume.width, volume.height, Bitmap.Config.ARGB_8888)
}
