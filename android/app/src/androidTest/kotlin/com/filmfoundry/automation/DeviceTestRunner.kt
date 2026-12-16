package com.filmfoundry.automation

import android.app.Activity
import android.app.Instrumentation
import android.app.UiAutomation
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.graphics.BitmapFactory
import android.os.*
import android.opengl.EGL14 as EGL
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import com.filmfoundry.app.session.DevicePerformance
import com.filmfoundry.app.session.ViewerFrameRows
import com.filmfoundry.app.session.ViewerRowScratch
import com.filmfoundry.app.testing.AutomationFixtureActivity
import com.filmfoundry.app.ui.GalleryQuery
import com.filmfoundry.app.ui.MobileLanguages
import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import com.filmfoundry.platform.*
import com.filmfoundry.workflow.*
import kotlinx.coroutines.runBlocking
import java.io.File
import java.nio.ByteBuffer
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.Collections
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicBoolean

/** No external test libraries: the Android instrumentation process owns only synthetic fixtures. */
class DeviceTestRunner : Instrumentation() {
    private lateinit var args: Bundle
    private lateinit var report: File
    private var fixture: AutomationFixtureActivity? = null
    private val cases = mutableListOf<Map<String, Any?>>()
    private val traces = mutableListOf<Map<String, Any?>>()
    private val gpuProbes = mutableListOf<Map<String,Any?>>()
    private var gpuDriver: Map<String,Any?> = emptyMap()
    private var hardwareSelfTest: Map<String,Any?> = emptyMap()
    private var state = "running"
    private var phase = "starting"
    private val began = SystemClock.elapsedRealtime()

    override fun onCreate(arguments: Bundle?) { super.onCreate(arguments); args = arguments ?: Bundle(); start() }

    override fun onStart() {
        val runId = args.getString("run_id") ?: "run-${System.currentTimeMillis()}"
        require(runId.matches(Regex("[A-Za-z0-9_-]{1,64}")))
        val profile = args.getString("profile") ?: "quick"
        require(profile in listOf("quick", "full", "gpu_probe", "hardware_self_test", "capture_ingest", "viewer_ui", "capture_ui", "finder_layout", "scan_ui", "language_pack", "material_gallery", "sheet_queue", "sheet_preview"))
        report = File(targetContext.filesDir, "automation/results/$runId.json")
        val workspace = File(targetContext.cacheDir, "automation/$runId").canonicalFile
        var isolated: FixtureContext? = null
        var wake: PowerManager.WakeLock? = null
        try {
            wake=targetContext.getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"FilmFoundry:automation").apply {
                    setReferenceCounted(false)
                    acquire(33*60*1000L) // Bounded even if the host disconnects; normal exit releases immediately.
                }
            check(!workspace.exists()) { "Run ID already used" }
            check(workspace.mkdirs())
            isolated = FixtureContext(targetContext, workspace)
            checkpoint()
            if (profile == "sheet_preview") {
                verify("sheet_preview") { sheetPreview(isolated) }
                state="passed"
                return
            }
            if (profile == "sheet_queue") {
                verify("sheet_queue") { SheetQueueSmoke.run(isolated,workspace,::onMain) }
                state="passed"
                return
            }
            if (profile == "material_gallery") {
                val storage = AndroidStorageAdapter(isolated)
                val gallery = PrivateScanStore(storage)
                val sample = StillPixels(8, 6, FloatArray(8 * 6 * 3) { .02f + (it % 17) / 40f })
                for ((index, choice) in ExperimentalMaterialShot.choices.withIndex()) {
                    verify("library_" + choice.id) {
                        val result = ExperimentalMaterialShot.develop(sample, choice.id, 4)
                        val print = com.filmfoundry.app.ui.materialPictureBitmap(result.image)
                        check(gallery.count() == index)
                        val saved = gallery.saveMaterialPhoto(choice.id, print)
                        val reopened = PrivateScanStore(storage)
                        check(reopened.listNewest().first() == saved && saved.materialChoiceId == choice.id)
                        check(reopened.matching("fixture-roll").isEmpty())
                        val decoded = storage.readPrivate(saved.displayPath) { BitmapFactory.decodeStream(it) }
                        check(decoded.width == print.width && decoded.height == print.height)
                        for (y in 0 until print.height) for (x in 0 until print.width) {
                            check(print.getPixel(x,y) == decoded.getPixel(x,y))
                        }
                        decoded.recycle()
                        print.recycle()
                    }
                }
                check(!storage.existsPrivate(DataKernel.PHONE_LIBRARY_INDEX_FILENAME))
                state = "passed"
                return
            }
            if (profile == "language_pack") {
                verify("runtime_language_install_and_update") {
                    val languageContext = object : ContextWrapper(isolated) {
                        override fun getExternalFilesDir(type: String?): File = File(workspace, "external")
                    }
                    val source = """{"format":"film-foundry-language","version":1,"code":"fr_CA","name":"Français","fallback":"en_US","translations":{"text:Settings":"Réglages"}}"""
                    val directory = File(languageContext.getExternalFilesDir(null), "languages")
                    check(directory.mkdirs())
                    File(directory, "de_AT.json").writeText(source.replace("fr_CA", "de_AT").replace("Français", "Deutsch"))
                    File(directory, "fr_CA.json").writeText(source.replace("Réglages", "Paramètres"))
                    check(MobileLanguages.install(languageContext, source.byteInputStream()) == "fr_CA")
                    check("de_AT" to "Deutsch" in MobileLanguages.choices(languageContext))
                    check("fr_CA" to "Français" in MobileLanguages.choices(languageContext))
                    val locale = android.content.res.Configuration().apply { setLocale(java.util.Locale.CANADA_FRENCH) }
                    val localized = languageContext.createConfigurationContext(locale)
                    check(MobileLanguages.forContext(localized).text("设置", "Settings") == "Réglages")
                    check(MobileLanguages.forContext(localized).text("相机", "Camera") == "Camera")
                    check(runCatching { MobileLanguages.install(languageContext, "{}".byteInputStream()) }.isFailure)
                    MobileLanguages.install(languageContext, source.replace("Réglages", "Options").byteInputStream())
                    MobileLanguages.choices(languageContext)
                    check(MobileLanguages.forContext(localized).text("设置", "Settings") == "Options")
                }
                state = "passed"
                return
            }
            if(profile=="capture_ingest") {
                CaptureIngestProbe.run(context,isolated.filesDir) { name,action -> verify(name,action) }
                state="passed"
                return
            }
            if(profile=="gpu_probe") {
                verify("gpu_numeric_probe") { gpuProbe() }
                state="passed"
                return
            }
            phase="fixture_launch"; checkpoint()
            // Only Android 10+ uses the background launch permission below. Earlier systems
            // may already have an automation service, and the fixture uses local View callbacks.
            val automation=if(Build.VERSION.SDK_INT>=29)
                getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES) else null
            val monitor=addMonitor(AutomationFixtureActivity::class.java.name,null,false)
            try {
                if(Build.VERSION.SDK_INT>=29) automation?.adoptShellPermissionIdentity("android.permission.START_ACTIVITIES_FROM_BACKGROUND")
                targetContext.startActivity(Intent(targetContext,AutomationFixtureActivity::class.java)
                    .putExtra("landscape",profile=="capture_ui" || profile=="finder_layout").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                fixture=waitForMonitorWithTimeout(monitor,15000) as? AutomationFixtureActivity
                    ?: error("Test page did not start within 15 seconds")
            } finally { removeMonitor(monitor); if(Build.VERSION.SDK_INT>=29) automation?.dropShellPermissionIdentity() }
            val laidOut=CountDownLatch(1)
            onMain {
                val root=fixture!!.shell.root
                if(root.width>0) laidOut.countDown()
                else root.viewTreeObserver.addOnGlobalLayoutListener(object: android.view.ViewTreeObserver.OnGlobalLayoutListener {
                    override fun onGlobalLayout() { root.viewTreeObserver.removeOnGlobalLayoutListener(this);laidOut.countDown() }
                })
            }
            check(laidOut.await(10,TimeUnit.SECONDS)) { "Test page layout timed out" }
            check(targetContext.getSystemService(PowerManager::class.java).isInteractive) { "Wake the display before benchmarking" }
            if(profile=="scan_ui") {
                ScanGestureChecks(fixture!!, AndroidStorageAdapter(isolated), ::onMain, ::waitForIdleSync, ::saveView).run(::verify)
                state="passed"
                return
            }
            if(profile=="capture_ui" || profile=="finder_layout") {
                val deadline=SystemClock.elapsedRealtime()+5000
                while(fixture!!.resources.configuration.orientation!=android.content.res.Configuration.ORIENTATION_LANDSCAPE && SystemClock.elapsedRealtime()<deadline) Thread.sleep(50)
                captureUiChecks(finderOnly=profile=="finder_layout")
                state="passed"
                return
            }
            if(profile=="viewer_ui") {
                viewerUiChecks()
                state="passed"
                return
            }
            if(profile=="hardware_self_test") {
                hardwareSelfTestUi()
                state="passed"
                return
            }
            uiChecks()
            pipeline(isolated, if(profile == "full") 4096 else 768, if(profile == "full") 2730 else 512)
            state = if(cases.any { it["status"] == "failed" }) "failed" else "passed"
        } catch(error: Throwable) {
            if(cases.lastOrNull()?.let { it["name"]==phase && it["status"]=="failed" } != true)
                cases += mapOf("name" to phase, "status" to "failed", "error" to error.javaClass.simpleName,
                    "detail" to error.message?.take(240))
            state = "failed"
        } finally {
            wake?.let { if(it.isHeld) it.release() }
            fixture?.let { activity -> runCatching { onMain { activity.finish() } } }
            isolated?.clearPreferences()
            // Fixed, canonical descendant generated above; never follows or deletes user media paths.
            val allowed = File(targetContext.cacheDir, "automation").canonicalFile
            check(workspace.parentFile == allowed)
            if(workspace.exists() && !workspace.deleteRecursively()) {
                cases += mapOf("name" to "fixture_cleanup", "status" to "failed"); state = "failed"
            }
            phase = "finished"
            checkpoint()
            finish(if(state == "passed") Activity.RESULT_OK else Activity.RESULT_CANCELED,
                Bundle().apply { putString("stream", "\nFilm Foundry automation: $state; ${cases.size} checks\n") })
        }
    }

    private fun checkpoint() {
        report.parentFile!!.mkdirs()
        val content = mapOf("schema" to "film_foundry_device_automation_v1", "status" to state,
            "phase" to phase, "profile" to (args.getString("profile") ?: "quick"),
            "focused" to (args.getString("focused")=="true"),
            "gpu_requested" to (args.getString("gpu")=="true"),
            "scan_kind" to if(args.getString("spectral")=="true") "spectral_31" else "rgb",
            "gpu_probes" to gpuProbes.toList(),
            "gpu_driver" to gpuDriver,
            "hardware_self_test" to hardwareSelfTest,
            "build" to targetContext.packageManager.getPackageInfo(targetContext.packageName,0).versionName,
            "wall_ms" to SystemClock.elapsedRealtime()-began, "checks" to cases.toList(), "performance" to traces.toList(),
            "scope" to if(args.getString("profile")=="hardware_self_test") "Production self-test dialog and service lease, synthetic data and isolated preferences; no user media or visual acceptance."
                else if(args.getString("profile")=="sheet_preview") "Isolated sheet switches, built-in scenes and a synthetic picker source."
                else if(args.getString("profile")=="sheet_queue") "Two synthetic JPEGs, isolated private storage and the sheet processing service."
                else "Synthetic component callbacks and real row pipeline; no camera, user library, MediaStore, service lifecycle or visual acceptance. Timings are nested; a single pass is not a benchmark.")
        val pending = File(report.parentFile, "${report.name}.pending")
        pending.writeText(RecipeJson.text(content), Charsets.UTF_8)
        Files.move(pending.toPath(), report.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        sendStatus(0, Bundle().apply { putString("stream", "\n$phase ($state)\n") })
    }

    private fun saveView(view: View, name: String) {
        val bitmap=android.graphics.Bitmap.createBitmap(view.width,view.height,android.graphics.Bitmap.Config.ARGB_8888)
        try {
            view.draw(android.graphics.Canvas(bitmap))
            File(report.parentFile,"${report.nameWithoutExtension}-$name.png").outputStream().use {
                bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it)
            }
        } finally { bitmap.recycle() }
    }

    private fun captureUiChecks(finderOnly: Boolean) {
        val activity=fixture!!
        val worker=Executors.newSingleThreadExecutor()
        var dialog: android.app.AlertDialog?=null
        var saved: Map<String,Any?>?=null
        val initial=mapOf<String,Any?>("imprint" to "Film Aa-01 @50%!","leak" to .2,"seed" to 17L)
        fun descendants(v: View): List<View> = listOf(v)+if(v is ViewGroup) (0 until v.childCount).flatMap { descendants(v.getChildAt(it)) } else emptyList()
        try {
            verify("finder_switches_jpeg_raw_jpeg_with_synthetic_adapter") {
                val shell=activity.shell
                var adapter: CameraXCameraAdapter?=null
                var allowed=true
                lateinit var controls: com.filmfoundry.app.ui.CameraTouchControls
                fun bind(format: String) {
                    adapter?.unbind()
                    adapter=CameraXCameraAdapter(activity,activity,nativeSettings=NativeCaptureSettings(format=format))
                    controls.bind(adapter)
                }
                fun button(label: String)=descendants(shell.root).filterIsInstance<Button>().single { it.isShown && it.text==label }
                fun finderMenu()=shell.root.findViewById<Button>(com.filmfoundry.mobile.R.id.finder_format)
                try {
                    onMain {
                        // The fixture also hosts gallery checks. Give the finder its normal viewport.
                        listOf(activity.rating, activity.tile, activity.selection).forEach { it.visibility=View.GONE }
                        shell.enterLoadedCamera()
                        controls=com.filmfoundry.app.ui.CameraTouchControls(androidx.camera.view.PreviewView(activity),shell,
                            {allowed},{},{},{},{false},{listOf("jpeg","ultra_hdr","raw")},::bind)
                        bind("jpeg")
                    }
                    waitForIdleSync()
                    onMain {
                        shell.resumeFinderGuides()
                        shell.showFinderGuide()
                    }
                    waitForIdleSync()
                    onMain {
                        val coach=descendants(shell.root).filterIsInstance<com.filmfoundry.app.ui.FinderCoachOverlay>().single()
                        check(coach.isShown)
                        saveView(shell.root,"guide")
                        coach.dismiss()
                        allowed=false;finderMenu().performClick()
                        button("DNG").performClick()
                        check(adapter?.nativeRequests()?.format=="jpeg" && !shell.quickControls.isOpen)
                        allowed=true
                    }
                    waitForIdleSync()
                    onMain {
                        val choice=button("DNG")
                        check(button("HDR").isEnabled)
                        check(choice.layout.getLineWidth(0)<=choice.width-choice.compoundPaddingLeft-choice.compoundPaddingRight)
                        check(button(shell.copy("三分","Thirds")).isShown)
                        check(button(shell.copy("黄金","Golden")).isShown)
                        val visible=android.graphics.Rect()
                        check(choice.getGlobalVisibleRect(visible) && visible.height()==choice.height) {
                            "DNG choice must be fully visible in the finder"
                        }
                        val bitmap=android.graphics.Bitmap.createBitmap(shell.root.width,shell.root.height,android.graphics.Bitmap.Config.ARGB_8888)
                        shell.root.draw(android.graphics.Canvas(bitmap))
                        File(report.parentFile,"${report.nameWithoutExtension}-format.png").outputStream().use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it) }
                        bitmap.recycle();choice.performClick()
                        check(adapter?.nativeRequests()?.format=="raw")
                        button("JPEG").performClick()
                        check(adapter?.nativeRequests()?.format=="jpeg" && finderMenu().isEnabled)
                    }
                } finally { onMain { controls.bind(null);adapter?.unbind() } }
            }
            if(finderOnly) {
                verify("finder_progress_fits_at_roll_boundaries") {
                    onMain {
                        val ui=activity.shell
                        val panel=com.filmfoundry.app.ui.CaptureReadout(ui)
                        val cell=panel.findViewWithTag<android.widget.LinearLayout>("finder_readout_frame")
                        val digits=cell.getChildAt(1) as android.widget.TextView
                        val w=View.MeasureSpec.makeMeasureSpec(ui.dp(72),View.MeasureSpec.EXACTLY)
                        val half=StillFrameFormat.capacity("half",36)
                        val counts=listOf("--/--","00/24","09/24","10/24","23/24","24/24","12/12","36/36","08/8","16/16","$half/$half")
                        // Exercise short landscape windows as well as the device's actual height.
                        for(pro in listOf(false,true)) for(height in listOf(ui.dp(284),ui.root.height-ui.dp(16))) {
                            panel.mode(pro,true)
                            val h=View.MeasureSpec.makeMeasureSpec(height,View.MeasureSpec.EXACTLY)
                            for(value in counts) {
                                panel.value("frame",value,value)
                                panel.measure(w,h)
                                panel.layout(0,0,panel.measuredWidth,height)
                                val line=checkNotNull(digits.layout)
                                val inner=digits.width-digits.compoundPaddingLeft-digits.compoundPaddingRight
                                check(line.lineCount==1 && line.getLineEnd(0)==value.length &&
                                    line.getEllipsisCount(0)==0 && line.getLineWidth(0)<=inner+.5f &&
                                    line.height<=digits.height-digits.compoundPaddingTop-digits.compoundPaddingBottom &&
                                    digits.scrollX==0) { "Clipped $value at ${digits.width}x${digits.height}, ${line.getLineWidth(0)}x${line.height}" }
                            }
                        }
                        saveView(cell,"progress")
                    }
                }
                verify("finder_command_dial_and_focus_ring") {
                    val ui=activity.shell
                    lateinit var panel: com.filmfoundry.app.ui.CaptureReadout
                    onMain {
                        ui.closeCaptureMenu()
                        panel=com.filmfoundry.app.ui.CaptureReadout(ui)
                        panel.mode(true,true)
                        panel.value("frame","10/24","")
                        panel.value("ev","+0.3","")
                        panel.value("focus","MF","")
                        ui.captureHud.addView(panel,android.widget.LinearLayout.LayoutParams(-1,-1))
                    }
                    waitForIdleSync()
                    onMain {
                        val source=panel.findViewWithTag<View>("finder_readout_ev")
                        ui.quickControls.dial("ev",source,"EV","",-12,12,1,
                            { String.format(java.util.Locale.ROOT,"%+.1f EV",it/3.0) },{})
                    }
                    waitForIdleSync()
                    onMain {
                        try {
                            val wheel=descendants(ui.root).single { it.javaClass.simpleName=="ArcDialView" }
                            check(wheel.width>0 && wheel.height>0)
                            saveView(wheel,"wheel")
                            val bar=com.filmfoundry.app.ui.FocusRingBar(activity)
                            bar.max=200;bar.progress=75
                            bar.layout(0,0,ui.dp(50),ui.dp(180))
                            saveView(bar,"ring")
                        } finally {
                            ui.closeQuickControls()
                            ui.captureHud.removeView(panel)
                        }
                    }
                }
                verify("sheet_shutter_and_horizontal_stock_strip") {
                    onMain {
                        val ui=activity.shell
                        val finder=com.filmfoundry.app.ui.SheetFinder(activity,SingleStillCamera(activity,activity),
                            { false },{},{},{},com.filmfoundry.app.ui.SheetCameraSetup("0","jpeg",1280 to 720,true))
                        val trigger=Button(activity)
                        finder.mountShutter(trigger)
                        fun layout(view: View,h: Int) {
                            val w=View.MeasureSpec.makeMeasureSpec(ui.dp(320),View.MeasureSpec.EXACTLY)
                            view.measure(w,View.MeasureSpec.makeMeasureSpec(ui.dp(h),View.MeasureSpec.EXACTLY))
                            view.layout(0,0,view.measuredWidth,view.measuredHeight)
                        }
                        layout(finder,300)
                        val rect=android.graphics.Rect()
                        trigger.getDrawingRect(rect)
                        finder.offsetDescendantRectToMyCoords(trigger,rect)
                        check(rect.height()==ui.dp(72) && rect.bottom<finder.height && rect.top>ui.dp(48))
                        val picker=android.widget.LinearLayout(activity)
                        val toggle=Button(activity)
                        val stock=com.filmfoundry.workflow.ExperimentalMaterialShot.choice("peel-silver")
                        com.filmfoundry.app.ui.SheetChooser(activity).bind(toggle,picker,stock) {}
                        toggle.performClick()
                        layout(picker,128)
                        val strip=picker.getChildAt(0) as android.widget.HorizontalScrollView
                        val row=strip.getChildAt(0) as android.widget.LinearLayout
                        check(row.width>strip.width && row.height<=picker.height)
                        val tile=row.getChildAt(0) as ViewGroup
                        check(tile.getChildAt(0).bottom<=tile.getChildAt(1).top)
                        saveView(finder,"sheet")
                    }
                }
                return
            }
            verify("landscape_imprint_preview_and_controls_fit_side_by_side") {
                onMain {
                    check(activity.resources.configuration.orientation==android.content.res.Configuration.ORIENTATION_LANDSCAPE)
                    dialog=com.filmfoundry.app.ui.CameraEffectsDialog(activity,activity.shell,worker).open(initial,emptyMap(),mapOf("format" to "135"),imprintOnly=true) { saved=it }
                }
                val deadline=SystemClock.elapsedRealtime()+15000
                var ready=false
                while(!ready && SystemClock.elapsedRealtime()<deadline) {
                    onMain { ready=descendants(dialog!!.window!!.decorView).filterIsInstance<android.widget.ImageView>().any { it.drawable is android.graphics.drawable.BitmapDrawable } }
                    if(!ready) Thread.sleep(50)
                }
                check(ready) { "Synthetic imprint preview did not render" }
                onMain {
                    val decor=dialog!!.window!!.decorView
                    val layout=decor.findViewWithTag<android.widget.LinearLayout>("camera_effects_layout")
                    check(layout.orientation==android.widget.LinearLayout.HORIZONTAL && layout.childCount==2)
                    val left=layout.getChildAt(0);val right=layout.getChildAt(1)
                    check(left.width>100 && right.width>100 && left.right<=right.left && left.height>100)
                    val image=descendants(left).filterIsInstance<android.widget.ImageView>().single()
                    check(image.height>100 && image.drawable!=null)
                    check(dialog!!.getButton(android.app.AlertDialog.BUTTON_POSITIVE).isShown)
                    val bitmap=android.graphics.Bitmap.createBitmap(decor.width,decor.height,android.graphics.Bitmap.Config.ARGB_8888)
                    decor.draw(android.graphics.Canvas(bitmap))
                    File(report.parentFile,"${report.nameWithoutExtension}-imprint.png").outputStream().use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it) };bitmap.recycle()
                }
            }
            verify("imprint_custom_position_brightness_save_and_cancel") {
                onMain { descendants(dialog!!.window!!.decorView).filterIsInstance<Button>().single { it.text==activity.shell.copy("亮度位置","Placement") }.performClick() }
                waitForIdleSync()
                onMain {
                    val decor=dialog!!.window!!.decorView
                    val bitmap=android.graphics.Bitmap.createBitmap(decor.width,decor.height,android.graphics.Bitmap.Config.ARGB_8888)
                    decor.draw(android.graphics.Canvas(bitmap))
                    File(report.parentFile,"${report.nameWithoutExtension}-placement.png").outputStream().use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it) };bitmap.recycle()
                    val controls=descendants(dialog!!.window!!.decorView).filterIsInstance<com.filmfoundry.app.ui.PrintPlacementControls>().single()
                    val bars=descendants(controls).filterIsInstance<android.widget.SeekBar>()
                    check(controls.isShown)
                    bars[0].progress=145;bars[1].progress=29;bars[2].progress=58
                    check(saved==null && initial["imprint_x"]==null)
                    dialog!!.getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick()
                    check(saved?.get("imprint_brightness")==1.45 && saved?.get("imprint_x")==.29 && saved?.get("imprint_y")==.58)
                    check(saved?.get("leak")==.2 && saved?.get("seed")==17L && saved?.get("imprint")=="Film Aa-01 @50%!")
                    dialog=com.filmfoundry.app.ui.CameraEffectsDialog(activity,activity.shell,worker).open(saved!!,emptyMap(),emptyMap(),imprintOnly=true) { error("Cancel must not save") }
                }
                onMain {
                    val controls=descendants(dialog!!.window!!.decorView).filterIsInstance<com.filmfoundry.app.ui.PrintPlacementControls>().single()
                    check(controls.brightness==1.45 && controls.x==.29 && controls.y==.58)
                    descendants(controls).filterIsInstance<Button>().last().performClick()
                    check(controls.x==1.0 && controls.y==1.0)
                    dialog!!.getButton(android.app.AlertDialog.BUTTON_NEGATIVE).performClick()
                }
            }
            verify("auto_advance_setting_is_draft_until_saved") {
                var auto=false
                onMain {
                    dialog=com.filmfoundry.app.ui.CameraEffectsDialog(activity,activity.shell,worker).open(initial,emptyMap(),emptyMap(),initialAutoAdvance=false,saveAutoAdvance={ auto=it }) { }
                }
                onMain {
                    val toggle=descendants(dialog!!.window!!.decorView).filterIsInstance<android.widget.CheckBox>().single { it.text==activity.shell.copy("自动过片","Auto advance") }
                    toggle.isChecked=true;check(!auto)
                    dialog!!.getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick();check(auto)
                }
            }
        } finally { onMain { dialog?.dismiss() };worker.shutdownNow() }
    }

    private fun viewerUiChecks() {
        syntheticViewingChecks()
        fun onUi(name: String,work: ()->Unit)=verify(name) { onMain(work) }
        onUi("viewer_preview_hd_and_cold_page_never_clear_pixels") {
            val view=com.filmfoundry.app.ui.TouchPhotoView(fixture!!)
            val preview=android.graphics.Bitmap.createBitmap(20,20,android.graphics.Bitmap.Config.ARGB_8888).apply { eraseColor(android.graphics.Color.RED) }
            val detail=android.graphics.Bitmap.createBitmap(80,80,android.graphics.Bitmap.Config.ARGB_8888).apply { eraseColor(android.graphics.Color.GREEN) }
            val rendered=android.graphics.Bitmap.createBitmap(100,100,android.graphics.Bitmap.Config.ARGB_8888)
            fun pixel(): Int { rendered.eraseColor(android.graphics.Color.BLACK);view.draw(android.graphics.Canvas(rendered));return rendered.getPixel(50,50) }
            try {
                view.layout(0,0,100,100)
                val first=view.requestPage("photo:first");check(view.previewPage(first,preview));check(pixel()==android.graphics.Color.RED)
                check(view.presentPage(first,detail));check(pixel()==android.graphics.Color.GREEN)
                view.neighbors(first,null,preview,false,true)
                val pinned=view.neighborPreview(1);check(pinned===preview)
                val second=view.requestPage("photo:second");check(view.previewPage(second,pinned));check(pixel()==android.graphics.Color.RED)
                check(!view.presentPage(first,detail));check(pixel()==android.graphics.Color.RED)
                check(view.presentPage(second,detail))
                val cold=view.requestPage("photo:cold");check(view.previewPage(cold,null))
                check(view.displayedPage==second && view.pageLoading && pixel()==android.graphics.Color.GREEN)
                check(view.previewPage(cold,preview));check(pixel()==android.graphics.Color.RED)
                check(view.presentPage(cold,detail));check(pixel()==android.graphics.Color.GREEN)
            } finally { view.clearPage();view.dispose();preview.recycle();detail.recycle();rendered.recycle() }
        }
        onUi("oversized_hd_does_not_evict_next_thumbnail") {
            val cache=com.filmfoundry.app.ui.DisplayThumbnailCache()
            val preview=android.graphics.Bitmap.createBitmap(20,20,android.graphics.Bitmap.Config.ARGB_8888)
            val huge=android.graphics.Bitmap.createBitmap(1024,cache.budget/4096+1,android.graphics.Bitmap.Config.ARGB_8888)
            try {
                cache.put("photo:next",preview);cache.put("display:photo:current",huge)
                check(cache.get("photo:next")===preview && cache.get("display:photo:current")==null)
            } finally { cache.clear();preview.recycle();huge.recycle() }
        }
        onUi("ivory_viewer_safe_area_black_and_theme_restored") {
            val shell=com.filmfoundry.app.ui.MobileShell(fixture!!,true,"observe")
            val original=(shell.root.background as android.graphics.drawable.ColorDrawable).color
            check(original!=android.graphics.Color.BLACK)
            shell.select(com.filmfoundry.app.ui.MobileShell.Page.VIEWER)
            check((shell.root.background as android.graphics.drawable.ColorDrawable).color==android.graphics.Color.BLACK)
            shell.select(com.filmfoundry.app.ui.MobileShell.Page.OBSERVE)
            check((shell.root.background as android.graphics.drawable.ColorDrawable).color==original)
        }
    }

    /** Feed production frame and pose adapters without opening a camera or registering a sensor. */
    private fun syntheticViewingChecks() {
        fun rotation(degrees: Double): FloatArray {
            val radians=Math.toRadians(degrees)
            val c=kotlin.math.cos(radians).toFloat()
            val s=kotlin.math.sin(radians).toFloat()
            return floatArrayOf(c,0f,s,0f,1f,0f,-s,0f,c)
        }
        verify("synthetic_yuv_transmission_tilt_reset_and_disconnect") {
            val density=FloatArray(9*5*3) { if(it/3%9<4) .12f else .9f }
            val original=density.copyOf()
            val film=OpticalPreview(DevelopedOpticalArchive(FloatNd(intArrayOf(5,9,3),density),
                mapOf("medium_process" to "slide")),9,5,1)
            val session=LiveSceneSession(film,WorkflowControl())
            val scratch=ViewerRowScratch()
            fun frame(luma: Int=105): IntArray {
                val planes=Yuv420888(40,32,ByteArray(44*32) { luma.toByte() },
                    ByteArray(20*16) { -128 },ByteArray(20*16) { -128 },44,20,20)
                val proxy=CameraXImageProxy(CameraXUseCase.IMAGE_ANALYSIS,CameraXBufferFormat.YUV_420_888,
                    planes.width,planes.height,90,yuv=planes)
                val rows=ViewerFrameRows(CameraXCaptureBridge.streamPreview(proxy),scratch=scratch)
                check(rows.width==32 && rows.height==40)
                return IntArray(rows.width*rows.height).also { session.renderArgb(rows.rows(),it) }
            }
            val bare=frame()
            check(!bare.contentEquals(frame(152))) { "Second camera frame did not reach the display" }
            val surface=LiveSceneRelief(film,emptyMap()) {}
            val orientation=PlateOrientation()
            session.relief=surface
            fun tilt(degrees: Double): IntArray {
                surface.pose=checkNotNull(orientation.sensor(rotation(degrees)))
                return frame()
            }
            check(bare.contentEquals(tilt(20.0)) && bare.contentEquals(tilt(21.0)))
            val tilted=tilt(32.5)
            check(!bare.contentEquals(tilted) && bare.first()==tilted.first()) { "Reflection must stay on the film" }
            check(bare.contentEquals(tilt(20.0))) { "Returning to neutral left a highlight" }
            orientation.reset()
            check(bare.contentEquals(tilt(32.5)))
            surface.pose=orientation.sensor(FloatArray(9))
            check(surface.pose==null && bare.contentEquals(frame()))
            surface.pose=orientation.manual(12.5)
            check(!bare.contentEquals(frame()))
            session.relief=null
            check(bare.contentEquals(frame()) && original.contentEquals(density))
        }
        verify("synthetic_silver_plate_relative_tilt_and_manual_fallback") {
            val source=StillPixels(9,6,FloatArray(9*6*3) { (it%31)/32f })
            val plate=checkNotNull(ExperimentalMaterialShot.develop(source,"silver",7).silverPlate)
            val body=plate.bodies.single()
            val before=body.fields().mapValues { it.value.values.copyOf() }
            val viewer=SilverViewing(plate)
            val orientation=PlateOrientation()
            fun render(pose: PlatePose)=IntArray(54).also { viewer.renderArgb(pose,it) }
            fun at(degrees: Double)=checkNotNull(orientation.sensor(rotation(degrees)))
            val home=render(at(20.0))
            val tilt=at(32.5)
            check(!home.contentEquals(render(tilt)))
            check(tilt.near(orientation.manual(12.5))) { "Tilt disagrees with manual angle" }
            orientation.reset()
            check(home.contentEquals(render(at(32.5))))
            check(body.fields().all { (key,field) -> before.getValue(key).contentEquals(field.values) })
        }
    }

    private fun hardwareSelfTestUi() {
        val activity=fixture!!
        val preferences=activity.getSharedPreferences("hardware_self_test",Context.MODE_PRIVATE)
        val capture=activity.getSharedPreferences("capture_conditions",Context.MODE_PRIVATE)
        val previousCapture=capture.all.toMap()
        var ui: com.filmfoundry.app.ui.HardwareSelfTestUi?=null
        lateinit var dialog: android.app.AlertDialog
        fun awaitIdle() {
            val deadline=SystemClock.elapsedRealtime()+75_000
            while(com.filmfoundry.app.session.ProcessingWork.busy && SystemClock.elapsedRealtime()<deadline) Thread.sleep(50)
            onMain {} // Complete callbacks and their result commit precede this barrier.
            check(!com.filmfoundry.app.session.ProcessingWork.busy) { "Self-test service did not release its lease" }
        }
        try {
            verify("hardware_self_test_dialog_service") {
                onMain {
                    ui=com.filmfoundry.app.ui.HardwareSelfTestUi(activity,activity.shell) { true }
                    dialog=ui!!.open()!!
                }
                // Dialog dispatches OnShow on the next main-loop turn before installing its click handler.
                onMain {
                    dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick()
                    check(com.filmfoundry.app.session.ProcessingWork.busy) { "Self-test did not acquire processing lease" }
                    check(!com.filmfoundry.app.session.ProcessingWork.availableTo(Any())) { "Concurrent work was not blocked" }
                }
                awaitIdle()
                val saved=preferences.getString("last_result",null) ?: error("Self-test did not save its result")
                val parsed=RecipeJson.parse(saved) as Map<*,*>
                @Suppress("UNCHECKED_CAST")
                hardwareSelfTest=parsed["result"] as Map<String,Any?>
                val measurements=hardwareSelfTest["measurements"] as List<*>
                check(measurements.size==5)
                check(capture.all==previousCapture) { "Self-test changed acceleration preferences" }
                onMain { check(dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).isEnabled) }
            }
            verify("hardware_self_test_cancel_preserves_result") {
                val saved=preferences.getString("last_result",null)
                onMain {
                    dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick()
                    dialog.dismiss()
                }
                awaitIdle()
                check(preferences.getString("last_result",null)==saved)
            }
        } finally {
            onMain { ui?.close() }
            awaitIdle()
            preferences.edit().clear().commit()
        }
    }

    private fun gpuProbe() {
        GlesSrgbRowCompute().use { gpu ->
            fun record(name: String,input: FloatArray,expected: FloatArray,actual: FloatArray,absolute: Float,relative: Float) {
                check(actual.size==expected.size)
                gpuProbes+=mapOf("operation" to name,"input" to input.toList(),"expected" to expected.toList(),
                    "within_tolerance" to actual.indices.all { actual[it].isFinite() && kotlin.math.abs(actual[it]-expected[it])<=absolute+kotlin.math.abs(expected[it])*relative },
                    "actual" to actual.map { if(it.isFinite()) it else it.toString() },
                    "max_absolute_error" to actual.indices.maxOf { kotlin.math.abs(actual[it]-expected[it]).toDouble() }.let { if(it.isFinite()) it else it.toString() })
            }
            val srgb=floatArrayOf(-.1f,0f,.003f,.04044f,.04045f,.04046f,.18f,.5f,.9f,1f,1.1f)
            record("srgb",srgb,TransferFunctions.srgbToLinear(srgb),gpu.linearize(srgb),2e-6f,2e-5f)
            val density=floatArrayOf(-.1f,0f,.04f,.5f,1f,2f,4f,6f,12f)
            record("density",density,DensityTransmissionCompute.reference(density),gpu.transmit(density),1e-8f,2e-5f)
            val plan=SpectralTransmissionPlan(3,DoubleArray(27) { .03+it%7*.01 },DoubleArray(9) { 1.0/3 },DoubleArray(9) { 1.0/3 })
            val amounts=FloatArray(27) { it%9*.2f };val post=FloatArray(9) { if(it%3==0) -.1f else .2f }
            record("spectral",amounts,plan.reference(amounts,post),gpu.transmitSpectral(amounts,post,plan),1e-8f,5e-5f)
            gpu.linearize(srgb);gpu.transmit(density)
            record("spectral_after_switch",amounts,plan.reference(amounts,post),gpu.transmitSpectral(amounts,post,plan),1e-8f,5e-5f)
            val samples=floatArrayOf(-.1f,0f,.0031308f,.02f,.18f,.5f,1f,4f,8f,.6f,.2f,.7f)
            val curve=listOf(listOf(0.0,.01),listOf(.23,.15),listOf(.66,.8),listOf(1.0,.98))
            for(mode in listOf("off","luma","rgb","flat")) for(bounded in listOf(false,true)) {
                val recipe=mapOf("scanner" to mapOf("scan_normalize" to (mode!="off"),"scan_normalize_mode" to mode,
                    "invert_transmission" to bounded,"print_mapping_mode" to "sigmoid","transmission_light_temperature_k" to 3200,
                    "color_curve_rgb" to List(3) {curve},"tone_curve" to curve),"look" to mapOf("print_exposure_ev" to .7,"print_contrast" to 1.2))
                val row=PhoneRowObservation(recipe)
                row.linear(OpticalMaster(FloatNd(intArrayOf(1,1,3),floatArrayOf(.1f,.2f,.3f)),emptyMap()))
                val statistics=if(mode=="flat") FloatArray(samples.size){.5f} else samples
                val outputPlan=row.outputPlan(samples.size/3) { it(statistics) }
                record("output_${mode}_$bounded",samples,outputPlan.reference(samples),gpu.encodeOutput(samples,outputPlan),2e-6f,2e-5f)
                record("spectral_after_output_${mode}_$bounded",amounts,plan.reference(amounts,post),gpu.transmitSpectral(amounts,post,plan),1e-8f,5e-5f)
                record("output_after_spectral_${mode}_$bounded",samples,outputPlan.reference(samples),gpu.encodeOutput(samples,outputPlan),2e-6f,2e-5f)
            }
            // Test-only inspection of the existing backend, without exposing production hooks.
            fun field(name: String)=gpu.javaClass.getDeclaredField(name).apply { isAccessible=true }.get(gpu)
            val display=field("display") as android.opengl.EGLDisplay
            val surface=field("surface") as android.opengl.EGLSurface
            val context=field("context") as android.opengl.EGLContext
            check(EGL.eglMakeCurrent(display,surface,surface,context))
            try {
                val program=field("program") as Int
                fun uniform(name: String): List<Int> {
                    val location=android.opengl.GLES31.glGetUniformLocation(program,name)
                    val value=IntArray(1);if(location>=0) android.opengl.GLES31.glGetUniformiv(program,location,value,0)
                    return listOf(location,value[0])
                }
                val bufferIds=field("buffers") as IntArray
                val memory=bufferIds.take(2).mapIndexed { index,id ->
                    android.opengl.GLES31.glBindBuffer(android.opengl.GLES31.GL_SHADER_STORAGE_BUFFER,id)
                    val size=IntArray(1);android.opengl.GLES31.glGetBufferParameteriv(android.opengl.GLES31.GL_SHADER_STORAGE_BUFFER,android.opengl.GLES31.GL_BUFFER_SIZE,size,0)
                    val bound=IntArray(1);android.opengl.GLES31.glGetIntegeri_v(android.opengl.GLES31.GL_SHADER_STORAGE_BUFFER_BINDING,index,bound,0)
                    val mapped=android.opengl.GLES31.glMapBufferRange(android.opengl.GLES31.GL_SHADER_STORAGE_BUFFER,0,minOf(size[0],36),android.opengl.GLES31.GL_MAP_READ_BIT) as? ByteBuffer
                    val values=if(mapped!=null) try { FloatArray(minOf(size[0],36)/4).also { mapped.order(java.nio.ByteOrder.nativeOrder()).asFloatBuffer().get(it) }.toList() } finally { android.opengl.GLES31.glUnmapBuffer(android.opengl.GLES31.GL_SHADER_STORAGE_BUFFER) } else emptyList()
                    mapOf("id" to id,"binding" to bound[0],"bytes" to size[0],"values" to values)
                }
                gpuDriver=mapOf("renderer" to android.opengl.GLES31.glGetString(android.opengl.GLES31.GL_RENDERER),
                    "version" to android.opengl.GLES31.glGetString(android.opengl.GLES31.GL_VERSION),
                    "program" to program,"size" to uniform("size"),"operation" to uniform("operation"),"buffers" to memory,
                    "error" to android.opengl.GLES31.glGetError())
            } finally { EGL.eglMakeCurrent(display,EGL.EGL_NO_SURFACE,EGL.EGL_NO_SURFACE,EGL.EGL_NO_CONTEXT) }
            check(gpuProbes.all { it["within_tolerance"]==true }) { "GPU numeric probe exceeds the existing operation tolerance" }
        }
    }

    private fun sheetPreview(context: FixtureContext) {
        val prefs=context.getSharedPreferences("camera_pages",0)
        val scenes=com.filmfoundry.app.ui.SheetPreviewSources
        val paper=ExperimentalMaterialShot.choice("paper")
        val positive=ExperimentalMaterialShot.choice("paper-direct_positive")
        val cyan=ExperimentalMaterialShot.choice("cyanotype")
        try {
            prefs.edit().putString("current",paper.id).putBoolean("invert:"+paper.id,false).apply()
            val selection=com.filmfoundry.app.ui.SheetSelection(context)
            check(!selection.inverted(cyan))
            selection.inverted(cyan,true)
            selection.select(positive)
            check(!selection.inverted(positive))
            check(com.filmfoundry.app.ui.SheetSelection(context).inverted(paper))
            selection.inverted(paper,false)
            check(!com.filmfoundry.app.ui.SheetSelection(context).inverted(cyan))
            val chart=scenes.bitmap(context,scenes.chart)
            val file=File(context.cacheDir,"preview.png")
            file.outputStream().use { check(chart.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it)) }
            chart.recycle()
            val id=scenes.add(context,android.net.Uri.fromFile(file))
            scenes.select(context,id)
            check(scenes.current(context)==id)
            check(scenes.list(context).size==4)
            for(scene in scenes.list(context)) {
                val image=scenes.bitmap(context,scene)
                check(image.width>0 && image.height>0)
                image.recycle()
            }
            scenes.remove(context,id)
            check(scenes.current(context)==scenes.chart && file.exists())
        } finally {
            prefs.edit().clear().commit()
            context.getSharedPreferences("sheet_samples",0).edit().clear().commit()
        }
    }

    private fun verify(name: String, work: () -> Unit) {
        phase = name; checkpoint()
        val started = SystemClock.elapsedRealtime()
        try { work(); cases += mapOf("name" to name, "status" to "passed", "wall_ms" to SystemClock.elapsedRealtime()-started) }
        catch(error: Throwable) {
            cases += mapOf("name" to name, "status" to "failed", "error" to error.javaClass.simpleName,
                "detail" to error.message?.take(240))
            throw error
        }
        checkpoint()
    }

    private fun uiChecks() {
        val a = fixture!!
        fun onUi(name: String, work: () -> Unit) = verify(name) {
            onMain(work)
        }
        onUi("rating_toggle_and_favorite_independence") {
            check(a.rating.childCount == 6)
            check((0..5).none { a.rating.getChildAt(it).isSelected })
            a.rating.getChildAt(3).performClick()
            check(a.preferences.rating("fixture-a") == 4)
            a.rating.getChildAt(5).performClick()
            check(a.preferences.favorite("fixture-a"))
            a.rating.getChildAt(3).performClick()
            check(a.preferences.rating("fixture-a") == 0 && a.preferences.favorite("fixture-a"))
            a.rating.getChildAt(5).performClick()
            check(!a.preferences.favorite("fixture-a"))
        }
        onUi("viewer_binding_and_pending_disable") {
            a.rating.getChildAt(1).performClick()
            a.rating.bind("fixture-b", true)
            check((0..5).none { a.rating.getChildAt(it).isSelected })
            a.rating.getChildAt(4).performClick()
            check(a.preferences.rating("fixture-b") == 5 && a.preferences.rating("fixture-a") == 2)
            a.rating.bind(null, false)
            check((0..5).none { a.rating.getChildAt(it).isEnabled })
            a.rating.bind("fixture-a", true)
        }
        onUi("layout_cycle_keeps_annotations") {
            check(a.preferences.columns == 3)
            for(expected in listOf(5,1,3)) { a.preferences.cycleLayout(); check(a.preferences.columns == expected) }
            check(a.preferences.rating("fixture-a") == 2)
            check(a.rating.width > 0)
            for(i in 0..5) {
                val v = a.rating.getChildAt(i)
                check(v.width >= a.shell.dp(44) && v.height >= a.shell.dp(44)) { "Annotation touch target too small" }
                check(v.left >= 0 && v.right <= a.rating.width)
            }
        }
        onUi("long_press_selection_and_export_guard") {
            check(a.selection.visibility == View.GONE)
            a.tile.performClick(); check(a.opened == 1 && !a.selection.state.active)
            a.tile.performLongClick(); check(a.selection.state.active && a.selection.state.count == 1)
            a.tile.performClick(); check(a.opened == 1 && a.selection.state.count == 0)
            a.tile.performClick(); check(a.selection.state.count == 1)
            fun descendants(v: View): List<View> = listOf(v) + if(v is ViewGroup) (0 until v.childCount).flatMap { descendants(v.getChildAt(it)) } else emptyList()
            val export = descendants(a.shell.root).filterIsInstance<Button>().single { it.text == a.shell.copy("导出所选","Export selected") }
            check(!export.isEnabled)
            a.allowExport = true; a.selection.refresh(); check(export.isEnabled)
            a.selection.clear(); check(!a.selection.state.active && a.selection.visibility == View.GONE)
        }
        verify("filter_boundaries_and_sort") {
            val rows = listOf(GalleryQuery.Item("a","A",20,100,2,true),GalleryQuery.Item("b","B",10,300,4,false),GalleryQuery.Item("c","C",30,200,4,true))
            check(GalleryQuery("size",true).ordered(rows).map { it.id } == listOf("b","c","a"))
            check(GalleryQuery("name",false).ordered(rows).map { it.id } == listOf("a","b","c"))
            check(GalleryQuery("time",false,true,"ge",4).ordered(rows).map { it.id } == listOf("c"))
            for((op,expected) in mapOf("gt" to false,"lt" to false,"ge" to true,"le" to true)) check(GalleryQuery(ratingRelation=op,rating=4).accepts(4,true) == expected)
        }
    }

    private fun onMain(work: ()->Unit) {
        val done=CountDownLatch(1);var outcome: Result<Unit>?=null
        Handler(Looper.getMainLooper()).post { outcome=runCatching(work);done.countDown() }
        check(done.await(15,TimeUnit.SECONDS)) { "Main thread did not respond within 15 seconds" }
        outcome!!.getOrThrow()
    }

    private fun pipeline(context: FixtureContext, width: Int, height: Int) = runBlocking {
        val storage = AndroidStorageAdapter(context)
        val medium = MediumStore(storage)
        val io = medium.rowExecutionIo()!!
        val facade = DefaultWorkflowFacade()
        val recorder = DevicePerformance(context).apply { enabled = true }
        val recipe = syntheticRecipe()
        val spectral=args.getString("spectral")=="true"
        require(!spectral || args.getString("focused")=="true")
        val scanRecipe: Map<String,Any?> = if(spectral) mapOf(SpectralOptics.OBSERVER_KEY to mapOf(
            "model" to "spectral_transmission_observer_v1","profile_id" to "automation_observer_31",
            "wavelengths_nm" to List(31) { 400+it*10 },"illuminant" to List(31) { 1.0 },
            "response_rgb" to List(3) { c -> List(31) { n -> 1.0/(1.0+(n-(24-c*9))*(n-(24-c*9))*.04) } },
            "working_space" to DataKernel.CAPTURE_WORKING_SPACE,"normalization" to "open_gate_per_channel_v1")) else emptyMap()
        val latent = "synthetic${DataKernel.LATENT_SUFFIX}"
        val source = object : RgbRows {
            override val width = width
            override val height = height
            override fun readRows(start: Int, count: Int) = RgbVolume(width,count,3,FloatArray(width*count*3) { n ->
                val x = n/3%width; val y = start+n/(3*width); val c = n%3
                (.02 + .7*x/width + .15*y/height + .1*((x*13+y*7+c*31)%101)/101).toFloat()
            })
        }
        val deadline = SystemClock.elapsedRealtime() + if(width>1000) 30*60_000L else 5*60_000L
        val budget = 64L*1024*1024
        val gpuRequested=args.getString("gpu")=="true"
        require(!gpuRequested || args.getString("focused")=="true") { "GPU timing requires focused mode; CPU/GPU are not byte-identical contracts" }
        val backendMessages=mutableListOf<String>()
        suspend fun measured(name: String, workers: Int, handoff: Boolean, work: suspend (WorkflowControl) -> Unit) {
            phase = name; checkpoint(); recorder.testHandoff = handoff
            backendMessages.clear()
            val trace = recorder.begin(workers,gpuRequested && name!="synthetic_exposure",budget) ?: error("Cannot start diagnostics")
            val uiDelays = Collections.synchronizedList(mutableListOf<Long>())
            val pending = AtomicBoolean(false); val active = AtomicBoolean(true)
            val timer = Executors.newSingleThreadScheduledExecutor()
            val handler = Handler(Looper.getMainLooper())
            timer.scheduleWithFixedDelay({
                if(active.get() && pending.compareAndSet(false,true)) {
                    val sent = SystemClock.uptimeMillis()
                    handler.post {
                        if(active.get()) {
                            uiDelays += SystemClock.uptimeMillis()-sent
                            // Real rating callback runs alongside the numerical pipeline, on fixture data only.
                            fixture!!.rating.getChildAt(5).performClick()
                        }
                        pending.set(false)
                    }
                }
            },0,250,TimeUnit.MILLISECONDS)
            var failure: Throwable? = null
            try {
                work(WorkflowControl(cancelRequested={ SystemClock.elapsedRealtime() >= deadline },onTiming=trace::timing))
            } catch(error: Throwable) { failure=error; throw error }
            finally {
                active.set(false); timer.shutdownNow(); trace.finish(if(failure==null) "completed" else "failed",failure)
                val delays = synchronized(uiDelays) { uiDelays.sorted() }
                traces += mapOf("case" to name,"trace" to recorder.records().first(),
                    "compute_backend" to backendMessages.toList(),
                    "width" to width,"height" to height,
                    "main_queue_samples" to delays.size,"main_queue_max_ms" to delays.lastOrNull(),
                    "main_queue_p95_ms" to delays.getOrNull(((delays.size-1)*.95).toInt()))
                check(recorder.lastError == null) { "Performance record failed" }
                checkpoint()
            }
        }
        measured("synthetic_exposure",2,true) { control ->
            facade.run(WorkflowRequest(Command.EXPOSE,MediumRef("camera"),MediumRef(latent),recipe,
                rgbRows=source,rowIo=io,control=control,rowBudgetBytes=budget,rowWorkers=2))
        }
        val focused=args.getString("focused")=="true"
        val baselineName=if(focused) "workers_2_handoff_true.png" else "workers_1_handoff_true.png"
        val modes = if(focused) listOf(2 to true) else listOf(1 to true,2 to true,2 to false)
        for((workers,direct) in modes) {
            val label = "workers_${workers}_handoff_$direct"
            val optical = "$label${DataKernel.NEGATIVE_SUFFIX}"
            measured(label,workers,direct) { control ->
                RowMediumHandoff().use { lease ->
                    facade.run(WorkflowRequests.developLatent(latent,optical,recipe,rowIo=io,control=control)
                        .copy(rowBudgetBytes=budget,rowWorkers=workers,opticalHandoff=if(direct) lease else null))
                    control.measured("scan","png_commit") {
                        val compute=if(gpuRequested) DeferredPixelCompute(true,report={ message -> if(backendMessages.size<8 && message !in backendMessages) backendMessages+=message }) else null
                        try {
                            storage.writePrivate("$label.png") { out ->
                                val dimensions = medium.scanPng(optical,scanRecipe,out,control,budget,compute=compute,bitDepth=16,rowIo=io,handoff=if(direct) lease else null)
                                check(dimensions == width to height)
                            }
                        } finally { compute?.close() }
                    }
                }
            }
            verify("${label}_png16_and_scratch") {
                val f = File(context.filesDir,"$label.png")
                f.inputStream().use { input ->
                    val header=ByteArray(25); check(input.read(header)==25)
                    check(ByteBuffer.wrap(header,16,8).let { it.int==width && it.int==height } && header[24].toInt()==16)
                }
                check(context.cacheDir.listFiles().orEmpty().isEmpty()) { "Unreleased row scratch" }
                val baseline=File(context.filesDir,baselineName)
                if(f!=baseline) check(sameBytes(baseline,f)) { "Worker/handoff output differs" }
                val timings = ((traces.last()["trace"] as Map<*,*>)["stage_timings"] as Map<*,*>)
                check(("scan.handoff_hit" in timings) == direct)
                check(("scan.archive_read" in timings) != direct)
            }
        }
        verify("jpeg_40_70_100_and_tiff16_encoding") {
            val png=baselineName
            for(q in listOf(40,70,100)) {
                val path="quality-$q.jpg"
                storage.writePrivate(path) { ScanImageExport.write(storage,png,ScanImageFormat.JPEG,0,it,jpegQuality=q) }
                val bounds=BitmapFactory.Options().apply { inJustDecodeBounds=true }
                storage.readPrivate(path) { BitmapFactory.decodeStream(it,null,bounds) }
                check(bounds.outWidth==width && bounds.outHeight==height && bounds.outMimeType=="image/jpeg")
            }
            storage.writePrivate("output.tif") { ScanImageExport.write(storage,png,ScanImageFormat.TIFF,0,it) }
            check(File(context.filesDir,"output.tif").length()>width.toLong()*height*6)
        }
        verify("cancellation_no_partial_output") {
            var cancelled=false
            try { runBlocking { facade.run(WorkflowRequests.developLatent(latent,"cancel${DataKernel.NEGATIVE_SUFFIX}",recipe,rowIo=io,control=WorkflowControl(cancelRequested={ true }))) } }
            catch(e: WorkflowException) { check(e.code=="cancelled"); cancelled=true }
            check(cancelled && storage.existsPrivate(latent) && !storage.existsPrivate("cancel${DataKernel.NEGATIVE_SUFFIX}"))
            check(context.cacheDir.listFiles().orEmpty().isEmpty())
        }
    }

    private fun sameBytes(a: File,b: File): Boolean {
        if(a.length()!=b.length()) return false
        return a.inputStream().buffered(65536).use { x -> b.inputStream().buffered(65536).use { y ->
            val xb=ByteArray(65536);val yb=ByteArray(65536)
            while(true) { val n=x.read(xb);if(n<0) break;var offset=0
                while(offset<n) { val size=y.read(yb,offset,n-offset);if(size<0) return false;offset+=size }
                for(i in 0 until n) if(xb[i]!=yb[i]) return false
            };true
        } }
    }

    private class FixtureContext(base: Context, private val root: File): ContextWrapper(base) {
        override fun getApplicationContext(): Context = this
        override fun getFilesDir() = File(root,"files").apply { mkdirs() }
        override fun getCacheDir() = File(root,"scratch").apply { mkdirs() }
        override fun getNoBackupFilesDir() = File(root,"private").apply { mkdirs() }
        override fun getSharedPreferences(name: String,mode: Int) = super.getSharedPreferences("automation_runner_$name",mode)
        fun clearPreferences() { getSharedPreferences("performance_test",0).edit().clear().commit() }
    }

    private fun syntheticRecipe(): Map<String,Any?> {
        val spectral=args.getString("spectral")=="true"
        val wave=if(spectral) List(31) { 400+it*10 } else listOf(400,550,700)
        val material=mapOf("model" to "normalized_pool_absorbance_v1","profile_id" to "automation_fixture",
            "coefficient_unit" to "normalized_final_pool_v1","component_names" to SpectralOptics.components,
            "wavelengths_nm" to wave,"component_absorbance" to List(9) { k -> List(wave.size) { n -> .05+k*.02+n*(if(spectral) .002 else .03) } })
        val exposure=mapOf("model" to DataKernel.SPECTRAL_EXPOSURE_MODEL_ID,"profile_id" to "automation_exposure",
            "working_space" to DataKernel.CAPTURE_WORKING_SPACE,"wavelengths_nm" to wave,
            "rgb_basis" to List(3) { List(wave.size) { .003 } },"layer_sensitivity" to List(3) { List(wave.size) { 1.0 } },"layer_gain" to listOf(1,1.2,.8))
        val film=PhoneMaterialDefaults.withEffects(mapOf("image_polarity" to "positive","spatial_reference_short_edge_mm" to 24,
            SpectralOptics.MATERIAL_KEY to material,DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY to exposure),.3,.4,1.0)
        return mapOf("film" to film,"develop" to mapOf("program_key" to "color_negative","uneven_development" to .2),
            PhoneProcessModels.OPTION to PhoneProcessModels.CURRENT,PhoneGrainModels.EXPOSURE_OPTION to PhoneGrainModels.LAYERED,
            PhoneMaterialPhenomena.DEVELOPMENT_OPTION to PhoneMaterialPhenomena.CURRENT)
    }
}
