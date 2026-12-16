package com.filmfoundry.platform

import android.content.Context
import androidx.camera.core.Preview
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import java.io.File
import java.util.concurrent.Executor

/** The sheet owns its camera binding and a single private capture, never a roll. */
class SingleStillCamera(context: Context, private val owner: LifecycleOwner) {
    private val app=context.applicationContext
    var adapter: CameraXCameraAdapter?=null
        private set
    private val root=File(app.cacheDir,"sheet_sources")

    fun bind(surface: Preview.SurfaceProvider,rotation: Int,lens: NativeCameraCatalog.Lens?,
             settings: NativeCaptureSettings,size: Pair<Int,Int>,onReady: (Throwable?)->Unit) {
        unbind()
        val session=CameraXCameraAdapter(app,owner,previewSurfaceProvider=surface,viewerAnalysisEnabled=false,
            frameWidth=size.first,frameHeight=size.second,targetRotation=rotation,nativeLens=lens,nativeSettings=settings,orientSaved=true)
        adapter=session
        session.bind callback@{ error ->
            if(adapter!==session || !owner.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) return@callback
            val actual=session.stillGeometry()?.let { it[0] to it[1] }
            val failure=error ?: if(actual!=size && actual!=(size.second to size.first))
                IllegalStateException("Camera did not bind the requested size") else null
            if(failure!=null) unbind()
            onReady(failure)
        }
    }

    fun take(executor: Executor,aspect: com.filmfoundry.workflow.SheetAspect,onCaptured: (SheetCapture)->Unit,onError: (Throwable)->Unit) {
        val session=adapter ?: return onError(CaptureNotReady("Camera is not ready"))
        executor.execute {
            try {
                val cutoff=System.currentTimeMillis()-86400000L
                root.listFiles()?.filter { it.isFile && it.name.startsWith("sheet-") && it.lastModified()<cutoff }
                    ?.forEach { it.delete() }
                val shot=SheetCapture.take(session,root,aspect)
                try { onCaptured(shot) } catch(error: Throwable) { shot.close();throw error }
            } catch(error: Throwable) {
                onError(error)
            }
        }
    }

    fun unbind() {
        val old=adapter
        adapter=null
        old?.unbind()
    }
}
