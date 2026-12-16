package com.filmfoundry.platform

import com.filmfoundry.interchange.MaterialProducts
import com.filmfoundry.interchange.MaterialProductArchive
import com.filmfoundry.interchange.RecipeShareCodec
import com.filmfoundry.workflow.DevelopedResult
import com.filmfoundry.workflow.WorkflowControl
import com.filmfoundry.workflow.ObservationImplementation
import com.filmfoundry.workflow.SheetHistory
import com.filmfoundry.workflow.PeelNegative
import com.filmfoundry.workflow.SheetExposure
import com.filmfoundry.workflow.SheetSize
import com.filmfoundry.workflow.SheetPrint
import com.filmfoundry.interchange.MaterialRowReader
import java.io.File
import com.filmfoundry.workflow.ExperimentalMaterialShot
import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStream
import java.time.Instant
import java.util.UUID

private const val HALF_PAIR_LAYOUT = "half_frame_19mm_oriented_v2"

data class DonorScan(val source: String,val ev: Double,val invert: Boolean)

data class SavedScan(val id: String,val resultId: String,val rollId: String,val frameIndex: Int,
    val width: Int,val height: Int,val createdAt: String,val recipeShare: String,val observationModel: String?=null,
    val sourcePolarity: String?=null,val sourceWidth: Int?=null,val sourceHeight: Int?=null,
    val sourceDevelopRecipeShare: String?=null,val viewRotationDegrees: Int=0,val precisionBits: Int=8,val format: ScanImageFormat=ScanImageFormat.PNG,val pairedResultId: String?=null,val pairLayout: String?=null,
    val polarityAwarePerforations: Boolean=true,val materialChoiceId: String?=null,val hasSilverPlate: Boolean=false,
    val sheet: SheetHistory?=null,val sheetImageOnly: Boolean=false,val donorScan: DonorScan?=null,
    val materialOnly: Boolean=false) {
    val hasSheet get()=!sheetImageOnly && (sheet!=null || hasSilverPlate)
    val sheetRoles get()=sheet?.roles ?: if(hasSilverPlate) listOf("silver_plate") else emptyList()
    val mainRole get()=sheetRoles.firstOrNull { it!="silver_negative" && it!="donor_residue" }
    val hasRecoveredNegative get()=hasSheet && sheet!=null && "silver_negative" in sheet.roles &&
        "receiver" in sheet.roles && ExperimentalMaterialShot.choices.any { it.id==materialChoiceId && it.pairedNegative }
    val materialPath get()="scans/$id/plate.ffmaterial.npz"
    internal val platePath get()=materialPath
    val imagePath get()="scans/$id/image.${format.extension}"
    val displayPath get()=if(format==ScanImageFormat.TIFF) "scans/$id/image.png" else imagePath
    val displayName get()="FilmFoundry-${id}.${format.extension}"
    val displayWidth get()=OutputOrientation.size(width,height,viewRotationDegrees).first
    val displayHeight get()=OutputOrientation.size(width,height,viewRotationDegrees).second
    fun editingRecipe()=RecipeShareCodec.decode(recipeShare).let { OutputOrientation.apply(it,OutputOrientation.read(it)+viewRotationDegrees) }
}

/** Private gallery photos. Roll and optical-master ownership stay in their own index. */
class PrivateScanStore(private val storage: StorageAdapter,
    private val convert: (String,ScanImageFormat,Int,OutputStream,()->Unit)->Unit={ path,format,quality,out,check -> ScanImageExport.write(storage,path,format,0,out,check,quality) }) {
    private val renderLock=Any() // Serial writers; catalog readers never wait for numerical rendering.
    private companion object {
        // The roll workbench and single-shot activity can publish through separate store instances.
        val indexLock = Any()
        const val MATERIAL_MODEL = "phone_material_photo_v1"
    }
    private val index="phone_scan_index.json"
    // Old catalogs contain only ids. Detached masters retain their existing ID and scan.json.
    private data class Index(val photos: List<String>,val materials: List<String>) {
        operator fun contains(id: String)=id in photos || id in materials
    }
    private fun snapshot(): Index {
        if(!storage.existsPrivate(index)) return Index(emptyList(),emptyList())
        val bytes=storage.readPrivate(index)
        require(bytes.size<=4*1024*1024)
        val root=JSONObject(bytes.toString(Charsets.UTF_8))
        require(root.getString("model")=="phone_scan_index_v1")
        val seen=HashSet<String>()
        fun entries(a: JSONArray)=List(a.length()) { a.getString(it).also { id -> checkId(id);require(seen.add(id)) } }
        return Index(entries(root.getJSONArray("ids")),entries(if(root.has("material_only")) root.getJSONArray("material_only") else JSONArray()))
    }
    private fun persist(photos: List<String>,materials: List<String>,check: ()->Unit={}) {
        val record=JSONObject().put("model","phone_scan_index_v1").put("ids",JSONArray(photos))
        if(materials.isNotEmpty()) record.put("material_only",JSONArray(materials))
        val data=record.toString().toByteArray(Charsets.UTF_8)
        require(data.size<=4*1024*1024)
        storage.writePrivate(index,check) { it.write(data) }
    }
    private fun ids()=snapshot().photos
    private fun checkId(id: String) { require(UUID.fromString(id).toString() == id) }
    @Synchronized fun count(): Int=ids().size
    /** Metadata only, for explicit select-all and continuous browsing. No image decode. */
    @Synchronized fun matching(rollId: String?=null,check: ()->Unit={}): List<SavedScan> =
        ids().asReversed().map { check();readSaved(it) }.filter { rollId==null || it.rollId==rollId }
    // A catalog ID never changes from a roll scan into a sheet. Keep just these IDs, not
    // their recipes or pixels, so switching material filters skips unrelated scan files.
    private val rollImages=HashSet<String>()
    @Synchronized fun sheetCatalog(check: ()->Unit={}): List<SavedScan> {
        val index=snapshot()
        return buildList {
            for(id in index.photos.asReversed()) {
                check()
                if(id in rollImages) continue
                val saved=readSaved(id)
                if(saved.materialChoiceId!=null) add(saved) else rollImages.add(id)
            }
            for(id in index.materials.asReversed()) {
                check()
                add(readSaved(id).copy(materialOnly=true).also { require(it.hasSheet) })
            }
        }
    }
    @Synchronized fun ownsPath(path: String): Boolean {
        if(!path.startsWith("scans/")) return false
        val id=path.substringAfter('/').substringBefore('/')
        val state=snapshot()
        if(id !in state) return false
        return when(path) {
            "scans/$id","scans/$id/scan.json" -> true
            "scans/$id/plate.ffmaterial.npz" -> readSaved(id).hasSheet
            "scans/$id/image.png","scans/$id/image.jpg","scans/$id/image.tif" -> id in state.photos
            else -> false
        }
    }

    // The staged file is restored on interruption unless the corresponding ownership changed.
    fun removeLayer(saved: SavedScan,master: Boolean,removal: PrivateResourceRemoval): Boolean = synchronized(renderLock) {
        checkId(saved.id)
        val state=snapshot()
        require(saved.id in state && readSaved(saved.id).copy(materialOnly=saved.id in state.materials)==saved)
        require(if(master) saved.hasSheet else !saved.materialOnly)
        if(!saved.hasSheet || saved.materialOnly)
            return removal.remove(listOf("scans/${saved.id}")) { remove(saved.id) }
        if(master) {
            require(storage.existsPrivate(saved.imagePath)) { "Photo unavailable. Master retained." }
            val path="scans/${saved.id}/scan.json"
            val record=JSONObject(storage.readPrivate(path).toString(Charsets.UTF_8))
            record.remove("silver_plate")
            record.put("sheet_image_only",true)
            return removal.remove(listOf(saved.materialPath)) {
                storage.writePrivate(path,record.toString().toByteArray(Charsets.UTF_8))
            }
        }
        require(storage.existsPrivate(saved.materialPath)) { "Master unavailable. Photo retained." }
        return removal.remove(listOf(saved.imagePath)) {
            synchronized(indexLock) {
                val now=snapshot()
                require(saved.id in now.photos)
                persist(now.photos-saved.id,now.materials+saved.id)
            }
        }
    }
    /** Index transaction only; the resource owner stages/removes the files separately. */
    @Synchronized fun remove(id: String) = synchronized(indexLock) {
        checkId(id);val before=snapshot();require(id in before) { "unknown saved photo" }
        // Keep a tiny deletion receipt outside the removed image directory. A stale pending task
        // must not mistake an intentionally removed photo for one that never committed.
        storage.writePrivate("scan_removed/$id.json",JSONObject().put("id",id).put("model","phone_scan_removal_v1").toString().toByteArray(Charsets.UTF_8))
        persist(before.photos-id,before.materials-id)
        rollImages.remove(id)
    }
    @Synchronized fun listNewest(offset: Int=0,limit: Int=20): List<SavedScan> {
        require(offset >= 0 && limit in 1..20)
        return ids().asReversed().drop(offset).take(limit).map(::readSaved)
    }
    private fun readSaved(id: String): SavedScan {
        val bytes=storage.readPrivate("scans/$id/scan.json");require(bytes.size <= 1024*1024)
        val o=JSONObject(bytes.toString(Charsets.UTF_8))
        require(o.getString("id") == id)
        if (o.getString("model") == MATERIAL_MODEL) {
            return SavedScan(id, "", "", 0, o.getInt("width"), o.getInt("height"), o.getString("created_at"), "",
                viewRotationDegrees=OutputOrientation.normalized(o.optInt("view_rotation_degrees",0)),
                materialChoiceId=o.getString("material_choice"),hasSilverPlate=o.optBoolean("silver_plate",false),
                sheet=o.optJSONObject("sheet_history")?.let { SheetHistory.read(it.toString()) },
                sheetImageOnly=o.optBoolean("sheet_image_only",false),
                donorScan=o.optJSONObject("donor_scan")?.let {
                    DonorScan(it.getString("source").also(::checkId),it.getDouble("ev"),it.getBoolean("invert"))
                })
        }
        require(o.getString("model") == "phone_saved_scan_v1")
        return SavedScan(id,o.getString("result_id"),o.getString("roll_id"),o.getInt("frame_index"),o.getInt("width"),o.getInt("height"),o.getString("created_at"),o.getString("recipe_share"),
            if(o.has("observation_implementation") && !o.isNull("observation_implementation")) o.getString("observation_implementation") else null,
            o.optString("source_polarity").takeIf { it in listOf("positive","negative") },
            o.optInt("source_width").takeIf { it>0 },o.optInt("source_height").takeIf { it>0 },
            o.optString("source_develop_recipe_share").takeIf { it.isNotBlank() },OutputOrientation.normalized(o.optInt("view_rotation_degrees",0)),o.optInt("scan_sample_bits",8),ScanImageFormat.valueOf(o.optString("output_format","PNG")),o.optString("paired_result_id").takeIf { it.isNotEmpty() },o.optString("pair_layout").takeIf { it.isNotEmpty() },
            o.optBoolean("polarity_aware_perforations",false))
    }
    /** Non-destructive photo orientation; original PNG, recipe and task receipts stay intact. */
    @Synchronized fun rotateClockwise(id: String): SavedScan {
        checkId(id);require(id in ids()) { "Saved photo is missing" }
        val saved=readSaved(id);require(storage.existsPrivate(saved.imagePath)) { "Saved photo file is missing" }
        val angle=OutputOrientation.normalized(saved.viewRotationDegrees+90)
        val path="scans/$id/scan.json";val record=JSONObject(storage.readPrivate(path).toString(Charsets.UTF_8))
        record.put("view_rotation_degrees",angle)
        storage.writePrivate(path,record.toString().toByteArray(Charsets.UTF_8))
        return saved.copy(viewRotationDegrees=angle)
    }
    data class Page(val total: Int,val items: List<SavedScan>)
    private fun publish(id: String,check: ()->Unit={}) = synchronized(indexLock) {
        check()
        val before = snapshot()
        if(id !in before) persist(before.photos+id,before.materials,check)
    }

    fun readSheet(saved: SavedScan): MaterialProducts {
        checkId(saved.id)
        require(saved.hasSheet && saved.materialChoiceId!=null && saved.id in snapshot())
        return storage.readPrivate(saved.materialPath) { input ->
            MaterialProductArchive.read(input).also { validateSheet(it,saved) }
        }
    }

    private fun localSheet(saved: SavedScan): File? {
        checkId(saved.id)
        require(saved.hasSheet && saved.materialChoiceId!=null && saved.id in snapshot())
        return storage.privateVersion(saved.materialPath)?.let { File(it.location) }
    }

    fun source(saved: SavedScan,role: String,check: ()->Unit): SheetExposure {
        val file=requireNotNull(localSheet(saved))
        return SheetExposure.archive(file,SheetSize(saved.width,saved.height),saved.id,
            checkNotNull(saved.materialChoiceId),role,saved.sheet,check)
    }

    fun materialProof(saved: SavedScan,role: String,check: ()->Unit): com.filmfoundry.workflow.StillPixels {
        checkId(saved.id)
        require(saved.hasSheet && role in saved.sheetRoles)
        val file=File(requireNotNull(storage.privateVersion(saved.materialPath)).location)
        val products=MaterialRowReader.sample(file,saved.width,saved.height,role,SheetSize.PROOF_EDGE,check)
        if(saved.sheet!=null) require(SheetHistory.from(products)==saved.sheet.copy(roles=listOf(role)))
        return SheetExposure.sheet(products,saved.id,requireNotNull(saved.materialChoiceId),role,check).proofPixels()
    }

    /** Recreate a deleted display image only on demand, one band at a time. */
    fun restorePhoto(saved: SavedScan,check: ()->Unit={}): SavedScan = synchronized(renderLock) {
        require(saved.materialOnly && saved.id in snapshot().materials)
        val light=source(saved,requireNotNull(saved.mainRole),check)
        storage.writePrivate(saved.imagePath,check) { output ->
            SheetPhotoWriter.encode(light.outputSize,output,check) { emit -> light.observeRows(check,emit) }
        }
        try {
            synchronized(indexLock) {
                val now=snapshot()
                require(saved.id in now.materials)
                persist(now.photos+saved.id,now.materials-saved.id,check)
            }
        } catch(error: Exception) {
            if(saved.id !in snapshot().photos) storage.deletePrivate(saved.imagePath)
            throw error
        }
        saved.copy(materialOnly=false)
    }

    fun recovered(saved: SavedScan,check: ()->Unit={}): PeelNegative {
        require(saved.hasRecoveredNegative)
        return PeelNegative(requireNotNull(localSheet(saved)),SheetSize(saved.width,saved.height),
            requireNotNull(saved.sheet),check)
    }

    fun saveNegativeScan(saved: SavedScan,ev: Double,invert: Boolean,check: ()->Unit={}): SavedScan =
        synchronized(renderLock) {
            val donor=recovered(saved,check)
            val size=SheetSize(saved.width,saved.height)
            commitSheet(requireNotNull(saved.materialChoiceId),size.width,size.height,false,check) { draft ->
                storage.writePrivate(draft.imagePath,check) { output ->
                    SheetPhotoWriter.encode(size,output,check) { emit -> donor.rows(ev,invert,check,emit) }
                }
                draft.copy(sheetImageOnly=true,sheet=saved.sheet?.copy(roles=listOf("silver_negative")),
                    donorScan=DonorScan(saved.id,ev,invert))
            }
        }

    fun filmSource(result: DevelopedResult,check: ()->Unit): SheetExposure {
        val file=File(requireNotNull(storage.privateVersion(result.opticalPath)).location)
        return SheetExposure.filmFile(file,File(requireNotNull(storage.rowScratchRoot()),"sheet_projection"),result.resultId,check)
    }

    fun readSilverPlate(saved: SavedScan): MaterialProducts {
        require(saved.hasSilverPlate)
        val file=localSheet(saved) ?: return readSheet(saved)
        val sample=MaterialRowReader.sample(file,saved.width,saved.height,"silver_plate",384)
        val body=sample.bodies.single()
        require(body.family==ExperimentalMaterialShot.choice(checkNotNull(saved.materialChoiceId)).familyId &&
            body.observationModel=="metal_particle_reflection_v2")
        if(saved.sheet!=null) require(SheetHistory.from(sample)==saved.sheet)
        return sample
    }

    fun sheetBytes(saved: SavedScan): Long? {
        if(saved.sheetImageOnly) return storage.privateVersion(saved.imagePath)?.bytes
        if(!saved.hasSheet) return null
        val master=storage.privateVersion(saved.materialPath) ?: return null
        return if(saved.materialOnly) master.bytes else master.bytes+(storage.privateVersion(saved.imagePath)?.bytes ?: 0L)
    }

    private fun validateSheet(products: MaterialProducts,saved: SavedScan) {
        val choice=ExperimentalMaterialShot.choice(checkNotNull(saved.materialChoiceId))
        require(products.bodies.all { it.family==choice.familyId && it.width==saved.width && it.height==saved.height })
        if(saved.hasSilverPlate) {
            val body=products.bodies.single()
            require(body.role=="silver_plate" && body.observationModel=="metal_particle_reflection_v2")
        }
        if(saved.sheet!=null) require(saved.sheet==SheetHistory.from(products))
    }

    /** Publish the complete material group and its fixed image in one catalog transaction. */
    fun saveMaterialPhoto(choiceId: String, bitmap: android.graphics.Bitmap, plate: MaterialProducts?=null): SavedScan {
        val width=bitmap.width;val height=bitmap.height
        return saveSheet(choiceId,width,height,plate) { stream ->
            RgbPngRows(stream).use { png ->
                png.begin(width, height)
                val argb = IntArray(width)
                val rgb = ByteArray(width * 3)
                for (y in 0 until height) {
                    bitmap.getPixels(argb, 0, width, 0, y, width, 1)
                    for (x in argb.indices) {
                        rgb[3*x] = (argb[x] ushr 16).toByte()
                        rgb[3*x+1] = (argb[x] ushr 8).toByte()
                        rgb[3*x+2] = argb[x].toByte()
                    }
                    png.packedRow(y, rgb)
                }
                png.finish()
            }
        }
    }

    internal fun saveSheet(choiceId: String,width: Int,height: Int,plate: MaterialProducts?,
        writeImage: (OutputStream)->Unit): SavedScan {
        require(width > 0 && height > 0 && choiceId.isNotBlank())
        return commitSheet(choiceId,width,height,plate!=null) { draft ->
            val saved=draft.copy(hasSilverPlate=plate?.bodies?.singleOrNull()?.role=="silver_plate",
                sheet=plate?.let(SheetHistory::from))
            if(plate!=null) {
                validateSheet(plate,saved)
                storage.writePrivate(saved.materialPath) { MaterialProductArchive.write(plate,it) }
            }
            storage.writePrivate(saved.imagePath,writeImage)
            saved
        }
    }

    // A stop after publishing but before retiring the original must not create a second print.
    internal fun printQueued(id: String,keep: Boolean,check: ()->Unit,progress: (Int)->Unit,print: ()->SheetPrint) {
        checkId(id)
        if(id in snapshot() || storage.existsPrivate("scan_removed/$id.json")) return
        check()
        renderSheet(id,print(),check,keep,progress)
    }

    fun savePrint(print: SheetPrint,check: ()->Unit={},keepMaster: Boolean=true,
                  progress: (Int)->Unit={}): SavedScan =
        renderSheet(UUID.randomUUID().toString(),print,check,keepMaster,progress)

    private fun renderSheet(id: String,print: SheetPrint,check: ()->Unit,keepMaster: Boolean,
                            progress: (Int)->Unit): SavedScan = synchronized(renderLock) {
        check()
        val root=File(requireNotNull(storage.rowScratchRoot()),"sheet_fields")
        // A killed process may have left temporary compressed members outside the gallery.
        if(keepMaster) {
            val cutoff=System.currentTimeMillis()-86400000L
            root.listFiles()?.filter { it.isFile && it.name.startsWith("ff-sheet-") &&
                it.name.endsWith(".part") && it.lastModified()<cutoff }?.forEach { it.delete() }
        }
        commitSheet(print.choiceId,print.size.width,print.size.height,keepMaster,check,id) { draft ->
            var history: SheetHistory?=null
            fun render(master: OutputStream?) {
                storage.writePrivate(draft.imagePath,check) { image ->
                    history=SheetPhotoWriter.write(print,root,master,image,check,progress)
                }
            }
            if(keepMaster) storage.writePrivate(draft.materialPath,check,::render) else render(null)
            check()
            val sheet=checkNotNull(history)
            draft.copy(hasSilverPlate=keepMaster && sheet.roles==listOf("silver_plate"),sheet=sheet,
                sheetImageOnly=!keepMaster)
        }
    }

    private fun commitSheet(choiceId: String,width: Int,height: Int,hasMaster: Boolean,check: ()->Unit={},
                            id: String=UUID.randomUUID().toString(),write: (SavedScan)->SavedScan): SavedScan {
        val draft=SavedScan(id,"","",0,width,height,Instant.now().toString(),"",materialChoiceId=choiceId)
        val record="scans/$id/scan.json"
        val saved: SavedScan
        try {
            saved=write(draft)
            check()
            val metadata = JSONObject().put("model", MATERIAL_MODEL).put("id", id).put("material_choice", choiceId)
                .put("width", width).put("height", height).put("created_at", saved.createdAt)
            if(saved.hasSilverPlate) metadata.put("silver_plate",true)
            saved.sheet?.let { metadata.put("sheet_history",JSONObject(it.toJson())) }
            if(saved.sheetImageOnly) metadata.put("sheet_image_only",true)
            saved.donorScan?.let { metadata.put("donor_scan",JSONObject().put("source",it.source)
                .put("ev",it.ev).put("invert",it.invert)) }
            storage.writePrivate(record,check) { it.write(metadata.toString().toByteArray(Charsets.UTF_8)) }
            publish(id,check)
        } catch (error: Throwable) {
            // Do not discard an already committed entry. Attempt each independent
            // cleanup even if one deletion fails, without hiding the original error.
            if(id in ids()) return readSaved(id)
            for(path in listOfNotNull(draft.imagePath,draft.materialPath.takeIf { hasMaster },record))
                runCatching { storage.deletePrivate(path) }.onFailure { error.addSuppressed(it) }
            throw error
        }
        return saved
    }
    @Synchronized fun findNewest(resultId: String,recipeShare: String,check: ()->Unit={},minimumBits: Int=8,pairedResultId: String?=null): SavedScan? {
        val recipe=RecipeShareCodec.decode(recipeShare)
        val expected=ObservationImplementation.forRecipe(recipe)
        val invert=(recipe["scanner"] as? Map<*,*>)?.get("invert_transmission") ?: recipe["invert_transmission"]
        for(id in ids().asReversed()) { check();val saved=readSaved(id)
            if(saved.materialChoiceId!=null) continue
            if(pairedResultId!=null && saved.pairLayout!=HALF_PAIR_LAYOUT) continue
            if(!saved.polarityAwarePerforations && invert!=false &&
                (invert!=null || saved.sourcePolarity!="positive" || pairedResultId!=null)) continue
            if(saved.pairedResultId==pairedResultId && saved.precisionBits>=minimumBits && saved.resultId==resultId && saved.viewRotationDegrees==0 && saved.recipeShare==recipeShare && ObservationImplementation.matches(saved.observationModel,expected)) return saved
        };return null
    }
    /** One index snapshot per query. Caller runs I/O off the UI thread; image bytes are untouched. */
    @Synchronized fun pageNewest(rollId: String?=null,offset: Int=0,limit: Int=20,check: ()->Unit={}): Page {
        require(offset>=0 && limit in 1..20);check()
        val all=ids().asReversed()
        if(rollId==null) return Page(all.size,all.drop(offset).take(limit).map { check();readSaved(it) })
        var total=0;val items=mutableListOf<SavedScan>()
        for(id in all) { check();val entry=readSaved(id);if(entry.rollId==rollId) {
            if(total>=offset && items.size<limit) items+=entry
            total++
        } }
        return Page(total,items)
    }
    fun save(result: DevelopedResult,width: Int,height: Int,recipe: Map<String,Any?>,
        control: WorkflowControl=WorkflowControl(),writePng: (OutputStream)->Unit): SavedScan {
        require(width > 0 && height > 0)
        return saveStreamed(result,recipe,control) { output -> writePng(output);width to height }
    }
    /** Dimensions arrive from the row scanner; no whole output Bitmap is required. */
    fun saveStreamed(result: DevelopedResult,recipe: Map<String,Any?>,
        control: WorkflowControl=WorkflowControl(),paired: DevelopedResult?=null,writePng: (OutputStream)->Pair<Int,Int>): SavedScan {
        return synchronized(renderLock) { commit(UUID.randomUUID().toString(),null,result,recipe,control,writePng,paired=paired) }
    }
    /** A durable task reserves the ID before rendering. Completed owned files may be registered after a crash. */
    fun saveOwnedFrame(id: String,taskId: String,result: DevelopedResult,recipe: Map<String,Any?>,
        control: WorkflowControl=WorkflowControl(),observationModel: String=ObservationImplementation.forRecipe(recipe),writePng: (OutputStream)->Pair<Int,Int>): SavedScan {
        return synchronized(renderLock) { saveOwnedUnlocked(id,taskId,result,recipe,control,observationModel,writePng) }
    }
    private fun saveOwnedUnlocked(id: String,taskId: String,result: DevelopedResult,recipe: Map<String,Any?>,
        control: WorkflowControl,observationModel: String,writePng: (OutputStream)->Pair<Int,Int>): SavedScan {
        ObservationImplementation.frozenRuntime(recipe,observationModel)
        checkId(id);checkId(taskId);control.checkCancel()
        val before=ids();val path="scans/$id/scan.json";val image="scans/$id/image.png"
        require(id in before || !storage.existsPrivate("scan_removed/$id.json")) { "Task photo was removed; end the task before starting again" }
        if(storage.existsPrivate(path)) {
            val saved=readSaved(id);val record=JSONObject(storage.readPrivate(path).toString(Charsets.UTF_8))
            require(record.optString("owner_task_id")==taskId && saved.resultId==result.resultId && saved.rollId==result.sourceRollId &&
                saved.frameIndex==result.sourceFrameIndex && record.optString("source_optical_path")==result.opticalPath &&
                saved.recipeShare==RecipeShareCodec.encode(recipe) && saved.observationModel==observationModel) { "reserved photo belongs to another task or recipe" }
            require(storage.existsPrivate(saved.imagePath)) { "Saved task photo is missing; end the task before starting again" }
            if(id !in before) publish(id)
            return saved
        }
        require(id !in before && listOf("png","jpg","tif").none { storage.existsPrivate("scans/$id/image.$it") }) { "Incomplete reserved photo; end the task before starting again" }
        return commit(id,taskId,result,recipe,control,writePng,observationModel)
    }
    @Synchronized fun requireSaved(id: String,resultId: String,recipeShare: String,taskId: String): SavedScan {
        checkId(id);checkId(taskId);require(id in ids()) { "Completed task photo was removed; end this task to start again" }
        return readSaved(id).also {
            val record=JSONObject(storage.readPrivate("scans/$id/scan.json").toString(Charsets.UTF_8))
            require(it.resultId==resultId && it.recipeShare==recipeShare && record.optString("owner_task_id")==taskId && storage.existsPrivate(it.imagePath)) { "Completed task photo is missing or changed" }
        }
    }
    private fun commit(id: String,taskId: String?,result: DevelopedResult,recipe: Map<String,Any?>,
        control: WorkflowControl,writePng: (OutputStream)->Pair<Int,Int>,observationModel: String=ObservationImplementation.forRecipe(recipe),paired: DevelopedResult?=null): SavedScan {
        require(paired==null || paired.sourceRollId==result.sourceRollId && result.sourceFrameIndex%2==1 && paired.sourceFrameIndex==result.sourceFrameIndex+1)
        control.checkCancel()
        val before=ids();require(id !in before)
        val share=RecipeShareCodec.encode(recipe)
        val sourceShare=runCatching { RecipeShareCodec.encode(result.developRecipe) }.getOrNull()
        val imagePath="scans/$id/image.png"
        val path="scans/$id/scan.json"
        try {
            var dimensions: Pair<Int,Int>?=null
            control.measured("scan","render_and_png_commit") { storage.writePrivate(imagePath,control::checkCancel) { output ->
                dimensions=writePng(output).also { require(it.first>0 && it.second>0) }
            } }
            val (width,height)=checkNotNull(dimensions)
            val format=ScanDelivery.format(recipe)
            if(format!=ScanImageFormat.PNG) control.measured("scan","${format.extension}_encode_commit") { storage.writePrivate("scans/$id/image.${format.extension}",control::checkCancel) {
                convert(imagePath,format,ScanDelivery.jpegQuality(recipe),it,control::checkCancel)
            } }
            val source=runCatching {
                val root=java.io.File(storage.privateDir())
                if(root.isDirectory) OpticalFileInformationReader.read(PrivateMediumFiles(root).resolve(result.opticalPath)) else null
            }.getOrNull()
            val encodedBits=storage.readPrivate(imagePath) { input ->
                val header=ByteArray(25);var n=0
                while(n<header.size) { val read=input.read(header,n,header.size-n);if(read<0) break;n+=read }
                val png=n==25 && header.take(8)==listOf(137.toByte(),80.toByte(),78.toByte(),71.toByte(),13.toByte(),10.toByte(),26.toByte(),10.toByte())
                if((recipe["scanner"] as? Map<*,*>)?.containsKey("output_format")==true) {
                    require(png) { "Scanner did not produce PNG rows" }
                    val size=java.nio.ByteBuffer.wrap(header).order(java.nio.ByteOrder.BIG_ENDIAN)
                    require(size.getInt(16)==width && size.getInt(20)==height) { "Scan dimensions differ from its pixels" }
                    if(format!=ScanImageFormat.JPEG) require(header[24].toInt()==ScanDelivery.bits(recipe)) { "Scanner sample depth differs from the selected output quality" }
                }
                if(png && header[24].toInt()==16) 16 else 8
            }
            if(format==ScanImageFormat.JPEG) {
                storage.deletePrivate(imagePath)
                require(!storage.existsPrivate(imagePath)) { "Cannot release temporary scan pixels" }
            }
            val saved=SavedScan(id,result.resultId,result.sourceRollId,result.sourceFrameIndex,width,height,Instant.now().toString(),share,observationModel,
                source?.polarity,source?.width,source?.height,sourceShare,precisionBits=if(format==ScanImageFormat.JPEG) 8 else encodedBits,format=format,pairedResultId=paired?.resultId,pairLayout=paired?.let { HALF_PAIR_LAYOUT })
            val record=JSONObject(mapOf("model" to "phone_saved_scan_v1","id" to id,"result_id" to result.resultId,
                "roll_id" to result.sourceRollId,"frame_index" to result.sourceFrameIndex,"source_optical_path" to result.opticalPath,
                "width" to width,"height" to height,"created_at" to saved.createdAt,"recipe_share" to share,"observation_implementation" to saved.observationModel))
            paired?.let { record.put("pair_layout",HALF_PAIR_LAYOUT).put("paired_result_id",it.resultId).put("paired_optical_path",it.opticalPath).put("paired_frame_index",it.sourceFrameIndex) }
            record.put("scan_sample_bits",saved.precisionBits).put("output_format",format.name)
            record.put("polarity_aware_perforations",saved.polarityAwarePerforations)
            sourceShare?.let { record.put("source_develop_recipe_share",it) }
            source?.let { record.put("source_polarity",it.polarity).put("source_width",it.width).put("source_height",it.height) }
            if(taskId!=null) record.put("owner_task_id",taskId)
            storage.writePrivate(path,record.toString().toByteArray(Charsets.UTF_8))
            control.checkCancel()
            publish(id)
            return saved
        } catch(error: Exception) {
            // Only this unregistered scan's files are owned here; originals and earlier scans survive.
            // An adapter can report an error after its atomic index commit. Never remove a published photo.
            if(runCatching { id !in ids() }.getOrDefault(false)) { listOf("png","jpg","tif").forEach { storage.deletePrivate("scans/$id/image.$it") };storage.deletePrivate(path) }
            throw error
        }
    }
}
