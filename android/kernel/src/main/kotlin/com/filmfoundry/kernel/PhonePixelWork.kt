package com.filmfoundry.kernel

import java.util.concurrent.CountDownLatch
import java.util.concurrent.SynchronousQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit

/** Bounded CPU assistance for independent samples. Never queue frames behind another roll. */
internal object PhonePixelWork {
    private val helpers = (Runtime.getRuntime().availableProcessors() - 1).coerceIn(0, 2)
    private val pool by lazy {
        ThreadPoolExecutor(0, helpers, 15, TimeUnit.SECONDS, SynchronousQueue(),
            { job -> Thread(job, "FilmFoundry-pixels").apply { isDaemon = true } },
            ThreadPoolExecutor.CallerRunsPolicy())
    }

    // Strips below this size stay with the existing row workers. The caller
    // always owns the first span and all spans finish before buffers return.
    fun ranges(pixels: Int, enabled: Boolean = true, work: (Int, Int) -> Unit) {
        val count = if (enabled) minOf(helpers + 1, pixels / 65536) else 1
        if (count < 2) return work(0, pixels)
        dispatch(pixels, count) { _, first, end -> work(first, end) }
    }

    /** Divide whole rows or row blocks. Slot zero belongs to the caller, slots 1 and 2 to helpers. */
    fun bands(blocks: Int, pixels: Int, minPixels: Int, work: (Int, Int, Int) -> Unit) {
        val count = minOf(blocks, helpers + 1, pixels / minPixels)
        if (count < 2) return work(0, 0, blocks)
        dispatch(blocks, count, work)
    }

    private fun dispatch(pixels: Int, count: Int, work: (Int, Int, Int) -> Unit) {
        val size = pixels / count
        val done = CountDownLatch(count - 1)
        val failures = arrayOfNulls<Throwable>(count)
        for (index in 1 until count) {
            val job = Runnable {
                try {
                    work(index, index * size, if (index == count - 1) pixels else (index + 1) * size)
                } catch (failure: Throwable) {
                    failures[index] = failure
                } finally {
                    done.countDown()
                }
            }
            try {
                pool.execute(job)
            } catch (_: SecurityException) {
                job.run()
            }
        }
        try {
            work(0, 0, size)
        } catch (failure: Throwable) {
            failures[0] = failure
        }
        var interrupted: InterruptedException? = null
        while (true) {
            try {
                done.await()
                break
            } catch (failure: InterruptedException) {
                interrupted = failure
            }
        }
        if (interrupted != null) Thread.currentThread().interrupt()
        failures.firstOrNull { it != null }?.let { throw it }
        if (interrupted != null) throw interrupted
    }
}
