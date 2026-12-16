package com.filmfoundry.platform

import com.filmfoundry.interchange.RecipeJson
import org.json.JSONObject
import java.io.File
import java.util.UUID

/** Private spool only. The camera has already synced the original before handoff.
 * A single writer appends in shutter order, independent of wall clock changes. */
class SheetQueue(private val root: File) {
    data class Options(val choice: String,val seed: Long,val invert: Boolean,val edge: Int,val keep: Boolean)
    class Ticket internal constructor(internal val file: File) {
        internal val receipt get()=File(file.parentFile,file.nameWithoutExtension+".json")
        internal val id get()=file.nameWithoutExtension.substringAfter('_')
        fun retire() {
            check(file.delete() || !file.exists())
            receipt.delete()
        }
        internal fun read(): Pair<SheetCapture,Options> {
            require(receipt.length() in 1..262144L)
            val json=JSONObject(receipt.readText())
            require(json.getInt("version")==1)
            val meta=json.getJSONObject("record")
            val record=CaptureRecord(CaptureKind.fromWire(meta.getString("kind")),meta.getBoolean("isp_processed"),
                meta.getString("working_space"),meta.getString("source_encoding"),
                meta.optInt("bit_depth").takeIf { it>0 },meta.getString("hdr_gainmap"),
                meta.getBoolean("scene_referred_claim"),json.getInt("orientation"),
                meta.optLong("exposure_time_ns").takeIf { it>0 },meta.optInt("iso").takeIf { it>0 },meta.getInt("frame_count"))
            val saved=StoredStillInfo(json.getInt("width"),json.getInt("height"),record,
                RecipeJson.objectMap(json.getJSONObject("extra").toString()))
            return SheetCapture(file,saved) to Options(json.getString("choice"),json.getLong("seed"),
                json.getBoolean("invert"),json.getInt("edge"),json.getBoolean("keep"))
        }
        fun process(gallery: PrivateScanStore,check: ()->Unit,progress: (Int)->Unit) {
            val (source,options)=read()
            gallery.printQueued(id,options.keep,check,progress) {
                source.print(options.edge,options.choice,options.seed,options.invert)
            }
            retire()
        }
    }

    private var last=-1L
    fun restore(): List<Ticket> {
        check(root.isDirectory || root.mkdirs() || root.isDirectory)
        val files=checkNotNull(root.listFiles())
        val pending=files.filter { it.isFile && it.extension in listOf("jpg","dng") }
            .sortedBy { it.name }.map { Ticket(it) }
        val names=pending.mapTo(hashSetOf()) { it.receipt.name }
        files.filter { it.extension=="json" && it.name !in names }.forEach { it.delete() }
        last=pending.lastOrNull()?.file?.name?.substringBefore('_')?.toLong() ?: 0L
        return pending
    }

    fun append(source: SheetCapture,options: Options): Ticket {
        check(last>=0)
        val saved=source.saved
        val name=(++last).toString().padStart(19,'0')+"_"+UUID.randomUUID()
        val ticket=Ticket(File(root,name+"."+source.file.extension))
        val bytes=JSONObject().put("version",1).put("width",saved.width).put("height",saved.height)
            .put("record",JSONObject(saved.record.toMetadata())).put("extra",JSONObject(saved.extra))
            .put("orientation",saved.record.orientationDegrees).put("choice",options.choice)
            .put("seed",options.seed).put("invert",options.invert).put("edge",options.edge)
            .put("keep",options.keep).toString().toByteArray()
        require(bytes.size<=262144 && source.file.extension in listOf("jpg","dng"))
        try {
            ticket.receipt.outputStream().use { it.write(bytes);it.fd.sync() }
            // Same private filesystem. No second copy or decoded bitmap while waiting.
            check(source.file.renameTo(ticket.file))
        } catch(error: Throwable) {
            ticket.receipt.delete()
            throw error
        }
        return ticket
    }
}
