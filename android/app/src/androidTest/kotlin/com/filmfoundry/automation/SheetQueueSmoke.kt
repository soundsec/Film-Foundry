package com.filmfoundry.automation

import android.content.Context
import android.graphics.Bitmap
import com.filmfoundry.app.session.ProcessingWork
import com.filmfoundry.app.session.SheetProcessing
import com.filmfoundry.platform.*
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Two tiny synthetic stills in the runner's isolated files, scratch and no-backup directories. */
internal object SheetQueueSmoke {
    fun run(context: Context, workspace: File, onMain: (() -> Unit) -> Unit) {
        val directory = File(context.noBackupFilesDir, "sheet_queue_v1")
        check(context.applicationContext === context &&
            context.filesDir.canonicalFile == File(workspace, "files") &&
            context.cacheDir.canonicalFile == File(workspace, "scratch") &&
            directory.canonicalFile == File(workspace, "private/sheet_queue_v1")
        ) { "Sheet queue test requires isolated storage" }
        val camera=object: StoredStillCamera {
            override fun saveStill(target: File): StoredStillInfo {
                val bitmap=Bitmap.createBitmap(48,32,Bitmap.Config.ARGB_8888)
                try {
                    bitmap.eraseColor(0xff7199ba.toInt())
                    target.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.JPEG,95,it)) }
                } finally { bitmap.recycle() }
                return StoredStillInfo(48,32,CaptureRecord(CaptureKind.DISPLAY_REFERRED_SRGB,true,
                    sourceEncoding="iec61966_2_1_srgb",iso=200),mapOf("applied_exif_orientation" to 1))
            }
        }
        fun await(label: String,ready: ()->Boolean) {
            val latch=CountDownLatch(1)
            lateinit var stop: ()->Unit
            onMain { stop=ProcessingWork.observe { if(ready()) latch.countDown() } }
            try { check(latch.await(15,TimeUnit.SECONDS)) { "$label · ${SheetProcessing.message}" } }
            finally { onMain(stop) }
        }
        val spool=SheetQueue(directory)
        check(spool.restore().isEmpty())
        spool.append(SheetCapture.take(camera,context.cacheDir),SheetQueue.Options("wet",11,false,3072,true))
        val next=SheetCapture.take(camera,context.cacheDir)
        onMain { SheetProcessing.initialize(context) }
        await("restore") { SheetProcessing.retryable && SheetProcessing.count==1 }
        onMain {
            SheetProcessing.retry(context)
            check(SheetProcessing.active) { SheetProcessing.message }
            SheetProcessing.enqueue(context,next,SheetQueue.Options("paper",12,true,1280,false)) { }
            ProcessingWork.pauseCurrent()
        }
        await("pause") { SheetProcessing.retryable && SheetProcessing.count==2 }
        val gallery=PrivateScanStore(AndroidStorageAdapter(context))
        check(gallery.count()==0)
        onMain { SheetProcessing.retry(context) }
        await("print") { !ProcessingWork.busy }
        val photos=gallery.listNewest()
        check(photos.map { it.materialChoiceId }==listOf("paper","wet")) { SheetProcessing.message }
        check(photos[0].sheetImageOnly && photos[1].hasSheet)
        check(photos.all { it.width==48 && it.height==32 })
        check(SheetProcessing.count==0 && SheetQueue(directory).restore().isEmpty())
    }
}
