package com.filmfoundry.app.ui

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.drawable.GradientDrawable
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
import androidx.camera.view.PreviewView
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
import kotlin.math.pow

/** The one-shot camera publishes a finished print only when the user saves it. */
class ExperimentalMaterialActivity : ComponentActivity() {
    override fun attachBaseContext(newBase: android.content.Context) = super.attachBaseContext(MobileLanguages.configured(newBase))
    private val words by lazy { MobileLanguages.forContext(this) }
    private val worker = Executors.newSingleThreadExecutor()
    private val sounds by lazy { CameraSounds.get(this) }
    private lateinit var camera: SingleStillCamera
    private lateinit var preview: PreviewView
    private lateinit var stillView: ImageView
    private lateinit var peelView: ImageView
    private var peelStart = 0f
    private var peelOrigin = 0f
    private lateinit var shutter: Button
    private lateinit var status: TextView
    private lateinit var choices: Button
    private lateinit var processButton: Button
    private lateinit var retakeButton: Button
    private lateinit var saveButton: Button
    private val gallery by lazy { PrivateScanStore(AndroidStorageAdapter(applicationContext)) }
    private val saving = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() = Unit
    }
    private var finishedPhoto: Pair<String, Bitmap>? = null
    private var selected = ExperimentalMaterialShot.choices.first().id
    private var captured: StillPixels? = null
    private var busy = false
    private var resumed = false
    private val retryBind = Runnable { bindCamera() }

    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) bindCamera() else status.text = text("需要相机权限才能拍摄", "Camera permission is required")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        onBackPressedDispatcher.addCallback(this, saving)
        camera = SingleStillCamera(this, this)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = PreviewView(this).apply { scaleType = PreviewView.ScaleType.FILL_CENTER; implementationMode = PreviewView.ImplementationMode.COMPATIBLE }
        stillView = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_CENTER; visibility = View.GONE }
        peelView = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER; visibility = View.GONE
            setOnTouchListener { view, event -> peel(view, event) }
        }
        root.addView(preview, FrameLayout.LayoutParams(-1, -1))
        root.addView(stillView, FrameLayout.LayoutParams(-1, -1))
        root.addView(peelView, FrameLayout.LayoutParams(-1, -1))
        val bottom = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xCC000000.toInt()); setPadding(dp(16), dp(12), dp(16), dp(20)) }
        status = TextView(this).apply { setTextColor(Color.WHITE); textSize = 14f; text = text("拍一张，再选择材料", "Take one photo, then choose a material") }
        bottom.addView(status)
        choices = Button(this).apply { isAllCaps = false; visibility = View.GONE; setOnClickListener { if (!busy) chooseMaterial() } }
        bottom.addView(choices, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER }
        retakeButton = Button(this).apply { text = text("重拍", "Retake"); isAllCaps = false; visibility = View.GONE; setOnClickListener { live() } }
        processButton = Button(this).apply { text = text("处理这张", "Process this photo"); isAllCaps = false; visibility = View.GONE; setOnClickListener { process() } }
        shutter = Button(this).apply {
            text = ""; contentDescription = text("快门", "Shutter")
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.WHITE); setStroke(dp(4), 0xFFB0B0B0.toInt()) }
            setOnClickListener { shoot() }
        }
        actions.addView(retakeButton)
        actions.addView(shutter, LinearLayout.LayoutParams(dp(72), dp(72)).apply { marginStart = dp(16); marginEnd = dp(16) })
        actions.addView(processButton)
        bottom.addView(actions, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
        saveButton = Button(this).apply {
            text = text("保存到应用图库", "Save to app library")
            isAllCaps = false
            visibility = View.GONE
            setOnClickListener { savePhoto() }
        }
        bottom.addView(saveButton)
        root.addView(bottom, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
        setContentView(root)
        paintChoices()
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) bindCamera()
        else permission.launch(Manifest.permission.CAMERA)
        window.decorView.postDelayed(retryBind, 400)
    }

    override fun onPause() {
        resumed = false
        window.decorView.removeCallbacks(retryBind)
        sounds.cancelPending()
        camera.unbind()
        super.onPause()
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun bindCamera() {
        if (!resumed || busy || captured != null || isDestroyed || isFinishing) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        val rotation = preview.display?.rotation ?: android.view.Surface.ROTATION_0
        camera.bind(preview.surfaceProvider, rotation) { error ->
            if (error != null && captured == null) status.text = text("相机还没准备好", "Camera is not ready yet")
        }
    }

    private fun shoot() {
        if (busy || captured != null) return
        busy = true
        shutter.isEnabled = false
        sounds.playShutter(null)
        status.text = text("正在拍摄…", "Taking the photo…")
        camera.takeJpeg(worker, { bytes, rotation ->
            runCatching { prepare(bytes, rotation) }.fold(
                onSuccess = { volume -> runOnUiThread { if (!isDestroyed) showCapture(volume) } },
                onFailure = { error -> runOnUiThread { if (!isDestroyed) fail(error) } },
            )
        }, { error -> runOnUiThread { if (!isDestroyed) fail(error) } })
    }

    private fun prepare(jpeg: ByteArray, rotation: Int): StillPixels {
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: error("Could not read the photo")
        val upright = if (rotation % 360 == 0) bitmap else Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, Matrix().apply { postRotate(rotation.toFloat()) }, true)
        val width = upright.width
        val height = upright.height
        val pixels = IntArray(width * height)
        upright.getPixels(pixels, 0, width, 0, 0, width, height)
        if (upright !== bitmap) bitmap.recycle()
        upright.recycle()
        val encoded = FloatArray(pixels.size * 3)
        for (i in pixels.indices) {
            encoded[i * 3] = ((pixels[i] shr 16) and 255) / 255f
            encoded[i * 3 + 1] = ((pixels[i] shr 8) and 255) / 255f
            encoded[i * 3 + 2] = (pixels[i] and 255) / 255f
        }
        val fitted = ExperimentalMaterialShot.fit(width, height, encoded)
        TransferFunctions.srgbToLinearInPlace(fitted.values)
        return fitted
    }

    private fun showCapture(volume: StillPixels) {
        busy = false
        captured = volume
        stillView.setImageBitmap(materialPictureBitmap(volume))
        stillView.visibility = View.VISIBLE
        preview.visibility = View.GONE
        shutter.visibility = View.GONE
        choices.visibility = View.VISIBLE
        processButton.visibility = View.VISIBLE
        retakeButton.visibility = View.VISIBLE
        status.text = text("选择材料，然后处理这张照片。", "Choose a material, then process the photo.")
    }

    private fun process() {
        val source = captured ?: return
        if (busy) return
        busy = true
        processButton.isEnabled = false
        retakeButton.isEnabled = false
        status.text = text("正在处理…", "Processing…")
        val choice = selected
        finishedPhoto = null
        saveButton.visibility = View.GONE
        peelView.animate().cancel()
        peelView.visibility = View.GONE
        val seed = System.currentTimeMillis() and 0x7fffffff
        worker.execute {
            runCatching { ExperimentalMaterialShot.develop(source, choice, seed) }.fold(
                onSuccess = { result -> runOnUiThread { if (!isDestroyed) showResult(choice, result) } },
                onFailure = { error -> runOnUiThread { if (!isDestroyed) fail(error) } },
            )
        }
    }

    private fun showResult(choice: String, result: MaterialPicture) {
        busy = false
        processButton.isEnabled = true
        retakeButton.isEnabled = true
        val print = materialPictureBitmap(result.image)
        stillView.setImageBitmap(print)
        finishedPhoto = choice to print
        saveButton.isEnabled = true
        val cover = result.peelSheet
        if (cover != null) {
            peelView.setImageBitmap(materialPictureBitmap(cover))
            peelView.translationY = 0f
            peelView.visibility = View.VISIBLE
            status.text = text("按住负片向上揭开", "Drag the negative upward to peel it off")
        } else {
            peelView.visibility = View.GONE
            saveButton.visibility = View.VISIBLE
            status.text = text("处理完成", "Finished")
        }
    }

    private fun savePhoto() {
        val (choice, bitmap) = finishedPhoto ?: return
        if (busy || peelView.visibility == View.VISIBLE) return
        busy = true
        saving.isEnabled = true
        saveButton.isEnabled = false
        retakeButton.isEnabled = false
        processButton.isEnabled = false
        status.text = text("正在保存…", "Saving…")
        worker.execute {
            val attempt = runCatching {
                gallery.saveMaterialPhoto(choice, bitmap)
            }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                saving.isEnabled = false
                busy = false
                retakeButton.isEnabled = true
                processButton.isEnabled = true
                attempt.onSuccess {
                    finishedPhoto = null
                    setResult(RESULT_OK)
                    status.text = text("已保存到图库 → 照片", "Saved to Library → Photos")
                }.onFailure {
                    saveButton.isEnabled = true
                    status.text = text("保存失败，点按重试。", "Could not save. Tap to retry.")
                }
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
                        saveButton.visibility = View.VISIBLE
                        status.text = text("已揭开，可保存接收正片", "Peeled. The receiver print is ready to save.")
                    }
                }
                return true
            }
        }
        return false
    }

    private fun live() {
        busy = false
        captured = null
        finishedPhoto = null
        saveButton.visibility = View.GONE
        peelView.animate().cancel()
        stillView.setImageDrawable(null)
        peelView.setImageDrawable(null)
        stillView.visibility = View.GONE
        peelView.visibility = View.GONE
        peelView.translationY = 0f
        preview.visibility = View.VISIBLE
        shutter.visibility = View.VISIBLE
        shutter.isEnabled = true
        choices.visibility = View.GONE
        processButton.visibility = View.GONE
        retakeButton.visibility = View.GONE
        processButton.isEnabled = true
        retakeButton.isEnabled = true
        status.text = text("拍一张，再选择材料", "Take one photo, then choose a material")
        bindCamera()
    }

    private fun fail(error: Throwable) {
        busy = false
        shutter.isEnabled = true
        processButton.isEnabled = true
        retakeButton.isEnabled = true
        status.text = error.message ?: text("处理没有完成", "Processing did not finish")
    }

    private fun chooseMaterial() {
        val groups = ExperimentalMaterialShot.choices.groupBy { it.familyId }.values.toList()
        val names = groups.map { text(it.first().familyName(true), it.first().familyName(false)) }
        AlertDialog.Builder(this).setTitle(text("选择材料", "Choose material")).setItems(names.toTypedArray()) { _, i ->
            val group = groups[i]
            AlertDialog.Builder(this).setTitle(names[i]).setSingleChoiceItems(
                group.map { text(it.zh, it.en) }.toTypedArray(), group.indexOfFirst { it.id == selected }
            ) { dialog, j ->
                selected = group[j].id
                paintChoices()
                dialog.dismiss()
            }.setNegativeButton(text("返回", "Back")) { _, _ -> chooseMaterial() }.show()
        }.show()
    }

    private fun paintChoices() {
        val choice = ExperimentalMaterialShot.choices.first { it.id == selected }
        choices.text = text(choice.zh, choice.en) + " ▾"
    }

    private fun text(zh: String, en: String) = words.text(zh,en)
    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
}

internal fun materialPictureBitmap(volume: StillPixels): Bitmap {
    val pixels = IntArray(volume.width * volume.height)
    val rgb = volume.values
    for (i in pixels.indices) {
        val r = srgbByte(rgb[i * 3]); val g = srgbByte(rgb[i * 3 + 1]); val b = srgbByte(rgb[i * 3 + 2])
        pixels[i] = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
    }
    return Bitmap.createBitmap(pixels, volume.width, volume.height, Bitmap.Config.ARGB_8888)
}

private fun srgbByte(linear: Float): Int {
    val x = linear.toDouble().coerceIn(0.0, 1.0)
    val encoded = if (x <= 0.0031308) 12.92 * x else 1.055 * x.pow(1.0 / 2.4) - 0.055
    return (encoded.coerceIn(0.0, 1.0) * 255.0 + 0.5).toInt()
}
