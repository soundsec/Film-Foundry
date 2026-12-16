package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.RgbVolume
import com.filmfoundry.kernel.materials.*
import java.io.File
import java.io.InputStream
import java.util.UUID
import kotlin.math.*

/** Small private gallery projection of the product manifest. No image arrays or absolute paths. */
data class SheetHistory(val group: String,val roles: List<String>,val inverted: Boolean?,val steps: List<Step>,
                        val capture: Map<String,Any?> = emptyMap()) {
    data class Step(val sourceId: String,val choice: String?,val role: String,val mode: String,val ev: Double,
                    val inverted: Boolean?)
    fun toJson()=RecipeJson.text(mapOf("group" to group,"roles" to roles,"invert_photo" to inverted,"capture" to capture,
        "steps" to steps.map { mapOf("source" to it.sourceId,"choice" to it.choice,"role" to it.role,
            "mode" to it.mode,"ev" to it.ev,"invert_photo" to it.inverted) }))
    companion object {
        fun capture(record: Map<*,*>?): Map<String,Any?> =
            (record?.get(DataKernel.CAPTURE_OBJECT_KEY) as? Map<*,*>)?.entries?.associate { it.key as String to it.value }.orEmpty()

        fun read(json: String): SheetHistory {
            val record=RecipeJson.objectMap(json)
            val steps=(record["steps"] as List<*>).map {
                val s=it as Map<*,*>
                Step(s["source"] as String,s["choice"] as? String,s["role"] as String,
                    s["mode"] as String,(s["ev"] as Number).toDouble(),s["invert_photo"] as? Boolean)
            }
            return SheetHistory(record["group"] as String,(record["roles"] as List<*>).map { it as String },
                record["invert_photo"] as? Boolean,steps,capture(record))
        }
        fun from(products: MaterialProducts): SheetHistory {
            val origin=RecipeJson.objectMap(products.provenanceJson)
            val process=origin["process"] as? Map<*,*>
            val steps=SheetExposure.parents(process).map {
                val source=it["source"] as Map<*,*>
                val relay=it["relay"] as Map<*,*>
                Step(source["library_id"] as? String ?: "",source["phone_material_choice"] as? String,
                    source["role"] as? String ?: "film",relay["mode"] as String,
                    (relay["exposure_ev"] as? Number)?.toDouble() ?: 0.0,source["invert_photo"] as? Boolean)
            }
            return SheetHistory(products.groupId,products.bodies.map { it.role },process?.get("invert_photo") as? Boolean,steps,capture(process))
        }
    }
}

/** A small reusable proof plus an optional reader for a separate, full-size exposure. */
class SheetExposure private constructor(private val light: StillPixels,private val descriptor: Map<String,Any?>,
                                        private val previous: List<Map<*,*>>,val mode: String,
                                        private val view: Double,private val background: Double,val negative: Boolean,
                                        val outputSize: SheetSize=SheetSize(light.width,light.height),
                                        private val full: SheetRows?=null,private val capture: Map<String,Any?> = emptyMap()) {
    fun proofPixels(): StillPixels=light
    fun observeRows(check: ()->Unit,emit: (Int,StillPixels)->Unit)=requireNotNull(full).read(64,check,emit)

    fun print(choiceId: String,ev: Double,seed: Long): SheetPrint {
        val choice=ExperimentalMaterialShot.choice(choiceId)
        val group=UUID.randomUUID().toString()
        val record=transferRecord(choice,group,seed,ev,outputSize)
        return SheetPrint(outputSize,choiceId,seed,group,record,requireNotNull(full),ev,false)
    }

    fun expose(choiceId: String,ev: Double,seed: Long,proof: Boolean=false,check: ()->Unit={}): MaterialPicture {
        check()
        require(previous.size<MAX_STEPS) { "Optical cascade already has 16 steps" }
        val choice=ExperimentalMaterialShot.choice(choiceId)
        val group=UUID.randomUUID().toString()
        require(full==null || proof) { "Use print for a full-size file-backed exposure" }
        val sample=if(proof && max(light.width,light.height)>SheetSize.PROOF_EDGE)
            ExperimentalMaterialShot.fit(light.width,light.height,light.values,SheetSize.PROOF_EDGE) else light
        val dose=SheetLight.dose(RgbVolume(sample.width,sample.height,linearRgb=sample.values),ev)
        val record=transferRecord(choice,group,seed,ev,SheetSize(sample.width,sample.height))
        return ExperimentalMaterialShot.form(dose,choice,seed,record,group,check)
    }

    private fun transferRecord(choice: ExperimentalMaterialShot.Choice,group: String,seed: Long,ev: Double,
                               size: SheetSize): Map<String,Any?> {
        require(previous.size<MAX_STEPS && ev in -20.0..20.0)
        val shape=listOf(size.height,size.width)
        val relay=mapOf("model" to "relative_rgb_optical_relay_v1","mode" to mode,"exposure_seconds" to 1.0,
            "exposure_ev" to ev,"output_shape" to shape,"light_angle" to 0.0,"view_angle" to view,
            "background_rgb" to List(3){background})
        val target=mapOf("kind" to "family","family" to choice.familyId,"group_id" to group,"seed" to seed,
            "phone_material_choice" to choice.id)
        val step=mapOf("id" to UUID.randomUUID().toString(),"source" to descriptor,"target" to target,
            "relay" to relay,"output_shape" to shape,"dose_units" to "relative_rgb_seconds",
            "spectral_transport" to "rgb_reduced","field_mapping" to "same_extent_resampled")
        val chain=mapOf("model" to MODEL,"steps" to previous+step)
        return mapOf("optical_cascade" to chain,"phone_negative_image" to (negative xor choice.negativeResponse)) +
            (if(capture.isEmpty()) emptyMap() else mapOf(DataKernel.CAPTURE_OBJECT_KEY to capture))
    }

    companion object {
        const val MAX_STEPS=16
        private const val MODEL="optical_cascade_v1"
        internal fun parents(process: Map<*,*>?): List<Map<*,*>> {
            val record=process?.get("optical_cascade") ?: return emptyList()
            require(record is Map<*,*> && record["model"]==MODEL)
            val steps=record["steps"] as List<*>
            require(steps.size in 1..MAX_STEPS)
            val ids=mutableSetOf<String>()
            return steps.map { item ->
                val step=item as Map<*,*>
                require(ids.add((step["id"] as String).also { require(it.isNotBlank()) }) &&
                    step["source"] is Map<*,*> && step["target"] is Map<*,*> && step["relay"] is Map<*,*>)
                step
            }
        }

        fun sheet(products: MaterialProducts,sourceId: String,choiceId: String,role: String,
                  check: ()->Unit={}): SheetExposure {
            val body=products.bodies.single { it.role==role }
            require(body.family==ExperimentalMaterialShot.choice(choiceId).familyId)
            val origin=RecipeJson.objectMap(products.provenanceJson)
            val process=origin["process"] as? Map<*,*>
            val history=parents(process)
            // The last generation still supports viewing and rendering. transferRecord limits new exposures.
            val descriptor=mapOf("kind" to "body","encoding" to "relative_linear_rgb","library_id" to sourceId,
                "phone_material_choice" to choiceId,"family" to body.family,"group_id" to body.groupId,
                "body_id" to body.bodyId,"role" to role,"observation" to body.observationModel,
                "invert_photo" to process?.get("invert_photo"))
            val negative=process?.get("phone_negative_image") as? Boolean ?: false
            val angle=if(role=="silver_plate") 25.0 else 0.0
            val theta=Math.toRadians(angle)
            val bg=if(role=="silver_plate") .02 else 0.0
            val projected=PhoneMaterialObserve.observe(body,MaterialView(viewDirection=listOf(sin(theta),0.0,cos(theta)),
                background=List(3){bg}),check)
            return SheetExposure(StillPixels(body.width,body.height,projected.linearRgb),descriptor,history,
                if(body.usableNegative) "transmission" else "reflection",angle,bg,negative xor (role=="silver_negative" || role=="donor_residue"),
                capture=SheetHistory.capture(process))
        }

        fun archive(file: File,size: SheetSize,sourceId: String,choiceId: String,role: String,
                    expected: SheetHistory?,check: ()->Unit={}): SheetExposure {
            val sample=MaterialRowReader.sample(file,size.width,size.height,role,SheetSize.PROOF_EDGE,check)
            if(expected!=null) require(role in expected.roles && SheetHistory.from(sample)==expected.copy(roles=listOf(role)))
            val proof=sheet(sample,sourceId,choiceId,role,check)
            val theta=Math.toRadians(proof.view)
            val projection=MaterialView(viewDirection=listOf(sin(theta),0.0,cos(theta)),background=List(3){proof.background})
            return proof.backed(size) { _,cancel,emit ->
                MaterialRowReader.read(file,size.width,size.height,role,check=cancel) { start,part ->
                    val body=part.bodies.single()
                    require(part.groupId==sample.groupId && part.provenanceJson==sample.provenanceJson &&
                        body.bodyId==proof.descriptor["body_id"] && body.family==proof.descriptor["family"])
                    val rgb=PhoneMaterialObserve.observe(body,projection,cancel)
                    emit(start,StillPixels(body.width,body.height,rgb.linearRgb))
                }
            }
        }

        private fun SheetExposure.backed(size: SheetSize,rows: SheetRows)=
            SheetExposure(light,descriptor,previous,mode,view,background,negative,size,rows,capture)

        fun filmFile(file: File,scratch: File,resultId: String,check: ()->Unit={}): SheetExposure {
            val length=file.length()
            val modified=file.lastModified()
            val (proof,dimensions)=file.inputStream().buffered(65536).use {
                projectFilm(it,scratch,resultId,SheetSize.PROOF_EDGE,check)
            }
            val (width,height)=dimensions
            val size=SheetSize.fit(width,height,SheetSize.MAX_EDGE)
            return proof.backed(size) { block,cancel,emit ->
                require(file.length()==length && file.lastModified()==modified) { "The source film changed" }
                MaterialRowReader.withDensity(file,width,height) { read ->
                    for(y in 0 until size.height step block) {
                        cancel()
                        val rows=min(block,size.height-y)
                        val rgb=SheetLight.projectRows(width,height,size.width,size.height,y,rows,read)
                        emit(y,StillPixels(size.width,rows,rgb.linearRgb))
                    }
                }
            }
        }

        fun film(input: InputStream,scratch: File,resultId: String,check: ()->Unit={}): SheetExposure =
            projectFilm(input,scratch,resultId,ExperimentalMaterialShot.BASIC_LONG_EDGE,check).first

        private fun projectFilm(input: InputStream,scratch: File,resultId: String,edge: Int,check: ()->Unit) =
            RowArchiveSpool.readForStaticScan(input,scratch,check).use { source ->
                val first=source.opticalRows(0,1,false)
                val meta=first.metadata
                require(meta["view_mode"]=="transmissive") { "Transmission requires a transparent film" }
                val history=parents(meta["film_process_model"] as? Map<*,*>)
                require(history.size<MAX_STEPS)
                val scale=max(1.0,max(source.width,source.height).toDouble()/edge)
                val w=max(1,(source.width/scale).roundToInt())
                val h=max(1,(source.height/scale).roundToInt())
                val volume=SheetLight.projectFilm(source.width,source.height,w,h) { start,count ->
                    check()
                    source.densityRows(start,count)
                }
                val descriptor=mapOf("kind" to "film","family" to meta["medium_family"],
                    "encoding" to "relative_linear_rgb","observation" to "optical_density_rgb",
                    "spectral_source" to (first.spectralComponentAmounts!=null),"polarity" to meta["image_polarity"],
                    "library_id" to resultId,"frame_identity" to meta["frame_identity"])
                SheetExposure(StillPixels(w,h,volume.linearRgb),descriptor,history,"transmission",0.0,0.0,meta["image_polarity"]=="negative",
                    capture=FrameExposure.compact(SheetHistory.capture(meta))) to (source.width to source.height)
            }
    }
}
