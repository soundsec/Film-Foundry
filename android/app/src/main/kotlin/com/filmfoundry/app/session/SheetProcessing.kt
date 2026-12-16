package com.filmfoundry.app.session

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.filmfoundry.app.ui.MobileLanguages
import com.filmfoundry.platform.AndroidStorageAdapter
import com.filmfoundry.platform.PrivateScanStore
import com.filmfoundry.platform.SheetCapture
import com.filmfoundry.platform.SheetQueue
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicBoolean

/** Ingest never waits for rendering. One foreground-service lease drains the FIFO.
 * Only tickets cross that boundary, never an Activity, bitmap or open decoder. */
internal object SheetProcessing {
    private val main=Handler(Looper.getMainLooper())
    private val ingest=Executors.newSingleThreadExecutor()
    private val pending=LinkedBlockingQueue<SheetQueue.Ticket>()
    private lateinit var spool: SheetQueue
    private var initialized=false
    private var retiring=false
    private var paused=false
    val count get()=pending.size
    val retryable get()=count>0 && !ProcessingWork.busy && !retiring
    val cameraAllowed get()=ProcessingWork.availableTo(this)
    val active get()=ProcessingWork.busy && ProcessingWork.snapshot.owner===this
    var message=""
        private set
    var published=0L
        private set

    fun initialize(context: Context) {
        if(initialized) return
        initialized=true
        val app=context.applicationContext
        ingest.execute {
            val restored=runCatching {
                spool=SheetQueue(File(app.noBackupFilesDir,"sheet_queue_v1"))
                spool.restore()
            }
            main.post {
                restored.onSuccess {
                    if(it.isNotEmpty()) {
                        pending.addAll(it)
                        paused=true
                        ProcessingWork.refresh()
                    }
                }.onFailure { initialized=false }
            }
        }
    }

    /** Ownership transfers on success. An unsuccessful handoff leaves the source intact. */
    fun enqueue(context: Context,source: SheetCapture,options: SheetQueue.Options,done: (Throwable?)->Unit) {
        check(Looper.myLooper()==Looper.getMainLooper())
        val app=context.applicationContext
        initialize(app)
        ingest.execute {
            val stored=runCatching { spool.append(source,options) }
            main.post {
                stored.onSuccess {
                    pending.add(it)
                    if(!paused && retryable) start(app) else ProcessingWork.refresh()
                }
                done(stored.exceptionOrNull())
            }
        }
    }

    fun retry(context: Context) {
        if(retryable) start(context.applicationContext)
    }

    fun discard(context: Context) {
        if(!retryable) return
        val head=pending.element()
        val words=MobileLanguages.forContext(MobileLanguages.configured(context.applicationContext))
        retiring=true
        ProcessingWork.refresh()
        ingest.execute {
            val result=runCatching { head.retire() }
            main.post {
                retiring=false
                message=if(result.isSuccess) {
                    pending.remove(head)
                    paused=pending.isNotEmpty()
                    words.text("已放弃第一张","First sheet discarded")
                } else words.text("未能删除原件","Unable to discard original")
                ProcessingWork.refresh()
            }
        }
    }

    private fun start(context: Context) {
        val words=MobileLanguages.forContext(MobileLanguages.configured(context))
        val title=words.text("单张出片","Sheet print")
        val saved=words.text("已保存到图库","Saved to library")
        val cancelled=AtomicBoolean()
        paused=false
        message=title
        ProcessingWork.launch(context,this,title,{ cancelled.set(true) },body={
            runCatching {
                val gallery=PrivateScanStore(AndroidStorageAdapter(context))
                var total=0
                val checkCancel: ()->Unit={
                    if(cancelled.get() || Thread.currentThread().isInterrupted) throw InterruptedException()
                }
                while(true) {
                    val head=pending.peek() ?: break
                    checkCancel()
                    var last=-1
                    head.process(gallery,checkCancel) { percent ->
                        if(percent!=last) {
                            last=percent
                            ProcessingWork.progress(this,"$title · $percent% · "+words.text("剩余","Remaining")+" $count")
                        }
                    }
                    pending.remove(head)
                    total++
                    main.post { published++;ProcessingWork.refresh() }
                }
                "$saved · $total"
            }
        },allowBrowsing=true,complete={ result ->
            paused=pending.isNotEmpty() && (cancelled.get() || result.isFailure)
            message=result.getOrElse {
                if(cancelled.get()) words.text("已暂停，原件已保留","Paused. Originals kept.")
                else words.text("出片中断，原件已保留。请检查空间后重试。","Print interrupted. Originals kept. Check storage and retry.")
            }
            // A shutter may have committed between peek() returning null and main-thread completion.
            if(!paused && retryable) start(context)
        })
    }
}
