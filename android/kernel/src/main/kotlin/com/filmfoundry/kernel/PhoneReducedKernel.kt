package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.FloatNd
import com.filmfoundry.interchange.PhoneScanModels
import com.filmfoundry.interchange.SpectralOptics
import com.filmfoundry.interchange.SpectralArea
import com.filmfoundry.interchange.PhoneRollArtwork
import com.filmfoundry.interchange.PhoneMaterialPhenomena
import com.filmfoundry.interchange.PhoneFormationProfile
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/**
 * Phone reduced formation. Same stage topology as desktop:
 * material pools -> exposure/latent -> process -> optical master -> read-only scan.
 *
 * Independent, versioned phone models: material response and optional spatial
 * exposure, ordered baths (or frozen legacy development), then optical pools.
 * The source binds its film parameters; observation reads the formed medium.
 */
class PhoneReducedKernel(private val formationCompute: FilmDevelopmentCompute?=null) : RowReducedKernel, ObservationPreparingKernel {
    override fun prepareObservation(optical: OpticalMaster,recipe: Map<String,Any?>,checkCancel: ()->Unit): PreparedObservation =
        PhoneObserve.capture(optical,recipe,baseDensity(recipe),checkCancel=checkCancel,retainTransport=true)
    fun usesScannerDeviceResponse(recipe: Map<String,Any?>): Boolean {
        val mode=recipe["observe_mode"]?.toString() ?: "scanner"
        require(mode in DataKernel.PHONE_OBSERVE_MODES)
        return mode=="scanner" && PhoneScannerCapture(mapOf(recipe,"scanner"),recipe).active
    }
    override fun expose(linearRgb: RgbVolume, recipe: Map<String, Any?>): LatentState {
        return exposeRows(linearRgb, recipe, linearRgb.height)
    }

    override fun exposeRows(linearRgb: RgbVolume, recipe: Map<String, Any?>, fullHeight: Int): LatentState {
        require(fullHeight >= linearRgb.height) { "fullHeight must contain the row block" }
        return prepareExposure(recipe, linearRgb.width, fullHeight).exposeRows(linearRgb)
    }

    override fun prepareExposure(recipe: Map<String, Any?>, width: Int, fullHeight: Int): PreparedRowExposure {
        require(width > 0 && fullHeight > 0) { "frame dimensions must be positive" }
        val colorProcess = mapOf(recipe, "film")?.get("color_process")?.toString()?.trim()?.lowercase()
        val subtractive = booleanOf(recipe["enable_subtractive"], true) &&
            colorProcess !in listOf("bw", "black_white", "monochrome")
        val layers = if (subtractive) 3 else 1
        val geometry = PhoneMaterialGeometry.resolve(recipe, fullHeight, width)
        val materialSpectrum = mapOf(recipe, "film")?.get(SpectralOptics.MATERIAL_KEY)?.let { SpectralOptics.material(it) }
        val spectral = mapOf(recipe, "film")?.get(DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY)?.let {
            PhoneSpectralExposure.from(it, layers)
        }
        val ev = numberOf(mapOf(recipe, "look")?.get("exposure_ev"), 0f)
        val contrast = numberOf(mapOf(recipe, "film")?.get("contrast"), 1.08f).coerceIn(0.25f, 3f)
        val half = HALF_SATURATION / contrast
        val gain = 2.0.pow(ev.toDouble()).toFloat()
        val coatingResponse=PhoneCoatingProcess.sensitivity(mapOf(recipe,"film").orEmpty(),
            mapOf(recipe,"exposure")?.get("film_side")=="base")
        require(coatingResponse==null || (subtractive && spectral==null && materialSpectrum==null))
        val sensitivity = coatingResponse ?: spectral?.matrix ?: matrix3(mapOf(recipe, "film"), "layer_sensitivity_matrix", DEFAULT_SENSITIVITY)
            .map { it.copyOf() }.toTypedArray()
        val metadata = latentMetadata(recipe, layers, subtractive).toMutableMap()
        val rear = RearExposure.from(recipe,width,fullHeight)
        if (rear != null) {
            metadata["film_side"] = "base"
            metadata["rear_optics"] = rear.record
        }
        PhoneFormationProfile.validate(recipe[PhoneFormationProfile.OPTION])?.let { metadata[PhoneFormationProfile.OPTION]=it }
        val film=mapOf(recipe,"film").orEmpty()
        val time=if(PhoneFormationProfile.hasTimeResponse(recipe[PhoneFormationProfile.OPTION]))
            PhoneFilmTime(film,mapOf(recipe,"exposure").orEmpty(),emptyMap(),layers) else null
        if(time!=null) {
            metadata["phone_exposure_time"]=time.record
            time.record["duration_seconds"]?.let { duration ->
                metadata["exposure_conditions"] = mapOf("model" to "film_exposure_conditions_v1",
                    "duration_seconds" to duration, "input" to "integrated_relative_dose")
            }
        }
        // RGB proxy for declared mono sensitivity. Old captures retain equal-channel averaging.
        val monoWeights=if(layers==1 && spectral==null && PhoneFormationProfile.hasMonoResponse(recipe[PhoneFormationProfile.OPTION]))
            FloatArray(3) { c -> sensitivity.sumOf { it[c].toDouble() }.toFloat()/3f } else null
        if(monoWeights!=null) metadata["phone_monochrome_sensitivity"]=mapOf("model" to "rgb_layer_projection_v1","weights" to monoWeights.toList())
        val boundFilm=film.toMutableMap().apply {
            putIfAbsent("image_polarity",metadata["image_polarity"])
            putIfAbsent("medium_family",metadata["medium_family"])
            putIfAbsent("medium_process",metadata["medium_process"])
            if(!subtractive) put("color_process","monochrome") else putIfAbsent("color_process","color")
        }
        val effective = if (coatingResponse == null) com.filmfoundry.interchange.CoatingStack.effectiveFilm(boundFilm)
            else {
                val stack=mapOf(boundFilm,"coating_stack")!!
                val rows=(stack["layers"] as List<*>).map { it as Map<*,*> }
                metadata["coating_ids"]=rows.filter { it["kind"]=="emulsion" }.map { it["id"] }
                boundFilm + ("coating_stack" to (stack + ("mode" to "ordered")))
            }
        metadata[DataKernel.MATERIAL_SNAPSHOT_KEY]=com.filmfoundry.interchange.MaterialSnapshot.capture(effective)
        val artwork = PhoneRollArtwork.read(film["halide_pattern"])?.let {
            PhoneCoating.expose(it, recipe, width, fullHeight,
                matrix3(film, "dye_absorption_matrix", DEFAULT_ABSORPTION)).also { stock ->
                metadata["roll_window"] = stock.window
                it.lighting?.let { rig ->
                    metadata["phone_factory_exposure"] = mapOf("model" to "phone_factory_front_v1",
                        "active_lamps" to rig.lamps.size, "coordinate_space" to "roll_window", "camera_gain" to false)
                }
            }
        }
        val extended=recipe[PhoneMaterialPhenomena.EXPOSURE_OPTION]==PhoneMaterialPhenomena.CURRENT
        val opticsRecipe=if(extended && film["halation_return_model"]=="layer_selective") recipe+("enable_halation" to false) else recipe
        val optics=PhoneExposureOptics(opticsRecipe,width,fullHeight,gain)
        val referencePixels=geometry?.let { it.referenceShortEdgeMm*max(width,fullHeight)/it.longEdgeMm }?.toFloat() ?: min(width,fullHeight).toFloat()
        val layerOptics=if(extended) PhoneLayerExposure(recipe,width,fullHeight,layers,referencePixels,gain) { r,g,b,l ->
            if(layers==1) { if(spectral==null) monoWeights?.let { max(0f,r*it[0]+g*it[1]+b*it[2]) } ?: ((r+g+b)/3f) else max(spectral.exposure(r,g,b,0),1e-6f) }
            else if(spectral==null) max(0f,r*sensitivity[l][0]+g*sensitivity[l][1]+b*sensitivity[l][2]) else max(spectral.exposure(r,g,b,l),1e-6f)
        } else null
        val response = when {
            coatingResponse!=null && com.filmfoundry.interchange.SpecialStockPairs.paper(film) &&
                PhoneFormationProfile.hasStockCurve(recipe[PhoneFormationProfile.OPTION]) -> StockExposureCurve(film,layers)
            !com.filmfoundry.interchange.PhoneProcessModels.interactive(recipe[com.filmfoundry.interchange.PhoneProcessModels.OPTION]) || film["hd_gamma"] == null -> null
            PhoneFormationProfile.hasStockCurve(recipe[PhoneFormationProfile.OPTION]) -> StockExposureCurve(film,layers)
            else -> PhoneLayerResponse(film,layers,contrast)
        }
        if (response != null) metadata["phone_layer_response"] =
            if (response is StockExposureCurve) "phone_stock_hd_v1" else "phone_stock_logistic_v1"
        if(optics.enabled) metadata[PhoneExposureOptics.KEY]=optics.record()
        if(layerOptics?.enabled==true) metadata[PhoneLayerExposure.KEY]=layerOptics.record()
        PhoneGrainProfile.fromRecipe(recipe)?.let { metadata[PhoneGrainProfile.KEY]=it }
        if (geometry != null) metadata[DataKernel.MATERIAL_GEOMETRY_KEY] = geometry.metadata()
        if (spectral != null) metadata[DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY] = spectral.metadata
        if (materialSpectrum != null) metadata[SpectralOptics.MATERIAL_KEY] = materialSpectrum.metadata
        val setup = ExposureSetup(width, fullHeight, layers, subtractive, half, gain, sensitivity,
            spectral, preparedValues(metadata),response,time,monoWeights,artwork,rear != null || recipe["phone_native_rear"] == true,
            if(coatingResponse!=null) PhoneCoatingProcess.initialDyes(film) else null)
        return object: PreparedRowExposure {
            override fun exposeRows(linearRgb: RgbVolume): LatentState {
                if(!optics.enabled && layerOptics?.enabled!=true && rear?.needsRows!=true)
                    return exposePrepared(rear?.transmitBlock(linearRgb) ?: linearRgb,setup)
                require(linearRgb.width == width && linearRgb.height == fullHeight) { "Spatial exposure needs a full row source; use bindSource" }
                val source=object: LinearRgbRows {
                    override val width=linearRgb.width;override val height=linearRgb.height
                    override fun readRows(start: Int,count: Int)=RgbVolume(width,count,linearRgb=linearRgb.linearRgb.copyOfRange(start*width*3,(start+count)*width*3))
                }
                return bindSource(source).use { it.exposeRows(0,fullHeight) }
            }
            override fun bindSource(source: LinearRgbRows): BoundRowExposure {
                require(source.width == width && source.height == fullHeight)
                val incident = rear?.bind(source) ?: source
                if(!optics.enabled && layerOptics?.enabled!=true) return object: BoundRowExposure {
                    override fun exposeRows(start: Int,count: Int) = exposePrepared(incident.readRows(start,count),setup,start)
                }
                val spatial=optics.bind(incident)
                val additions=try { layerOptics?.takeIf { it.enabled }?.bind(object: LinearRgbRows {
                    override val width=source.width;override val height=source.height
                    override fun checkActive()=source.checkActive()
                    override fun readRows(start: Int,count: Int)=spatial.preReturnRows(start,count)
                }) } catch(error: Throwable) { spatial.close();throw error }
                return object: BoundRowExposure {
                    private var closed=false
                    override fun exposeRows(start: Int,count: Int): LatentState { check(!closed);source.checkActive();return exposePrepared(spatial.readRows(start,count),setup,start,additions) }
                    override fun close() { closed=true;try { additions?.close() } finally { spatial.close() } }
                }
            }
        }
    }

    private class ExposureSetup(
        val width: Int, val fullHeight: Int, val layers: Int, val subtractive: Boolean,
        val half: Float, val gain: Float, val sensitivity: Array<FloatArray>,
        val spectral: PhoneSpectralExposure?, val metadata: Map<String, Any?>,val response: LayerResponse?,
        val time: PhoneFilmTime?,val monoWeights: FloatArray?,
        val artwork: PhoneCoating?, val rear: Boolean,
        val initialDyes: FloatArray?,
    ) {
        /** Project the factory lamp separately. Spectral reconstruction can be nonlinear in RGB. */
        fun factoryDose(rgb: FloatArray, layer: Int): Float {
            val r=rgb[0]; val g=rgb[1]; val b=rgb[2]
            val dose=when {
                spectral!=null -> spectral.exposure(r,g,b,layer)-1e-6f
                layers==1 && monoWeights==null -> (r+g+b)/3f
                else -> {
                    val row=monoWeights ?: sensitivity[layer]
                    r*row[0]+g*row[1]+b*row[2]
                }
            }
            return max(0f,dose)*(time?.storageSpeed?.get(layer) ?: 1f)
        }
    }

    private fun exposePrepared(linearRgb: RgbVolume, setup: ExposureSetup,startRow: Int=0,additions: PhoneLayerExposure.Binding?=null): LatentState {
        require(linearRgb.width == setup.width && linearRgb.height <= setup.fullHeight) { "row dimensions do not match exposure setup" }
        val width = linearRgb.width
        val height = linearRgb.height
        val pixels = width * height
        val layers = setup.layers
        val subtractive = setup.subtractive
        val half = setup.half
        val gain = setup.gain
        val sensitivity = setup.sensitivity
        val spectral = setup.spectral
        val sourceValues=linearRgb.linearRgb
        val response=setup.response

        val halide = FloatArray(pixels * layers) { 1f }
        val silver = FloatArray(pixels * layers)
        val developability = FloatArray(pixels * layers)
        val initial=setup.initialDyes
        val coupler = when {
            !subtractive -> null
            initial != null -> FloatArray(pixels * layers)
            else -> FloatArray(pixels * layers) { 1f }
        }
        val dye = when {
            !subtractive -> null
            initial != null -> FloatArray(pixels * layers) { initial[2 - it % 3] }
            else -> FloatArray(pixels * layers)
        }

        val sample = setup.artwork?.let { PhoneCoating.Sample() }
        val flash = if (setup.artwork?.design?.lighting == null) null else sample!!.flash
        PhonePixelWork.ranges(pixels, sample == null && additions == null && spectral == null) { first, end ->
            for (i in first until end) {
                var r = max(sourceValues[i * 3] * gain, 0f)
                var g = max(sourceValues[i * 3 + 1] * gain, 0f)
                var b = max(sourceValues[i * 3 + 2] * gain, 0f)
                if (sample != null) {
                    setup.artwork.sample(sample, i % width, startRow + i / width)
                    for (l in 0 until layers) {
                        halide[i * layers + l] = sample.coverage * sample.silver
                        if (coupler != null) coupler[i * layers + l] = sample.coverage * (sample.coupler?.get(l)?.toFloat() ?: 1f)
                    }
                    if (sample.coverage == 0f) continue
                    if (setup.artwork.design.hasPrint) {
                        val d = if (setup.rear) sample.back else sample.front
                        if (d[0] > 0) r *= 10f.pow(-d[0])
                        if (d[1] > 0) g *= 10f.pow(-d[1])
                        if (d[2] > 0) b *= 10f.pow(-d[2])
                        if (flash != null) for (k in 0..2) {
                            if (sample.front[k]>0f) flash[k] *= 10f.pow(-sample.front[k])
                        }
                    }
                }
                if (layers == 1) {
                    var e = if (spectral == null) setup.monoWeights?.let { max(0f,r*it[0]+g*it[1]+b*it[2]) } ?: ((r + g + b) / 3f) else
                        max(spectral.exposure(r, g, b, 0), 1e-6f)
                    if(additions!=null) e+=additions.addition(i%width,startRow+i/width,0)
                    e*=setup.time?.speed?.get(0) ?: 1f
                    if(flash!=null) e+=setup.factoryDose(flash,0)
                    val activation=response?.activation(e,0) ?: (e / (e + half))
                    developability[i] = setup.time?.exposed(activation,0) ?: activation
                } else {
                    for (layer in 0 until 3) {
                        val e = if (spectral == null) r * sensitivity[layer][0] + g * sensitivity[layer][1] + b * sensitivity[layer][2]
                            else spectral.exposure(r, g, b, layer)
                        var exposure = max(e, if (spectral == null) 0f else 1e-6f)
                        if(additions!=null) exposure+=additions.addition(i%width,startRow+i/width,layer)
                        exposure*=setup.time?.speed?.get(layer) ?: 1f
                        if(flash!=null) exposure+=setup.factoryDose(flash,layer)
                        val activation=response?.activation(exposure,layer) ?: (exposure / (exposure + half))
                        // The archive and latent use physical front-to-back B,G,R. Response curves index R,G,B.
                        val poolLayer=if(initial!=null) 2-layer else layer
                        developability[i * 3 + poolLayer] = setup.time?.exposed(activation,layer) ?: activation
                    }
                }
            }
        }

        val arrays = linkedMapOf(
            "halide" to FloatNd(intArrayOf(height, width, layers), halide),
            "developability" to FloatNd(intArrayOf(height, width, layers), developability),
            "metallic_silver" to FloatNd(intArrayOf(height, width, layers), silver),
        )
        if (coupler != null) {
            arrays["coupler"] = FloatNd(intArrayOf(height, width, layers), coupler)
            arrays["dye"] = FloatNd(intArrayOf(height, width, layers), dye!!)
        }
        return LatentState(arrays, setup.metadata.toMutableMap())
    }

    override fun develop(
        latent: LatentState,
        recipe: Map<String, Any?>,
        consumeLatent: Boolean,
    ): OpticalMaster {
        return developImpl(latent, recipe, consumeLatent, pool(latent, "halide").shape.firstOrNull() ?: 0)
    }

    override fun developRows(latent: LatentState, recipe: Map<String, Any?>, fullHeight: Int): OpticalMaster {
        require(fullHeight >= pool(latent, "halide").shape[0]) { "fullHeight must contain the row block" }
        return developImpl(latent, recipe, true, fullHeight)
    }

    private fun developImpl(latent: LatentState, recipe: Map<String, Any?>, consumeLatent: Boolean, fullHeight: Int): OpticalMaster {
        val shape = pool(latent, "halide").shape
        if (shape.size != 3 || shape[2] !in listOf(1, 3)) throw KernelException("latent pools must have shape HxWx1 or HxWx3.")
        val setup = developmentSetup(latent, recipe, fullHeight)
        if(setup.spatial?.enabled==true || setup.silverGrain?.enabled==true) {
            require(shape[0]==fullHeight) { "spatial development requires a bound full latent source" }
            val source=object: LatentRows {
                override val width=shape[1];override val height=fullHeight
                override fun readRows(start: Int,count: Int)=LatentState(latent.arrays.mapValues { (_,v)->
                    val row=v.shape[1]*v.shape[2]
                    com.filmfoundry.interchange.FloatNd(intArrayOf(count,v.shape[1],v.shape[2]),v.values.copyOfRange(start*row,(start+count)*row))
                },latent.metadata)
            }
            val fields=setup.spatial?.takeIf { it.enabled }?.bind(source)
            return try {
                val silver=prepareSilverGrain(source,setup,fields)
                developPrepared(latent,setup,consumeLatent,spatial=fields,silverNormalization=silver)
            } finally { fields?.close() }
        }
        return developPrepared(latent, setup, consumeLatent)
    }

    override fun prepareDevelopment(recipe: Map<String, Any?>, firstRows: LatentState, fullHeight: Int): PreparedRowDevelopment {
        val setup = developmentSetup(firstRows, recipe, fullHeight)
        return object: PreparedRowDevelopment {
            override fun developRows(latent: LatentState)=developRowsAt(latent,0)
            override fun developRowsAt(latent: LatentState,startRow: Int): OpticalMaster {
                require(setup.spatial?.enabled!=true && setup.silverGrain?.enabled!=true) { "spatial development requires bindSource" }
                return developPrepared(latent,setup,true,startRow)
            }
            override fun bindSource(source: LatentRows): BoundRowDevelopment {
                require(source.width==setup.width && source.height==setup.fullHeight)
                val fields=setup.spatial?.takeIf { it.enabled }?.bind(source)
                val silver=try { prepareSilverGrain(source,setup,fields) } catch(error: Throwable) { fields?.close();throw error }
                return object: BoundRowDevelopment {
                    override val concurrentRows=true
                    private val grainSamples=ThreadLocal.withInitial { PhoneFormationEffects.GrainSamples() }
                    private var closed=false
                    override fun developRows(start: Int,count: Int): OpticalMaster {
                        check(!closed);source.checkActive()
                        return developPrepared(source.readRows(start,count),setup,false,start,fields,silver,grainSamples.get(),source::checkActive).also { source.checkActive() }
                    }
                    override fun close() { closed=true;grainSamples.remove();fields?.close() }
                }
            }
        }
    }

    private class DevelopmentSetup(
        val width: Int, val fullHeight: Int, val layers: Int, val hasCoupler: Boolean, val hasDye: Boolean,
        val sourceMetadata: Map<String, Any?>, val metadata: Map<String, Any?>,
        val completion: Float, val absorption: Array<FloatArray>, val base: FloatArray,
        val silverScale: Float, val saltScale: Float,
        val retained: FloatArray, val baseAmounts: DoubleArray?, val cross: Boolean,
        val effects: PhoneFormationEffects,val dyeOpticalScale: FloatArray,
        val program: PhoneProcessProgram?,val spatial: PhoneDevelopmentSpatial?,val silverGrain: PhoneSilverGrain?,
        val time: PhoneFilmTime?,val transparency: PhoneTransparencyResponse?,val computePlan: FilmDevelopmentPlan?,
        val coating: PhoneEmulsionGeometry?,
        val artwork: PhoneCoating?, val support: FloatArray?,
        val special: PhoneCoatingProcess?,
        val dyeSupport: PhoneDyeSupport?,
    )

    private fun developmentSetup(latent: LatentState, requestedRecipe: Map<String, Any?>, fullHeight: Int): DevelopmentSetup {
        val recipe=com.filmfoundry.interchange.MaterialSnapshot.resolve(requestedRecipe,latent.metadata)
        if (latent.metadata.containsKey(DataKernel.MATERIAL_SNAPSHOT_KEY)) {
            val film=mapOf(recipe,"film").orEmpty()
            if (com.filmfoundry.interchange.SpecialStockPairs.external(film)) {
                val rows=mapOf(film,"coating_stack")!!["layers"] as List<*>
                require(latent.metadata["coating_ids"]==rows.map { it as Map<*,*> }
                    .filter { it["kind"]=="emulsion" }.map { it["id"] }) { "Missing physical coating order" }
            } else requireReducedCoatings(recipe)
        }
        val shape = pool(latent, "halide").shape
        if (shape.size != 3 || shape[2] !in listOf(1, 3)) throw KernelException("latent pools must have shape HxWx1 or HxWx3.")
        require(fullHeight >= shape[0]) { "fullHeight must contain the row block" }
        val sourceMetadata = preparedValues(latent.metadata)
        val formationProfile=PhoneFormationProfile.resolve(recipe,sourceMetadata)
        val lightweight=PhoneFormationProfile.isLightweight(formationProfile)
        val geometry = if (DataKernel.MATERIAL_GEOMETRY_KEY in sourceMetadata)
            PhoneMaterialGeometry.from(sourceMetadata[DataKernel.MATERIAL_GEOMETRY_KEY], fullHeight, shape[1]) else null
        val spectral = if (DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY in sourceMetadata)
            PhoneSpectralExposure.from(sourceMetadata[DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY], shape[2]) else null
        val materialSpectrum = if (SpectralOptics.MATERIAL_KEY in sourceMetadata)
            SpectralOptics.material(sourceMetadata[SpectralOptics.MATERIAL_KEY]) else null
        val baseAmounts = if (materialSpectrum == null) null else SpectralOptics.vector(
            listOf(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0,
                sourceMetadata["masking_coupler_remaining"] ?: 1.0,
                sourceMetadata["auxiliary_remaining"] ?: 1.0), 9)
        val layers = shape[2]
        val hasCoupler = "coupler" in latent.arrays
        val hasDye = "dye" in latent.arrays
        val subtractive = hasCoupler && hasDye && layers == 3
        val develop=mapOf(recipe,"develop").orEmpty()
        val processModel=recipe[com.filmfoundry.interchange.PhoneProcessModels.OPTION]
        val interactive=com.filmfoundry.interchange.PhoneProcessModels.interactive(processModel)
        val material=mapOf(recipe,"film").orEmpty()
        val artwork = PhoneCoating.restore(PhoneRollArtwork.read(material["halide_pattern"]), sourceMetadata,
            shape[1], fullHeight, matrix3(material, "dye_absorption_matrix", DEFAULT_ABSORPTION))
        val partial = artwork?.design?.hasCoverage == true
        val support = if (partial) permanentSupport(material, sourceMetadata["image_polarity"]) else null
        val recordOptics=PhoneFormationProfile.hasRecordOptics(formationProfile)
        val special=PhoneCoatingProcess.compile(material,develop,recordOptics)
        require(special==null || (subtractive && materialSpectrum==null && spectral==null && artwork==null))
        val program=if(special!=null) null else PhoneProcessProgram.from(develop,subtractive,sourceMetadata["image_polarity"]=="positive",material,interactive,
            com.filmfoundry.interchange.PhoneProcessModels.activationLedger(processModel),
            processModel==com.filmfoundry.interchange.PhoneProcessModels.CURRENT,
            doseResponse=PhoneFormationProfile.hasBathDose(formationProfile))
        val time=if(PhoneFormationProfile.hasTimeResponse(formationProfile))
            PhoneFilmTime(material,emptyMap(),develop,layers) else null
        require(time?.hasProcessing!=true || program!=null || special!=null) { "Film time processing requires an ordered material-pool program" }
        val timeMin = numberOf(mapOf(recipe, "develop")?.get("time_min"), 8f).coerceAtLeast(0f)
        val completion = if(develop.keys.any { it in listOf("temperature_c","concentration","agitation","agitation_time_s") }) PhoneProcessProgram.completion(develop)
            else (1.0 - exp((-timeMin / CHARACTERISTIC_TIME).toDouble())).toFloat().coerceIn(0f, 1f)
        val chemistry = mapOf(recipe, "develop")?.get("chemistry")?.toString()?.trim()?.lowercase() ?: "native"
        if (chemistry !in listOf("native", "cross")) throw KernelException("develop.chemistry must be native or cross.")
        val cross = chemistry == "cross" && program==null
        val absorption = matrix3(mapOf(recipe, "film"), "dye_absorption_matrix", DEFAULT_ABSORPTION)
            .map { it.copyOf() }.toTypedArray()
        val dyeOpticalScale=FloatArray(3) { 1f }
        val opticalModel=recipe[com.filmfoundry.interchange.PhoneOpticalDensityModels.OPTION]
        require(opticalModel==null || opticalModel in listOf(com.filmfoundry.interchange.PhoneOpticalDensityModels.CURRENT,com.filmfoundry.interchange.PhoneOpticalDensityModels.PREVIOUS))
        val stockRange=opticalModel==com.filmfoundry.interchange.PhoneOpticalDensityModels.CURRENT
        val useEmulsionRange = stockRange && interactive && program != null &&
            PhoneFormationProfile.hasStockCurve(formationProfile) && material["density_max"] != null
        val minimum = if (useEmulsionRange) float3(material["density_min"], FloatArray(3) { .10f }) else FloatArray(3)
        val emulsionFloor = FloatArray(3)
        val ranges = FloatArray(3)
        if(interactive && special==null) (material["density_max"] as? List<*>)?.let { values ->
            require(values.size==3)
            for(l in 0..2) { val d=(values[l] as Number).toFloat();require(d.isFinite() && d in .1f..8f)
                dyeOpticalScale[l]=if(stockRange) d else d/2f
                ranges[l]=(dyeOpticalScale[l]-minimum[l]).coerceAtLeast(1e-6f)
                for(c in 0..2) {
                    emulsionFloor[c] += absorption[c][l] * minimum[l]
                    absorption[c][l] *= ranges[l]
                }
            }
        }
        if(special!=null) for (c in 0..2) special.absorption[c].copyInto(absorption[c])
        var base = baseDensity(recipe)
        if(program!=null) {
            if(program.maskRemaining<1f) {
                val support=if(interactive) permanentSupport(material,sourceMetadata["image_polarity"]) else FloatArray(3) { base.minOrNull()!! }
                base=FloatArray(3) { support[it].coerceIn(0f,base[it])+(base[it]-support[it].coerceIn(0f,base[it]))*program.maskRemaining }
            }
            val auxiliary=float3(if(interactive) material["auxiliary_layer_density_rgb"] ?: material["auxiliary_density_rgb"] else material["auxiliary_density_rgb"],floatArrayOf(0f,0f,0f))
            val amount=if(interactive) numberOf(material["auxiliary_layer_amount"],1f).coerceIn(0f,1f) else 1f
            if (support != null) for (c in 0..2) support[c] += auxiliary[c] * amount * program.auxiliaryRemaining
            base=FloatArray(3) { base[it]+auxiliary[it]*amount*program.auxiliaryRemaining }
        }
        val supportStrength=numberOf(material["base_dye_interaction_strength"],.42f).coerceIn(0f,1f)
        val dyeSupport=if(recordOptics && useEmulsionRange && subtractive && materialSpectrum==null &&
            supportStrength>1e-7f && base.maxOrNull()!!-base.minOrNull()!!>1e-7f) {
            val overlap=matrix3(material,"base_dye_interaction_matrix",
                arrayOf(floatArrayOf(.90f,.08f,.02f),floatArrayOf(.06f,.88f,.06f),floatArrayOf(.02f,.1f,.88f)))
            PhoneDyeSupport(absorption,emulsionFloor,base,overlap,supportStrength)
        } else null
        if (useEmulsionRange) {
            val monoFloor = minimum.average().toFloat()
            for (c in 0..2) base[c] += if (layers == 1) monoFloor else emulsionFloor[c]
        }
        val meanRange = ranges.average().toFloat()
        val silverScale = when {
            special?.paper==true -> {
                val high=float3(material["density_max"],FloatArray(3){1f})
                val low=float3(material["density_min"],FloatArray(3))
                (high.average()-low.average()).coerceAtLeast(1e-6).toFloat()
            }
            useEmulsionRange -> meanRange * (if (program!!.hasColor) .72f else 1f)
            else -> SILVER_DENSITY
        }
        val saltScale = if (useEmulsionRange) .12f * meanRange else .12f
        val retained = float3(mapOf(recipe, "film")?.get("retained_halide_density_rgb"), DEFAULT_RETAINED)
        val programPositive=program?.positiveFor(subtractive,absorption,retained,silverScale,saltScale) ?: false
        val effectsRecipe=program?.effectsRecipe(recipe) ?: recipe
        val recordRanges=when {
            !recordOptics || !subtractive || materialSpectrum!=null || artwork!=null -> null
            special?.wet!=null -> floatArrayOf(1f,1f,1f)
            useEmulsionRange && program!!.hasColor -> ranges
            else -> null
        }
        val effects=PhoneFormationEffects(effectsRecipe,sourceMetadata,shape[1],fullHeight,lightweight,
            calibratedCloud=PhoneFormationProfile.hasCalibratedGrain(formationProfile),
            recordRanges=recordRanges,recordPositive=programPositive || special!=null)
        val metadata = developedMetadata(recipe, sourceMetadata, layers, subtractive, cross).toMutableMap()
        metadata["material_binding"]=com.filmfoundry.interchange.MaterialSnapshot.binding(sourceMetadata)
        if(program!=null) {
            metadata["image_polarity"]=if(programPositive) "positive" else "negative"
            metadata["medium_process"]=program.key
            metadata["compatible_interpreters"]=listOf(if(programPositive) "positive_transparency_scan" else "negative_scan")
            val components=program.imageComponents(subtractive)
            metadata["color_system"]=if("dye" in components) "process_dye" else "bw_silver"
            metadata["formed_image_components"]=components
            metadata["formed_image_components_basis"]="unit_layer_response_probe_v1"
            metadata["image_formation_state"]=if(program.hasVariableImage(subtractive)) "image_bearing" else "no_developed_image"
            baseAmounts?.let { it[7]*=program.maskRemaining.toDouble();it[8]*=program.auxiliaryRemaining.toDouble()*(if(interactive) numberOf(material["auxiliary_layer_amount"],1f).coerceIn(0f,1f) else 1f) }
        }
        @Suppress("UNCHECKED_CAST")
        val process = (metadata["film_process_model"] as Map<String, Any?>).toMutableMap()
        val response = PhoneReliefResponse.stock(material, sourceMetadata)
        if (response != null) process["relief_response"] = response.record()
        val coating = if (develop["form_emulsion_geometry"] == true) {
            PhoneEmulsionGeometry(requireNotNull(response) { "Unsupported film.relief_response" },
                layers, material, develop, timeMin, program?.steps.orEmpty()).also {
                process[DataKernel.EMULSION_GEOMETRY_KEY] = it.record()
            }
        } else null
        if(formationProfile!=null) metadata[PhoneFormationProfile.OPTION]=formationProfile
        if(time!=null) process["phone_film_time"]=time.record
        if(lightweight) process["formation_budget"]=mapOf(
            "profile" to formationProfile,"resolution" to "unchanged","chemical_program" to (special?.model ?: "unchanged"),
            "omitted" to if(PhoneFormationProfile.omitsSpatial(formationProfile)) listOf("adjacency","dir_inhibition") else emptyList(),
            "simplified" to listOf("layer_dye_grain","silver_grain"),
            "incident_representation" to "parameter_driven_density_overlay_v1","scan" to "unchanged")
        if(program!=null) {
            process["ordered_process"]=program.record()
            if (useEmulsionRange) process["rgb_density_calibration"] = "stock_dmin_and_range_v1"
            if (dyeSupport!=null) process["dye_support_interaction"]="phone_dye_support_v1"
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            implementation["component_models"]=(implementation["component_models"] as Map<String,Any?>)+mapOf("develop" to program.model,"optical" to if(interactive) { if(stockRange) com.filmfoundry.interchange.PhoneOpticalDensityModels.CURRENT else com.filmfoundry.interchange.PhoneOpticalDensityModels.PREVIOUS } else "phone_compose_optical_pools_v1")
            process["execution_implementation"]=implementation
        }
        if (geometry != null) process[DataKernel.MATERIAL_GEOMETRY_KEY] = geometry.metadata()
        if (sourceMetadata["film_side"] == "base") process["film_side"] = "base"
        sourceMetadata["rear_optics"]?.let { process["rear_optics"] = it }
        sourceMetadata["exposure_conditions"]?.let { process["exposure_conditions"] = it }
        if (spectral != null) process[DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY] = spectral.metadata
        if(effects.enabled) {
            process["phone_material_effects"]=effects.record()
            @Suppress("UNCHECKED_CAST")
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            @Suppress("UNCHECKED_CAST")
            val components=(implementation["component_models"] as Map<String,Any?>).toMutableMap()
            if(effects.grain > 0f) components["grain"]=effects.grainModel
            if(effects.grain > 0f && interactive) components["grain_conditioning"]=processModel
            if(effects.hasOverlay) components["post_process"]="piecewise_rgb_density_overlay_v1"
            implementation["component_models"]=components;process["execution_implementation"]=implementation
        }
        (sourceMetadata[PhoneExposureOptics.KEY] as? Map<*,*>)?.let { source ->
            process["exposure_optics"]=source
            @Suppress("UNCHECKED_CAST")
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            @Suppress("UNCHECKED_CAST")
            val components=(implementation["component_models"] as Map<String,Any?>).toMutableMap()
            components["mtf"]=source["mtf"];components["halation"]=source["halation"]
            implementation["component_models"]=components;process["execution_implementation"]=implementation
        }
        (sourceMetadata[PhoneLayerExposure.KEY] as? Map<*,*>)?.let { source ->
            process["layer_exposure"]=source
            @Suppress("UNCHECKED_CAST")
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            @Suppress("UNCHECKED_CAST")
            val components=(implementation["component_models"] as Map<String,Any?>).toMutableMap()
            components["layer_exposure"]=source["model"];components["light_piping"]=source["light_piping"]
            components["emulsion_highlight_spread"]=source["emulsion_highlight_spread"]
            if(source["halation"]!="omitted_v0") components["halation"]=source["halation"]
            implementation["component_models"]=components;process["execution_implementation"]=implementation
        }
        if (artwork != null) {
            process["roll_window"] = artwork.window
            process["stock_pattern"] = (material["halide_pattern"] as Map<*, *>)["model"]
            if (partial) process["emulsion_area"] = mapOf("model" to SpectralOptics.AREA_MODEL,
                "support_density_rgb" to support!!.toList(), "source" to "stock_reserve")
        }
        if (special != null) {
            metadata["image_polarity"]="positive"
            metadata["color_system"]="positive_dye"
            metadata["formed_image_components"]=listOf("dye")
            metadata["image_formation_state"]="image_bearing"
            process["coating_program"]=develop["coating_program"]
            process["coating_reduction"]=special.model
            val implementation=process["execution_implementation"] as Map<*,*>
            val components=implementation["component_models"] as Map<*,*>
            process["execution_implementation"]=implementation.entries.associate { it.key.toString() to it.value } +
                ("component_models" to (components.entries.associate { it.key.toString() to it.value } +
                    mapOf("develop" to special.model,"optical" to "phone_record_dye_density_v1")))
        }
        metadata["film_process_model"] = process
        if (materialSpectrum != null) metadata[SpectralOptics.MEDIUM_KEY] = buildMap<String, Any?> {
            put("profile", materialSpectrum.metadata)
            put("base_component_amounts", baseAmounts!!.toList())
            if (partial) put("emulsion_model", SpectralOptics.AREA_MODEL)
            if (effects.hasOverlay) put(if (partial) "covered_density_model" else "post_process_model", SpectralOptics.POST_PROCESS_MODEL)
            if (artwork?.design?.hasPrint == true) put("post_process_model", SpectralOptics.POST_PROCESS_MODEL)
        }
        val spatial=if(!PhoneFormationProfile.omitsSpatial(formationProfile) && processModel==com.filmfoundry.interchange.PhoneProcessModels.CURRENT && program!=null)
            PhoneDevelopmentSpatial(material,develop,sourceMetadata,shape[1],fullHeight,layers,subtractive,program,effects) else null
        if(spatial!=null && spatial.requested && !spatial.enabled) {
            process["spatial_development"]=spatial.inactiveRecord()
            metadata["film_process_model"]=process
        }
        val silver=if(recipe[PhoneMaterialPhenomena.DEVELOPMENT_OPTION]==PhoneMaterialPhenomena.CURRENT)
            PhoneSilverGrain(effectsRecipe,sourceMetadata,shape[1],fullHeight,lightweight) else null
        require(silver?.enabled!=true || program!=null) { "independent silver grain requires an ordered phone process" }
        val transparency = if (useEmulsionRange && programPositive && material.keys.any { it.startsWith("positive_") })
            PhoneTransparencyResponse(material) else null
        return DevelopmentSetup(shape[1], fullHeight, layers, hasCoupler, hasDye, sourceMetadata,
            preparedValues(metadata), completion, absorption, base, silverScale, saltScale, retained, baseAmounts, cross,effects,dyeOpticalScale,program,spatial,silver,time,
            transparency,
            if(lightweight && spatial?.enabled!=true && formationCompute!=null) program?.computePlan(subtractive) else null, coating, artwork, support, special, dyeSupport)
    }

    /** One read-only full-program pass; scalar normalization, never a full-size silver image. */
    private fun prepareSilverGrain(source: LatentRows,setup: DevelopmentSetup,spatial: PhoneDevelopmentSpatial.Fields?): PhoneSilverGrain.Normalization? {
        val grain=setup.silverGrain?.takeIf { it.enabled } ?: return null
        if(setup.program!!.clearsRetainedSilver) return grain.normalization(0.0,0.0)
        if(grain.lightweight) return grain.lightweightNormalization()
        val p=PhoneProcessProgram.Pools();var total=0.0;var candidate=0.0
        val step=source.readRowsPerPass.coerceIn(1,setup.fullHeight)
        for(start in 0 until setup.fullHeight step step) {
            source.checkActive();val count=min(step,setup.fullHeight-start);val block=source.readRows(start,count)
            require(block.metadata==setup.sourceMetadata)
            for((_,array) in block.arrays) require(array.shape.contentEquals(intArrayOf(count,setup.width,setup.layers)))
            val h=pool(block,"halide").values;val a=pool(block,"developability").values;val s=pool(block,"metallic_silver").values
            val c=block.arrays["coupler"]?.values;val d=block.arrays["dye"]?.values;val b=block.arrays["bleached_halide"]?.values
            for(yy in 0 until count) { source.checkActive();val y=start+yy
                for(x in 0 until setup.width) {
                    val first=spatial?.firstRate(x,y) ?: 1f;var mean=0f
                    for(l in 0 until setup.layers) {
                        val i=(yy*setup.width+x)*setup.layers+l
                        p.halide=h[i];p.activation=a[i];p.silver=s[i];p.coupler=c?.get(i) ?: 0f;p.dye=d?.get(i) ?: 0f;p.bleached=b?.get(i) ?: 0f
                        setup.program!!.apply(p,setup.hasCoupler && setup.hasDye && setup.layers==3,setup.effects.completion(1f,x,y),l,first,spatial?.colorRate(x,y,l) ?: 1f)
                        mean+=p.silver
                    }
                    mean/=setup.layers
                    require(mean.isFinite() && mean>=0f) { "invalid retained silver" }
                    total+=mean;candidate+=grain.raw(mean,x,y)
                }
            }
        }
        source.checkActive();return grain.normalization(total,candidate)
    }

    private fun developPrepared(latent: LatentState, setup: DevelopmentSetup, consumeLatent: Boolean,startRow: Int=0,
        spatial: PhoneDevelopmentSpatial.Fields?=null,silverNormalization: PhoneSilverGrain.Normalization?=null,
        grainSamples: PhoneFormationEffects.GrainSamples=PhoneFormationEffects.GrainSamples(),checkActive: ()->Unit={}): OpticalMaster {
        checkActive()
        val shape = pool(latent, "halide").shape
        if (shape.size != 3 || shape[1] != setup.width || shape[0] > setup.fullHeight || shape[2] != setup.layers ||
            ("coupler" in latent.arrays) != setup.hasCoupler || ("dye" in latent.arrays) != setup.hasDye ||
            latent.metadata != setup.sourceMetadata
        ) throw KernelException("latent rows do not match development setup.")
        require(startRow >= 0 && startRow+shape[0] <= setup.fullHeight)
        val baseAmounts = setup.baseAmounts
        if (baseAmounts != null) {
            latent.arrays["bleached_halide"]?.let {
                if (!it.shape.contentEquals(shape) || it.values.any { v -> !v.isFinite() || v < 0f })
                    throw KernelException("spectral bleached_halide must match finite nonnegative material pools.")
            }
        }
        val halide = pool(latent, "halide")
        val developability = pool(latent, "developability")
        val silver = pool(latent, "metallic_silver")
        val coupler = latent.arrays["coupler"]
        val dye = latent.arrays["dye"]
        val bleached = latent.arrays["bleached_halide"]?.values
        if (halide.shape.contentEquals(developability.shape).not() ||
            halide.shape.contentEquals(silver.shape).not()
            || (coupler != null && !coupler.shape.contentEquals(shape))
            || (dye != null && !dye.shape.contentEquals(shape))
        ) {
            throw KernelException("latent pools must share shape HxWxL.")
        }
        val layers = halide.shape[2]
        val subtractive = coupler != null && dye != null && layers == 3
        val completion = setup.completion

        val pixels = shape[0] * shape[1]
        val absorption = setup.absorption
        val base = setup.base
        val retained = setup.retained
        // Task-local references preserve array aliasing and mutation order while avoiding
        // repeated property access in the pixel loop (also on unoptimized Android code).
        val halideValues=halide.values;val activationValues=developability.values
        val silverValues=silver.values;val couplerValues=coupler?.values;val dyeValues=dye?.values
        val width=setup.width;val program=setup.program;val effects=setup.effects
        val cross=setup.cross;val dyeOpticalScale=setup.dyeOpticalScale
        // Keep the existing consuming mutation order, including aliased caller pools.
        if (consumeLatent && program==null && setup.special==null) for (i in halideValues.indices) {
            val pixel=i/layers
                val localCompletion=effects.completion(completion,pixel%width,startRow+pixel/width)
            val fraction = activationValues[i].coerceIn(0f, 1f) * localCompletion
            val consumed = halideValues[i] * fraction
            if (cross && subtractive) {
                val remaining = (halideValues[i] - consumed).coerceAtLeast(0f)
                halideValues[i] = 0f
                val coupled = min(couplerValues!![i], remaining)
                coupler.values[i] = (coupler.values[i] - coupled).coerceAtLeast(0f)
                dyeValues!![i] += coupled
                silverValues[i] = 0f
            } else if (cross) {
                halideValues[i] = (halideValues[i] - consumed).coerceAtLeast(0f)
                activationValues[i] = consumed
                silverValues[i] = 0f
            } else {
                halideValues[i] = (halideValues[i] - consumed).coerceAtLeast(0f)
                if (subtractive) {
                    val coupled = min(couplerValues!![i], consumed)
                    coupler.values[i] = (coupler.values[i] - coupled).coerceAtLeast(0f)
                    dyeValues!![i] += coupled
                    silverValues[i] = 0f
                } else silverValues[i] += consumed
            }
        }
        val opticalValues = FloatArray(pixels * 3)
        val surface = setup.coating?.let { FloatArray(pixels * 2) }
        val amountValues = if (baseAmounts == null) null else FloatArray(pixels * 9)
        val sample = setup.artwork?.takeIf { it.design.hasCoverage || it.design.hasPrint }?.let { PhoneCoating.Sample() }
        val printed = setup.artwork?.design?.hasPrint == true
        val fractions = if (baseAmounts != null && setup.support != null) FloatArray(pixels) else null
        val covered = if (fractions != null && effects.hasOverlay) FloatArray(pixels * 3) else null
        val overlayValues = if (baseAmounts != null && (printed || (fractions == null && effects.hasOverlay)))
            FloatArray(pixels * 3) else null
        // No spatial-rate approximation: only the explicitly lightweight pointwise program.
        // Preserve the consuming/aliased legacy API; row workers use detached inputs.
        val accelerated=setup.computePlan?.takeIf { !consumeLatent && spatial==null && formationCompute?.available(it)==true &&
            pixels*layers>=formationCompute.minimumSamples }?.let { plan ->
            val prepareStart=System.nanoTime()
            val input=FloatArray(pixels*layers*8)
            for(pixel in 0 until pixels) {
                if(pixel and 255==0) checkActive()
                val rate=effects.completion(1f,pixel%width,startRow+pixel/width)
                for(layer in 0 until layers) {
                    val i=pixel*layers+layer;val o=i*8
                    input[o]=halideValues[i];input[o+1]=setup.time?.aged(activationValues[i],layer) ?: activationValues[i]
                    input[o+2]=silverValues[i];input[o+3]=couplerValues?.get(i) ?: 0f
                    input[o+4]=dyeValues?.get(i) ?: 0f;input[o+5]=bleached?.get(i) ?: 0f
                    input[o+6]=rate;input[o+7]=layer.toFloat()
                }
            }
            formationCompute!!.developPrepared(input,plan,System.nanoTime()-prepareStart).also { result ->
                require(result==null || result.size==pixels*layers*6) { "Invalid formation backend result" }
                checkActive()
            }
        }
        val recordCloud=effects.recordCloud
        val useCloud=!recordCloud && effects.calibratedCloud && effects.grain>0f && (subtractive || cross || silverNormalization==null)
        val wet=setup.special?.wet
        val dyeSupport=setup.dyeSupport
        val hasOverlay=effects.hasOverlay
        // Only independent pixels may share the immutable process program.
        val independent = !consumeLatent && sample == null && spatial == null && surface == null && accelerated == null
        PhonePixelWork.ranges(pixels, independent) { first, end ->
            val samples = if (first == 0) grainSamples else PhoneFormationEffects.GrainSamples()
            // The phone process is pointwise. Carry only one pixel's final pools into
            // optical composition, rather than copying four full-frame mutable pools.
            val finalHalide = FloatArray(layers)
            val finalSilver = FloatArray(layers)
            val finalDye = FloatArray(layers)
            val finalBleached = FloatArray(layers)
            val beforeGrain = FloatArray(3)
            val scratch = FloatArray(3)
            val supportChange = FloatArray(3)
            val pools=PhoneProcessProgram.Pools()
            for (pixel in first until end) {
                if(first == 0 && pixel and 255==0) checkActive()
                val x=pixel%width;val y=startRow+pixel/width
                if (sample != null) setup.artwork!!.sample(sample, x, y)
                val fraction = sample?.coverage ?: 1f
                if (fractions != null) fractions[pixel] = fraction
                val firstRate=spatial?.firstRate(x,y) ?: 1f
                val silverDeposit=effects.silverDeposit(x,y)
                val localCompletion=effects.completion(if(program!=null || setup.special!=null) 1f else completion,x,y)
                val cloud=if(useCloud) effects.pixelCloud(x,y) else 0f
                var silverMean = 0f
                var halideMean = 0f
                for (layer in 0 until layers) {
                    val i = pixel * layers + if(setup.special==null) layer else 2-layer
                    if(program!=null || setup.special!=null) {
                        if(accelerated!=null) {
                            val o=i*6;pools.halide=accelerated[o];pools.activation=accelerated[o+1];pools.silver=accelerated[o+2]
                            pools.coupler=accelerated[o+3];pools.dye=accelerated[o+4];pools.bleached=accelerated[o+5]
                        } else {
                        pools.halide=halideValues[i];pools.activation=setup.time?.aged(activationValues[i],layer) ?: activationValues[i];pools.silver=silverValues[i]
                        pools.coupler=couplerValues?.get(i) ?: 0f;pools.dye=dyeValues?.get(i) ?: 0f
                        pools.bleached=bleached?.get(i) ?: 0f
                        if(setup.special!=null) setup.special.develop(pools,layer,localCompletion)
                        else program!!.apply(pools,subtractive,localCompletion,layer,
                            firstRate,spatial?.colorRate(x,y,layer) ?: 1f)
                        }
                        setup.time?.finish(pools,layer)
                        finalHalide[layer]=pools.halide;finalSilver[layer]=pools.silver;finalDye[layer]=pools.dye;finalBleached[layer]=pools.bleached
                        if(consumeLatent) {
                            halideValues[i]=pools.halide;activationValues[i]=pools.activation;silverValues[i]=pools.silver
                            couplerValues?.set(i,pools.coupler);dyeValues?.set(i,pools.dye);bleached?.set(i,pools.bleached)
                        }
                    } else if (consumeLatent) {
                        finalHalide[layer] = halideValues[i]
                        finalSilver[layer] = silverValues[i]
                        if (subtractive) finalDye[layer] = dyeValues!![i]
                        else if (cross) finalDye[layer] = activationValues[i]
                    } else {
                        val consumed = halideValues[i] * activationValues[i].coerceIn(0f, 1f) * localCompletion
                        if (cross && subtractive) {
                            val remaining = (halideValues[i] - consumed).coerceAtLeast(0f)
                            finalHalide[layer] = 0f
                            finalDye[layer] = dyeValues!![i] + min(couplerValues!![i], remaining)
                            finalSilver[layer] = 0f
                        } else if (cross) {
                            finalHalide[layer] = (halideValues[i] - consumed).coerceAtLeast(0f)
                            finalDye[layer] = consumed
                            finalSilver[layer] = 0f
                        } else {
                            finalHalide[layer] = (halideValues[i] - consumed).coerceAtLeast(0f)
                            if (subtractive) {
                                val coupled = min(couplerValues!![i], consumed)
                                finalDye[layer] = dyeValues!![i] + coupled
                                finalSilver[layer] = 0f
                            } else finalSilver[layer] = silverValues[i] + consumed
                        }
                    }
                    if (program == null && setup.special == null && bleached != null) finalBleached[layer] = bleached[i]
                    if (surface != null) setup.coating!!.accumulate(surface, pixel, layer,
                        finalDye[layer], finalSilver[layer], finalHalide[layer], finalBleached[layer], fraction)
                    // Chemistry and dry volume use actual stock. Optics require amounts per coated area.
                    if (fraction != 1f) {
                        val inv = if (fraction > 0f) 1f / fraction else 0f
                        finalDye[layer] *= inv
                        finalSilver[layer] *= inv
                        finalHalide[layer] *= inv
                        finalBleached[layer] *= inv
                    }
                    // Imaging amounts vary; chemical ledger and support/base remain separate.
                    val imagingAmount=if(subtractive || cross) finalDye[layer] else finalSilver[layer]
                    if (wet!=null || dyeSupport!=null) beforeGrain[layer]=finalDye[layer]
                    if (!recordCloud && effects.grain!=0f && (silverNormalization==null || finalDye[layer]!=0f)) {
                        val factor=if(useCloud) effects.densityGain(cloud,imagingAmount)
                            else effects.grainFactor(x,y,layer,imagingAmount,samples)
                        finalDye[layer]*=factor
                        if(silverNormalization==null) finalSilver[layer]*=factor
                    }
                    if (setup.transparency != null && !subtractive) finalSilver[layer] = setup.transparency.density(finalSilver[layer])
                    silverMean += finalSilver[layer]
                    halideMean += finalHalide[layer]
                }
                if (recordCloud) effects.varyRecords(x,y,finalDye)
                if (wet!=null) wet.compose(beforeGrain,finalDye,scratch)
                if (dyeSupport!=null) dyeSupport.correction(beforeGrain,scratch,supportChange)
                if (subtractive) setup.transparency?.dye(finalDye)
                silverMean /= layers
                halideMean /= layers
                if(silverNormalization!=null && silverMean>0f) {
                    val varied=setup.silverGrain!!.normalized(silverMean,x,y,silverNormalization)
                    val ratio=varied/silverMean;for(l in 0 until layers) finalSilver[l]*=ratio
                    silverMean=varied
                }
                val bleachedDensity=if(program!=null || setup.special?.paper==true) finalBleached.sum()/layers*setup.saltScale else 0f
                for (c in 0 until 3) {
                    var density = base[c]
                    density += silverMean * setup.silverScale
                    density += halideMean * setup.saltScale * retained[c]
                    if(program!=null || setup.special?.paper==true) density+=bleachedDensity*retained[c]
                    if (subtractive) {
                        var dyeDensity = 0f
                        for (layer in 0 until 3) dyeDensity += absorption[c][layer] * finalDye[layer]
                        density += dyeDensity
                        if (dyeSupport!=null) density += supportChange[c]
                    } else if (cross) density += absorption[c][0] * finalDye[0]
                    val overlay=if(hasOverlay) effects.overlay(x,y,c)+silverDeposit else 0f
                    val print = if (printed) sample!!.front[c] + sample.back[c] else 0f
                    val index = pixel * 3 + c
                    if (covered != null) covered[index] = overlay
                    if (overlayValues != null) overlayValues[index] = if (fractions == null) overlay + print else print
                    val intact = max(density + overlay, 0f)
                    val mixed = if (fraction == 1f) intact else PhoneCoating.mix(intact, setup.support!![c], fraction)
                    val floor = setup.special?.supportFloor
                    opticalValues[index] = if (floor == null) mixed + print else 2f * (mixed + print) + floor[c]
                }
                if (amountValues != null) {
                    for (layer in 0 until layers) {
                        if (subtractive) amountValues[pixel*9+layer] = finalDye[layer]*dyeOpticalScale[layer]
                        else if (cross && layer == 0) amountValues[pixel*9] = finalDye[0]
                        amountValues[pixel*9+3] += finalSilver[layer] / layers
                        amountValues[pixel*9+4] += finalHalide[layer] / layers
                        amountValues[pixel*9+5] += finalBleached[layer] / layers
                    }
                    for (k in 6..8) amountValues[pixel*9+k] = baseAmounts!![k].toFloat()
                }
            }
        }
        val optical = FloatNd(intArrayOf(shape[0], shape[1], 3), opticalValues)
        val metadata = setup.metadata.toMutableMap()
        if(spatial!=null) {
            @Suppress("UNCHECKED_CAST")
            val process=(metadata["film_process_model"] as Map<String,Any?>).toMutableMap()
            process["spatial_development"]=spatial.record
            @Suppress("UNCHECKED_CAST")
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            @Suppress("UNCHECKED_CAST")
            val components=(implementation["component_models"] as Map<String,Any?>).toMutableMap()
            components["spatial_development"]=PhoneDevelopmentSpatial.MODEL
            implementation["component_models"]=components;process["execution_implementation"]=implementation
            metadata["film_process_model"]=process
        }
        if(silverNormalization!=null) {
            @Suppress("UNCHECKED_CAST")
            val process=(metadata["film_process_model"] as Map<String,Any?>).toMutableMap()
            process["independent_silver_grain"]=silverNormalization.record
            @Suppress("UNCHECKED_CAST")
            val implementation=(process["execution_implementation"] as Map<String,Any?>).toMutableMap()
            @Suppress("UNCHECKED_CAST")
            val components=(implementation["component_models"] as Map<String,Any?>).toMutableMap()
            components["silver_grain"]=silverNormalization.record.getValue("model")
            implementation["component_models"]=components;process["execution_implementation"]=implementation
            metadata["film_process_model"]=process
        }
        val amounts = amountValues?.let { FloatNd(intArrayOf(shape[0], shape[1], 9), it) }
        return OpticalMaster(
            opticalDensityRgb = optical,
            clearBaseOpticalDensityRgb = setup.special?.supportFloor?.let { floor -> FloatArray(3) { c -> 2f*base[c]+floor[c] } }
                ?: dyeSupport?.clearBase(base) ?: base.copyOf(),
            metadata = metadata,
            spectralComponentAmounts = amounts,
            spectralPostProcessDensityRgb = overlayValues?.let { FloatNd(intArrayOf(shape[0],shape[1],3),it) },
            emulsionGeometry = surface?.let { FloatNd(intArrayOf(shape[0], shape[1], 2), it) },
            spectralArea = fractions?.let { SpectralArea(FloatNd(intArrayOf(shape[0], shape[1]), it),
                covered?.let { values -> FloatNd(intArrayOf(shape[0], shape[1], 3), values) }) },
        )
    }

    override fun observe(optical: OpticalMaster, recipe: Map<String, Any?>): ScanObservation {
        return PhoneObserve.run(optical, recipe, baseDensity(recipe))
    }

    private fun latentMetadata(
        recipe: Map<String, Any?>,
        layers: Int,
        subtractive: Boolean,
    ): Map<String, Any?> {
        val payload = identityFromRecipe(recipe, subtractive).toMutableMap()
        payload[DataKernel.LATENT_KIND_KEY] = DataKernel.LATENT_KIND
        payload[DataKernel.LATENT_STAGE_KEY] = DataKernel.LATENT_STAGE
        payload["layer_count"] = layers
        payload["auxiliary_remaining"] = 1.0
        payload["masking_coupler_remaining"] = 1.0
        payload["consumable"] = true
        payload["consumed"] = false
        copyFrameIdentity(recipe, payload)
        return payload
    }

    private fun developedMetadata(
        recipe: Map<String, Any?>,
        latentMeta: Map<String, Any?>,
        layers: Int,
        subtractive: Boolean,
        cross: Boolean,
    ): Map<String, Any?> {
        val payload = identityFromRecipe(recipe, subtractive).toMutableMap()
        if (cross && subtractive) {
            payload["image_polarity"] = "positive"
            payload["medium_process"] = "cross_positive"
            payload["color_system"] = "cross_reversal_dye"
            payload["compatible_interpreters"] = listOf("positive_transparency_scan")
        } else if (cross) {
            payload["medium_process"] = "cross_negative"
            payload["color_system"] = "cross_bw_dye"
        }
        for (key in listOf(DataKernel.FRAME_IDENTITY_KEY)) {
            if (key in latentMeta) payload[key] = latentMeta[key]
        }
        copyFrameIdentity(recipe, payload)
        payload["film_process_model"] = mapOf(
            "execution_implementation" to mapOf(
                "profile_id" to DataKernel.PHONE_REDUCED_PROFILE_ID,
                "lower_order_enabled" to true,
                "component_models" to (mapOf(
                    "expose" to (latentMeta["phone_layer_response"] ?: "phone_half_saturation_latent_v0"),
                    "develop" to if (cross) DataKernel.PHONE_CROSS_CHEMISTRY_ID else "phone_first_order_develop_v0",
                    "optical" to "phone_compose_optical_v0",
                    "observe" to DataKernel.PHONE_TRANSMISSION_CAPTURE_ID,
                    "mtf" to "omitted_v0",
                    "halation" to "omitted_v0",
                    "grain" to "omitted_v0",
                ) + if (DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY in latentMeta)
                    mapOf("exposure_mapping" to (latentMeta[DataKernel.SPECTRAL_EXPOSURE_PROFILE_KEY] as Map<*, *>)["model"]) else emptyMap()),
            ),
        )
        payload["authoritative_optical_density_rgb"] = true
        payload["layer_count"] = layers
        return payload
    }

    private fun identityFromRecipe(recipe: Map<String, Any?>, subtractive: Boolean): MutableMap<String, Any?> {
        val polarity = polarityOf(recipe, recipe)
        val positive = polarity == "positive"
        val paper = com.filmfoundry.interchange.SpecialStockPairs.paper(mapOf(recipe,"film").orEmpty())
        return mutableMapOf(
            "medium_family" to if(paper) "paper" else "film",
            "medium_process" to if(paper) "positive" else if (positive) "slide" else if (subtractive) "negative" else "bw_negative",
            "image_polarity" to polarity,
            "view_mode" to if(paper) "reflective" else "transmissive",
            "base_type" to if(paper) "opaque_reflecting_support" else if (positive || !subtractive) "clear_base" else "orange_mask",
            "color_system" to if (!subtractive) "bw_silver" else if (positive) "positive_dye" else "color_negative_dye",
            "compatible_interpreters" to listOf(
                if(paper) "reflective_scan" else if (positive) "positive_transparency_scan" else "negative_scan",
            ),
        )
    }

    private fun polarityOf(recipe: Map<String, Any?>, metadata: Map<String, Any?>): String {
        val explicit = metadata["image_polarity"] ?: mapOf(recipe, "film")?.get("image_polarity")
            ?: recipe["medium"]
        val text = explicit?.toString()?.trim()?.lowercase().orEmpty()
        return when {
            "positive" in text || text == "slide" -> "positive"
            else -> "negative"
        }
    }

    private fun copyFrameIdentity(recipe: Map<String, Any?>, payload: MutableMap<String, Any?>) {
        val identity = recipe[DataKernel.FRAME_IDENTITY_KEY] as? Map<*, *> ?: return
        payload[DataKernel.FRAME_IDENTITY_KEY] = identity.entries.associate { it.key.toString() to it.value }
    }

    private fun pool(latent: LatentState, key: String): FloatNd {
        return latent.arrays[key] ?: throw KernelException("latent state missing $key.")
    }

    private fun requireReducedCoatings(recipe: Map<String, Any?>) {
        val stack = mapOf(recipe, "film")?.get("coating_stack") ?: return
        if (stack !is Map<*, *> || stack["model"] != "ordered_coatings_v1" || stack["mode"] != "reduced")
            throw KernelException("此材料使用桌面逐层涂布。请在桌面处理，或在手机装卷时选择等效胶片材料。")
    }

    private fun mapOf(recipe: Map<String, Any?>, key: String): Map<String, Any?>? {
        val raw = recipe[key] as? Map<*, *> ?: return null
        return raw.entries.associate { it.key.toString() to it.value }
    }

    private fun numberOf(value: Any?, default: Float): Float {
        return when (value) {
            null -> default
            is Number -> value.toFloat()
            else -> default
        }
    }

    private fun booleanOf(value: Any?, default: Boolean): Boolean {
        return when (value) {
            null -> default
            is Boolean -> value
            else -> default
        }
    }

    internal fun baseDensity(recipe: Map<String, Any?>): FloatArray {
        return float3(mapOf(recipe, "film")?.get("film_base_density_rgb"), DEFAULT_BASE)
    }

    private fun float3(value: Any?, default: FloatArray): FloatArray {
        val list = value as? List<*> ?: return default.copyOf()
        if (list.size != 3) return default.copyOf()
        return FloatArray(3) { idx ->
            val item = list[idx]
            if (item is Number) max(item.toFloat(), 0f) else default[idx]
        }
    }

    private fun matrix3(
        film: Map<String, Any?>?,
        key: String,
        default: Array<FloatArray>,
    ): Array<FloatArray> {
        val raw = film?.get(key) as? List<*> ?: return default
        if (raw.size != 3) return default
        return Array(3) { row ->
            val line = raw[row] as? List<*> ?: return default
            if (line.size != 3) return default
            FloatArray(3) { col ->
                val item = line[col]
                if (item is Number) item.toFloat() else default[row][col]
            }
        }
    }

    companion object {
        fun reliefLampEv(recipe: Map<String,Any?>): Float {
            val scanner=recipe["scanner"] as? Map<*,*>
            val inherited=PhoneScanModels.lightDefaults(recipe)
            val light=PhoneReflection({ key -> scanner?.get(key) ?: recipe[key] ?: inherited[key] })
            light.meterSurface {
                val settings=PhoneScanModels.slabSettings(recipe)
                PhoneSlab.clearReturn(settings,light)+
                    PhoneReliefScan(PhoneScanModels.reliefSettings(recipe),settings,light).flat
            }
            return light.ev
        }

        const val HALF_SATURATION = 0.18f
        const val CHARACTERISTIC_TIME = 8f
        const val SILVER_DENSITY = 0.85f
        const val OBSERVE_GAIN = 0.18f
        val DEFAULT_SENSITIVITY = arrayOf(
            floatArrayOf(0.82f, 0.14f, 0.04f),
            floatArrayOf(0.10f, 0.78f, 0.12f),
            floatArrayOf(0.05f, 0.20f, 0.75f),
        )
        val DEFAULT_ABSORPTION = arrayOf(
            floatArrayOf(1.00f, 0.10f, 0.04f),
            floatArrayOf(0.08f, 1.00f, 0.12f),
            floatArrayOf(0.03f, 0.16f, 1.00f),
        )
        val DEFAULT_BASE = floatArrayOf(0.18f, 0.55f, 0.85f)
        val DEFAULT_RETAINED = floatArrayOf(0.62f, 0.82f, 1.0f)
    }
}
