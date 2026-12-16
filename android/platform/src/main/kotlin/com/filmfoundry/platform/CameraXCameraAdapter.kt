package com.filmfoundry.platform

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CaptureRequest
import android.os.Handler
import android.os.Looper
import android.util.Range
import android.util.Size
import androidx.camera.camera2.interop.Camera2CameraInfo
import androidx.camera.camera2.interop.Camera2Interop
import androidx.camera.core.CameraSelector
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.UseCase
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.lifecycle.LifecycleOwner
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import java.util.concurrent.atomic.AtomicBoolean
import java.io.File

/**
 * Live CameraX still + analysis adapter. ImageCapture fills a roll;
 * ImageAnalysis only lights the viewer. RAW uses an actual saved DNG file.
 * Kernel never sees ImageProxy.
 */
class CameraXCameraAdapter(
    private val context: Context,
    private val lifecycleOwner: LifecycleOwner,
    private val jpegDecoder: JpegStillDecoder = AndroidJpegDecoder,
    private val cameraSelector: CameraSelector = CameraSelector.DEFAULT_BACK_CAMERA,
    private val previewSurfaceProvider: Preview.SurfaceProvider? = null,
    private val viewerAnalysisEnabled: Boolean = true,
    private val targetRotation: Int = android.view.Surface.ROTATION_0,
    private val frameWidth: Int = 0,
    private val frameHeight: Int = 0,
    private val motionFrames: Boolean = false,
    private val motionFps: Range<Int>? = null,
    private val nativeLens: NativeCameraCatalog.Lens? = null,
    @Volatile private var nativeSettings: NativeCaptureSettings = NativeCaptureSettings(),
    private val viewerOnly: Boolean = false,
    private val orientSaved: Boolean = nativeLens!=null,
) : CameraAdapter, StoredStillCamera {
    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private var imageCapture = ImageCapture.Builder()
        .setTargetRotation(targetRotation)
        .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
        .build()
    private val imageAnalysis = ImageAnalysis.Builder()
        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
        .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888)
        .build()
    private val latestAnalysis = AtomicReference<CameraXImageProxy?>()
    private val viewerSample=AtomicReference<((Result<List<Double>>)->Unit)?>(null)
    private val viewerFrames=AtomicReference<((CameraXImageProxy)->Unit)?>(null)
    private val streamingPlanes=ViewerPlaneScratch()
    private val viewerReady=AtomicReference<()->Boolean>({ true })
    private val viewerFailure=AtomicReference<((Throwable)->Unit)?>(null)
    fun streamViewerFrames(deliver: (ViewerPreviewFrame)->Unit,failed: (Throwable)->Unit,ready: ()->Boolean={true}) {
        var rgb: FloatArray?=null
        bindFrames({ packet ->
            val size=packet.width*packet.height*3
            val scratch=rgb?.takeIf { it.size==size } ?: FloatArray(size).also { rgb=it }
            deliver(CameraXCaptureBridge.preview(packet,scratch))
        },failed,ready)
    }
    fun streamViewerRows(deliver: (ViewerStreamFrame)->Unit,failed: (Throwable)->Unit,ready: ()->Boolean={true}) =
        bindFrames({ packet -> deliver(CameraXCaptureBridge.streamPreview(packet)) },failed,ready)

    private fun bindFrames(deliver: (CameraXImageProxy)->Unit,failed: (Throwable)->Unit,ready: ()->Boolean) {
        check(viewerOnly && viewerAnalysisEnabled)
        viewerFailure.set(failed);viewerReady.set(ready);viewerFrames.set(deliver)
    }
    fun sampleViewerLight(done: (Result<List<Double>>)->Unit) {
        check(viewerOnly && viewerAnalysisEnabled) { "One-shot viewer light requires an analysis-only session" }
        viewerSample.set(done)
    }
    private val bindError = AtomicReference<Throwable?>()
    private var provider: ProcessCameraProvider? = null
    @Volatile private var liveCamera: androidx.camera.core.Camera?=null
    private val lastStillResult=AtomicReference<Map<String,Any?>?>()
    data class EvaluativeMeter(val state: String,val ev100: Double?)
    @Volatile var meterWatch: ((EvaluativeMeter)->Unit)?=null
    @Volatile private var evaluativeMeter=EvaluativeMeter("inactive",null)
    fun evaluativeMeter(): EvaluativeMeter=evaluativeMeter
    private val nativeControlSerial=java.util.concurrent.atomic.AtomicInteger()
    private val nativeHandler=Handler(Looper.getMainLooper())
    private var nativeTimeout: Runnable?=null
    private var ownedUseCases: List<UseCase> = emptyList()
    private val motionArmed = AtomicBoolean(false)
    @Volatile private var motionHandler: ((ByteArray, Int, Int) -> Unit)? = null
    data class NativeExposure(val supported: Boolean,val index: Int,val lower: Int,val upper: Int,val stepEv: Double) {
        fun metadata(): Map<String,Any?> = mapOf("model" to "camerax_native_exposure_compensation_v1","index" to index,"step_ev" to stepEv,"ev" to index*stepEv)
    }
    fun nativeExposure(): NativeExposure {
        val state=liveCamera?.cameraInfo?.exposureState ?: return NativeExposure(false,0,0,0,0.0)
        return NativeExposure(state.isExposureCompensationSupported && nativeSettings.iso==null,state.exposureCompensationIndex,
            state.exposureCompensationRange.lower,state.exposureCompensationRange.upper,state.exposureCompensationStep.toDouble())
    }
    data class NativeZoom(val ratio: Float,val minimum: Float,val maximum: Float)
    fun lensLabel(zh: Boolean): String=nativeLens?.label(zh) ?: if(zh) "默认相机" else "Default camera"
    fun finderLensLabel(): String?=nativeLens?.finderLabel()
    fun finderFrontFacing(): Boolean?=nativeLens?.front
    val controlLimits by lazy {
        if(viewerOnly || motionFrames || nativeLens==null) NativeControlLimits()
        else NativeControlLimits.from(nativeLens.characteristics)
    }
    @Volatile var meteredIso: Int?=null
        private set
    @Volatile var meteredShutterNs: Long?=null
        private set
    @Volatile var currentFocus: Float?=null
        private set
    fun nativeRequests(): NativeCaptureSettings=nativeSettings
    /** Transient focus-only preview. The regular settings transaction commits the final
     * position and supersedes any unfinished preview request on this same control. */
    @SuppressLint("UnsafeOptInUsageError")
    fun previewFocus(distance: Float,finished: ()->Unit) {
        val camera=liveCamera ?: return finished()
        val max=controlLimits.focusMax ?: return finished()
        if(!distance.isFinite() || distance !in 0f..max) return finished()
        val future=try {
            androidx.camera.camera2.interop.Camera2CameraControl.from(camera.cameraControl)
                .setCaptureRequestOptions(requestOptions(nativeSettings.copy(focusDiopters=distance)))
        } catch(_: IllegalStateException) { finished();return }
        // Preview completion only frees the slot. The final transaction owns error reporting.
        future.addListener({ finished() },mainExecutor())
    }
    @SuppressLint("UnsafeOptInUsageError")
    fun applyNativeSettings(settings: NativeCaptureSettings,checkFormat: Boolean=true,done: (Throwable?)->Unit) {
        val camera=liveCamera ?: return done(CaptureNotReady("Camera is not ready"))
        val validation=runCatching {
            nativeLens?.let { validateNativeSettings(it,settings) }
            require(!checkFormat || outputFormat(settings.format)==boundOutputFormat) { "Format changes require a new camera binding" }
        }.exceptionOrNull()
        if(validation!=null) return done(validation)
        val serial=nativeControlSerial.incrementAndGet();val finished=AtomicBoolean(false)
        nativeTimeout?.let(nativeHandler::removeCallbacks)
        lateinit var timeout: Runnable
        fun finish(error: Throwable?) {
            if(!finished.compareAndSet(false,true)) return
            nativeHandler.removeCallbacks(timeout)
            if(nativeTimeout === timeout) nativeTimeout=null
            done(error)
        }
        timeout=Runnable { if(liveCamera === camera && nativeControlSerial.get()==serial) {
            nativeControlSerial.incrementAndGet();finish(CaptureNotReady("Native camera controls timed out"))
        } }
        nativeTimeout=timeout;nativeHandler.postDelayed(timeout,15_000)
        val future=try { androidx.camera.camera2.interop.Camera2CameraControl.from(camera.cameraControl).setCaptureRequestOptions(requestOptions(settings)) }
            catch(error: Exception) { finish(error);return }
        future.addListener({
            if(liveCamera !== camera || nativeControlSerial.get()!=serial) return@addListener
            val error=runCatching { future.get();Unit }.exceptionOrNull()
            if(error!=null) { finish(error);return@addListener }
            imageCapture.flashMode=when(settings.flash) { "auto"->ImageCapture.FLASH_MODE_AUTO;"on"->ImageCapture.FLASH_MODE_ON;else->ImageCapture.FLASH_MODE_OFF }
            if(!camera.cameraInfo.hasFlashUnit()) { nativeSettings=settings;finish(null);return@addListener }
            val torch=camera.cameraControl.enableTorch(settings.torch)
            torch.addListener({ if(liveCamera===camera && nativeControlSerial.get()==serial) {
                val torchError=runCatching { torch.get();Unit }.exceptionOrNull()
                if(torchError==null) nativeSettings=settings
                finish(torchError)
            } },mainExecutor())
        },mainExecutor())
    }
    @SuppressLint("UnsafeOptInUsageError")
    private fun requestOptions(settings: NativeCaptureSettings): androidx.camera.camera2.interop.CaptureRequestOptions {
        // Replacing the entire option set also removes all overrides when returning to auto.
        val options=androidx.camera.camera2.interop.CaptureRequestOptions.Builder()
        if(settings.lockAe) options.setCaptureRequestOption(CaptureRequest.CONTROL_AE_LOCK,true)
        if(settings.lockAwb) options.setCaptureRequestOption(CaptureRequest.CONTROL_AWB_LOCK,true)
        val temperature=settings.colorTemperatureK
        if(temperature!=null) {
            require(android.os.Build.VERSION.SDK_INT>=36)
            options.setCaptureRequestOption(CaptureRequest.CONTROL_AWB_MODE,CaptureRequest.CONTROL_AWB_MODE_OFF)
                .setCaptureRequestOption(CaptureRequest.COLOR_CORRECTION_MODE,CaptureRequest.COLOR_CORRECTION_MODE_CCT)
                .setCaptureRequestOption(CaptureRequest.COLOR_CORRECTION_COLOR_TEMPERATURE,temperature)
        } else if(settings.whiteBalance!=CaptureRequest.CONTROL_AWB_MODE_AUTO) {
            options.setCaptureRequestOption(CaptureRequest.CONTROL_AWB_MODE,settings.whiteBalance)
        }
        settings.iso?.let {
            options.setCaptureRequestOption(CaptureRequest.CONTROL_AE_MODE,CaptureRequest.CONTROL_AE_MODE_OFF)
            options.setCaptureRequestOption(CaptureRequest.SENSOR_SENSITIVITY,it)
            options.setCaptureRequestOption(CaptureRequest.SENSOR_EXPOSURE_TIME,settings.exposureNs!!)
        }
        settings.focusDiopters?.let {
            options.setCaptureRequestOption(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_OFF)
            options.setCaptureRequestOption(CaptureRequest.LENS_FOCUS_DISTANCE,it)
        }
        if(android.os.Build.VERSION.SDK_INT>=36 && controlLimits.nativeShutterPriority && settings.priorityNs!=null) {
            options.setCaptureRequestOption(CaptureRequest.CONTROL_AE_MODE,CaptureRequest.CONTROL_AE_MODE_ON)
                .setCaptureRequestOption(CaptureRequest.CONTROL_AE_PRIORITY_MODE,CaptureRequest.CONTROL_AE_PRIORITY_MODE_SENSOR_EXPOSURE_TIME_PRIORITY)
                .setCaptureRequestOption(CaptureRequest.SENSOR_EXPOSURE_TIME,settings.priorityNs)
        }
        return options.build()
    }
    fun nativeZoom(): NativeZoom?=liveCamera?.cameraInfo?.zoomState?.value?.let { NativeZoom(it.zoomRatio,it.minZoomRatio,it.maxZoomRatio) }
    /** Nonblocking native controls. Preview coordinates must come from PreviewView's factory. */
    fun zoomTo(ratio: Float,done: (Throwable?)->Unit) {
        val camera=liveCamera ?: return done(CaptureNotReady("Camera is not ready"))
        val state=nativeZoom() ?: return done(CaptureNotReady("Zoom unavailable"))
        if(!ratio.isFinite()) return done(CaptureRejected("Invalid zoom"))
        val future=camera.cameraControl.setZoomRatio(ratio.coerceIn(state.minimum,state.maximum))
        future.addListener({ if(liveCamera === camera) done(runCatching { future.get();Unit }.exceptionOrNull()) },mainExecutor())
    }
    fun meterAt(focus: androidx.camera.core.MeteringPoint?,exposure: androidx.camera.core.MeteringPoint?,
                done: (Boolean,Throwable?)->Unit) {
        val camera=liveCamera ?: return done(false,CaptureNotReady("Camera is not ready"))
        val af=focus?.takeIf { controlLimits.afRegion && nativeSettings.focusDiopters==null }
        val ae=exposure?.takeIf { controlLimits.aeRegion && nativeSettings.iso==null && !nativeSettings.lockAe }
        val builder=when {
            af!=null -> androidx.camera.core.FocusMeteringAction.Builder(af,androidx.camera.core.FocusMeteringAction.FLAG_AF).apply {
                if(ae!=null) addPoint(ae,androidx.camera.core.FocusMeteringAction.FLAG_AE)
                setAutoCancelDuration(4,TimeUnit.SECONDS)
            }
            ae!=null -> androidx.camera.core.FocusMeteringAction.Builder(ae,androidx.camera.core.FocusMeteringAction.FLAG_AE).disableAutoCancel()
            else -> {
                val clear=camera.cameraControl.cancelFocusAndMetering()
                clear.addListener({ if(liveCamera===camera) done(false,runCatching { clear.get() }.exceptionOrNull()) },mainExecutor())
                return
            }
        }
        val action=builder.build()
        if(!camera.cameraInfo.isFocusMeteringSupported(action)) return done(false,CaptureRejected("Point metering unavailable"))
        val future=camera.cameraControl.startFocusAndMetering(action)
        future.addListener({ if(liveCamera === camera) {
            val result=runCatching { future.get().isFocusSuccessful && af!=null };done(result.getOrDefault(false),result.exceptionOrNull())
        } },mainExecutor())
    }
    fun stillGeometry(): IntArray?=imageCapture.resolutionInfo?.let { intArrayOf(it.resolution.width,it.resolution.height,it.rotationDegrees) }
    override fun plannedOrientationDegrees(): Int?=stillGeometry()?.get(2)
    override fun plannedDimensions(): Pair<Int,Int>?=if(nativeSettings.format=="raw") null else stillGeometry()?.let { if(orientSaved && it[2] in listOf(90,270)) it[1] to it[0] else it[0] to it[1] }
    @Synchronized fun setNativeExposureIndex(index: Int): NativeExposure {
        if(Looper.myLooper() == Looper.getMainLooper()) throw CaptureRejected("Exposure adjustment must run on a worker thread")
        ensureBound();val state=nativeExposure()
        require(state.supported && index in state.lower..state.upper) { "native exposure compensation unavailable or out of range" }
        liveCamera!!.cameraControl.setExposureCompensationIndex(index).get(10,TimeUnit.SECONDS)
        return nativeExposure()
    }
    /** Shooting control: returns immediately and does not take the workflow lock. */
    fun adjustExposureCompensation(index: Int,done: (Throwable?)->Unit) {
        val camera=liveCamera ?: return done(CaptureNotReady("Camera is not ready"))
        val state=nativeExposure()
        if(!state.supported || index !in state.lower..state.upper) return done(CaptureRejected("native exposure compensation unavailable or out of range"))
        val future=camera.cameraControl.setExposureCompensationIndex(index)
        future.addListener({
            if(liveCamera === camera) done(runCatching { future.get();Unit }.exceptionOrNull())
            else done(CaptureNotReady("Camera is not ready"))
        },mainExecutor())
    }
    @Volatile private var bound = false
    @Volatile private var closed = false
    @Volatile private var boundOutputFormat = ImageCapture.OUTPUT_FORMAT_JPEG
    @Volatile private var reported = CameraCapabilities(
        previewIsNotCapture = true,
        previewMayIlluminateViewer = true,
    )

    fun bind(preferHdr: Boolean = false, onBound: ((Throwable?) -> Unit)? = null) {
        bindFormat(if(preferHdr) ImageCapture.OUTPUT_FORMAT_JPEG_ULTRA_HDR else outputFormat(nativeSettings.format),onBound)
    }
    private fun outputFormat(format: String)=when(format) { "raw"->ImageCapture.OUTPUT_FORMAT_RAW;"ultra_hdr"->ImageCapture.OUTPUT_FORMAT_JPEG_ULTRA_HDR;else->ImageCapture.OUTPUT_FORMAT_JPEG }

    private fun bindFormat(outputFormat: Int,onBound: ((Throwable?) -> Unit)? = null) {
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener(
            {
                if(closed) {
                    onBound?.invoke(CaptureRejected("Camera adapter has closed."))
                    return@addListener
                }
                try {
                    val cameraProvider = future.get()
                    nativeLens?.let { validateNativeSettings(it) }
                    val captureBuilder = ImageCapture.Builder()
                        .setTargetRotation(targetRotation)
                        .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
                        .setOutputFormat(outputFormat)
                        .apply { resolution()?.let(::setResolutionSelector) }
                    configureNative(captureBuilder)
                    val candidate = captureBuilder.build().also { it.flashMode=when(nativeSettings.flash) { "on"->ImageCapture.FLASH_MODE_ON;"auto"->ImageCapture.FLASH_MODE_AUTO;else->ImageCapture.FLASH_MODE_OFF } }
                    // Exact native streams already have this grid. A second crop in target rotation can trim portrait captures.
                    if(nativeLens==null && frameWidth>0 && frameHeight>0 && outputFormat!=ImageCapture.OUTPUT_FORMAT_RAW) candidate.setCropAspectRatio(android.util.Rational(frameWidth,frameHeight))
                    if (viewerAnalysisEnabled) imageAnalysis.setAnalyzer(cameraExecutor) { image ->
                        try {
                            if(!viewerOnly || bound && (viewerSample.get()!=null || viewerFrames.get()!=null)) {
                                if(viewerOnly && viewerSample.get()==null && !viewerReady.get().invoke()) return@setAnalyzer
                                val packet=CameraXImageProxies.from(image,CameraXUseCase.IMAGE_ANALYSIS,jpegDecoder,
                                    if(viewerOnly && viewerFrames.get()!=null) streamingPlanes else null)
                                val streaming=viewerFrames.get()
                                if(viewerOnly && streaming!=null) {
                                    // Plane storage can be reused when the synchronous reader returns.
                                    streaming(packet)
                                }
                                else if(viewerOnly) viewerSample.getAndSet(null)?.let { done ->
                                    val result=runCatching { ViewerIlluminantSampler.mean(CameraXCaptureBridge.preview(packet)) }
                                    mainExecutor().execute { if(!closed) done(result) }
                                } else latestAnalysis.set(packet)
                            }
                        } catch (error: CaptureException) {
                            latestAnalysis.set(null)
                            if(viewerOnly) viewerFailure.getAndSet(null)?.let { failed -> mainExecutor().execute { if(!closed) failed(error) } }
                        } finally {
                            image.close()
                        }
                    }
                    if(ownedUseCases.isNotEmpty()) cameraProvider.unbind(*ownedUseCases.toTypedArray())
                    latestAnalysis.set(null)
                    val useCases = mutableListOf<UseCase>()
                    if(viewerOnly) useCases.add(imageAnalysis)
                    else {
                    if (!motionFrames || outputFormat == ImageCapture.OUTPUT_FORMAT_RAW) useCases.add(candidate)
                    if (outputFormat != ImageCapture.OUTPUT_FORMAT_RAW || nativeSettings.format=="raw") {
                        if (viewerAnalysisEnabled && !motionFrames) useCases.add(imageAnalysis)
                        if (motionFrames) useCases.add(motionAnalysis())
                        previewSurfaceProvider?.let { surface ->
                            useCases.add(Preview.Builder().setTargetRotation(targetRotation)
                                .apply { setResolutionSelector(previewResolution());configureNative(this) }
                                .build().also { it.setSurfaceProvider(surface) })
                        }
                    }
                    if (useCases.isEmpty()) useCases.add(candidate)
                    }
                    val camera = cameraProvider.bindToLifecycle(lifecycleOwner,nativeLens?.selector() ?: cameraSelector,*useCases.toTypedArray())
                    ownedUseCases=useCases
                    liveCamera=camera
                    provider = cameraProvider
                    imageCapture = candidate
                    boundOutputFormat = outputFormat
                    reported = capabilitiesFrom(camera.cameraInfo)
                    bound = true
                    bindError.set(null)
                    if(viewerOnly) onBound?.invoke(null) else applyNativeSettings(nativeSettings,checkFormat=false) { error ->
                        if(error!=null) { bound=false;bindError.set(error) }
                        onBound?.invoke(error)
                    }
                    return@addListener
                } catch (error: Throwable) {
                    bound = false
                    bindError.set(error)
                }
                onBound?.invoke(bindError.get())
            },
            mainExecutor(),
        )
    }

    fun unbind() {
        disarmMotion()
        nativeControlSerial.incrementAndGet();nativeTimeout?.let(nativeHandler::removeCallbacks);nativeTimeout=null
        liveCamera=null
        meterWatch=null
        evaluativeMeter=EvaluativeMeter("inactive",null)
        closed = true
        bound = false
        latestAnalysis.set(null)
        viewerSample.set(null)
        viewerFrames.set(null);viewerFailure.set(null)
        try {
            imageAnalysis.clearAnalyzer()
            if(ownedUseCases.isNotEmpty()) provider?.unbind(*ownedUseCases.toTypedArray())
            ownedUseCases=emptyList()
        } finally {
            cameraExecutor.shutdownNow()
        }
    }

    override fun capabilities(): CameraCapabilities = reported
    override fun transfersStillOwnership(): Boolean = true

    @Synchronized
    override fun sourceFileName()=if(nativeSettings.format=="raw") "source.dng" else "source.jpg"

    private data class MeterSample(val iso: Int,val ns: Long,val time: Long)
    @Volatile private var lastAuto: MeterSample?=null

    @SuppressLint("UnsafeOptInUsageError")
    @Synchronized
    override fun saveStill(target: File): StoredStillInfo {
        if(viewerOnly) throw CaptureRejected("Viewer light sessions cannot expose a roll")
        if(Looper.myLooper() == Looper.getMainLooper()) throw CaptureRejected("Still capture must run on a worker thread")
        ensureBound();ensureOutputFormat(nativeSettings.format=="ultra_hdr",nativeSettings.format=="raw")
        require(!target.exists()) { "capture source must not be overwritten" }
        val plan=nativeSettings
        if(plan.priorityNs==null || controlLimits.nativeShutterPriority) return saveBoundStill(target,plan)
        val sample=lastAuto?.takeIf { android.os.SystemClock.elapsedRealtime()-it.time<2000 }
            ?: throw CaptureNotReady("Wait for the exposure meter")
        val shot=plan.forMeteredShot(sample.iso,sample.ns,requireNotNull(controlLimits.iso))
        val active=liveCamera ?: throw CaptureNotReady("Camera is not ready")
        val control=androidx.camera.camera2.interop.Camera2CameraControl.from(active.cameraControl)
        // This is a worker. Change only the per-shot requests and always restore the
        // metering preview, even on timeout, cancellation or an image-save error.
        lastAuto=null
        try {
            control.setCaptureRequestOptions(requestOptions(shot)).get(15,TimeUnit.SECONDS)
            if(active!==liveCamera) throw CaptureNotReady("Camera changed during exposure")
            return saveBoundStill(target,shot)
        } finally {
            if(active===liveCamera) {
                lastAuto=null
                control.setCaptureRequestOptions(requestOptions(plan)).get(15,TimeUnit.SECONDS)
            }
        }
    }

    private fun saveBoundStill(target: File,shot: NativeCaptureSettings): StoredStillInfo {
        val nativeEv=nativeExposure();val nativeZoomRatio=nativeZoom()?.ratio ?: 1f
        lastStillResult.set(null)
        val done=CountDownLatch(1);val abandoned=AtomicBoolean(false);val error=AtomicReference<Throwable?>()
        imageCapture.takePicture(ImageCapture.OutputFileOptions.Builder(target).build(),mainExecutor(),
            object: ImageCapture.OnImageSavedCallback {
                override fun onImageSaved(result: ImageCapture.OutputFileResults) { if(abandoned.get()) target.delete();done.countDown() }
                override fun onError(exception: ImageCaptureException) { error.set(exception);if(abandoned.get()) target.delete();done.countDown() }
            })
        try {
            val timeout=maxOf(30L,(shot.shutterNs ?: 0L)/1_000_000_000L+15L)
            if(!done.await(timeout,TimeUnit.SECONDS)) throw CaptureNotReady("Still capture timed out")
            error.get()?.let { throw CaptureNotReady(it.message ?: "Still capture failed") }
            java.io.FileOutputStream(target,true).use { it.fd.sync() }
            val raw=nativeSettings.format=="raw"
            val hdr=nativeSettings.format=="ultra_hdr"
            val result=lastStillResult.get().orEmpty()
            // DNG EXIF support varies by vendor. The measured still result is a fallback.
            val exif=try { android.media.ExifInterface(target.path) }
                catch(e: java.io.IOException) { if(!raw) throw e else null }
                catch(e: IllegalArgumentException) { if(!raw) throw e else null }
            fun measurement(tag: String)=exif?.getAttributeDouble(tag,0.0)?.takeIf { it.isFinite() && it>0 }
            val orientation=if(orientSaved) exif?.getAttributeInt("Orientation",1)?.takeIf { it in 1..8 } ?: 1 else 1
            val size=if(raw) DngRawDecoder.storedDimensions(target,applyOrientation=true) else {
                val (w,h)=JpegSize.read(target)
                CapturePixelOrientation(w,h,orientation).let { it.width to it.height }
            }
            val extra=mapOf("native_exposure_compensation" to nativeEv.metadata(),"native_zoom_ratio" to nativeZoomRatio,
                "native_capture_requests" to nativeSettings.metadata(),"native_camera" to (nativeLens?.metadata() ?: emptyMap<String,Any?>()),
                "stored_pixel_orientation" to when { raw->"dng_exif_v1";orientSaved->"exif_v1";else->"encoded_v0" },
                "native_capture_result" to result,
                "shutter_priority" to nativeSettings.priorityNs?.let {
                    mapOf("strategy" to if(shot.priorityNs==null) "metered_iso" else "native","requested_iso" to shot.iso)
                },
                "applied_exif_orientation" to if(raw) null else orientation,
                "exif_aperture" to measurement("FNumber"),
                "exif_focal_length_mm" to measurement("FocalLength"),
                "exif_equivalent_focal_length_mm" to measurement("FocalLengthIn35mmFilm")?.toInt())
            val record=CaptureRecord(when {
                raw -> CaptureKind.SENSOR_RAW_DNG
                hdr -> CaptureKind.ULTRA_HDR_GAINMAP
                else -> CaptureKind.DISPLAY_REFERRED_SRGB
            },!raw,sourceEncoding=when {
                raw -> "stored_sensor_dng_v2"
                hdr -> "stored_ultra_hdr_jpeg_r_v1"
                else -> "iec61966_2_1_srgb"
            },bitDepth=if(raw) null else 8,hdrGainmap=if(hdr) "present_not_applied" else "absent",
                exposureTimeNs=measurement("ExposureTime")?.let { Math.round(it*1e9) }?.takeIf { it>0 }
                    ?: (result["exposure_time_ns"] as? Number)?.toLong()?.takeIf { it>0 },
                iso=(measurement("PhotographicSensitivity") ?: measurement("ISOSpeedRatings"))?.toInt()?.takeIf { it>0 }
                    ?: (result["iso"] as? Number)?.toInt()?.takeIf { it>0 })
            return StoredStillInfo(size.first,size.second,record,extra)
        } finally { abandoned.set(true) }
    }

    @Synchronized
    override fun captureStill(request: StillCaptureRequest): CaptureSource {
        if(viewerOnly) throw CaptureRejected("Viewer light sessions cannot expose a roll")
        if (Looper.myLooper() == Looper.getMainLooper())
            throw CaptureRejected("Still capture must run on a worker thread.")
        ensureBound()
        if (request.preferRaw) {
            if (request.preferHdr) throw CaptureRejected("RAW and Ultra HDR are separate capture modes.")
            if (!capabilities().supportsDng) throw CaptureNotReady("This CameraX camera has no RAW DNG output.")
            ensureOutputFormat(false,true)
            return takeDng()
        }
        if (request.preferHdr && !capabilities().supportsUltraHdr)
            throw CaptureNotReady("This CameraX device does not support Ultra HDR capture.")
        ensureOutputFormat(request.preferHdr)
        val proxy = takeStill()
        return CameraXCaptureBridge.still(proxy, request, capabilities())
    }

    override fun previewForViewer(): ViewerPreviewFrame {
        ensureBound()
        val proxy = latestAnalysis.get() ?: throw CaptureNotReady(
            "CameraX ImageAnalysis has not produced a viewer frame yet.",
        )
        return CameraXCaptureBridge.preview(proxy)
    }

    private fun ensureBound() {
        bindError.get()?.let { error ->
            throw CaptureNotReady(error.message ?: "CameraX bind failed.")
        }
        if (!bound) {
            throw CaptureNotReady(
                "CameraX adapter is not bound. Do not substitute a preview frame or a JPEG thumbnail for RAW.",
            )
        }
    }

    private fun ensureOutputFormat(preferHdr: Boolean,preferRaw: Boolean=false) {
        val desired = if (preferRaw) ImageCapture.OUTPUT_FORMAT_RAW else if (preferHdr) ImageCapture.OUTPUT_FORMAT_JPEG_ULTRA_HDR else ImageCapture.OUTPUT_FORMAT_JPEG
        if (boundOutputFormat == desired) return
        if (Looper.myLooper() == Looper.getMainLooper())
            throw CaptureRejected("Camera capture and format changes must run on a worker thread.")
        val latch = CountDownLatch(1)
        mainExecutor().execute { bindFormat(desired) { latch.countDown() } }
        if (!latch.await(20,TimeUnit.SECONDS)) throw CaptureNotReady("CameraX format change timed out.")
        ensureBound()
    }

    private fun takeDng(): DngCapture {
        val file=File.createTempFile("film-raw-", ".dng",context.cacheDir)
        val latch=CountDownLatch(1)
        val abandoned=AtomicBoolean(false)
        val failure=AtomicReference<Throwable?>()
        try {
            imageCapture.takePicture(ImageCapture.OutputFileOptions.Builder(file).build(),cameraExecutor,
                object : ImageCapture.OnImageSavedCallback {
                    override fun onImageSaved(result: ImageCapture.OutputFileResults) {
                        if (abandoned.get()) file.delete()
                        latch.countDown()
                    }
                    override fun onError(error: ImageCaptureException) {
                        failure.set(error)
                        if (abandoned.get()) file.delete()
                        latch.countDown()
                    }
                })
            if (!latch.await(30,TimeUnit.SECONDS)) throw CaptureNotReady("RAW DNG capture timed out.")
            failure.get()?.let { throw CaptureNotReady(it.message ?: "RAW DNG capture failed.") }
            if (file.length() !in 8..(512L*1024*1024)) throw CaptureRejected("RAW DNG file size is invalid.")
            return DngCapture(file.readBytes())
        } finally {
            abandoned.set(true)
            file.delete()
        }
    }

    private fun takeStill(): CameraXImageProxy {
        val latch = CountDownLatch(1)
        val captured = AtomicReference<CameraXImageProxy?>()
        val failure = AtomicReference<Throwable?>()
        imageCapture.takePicture(
            cameraExecutor,
            object : ImageCapture.OnImageCapturedCallback() {
                override fun onCaptureSuccess(image: ImageProxy) {
                    try {
                        captured.set(
                            CameraXImageProxies.from(
                                image,
                                CameraXUseCase.IMAGE_CAPTURE,
                                jpegDecoder,
                            ),
                        )
                    } catch (error: Throwable) {
                        failure.set(error)
                    } finally {
                        image.close()
                        latch.countDown()
                    }
                }

                override fun onError(exception: ImageCaptureException) {
                    failure.set(exception)
                    latch.countDown()
                }
            },
        )
        if (!latch.await(20, TimeUnit.SECONDS)) {
            throw CaptureNotReady("ImageCapture timed out.")
        }
        failure.get()?.let { error ->
            when (error) {
                is CaptureException -> throw error
                else -> throw CaptureNotReady(error.message ?: "ImageCapture failed.")
            }
        }
        return captured.get() ?: throw CaptureNotReady("ImageCapture produced no buffer.")
    }

    private fun recordEvaluativeMeter(result: android.hardware.camera2.TotalCaptureResult) {
        val ae=result.get(android.hardware.camera2.CaptureResult.CONTROL_AE_STATE)
        val state=when(ae) {
            android.hardware.camera2.CaptureResult.CONTROL_AE_STATE_SEARCHING->"searching"
            android.hardware.camera2.CaptureResult.CONTROL_AE_STATE_CONVERGED->"converged"
            android.hardware.camera2.CaptureResult.CONTROL_AE_STATE_LOCKED->"locked"
            android.hardware.camera2.CaptureResult.CONTROL_AE_STATE_FLASH_REQUIRED->"flash"
            android.hardware.camera2.CaptureResult.CONTROL_AE_STATE_PRECAPTURE->"precapture"
            else->"inactive"
        }
        val iso=result.get(android.hardware.camera2.CaptureResult.SENSOR_SENSITIVITY)
        val exposureNs=result.get(android.hardware.camera2.CaptureResult.SENSOR_EXPOSURE_TIME)
        val aperture=result.get(android.hardware.camera2.CaptureResult.LENS_APERTURE)
        if(nativeSettings.priorityNs!=null && !controlLimits.nativeShutterPriority &&
            iso!=null && iso>0 && exposureNs!=null && exposureNs>0 &&
            result.get(android.hardware.camera2.CaptureResult.CONTROL_AE_MODE)==CaptureRequest.CONTROL_AE_MODE_ON &&
            result.get(android.hardware.camera2.CaptureResult.CONTROL_CAPTURE_INTENT)==CaptureRequest.CONTROL_CAPTURE_INTENT_PREVIEW) {
            lastAuto=MeterSample(iso,exposureNs,android.os.SystemClock.elapsedRealtime())
        }
        meteredIso=iso
        meteredShutterNs=exposureNs
        currentFocus=result.get(android.hardware.camera2.CaptureResult.LENS_FOCUS_DISTANCE)
        val ev=if(state!="inactive" && iso!=null && iso>0 && exposureNs!=null && exposureNs>0 && aperture!=null && aperture>0f) {
            val seconds=exposureNs/1e9
            val value=kotlin.math.log2(aperture.toDouble()*aperture/seconds)-kotlin.math.log2(iso/100.0)
            if(value.isFinite()) kotlin.math.round(value*10)/10.0 else null
        } else null
        val previous=evaluativeMeter
        if(previous.state==state && previous.ev100==ev) return
        val next=EvaluativeMeter(state,ev)
        evaluativeMeter=next
        val watch=meterWatch ?: return
        mainExecutor().execute { if(meterWatch===watch) watch(next) }
    }
    @SuppressLint("UnsafeOptInUsageError")
    private fun <T> configureNative(builder: androidx.camera.core.ExtendableBuilder<T>) {
        val interop=Camera2Interop.Extender(builder)
        interop.setSessionCaptureCallback(object: android.hardware.camera2.CameraCaptureSession.CaptureCallback() {
            override fun onCaptureCompleted(session: android.hardware.camera2.CameraCaptureSession,request: android.hardware.camera2.CaptureRequest,result: android.hardware.camera2.TotalCaptureResult) {
                recordEvaluativeMeter(result)
                if(result.get(android.hardware.camera2.CaptureResult.CONTROL_CAPTURE_INTENT)!=CaptureRequest.CONTROL_CAPTURE_INTENT_STILL_CAPTURE) return
                val physical=if(android.os.Build.VERSION.SDK_INT>=28) result.get(android.hardware.camera2.CaptureResult.LOGICAL_MULTI_CAMERA_ACTIVE_PHYSICAL_ID) else null
                lastStillResult.set(mapOf("sensor_timestamp_ns" to result.get(android.hardware.camera2.CaptureResult.SENSOR_TIMESTAMP),
                    "iso" to result.get(android.hardware.camera2.CaptureResult.SENSOR_SENSITIVITY),
                    "exposure_time_ns" to result.get(android.hardware.camera2.CaptureResult.SENSOR_EXPOSURE_TIME),
                    "aperture" to result.get(android.hardware.camera2.CaptureResult.LENS_APERTURE),
                    "focal_length_mm" to result.get(android.hardware.camera2.CaptureResult.LENS_FOCAL_LENGTH),
                    "focus_diopters" to result.get(android.hardware.camera2.CaptureResult.LENS_FOCUS_DISTANCE),
                    "ae_mode" to result.get(android.hardware.camera2.CaptureResult.CONTROL_AE_MODE),
                    "af_mode" to result.get(android.hardware.camera2.CaptureResult.CONTROL_AF_MODE),
                    "awb_mode" to result.get(android.hardware.camera2.CaptureResult.CONTROL_AWB_MODE),
                    "awb_lock" to result.get(android.hardware.camera2.CaptureResult.CONTROL_AWB_LOCK),
                    "color_temperature_k" to if(android.os.Build.VERSION.SDK_INT>=36) result.get(android.hardware.camera2.CaptureResult.COLOR_CORRECTION_COLOR_TEMPERATURE) else null,
                    "active_physical_id" to physical))
            }
        })
    }
    private fun validateNativeSettings(lens: NativeCameraCatalog.Lens,settings: NativeCaptureSettings=nativeSettings) {
        val format=CameraOutputCatalog.streamFormat(settings.format,motionFrames)
        if(frameWidth>0 && frameHeight>0) require(lens.sizes(format).any { (it.first==frameWidth && it.second==frameHeight) || (it.first==frameHeight && it.second==frameWidth) }) { "Selected lens and format cannot provide this roll's capture size" }
        require(settings.format!="ultra_hdr" || lens.ultraHdr) { "Ultra HDR is unavailable for this camera selection" }
        require(settings.format!="raw" || lens.rawCapture) { "RAW file capture is unavailable for this selection" }
        require(controlLimits.forLens(settings)==settings) { "Unsupported manual control for the selected camera" }
        if(motionFrames) require(settings==NativeCaptureSettings()) { "Native still controls are not applied to motion capture" }
    }
    @SuppressLint("UnsafeOptInUsageError")
    private fun capabilitiesFrom(info: androidx.camera.core.CameraInfo): CameraCapabilities {
        val camera2 = Camera2CameraInfo.from(info)
        val caps = camera2.getCameraCharacteristic(
            CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES,
        ) ?: intArrayOf()
        val supportsRaw = nativeLens?.raw ?: caps.contains(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_RAW)
        val pixelArray: Size? = nativeLens?.characteristics?.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE) ?: camera2.getCameraCharacteristic(
            CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE,
        )
        return CameraCapabilities(
            maxStillWidth = pixelArray?.width,
            maxStillHeight = pixelArray?.height,
            supportsDng = supportsRaw && ImageCapture.getImageCaptureCapabilities(info).supportedOutputFormats.contains(ImageCapture.OUTPUT_FORMAT_RAW),
            supportsUltraHdr = nativeLens?.ultraHdr ?: (android.os.Build.VERSION.SDK_INT >= 34 &&
                ImageCapture.getImageCaptureCapabilities(info).supportedOutputFormats.contains(ImageCapture.OUTPUT_FORMAT_JPEG_ULTRA_HDR)),
            supportsUnprocessedRaw = supportsRaw,
            previewIsNotCapture = true,
            previewMayIlluminateViewer = true,
        )
    }

    fun armMotion(handler: (ByteArray, Int, Int) -> Unit) {
        require(motionFrames) { "motion frames are not bound" }
        motionHandler = handler
        motionArmed.set(true)
    }

    fun disarmMotion() {
        motionArmed.set(false)
        motionHandler = null
    }

    fun acceptsMotion(): Boolean = motionFrames && !closed

    private fun resolution(): ResolutionSelector? {
        if (frameWidth <= 0 || frameHeight <= 0) return null
        return ResolutionSelector.Builder().setAspectRatioStrategy(
            if(kotlin.math.abs(frameWidth.toDouble()/frameHeight-16.0/9)<.05) androidx.camera.core.resolutionselector.AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY
            else androidx.camera.core.resolutionselector.AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY
        ).setResolutionStrategy(
            ResolutionStrategy(Size(frameWidth, frameHeight), if(nativeLens!=null) ResolutionStrategy.FALLBACK_RULE_NONE else ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER),
        ).build()
    }

    /** Viewfinder is a display surface, not a second full-size still stream. */
    private fun previewResolution(): ResolutionSelector = ResolutionSelector.Builder()
        .setAspectRatioStrategy(
            if(frameWidth>0 && frameHeight>0 && kotlin.math.abs(frameWidth.toDouble()/frameHeight-16.0/9)<.05)
                androidx.camera.core.resolutionselector.AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY
            else androidx.camera.core.resolutionselector.AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY)
        .setResolutionStrategy(ResolutionStrategy(Size(1920,1080),ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER))
        .build()

    @SuppressLint("UnsafeOptInUsageError")
    private fun motionAnalysis(): ImageAnalysis {
        val builder = ImageAnalysis.Builder()
            .setTargetRotation(targetRotation)
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_BLOCK_PRODUCER)
            .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888)
        resolution()?.let { builder.setResolutionSelector(it) }
        motionFps?.let { Camera2Interop.Extender(builder).setCaptureRequestOption(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it) }
        return builder.build().also { analysis ->
            analysis.setAnalyzer(cameraExecutor) { image ->
                if (!motionArmed.get()) {
                    image.close()
                    return@setAnalyzer
                }
                try {
                    val jpeg = YuvJpeg.encode(image)
                    val width = image.width
                    val height = image.height
                    image.close()
                    motionHandler?.invoke(jpeg, width, height)
                } catch (_: Throwable) {
                    runCatching { image.close() }
                }
            }
        }
    }

    private fun mainExecutor(): Executor {
        val handler = Handler(Looper.getMainLooper())
        return Executor { command -> handler.post(command) }
    }
}
