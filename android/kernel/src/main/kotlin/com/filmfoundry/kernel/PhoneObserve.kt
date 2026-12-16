package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.FloatNd
import com.filmfoundry.interchange.SpectralOptics
import com.filmfoundry.interchange.PhoneScanModels
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/**
 * Static film observation. Viewers use a single pass, T = 10^{-D}.
 * White-backed reflection integrates the return before scanner readout.
 * V7 and V8 read the sensor at the actual lamp exposure. Older implementations
 * retain their own exposure, device encoding and normalization order.
 * Scanner then uses desktop field names for mask/invert/normalize/curve.
 * Never writes optical_density_rgb.
 */
internal object PhoneObserve {
    fun run(
        optical: OpticalMaster,
        recipe: Map<String, Any?>,
        fallbackBase: FloatArray,
        linearOnly: Boolean = false,
        preparedDevice: PhoneScannerCapture? = null,
        transmissionCompute: DensityTransmissionCompute?=null,
    ): ScanObservation {
        return capture(optical,recipe,fallbackBase,preparedDevice,transmissionCompute=transmissionCompute, includeApertures=!linearOnly || PhoneScanModels.resolvesApertures(recipe)).render(recipe,linearOnly,false)
    }
    fun capture(optical: OpticalMaster,recipe: Map<String,Any?>,fallbackBase: FloatArray,
        preparedDevice: PhoneScannerCapture?=null,checkCancel: (()->Unit)?=null,transmissionCompute: DensityTransmissionCompute?=null,
        retainTransport: Boolean=false, includeApertures: Boolean=true, opticalApertures: FloatArray?=null,
        firstRow: Int=0, fullHeight: Int?=null,neighbours: ((Int,Int)->OpticalMaster)?=null,
        filmHoles: ScanPerforations?=null): Captured {
        PhoneScanModels.validate(recipe)
        val paper=optical.metadata["view_mode"]=="reflective" &&
            (optical.metadata["film_process_model"] as? Map<*,*>)?.get("coating_reduction")=="phone_silver_dye_bleach_v1"
        if (paper) {
            require(PhoneScanModels.reflected(recipe) && !PhoneScanModels.slab(recipe) &&
                !PhoneScanModels.relief(recipe) && !PhoneScanModels.free(recipe)) {
                "银染料相纸仅支持定向或均匀反射 / Use directional or diffuse reflection for dye-bleach paper"
            }
        } else PhoneReflection.requireFilm(optical.metadata)
        val mode = observeMode(recipe)
        val lightTable = mode == "viewer_light_table"
        val projection = mode == "viewer_projection"
        val viewer = lightTable || projection
        val scanner = scannerMap(recipe)
        val device=if(viewer) null else preparedDevice?.takeIf { (it.reflection?.paper==true)==paper }
            ?: PhoneScannerCapture(scanner,recipe,paper)
        val reflection=device?.reflection
        val slab=device?.slab
        val deviceActive=device?.active==true
        val presented = if (lightTable) OpticalGrid.Sized(optical, null) else present(optical, scanner, recipe)
        val working = presented.master
        val density = working.opticalDensityRgb
        if (density.shape.size != 3 || density.shape[2] != 3) {
            throw KernelException("optical_density_rgb shape must be HxWx3.")
        }
        val height = density.shape[0]
        val width = density.shape[1]
        val pixels = height * width
        val apertures=if(includeApertures && !lightTable) ScanPerforations.from(working.metadata,width,height) { y ->
            density.values.copyOfRange(y*width*3,(y+1)*width*3)
        } else null
        val observer=field(scanner,recipe,SpectralOptics.OBSERVER_KEY)
        val free=device?.reflectionField(working.metadata,width,fullHeight ?: height,firstRow,observer!=null,checkCancel)
        val holes=if(slab==null && free==null) null else opticalApertures ?: apertures?.fractions(0,height)
        if(observer==null) free?.position(null)
        val spectral=observer?.let { PhoneSpectralCapture(working,it,reflection,slab,holes,free) }
        if (spectral != null && viewer && recipe["viewer_illuminant"] == "scene_camera")
            throw KernelException("spectral observation needs an explicit illuminant spectrum; scene RGB preview is insufficient.")
        val ev = reflection?.ev ?: numberOf(field(scanner, recipe, "transmission_light_ev"), 0f)
        val kelvin = reflection?.kelvin ?: numberOf(field(scanner, recipe, "transmission_light_temperature_k"), 5500f)
        val light = captureLight(recipe,viewer,spectral!=null,ev,kelvin)
        val sceneImage = if (lightTable && recipe["viewer_illuminant"]?.toString() == "scene_camera") {
            sceneImage(recipe)
        } else {
            null
        }
        if (sceneImage != null && (
                sceneImage.shape.size != 3 ||
                    sceneImage.shape[0] != height ||
                    sceneImage.shape[1] != width ||
                    sceneImage.shape[2] != 3
                )
        ) {
            throw KernelException("scene_illuminant_rgb_image must match optical HxWx3.")
        }
        val gain = if (sceneImage != null) {
            2.0.pow(ev.toDouble()).toFloat()
        } else {
            1f
        }
        // Interactive reuse keeps unilluminated transmission, not already clipped raw.
        // Spatial camera-light frames retain the existing per-frame capture path.
        val linearSensor=device?.sensor!=null
        val transport=(retainTransport || linearSensor) && sceneImage==null
        val base = working.clearBaseOpticalDensityRgb ?: fallbackBase
        val direct = working.metadata["image_polarity"] == "undetermined"
        val viewAsTransmission = positive(working) || direct
        val removeBaseDefault=when {
            direct -> false
            !viewer && PhoneScanModels.desktopPrint(recipe) -> !positive(working)
            recipe[PhoneScanModels.OPTION]==PhoneScanModels.LEGACY -> true
            else -> PhoneScanDefaults.removeBase(positive(working),base)
        }
        val baseRaw = FloatArray(3) { channel ->
            val transmittance = spectral?.baseTransmission(channel)
                ?: free?.reference(channel,base[channel].toDouble())?.toFloat()
                ?: slab?.through(base[channel].toDouble())?.toFloat()
                ?: reflection?.returned(base[channel].toDouble() * if (paper) .5 else 1.0)?.toFloat()
                ?: transmittanceOf(base[channel],linearSensor)
            if(transport) return@FloatArray transmittance
            val signal=transmittance*light[channel]
            if(deviceActive) signal else signal.coerceIn(1e-6f,1f)
        }
        if(!transport) device?.apply(baseRaw)
        // Spectral acceleration evaluates every wavelength with the same component spectra.
        // Unavailable/failed hardware returns null and keeps the original CPU integral.
        val transmissions=when {
            reflection!=null || slab!=null -> null
            spectral!=null -> spectral.accelerated(transmissionCompute)
            else -> transmissionCompute?.transmit(density.values)
        }
        if(transmissions!=null) require(transmissions.size==density.values.size && transmissions.all { it>=0f && it<=1.00001f })
        val raw = FloatArray(pixels * 3)
        val densityValues=density.values
        val sceneValues=sceneImage?.values
        if(free!=null && spectral==null) {
            for(y in 0 until height) {
                checkCancel?.invoke()
                for(i in y*width until (y+1)*width) free.rgb(densityValues,i,holes?.get(i) ?: 0f,raw)
            }
        } else if (slab!=null && spectral==null) {
            for(y in 0 until height) {
                checkCancel?.invoke()
                for(i in y*width until (y+1)*width) slab.rgb(densityValues,i*3,holes?.get(i) ?: 0f,raw)
            }
        } else if (reflection!=null && spectral==null) {
            val pass = if (paper) .5 else 1.0
            PhonePixelWork.ranges(pixels, checkCancel == null) { first, end ->
                for (i in first until end) {
                    if (checkCancel != null && i % width == 0) checkCancel()
                    for (j in i*3 until i*3+3) raw[j] = reflection.returned(densityValues[j].toDouble() * pass).toFloat()
                }
            }
        } else PhonePixelWork.ranges(pixels, checkCancel == null && spectral == null) { first, end ->
            for (i in first until end) {
                if(checkCancel!=null && i%width==0) checkCancel()
                for (channel in 0 until 3) {
                    val index=i*3+channel
                    // Legacy accelerators floor transmission at 1e-6. Gain can reveal denser film.
                    val transmittance = if(linearSensor && spectral==null && densityValues[index]>6f)
                        transmittanceOf(densityValues[index],true)
                    else transmissions?.get(index) ?: spectral?.transmission(i, channel) ?: transmittanceOf(densityValues[index])
                    if(transport) { raw[i*3+channel]=transmittance;continue }
                    val local = if (sceneValues != null) {
                        max(sceneValues[i * 3 + channel] * gain, 1e-6f)
                    } else {
                        light[channel]
                    }
                    val signal=transmittance*local
                    raw[i*3+channel]=if(deviceActive) signal else signal.coerceIn(1e-6f,1f)
                }
            }
        }
        val surface=device?.relief?.add(working,firstRow,fullHeight ?: height,holes,filmHoles,
            neighbours,raw,baseRaw,checkCancel)
        if(!transport) device?.apply(raw)
        // Only reusable previews need a detached sampling key. Row buffers can
        // otherwise retain many identical copies of a spectral material recipe.
        return Captured(if(retainTransport) samplingKey(recipe,transport) else null,mode,width,height,raw,baseRaw,viewAsTransmission,removeBaseDefault,
            com.filmfoundry.interchange.FilmRebateGeometry.gateRows(working.metadata,height),
            com.filmfoundry.interchange.FilmRebateGeometry.gateRows(working.metadata,width,columns=true),
            if(slab==null && free==null) apertures else null,
            gridRecord(optical,working,presented.sampler) + surface.orEmpty() + if(free==null) emptyMap() else
                mapOf("reflection_rig" to (free.record()+("lights" to field(scanner,recipe,"reflection_lights")))),
            if(spectral==null) emptyMap() else mapOf("optical_capture" to mapOf(
                "model" to when {
                    free!=null -> PhoneSpectralCapture.FREE_MODEL
                    slab!=null -> PhoneSpectralCapture.SLAB_MODEL
                    reflection!=null -> PhoneSpectralCapture.REFLECTED_MODEL
                    else -> PhoneSpectralCapture.MODEL
                },
                "observer_profile_id" to spectral.profileId,"normalization" to "open_gate_per_channel_v1")),
            device?.sensor?.record(reflection!=null) ?: if(deviceActive) device!!.record() else null,
            !linearSensor && device?.curveActive==true,transport,if(transport && (deviceActive || linearSensor)) device else null)
    }
    private fun samplingKey(recipe: Map<String,Any?>,transport: Boolean=false): Map<String,Any?> {
        val scanner=scannerMap(recipe)
        val keys=listOf("scan_grid_long_edge","transmission_light_ev","transmission_light_temperature_k","scanner_light_color",
            "scanner_response_matrix","device_response_rgb",SpectralOptics.OBSERVER_KEY,"capture_geometry","film_optics",
            "slab_refractive_index","slab_quadrature_order","transmission_cone_deg","slab_backing_reflectance") +
            if(PhoneScanModels.reflected(recipe)) listOf("reflection_lighting","reflection_light_angle",
                "reflection_view_angle","reflection_light_ev","reflection_light_temperature_k","emulsion_relief") +
                (if(PhoneScanModels.relief(recipe)) listOf("relief_height_um","relief_roughness","relief_azimuth_deg") else emptyList())
            else emptyList()
        val fixed=when {
            // Free lamps carry per-source colour inside optical power. Keep both possible
            // temperature sources in the key but reapply common EV, tint and readout cheaply.
            transport && PhoneScanModels.free(recipe) -> (keys+"reflection_lights")-
                setOf("reflection_light_angle","transmission_light_ev","reflection_light_ev","scanner_light_color")
            transport && (PhoneScanModels.slab(recipe) || PhoneScanModels.reflected(recipe)) -> keys-filterLightKeys-
                setOf("reflection_light_ev","reflection_light_temperature_k")
            PhoneScanModels.linear(recipe) -> keys+listOf("sensor_gain_ev","dark_signal","stray_light_fraction",
                "stray_light_radius_px","readout_bits","base_reference_rgb","base_reference_space","scan_fixed_range")
            transport -> keys-filterLightKeys
            else -> keys
        }
        return fixed.associateWith { freezeKey(field(scanner,recipe,it)) }+mapOf(PhoneScanModels.OPTION to recipe[PhoneScanModels.OPTION],"desktop_print" to PhoneScanModels.desktopPrint(recipe),"transparency" to PhoneScanModels.transparency(recipe),"observe_mode" to observeMode(recipe),
            "viewer_illuminant" to recipe["viewer_illuminant"],"scene_illuminant_rgb" to freezeKey(recipe["scene_illuminant_rgb"]),
            "scene_illuminant_rgb_image" to freezeKey(recipe["scene_illuminant_rgb_image"]),"film" to freezeKey(recipe["film"]))
    }
    private val filterLightKeys=setOf("transmission_light_ev","transmission_light_temperature_k","scanner_light_color")
    private fun freezeKey(value: Any?): Any? = when(value) {
        is Map<*,*> -> value.entries.associate { it.key to freezeKey(it.value) }
        is List<*> -> value.map(::freezeKey)
        is FloatNd -> listOf(value.shape.toList(),value.values.toList())
        else -> value
    }
    class Captured(private val key: Map<String,Any?>?,private val mode: String,private val width: Int,private val height: Int,
        private val samples: FloatArray,private val baseRaw: FloatArray,private val isPositive: Boolean,private val removeBaseDefault: Boolean,private val imageRows: IntRange,private val imageColumns: IntRange,
        private val apertures: ScanPerforations?, private val grid: Map<String,Any?>,private val spectralRecord: Map<String,Any?>,
        private val deviceRecord: Map<String,Any?>?,private val deviceCurve: Boolean,
        private val transport: Boolean=false,private val device: PhoneScannerCapture?=null): PreparedObservation {
        override val retainedBytes get()=samples.size.toLong()*4+baseRaw.size*4
        override fun matches(recipe: Map<String,Any?>)=key!=null && key==samplingKey(recipe,transport)
        override fun observe(recipe: Map<String,Any?>): ScanObservation {
            require(matches(recipe)) { "Readout sampling parameters changed" }
            return render(recipe,false,true)
        }
        internal fun transportRows(): FloatArray {
            check(transport && device?.sensor!=null)
            return samples
        }
        fun render(recipe: Map<String,Any?>,linearOnly: Boolean,copySamples: Boolean,
                   meter: SensorMeter?=null,scattered: Boolean=false): ScanObservation {
        val raw=if(copySamples) samples.copyOf() else samples
        val scanner=scannerMap(recipe);val pixels=width*height
        val lightTable=mode=="viewer_light_table";val projection=mode=="viewer_projection";val viewer=lightTable || projection
        val slab=device?.slab
        val paper=device?.reflection?.paper==true
        val readout=if(copySamples && (slab!=null || device?.reflection!=null)) PhoneScannerCapture(scanner,recipe,paper) else device
        val sensor=readout?.sensor
        val response=if(readout===device) deviceRecord else sensor?.record(readout.reflection!=null)
        var measurements: Map<String,Any?> = emptyMap()
        val litBase=if(transport) baseRaw.copyOf() else baseRaw
        if(sensor!=null) {
            val reflection=readout.reflection
            val ev=reflection?.ev ?: numberOf(field(scanner,recipe,"transmission_light_ev"),0f)
            val kelvin=reflection?.kelvin ?: numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f)
            val spectral=spectralRecord.isNotEmpty()
            val light=captureLight(recipe,false,spectral,ev,kelvin,paper)
            val blank=baseRaw.copyOf()
            sensor.read(blank,light)
            val remove=booleanOf(field(scanner,recipe,"remove_base_mask"),removeBaseDefault)
            sensor.read(litBase,captureLight(recipe,false,spectral,0f,kelvin,paper))
            val anchor=sensor.anchor(litBase,remove)
            if(anchor!==litBase) anchor.copyInto(litBase)
            if(!scattered && sensor.spill>0f) PhoneStrayLight(width,height,sensor).apply(raw)
            val current=meter ?: SensorMeter()
            sensor.read(raw,light,current)
            measurements=sensor.readings(current,blank,litBase,remove)
            if(slab!=null) measurements=measurements+mapOf("film_optics" to slab.record(spectral),
                "capture_model" to slab.captureModel)
            if(reflection!=null) measurements=measurements+mapOf(
                "capture_model" to reflection.captureModel(slab),
                "scanner_light_exposure" to reflection.record(light,spectral,slab))
            else if(slab!=null) measurements=measurements+("transmission_capture" to slab.captureModel)
        } else if(transport) {
            val ev=numberOf(field(scanner,recipe,"transmission_light_ev"),0f)
            val kelvin=numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f)
            val light=captureLight(recipe,viewer,spectralRecord.isNotEmpty(),ev,kelvin)
            val active=device?.active==true
            for(c in 0..2) { val signal=litBase[c]*light[c];litBase[c]=if(active) signal else signal.coerceIn(1e-6f,1f) }
            device?.apply(litBase)
            for(i in raw.indices) { val signal=raw[i]*light[i%3];raw[i]=if(active) signal else signal.coerceIn(1e-6f,1f) }
            device?.apply(raw)
        }
        if (!viewer) {
            interpretScanner(raw, litBase, pixels, scanner, recipe,isPositive,removeBaseDefault,!linearOnly,imageRows.first*width+imageColumns.first,imageRows.count()*imageColumns.count(),width,imageColumns.count())
        } else if (projection && !isPositive) {
            projectNegative(raw, litBase, pixels)
        }
        val curve = if (viewer) null else parseCurve(field(scanner, recipe, "color_curve_rgb"))
        val tone = if (viewer) null else parseToneCurve(field(scanner, recipe, "tone_curve"))
        if (!linearOnly) {
            val invert = booleanOf(field(scanner,recipe,"invert_transmission"),!isPositive)
            encodeRows(raw,recipe,viewer,invertTransmission=invert)
            val invertedOutput = if (viewer) projection && !isPositive else invert
            if (!invertedOutput) apertures?.show(raw,0,height,openGateLamp(recipe))
        }
        return ScanObservation(
            outputRgb = FloatNd(intArrayOf(height, width, 3), raw),
            metadata = observationMetadata(mode, lightTable, projection, isPositive, removeBaseDefault, scanner, recipe, curve != null, tone != null && tone.any { kotlin.math.abs(it.first - it.second) > 1e-7f }) +
                (if(response!=null) mapOf("scanner_capture_response" to response,"scanner_color_response" to mapOf(
                    "model" to "simple_channel_adjust_v1","curve" to if(curve!=null) "color_curve_rgb" else "omitted_v0",
                    "tone" to if(tone!=null && tone.any { kotlin.math.abs(it.first-it.second)>1e-7f }) "piecewise_output_luma_v1" else "none",
                    "device" to if(deviceCurve) "piecewise_scanner_raw_rgb_v1" else "omitted_v0")) else emptyMap()) + grid + spectralRecord + measurements,
        )
        }
    }

    internal fun encodeRows(raw: FloatArray,recipe: Map<String,Any?>,viewer: Boolean=false,invertTransmission: Boolean?=null) {
        encodeRows(raw,recipe,viewer,true,invertTransmission)
    }
    /** Developer fallback retains the preceding three separate pointwise passes. */
    internal fun encodeRowsReference(raw: FloatArray,recipe: Map<String,Any?>,viewer: Boolean=false,invertTransmission: Boolean?=null) {
        encodeRows(raw,recipe,viewer,false,invertTransmission)
    }
    private fun encodeRows(raw: FloatArray,recipe: Map<String,Any?>,viewer: Boolean,fused: Boolean,invertTransmission: Boolean?) {
        encodeRows(raw,outputEncoding(recipe,viewer,invertTransmission),fused)
    }
    internal fun outputEncoding(recipe: Map<String,Any?>,viewer: Boolean,invertTransmission: Boolean?): ScanOutputPlan.Encoding {
        val scanner=scannerMap(recipe)
        val curve=if(viewer) null else parseCurve(field(scanner,recipe,"color_curve_rgb"))
        val tone=if(viewer) null else parseToneCurve(field(scanner,recipe,"tone_curve"))
        val look=recipe["look"] as? Map<*,*>
        val lampEv=if(calibratedExposure(recipe,viewer)) numberOf(field(scanner,recipe,"transmission_light_ev"),0f) else 0f
        val invert=invertTransmission ?: booleanOf(field(scanner,recipe,"invert_transmission"),true)
        val desktopPrint=!viewer && PhoneScanModels.desktopPrint(recipe)
        val effectiveEv=(if(desktopPrint) 0f else numberOf(look?.get("print_exposure_ev"),0f))+(if(invert) -lampEv else lampEv)
        val printGain=if(viewer) 1f else 2.0.pow(effectiveEv.toDouble()).toFloat()
        val lampColor=if(rangeFirstModel(recipe) && !viewer) {
            val cct=colorTemperatureRgb(numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f))
            val neutral=colorTemperatureRgb(5500f)
            FloatArray(3) { c -> if(invert) neutral[c]/cct[c].coerceAtLeast(.02f) else cct[c]/neutral[c] }
        } else null
        val contrast=if(viewer || desktopPrint) 1f else numberOf(look?.get("print_contrast"),1f).coerceAtLeast(.01f)
        require(contrast.isFinite()) { "look.print_contrast must be finite" }
        return ScanOutputPlan.Encoding(printGain,lampColor?.toList(),contrast,curve?.toList(),tone,if(viewer) null else ColorMixer.parse(field(scanner,recipe,"color_mixer")))
    }
    internal fun encodeRows(raw: FloatArray,encoding: ScanOutputPlan.Encoding,fused: Boolean=true) {
        val pixels=raw.size/3
        val printGain=encoding.printGain;val lampColor=encoding.lampValues;val contrast=encoding.contrast
        val curve=encoding.curveValues;val tone=encoding.tone
        if(fused) {
            PhonePixelWork.ranges(pixels) { first, end ->
                for(i in first*3 until end*3) {
                    val linear=(if(printGain!=1f) raw[i]*printGain else raw[i])*(lampColor?.get(i%3) ?: 1f)
                    // Reduced scan contrast, centred on linear half-white. Curves stay independent.
                    val contrasted=if(contrast!=1f) (linear-.5f)*contrast+.5f else linear
                    var value=encodeSrgb(contrasted.coerceAtLeast(0f))
                    if(curve!=null) value=applyCurve(value,curve[i%3])
                    raw[i]=value.coerceIn(0f,1f)
                }
            }
        } else {
        if(printGain != 1f) for(i in raw.indices) raw[i]*=printGain
        if(lampColor!=null) for(i in raw.indices) raw[i]*=lampColor[i%3]
        if(contrast!=1f) for(i in raw.indices) raw[i]=(raw[i]-.5f)*contrast+.5f
        for (i in raw.indices) raw[i] = encodeSrgb(raw[i].coerceAtLeast(0f))
        for (i in raw.indices) {
            var value = raw[i]
            if (curve != null) value = applyCurve(value, curve[i % 3])
            raw[i] = value.coerceIn(0f, 1f)
        }
        }
        if (tone != null && tone.any { kotlin.math.abs(it.first - it.second) > 1e-7f }) {
            for (pixel in 0 until pixels) {
                val i = pixel * 3
                val brightness = raw[i] * 0.2126f + raw[i + 1] * 0.7152f + raw[i + 2] * 0.0722f
                val target = applyCurve(brightness, tone)
                for (channel in 0 until 3) {
                    raw[i + channel] = (if (brightness <= 1e-8f) target else raw[i + channel] * (target / brightness)).coerceIn(0f, 1f)
                }
            }
        }
        encoding.mixer?.apply(raw)
    }

    private fun interpretScanner(
        raw: FloatArray,
        baseRaw: FloatArray,
        pixels: Int,
        scanner: Map<String, Any?>?,
        recipe: Map<String, Any?>,
        positive: Boolean,
        removeBaseDefault: Boolean,
        normalize: Boolean = true,
        sampleStart: Int=0,samplePixels: Int=pixels,sampleStride: Int=pixels,sampleWidth: Int=pixels,
    ) {
        val removeMask = booleanOf(field(scanner, recipe, "remove_base_mask"), removeBaseDefault)
        val invert = booleanOf(field(scanner, recipe, "invert_transmission"), !positive)
        val mapping=field(scanner,recipe,"print_mapping_mode")
        val sigmoid=mapping=="sigmoid"
        val rangeFirst=rangeFirstNegative(recipe,invert)
        val printlike=mapping=="printlike" || sigmoid
        val requestedSaturation = numberOf(field(scanner, recipe, "scan_saturation"), 1f)
        val legacy=recipe[PhoneScanModels.OPTION]==PhoneScanModels.LEGACY
        val desktopPrint=PhoneScanModels.desktopPrint(recipe)
        val look=recipe["look"] as? Map<*,*>
        val gain=if(desktopPrint) 2.0.pow(numberOf(look?.get("print_exposure_ev"),0f).toDouble()).toFloat() else 1f
        val gamma=if(desktopPrint) numberOf(field(scanner,recipe,"print_gamma"),1f)*numberOf(look?.get("print_contrast"),1f).coerceAtLeast(.01f) else 1f
        val positiveControl=numberOf(field(scanner,recipe,"positive_scan_color_control_strength"),.35f).coerceIn(0f,1f)
        val positiveContrast=1f+(gamma-1f)*positiveControl
        val transparency=desktopPrint && !invert && PhoneScanModels.transparency(recipe)
        val lift=if(transparency) numberOf(field(scanner,recipe,"projection_black_adaptation"),0f).coerceIn(0f,.95f) else 0f
        val softness=if(transparency) numberOf(field(scanner,recipe,"projection_white_softness"),0f).coerceIn(0f,.95f) else 0f
        val saturation=if(desktopPrint && !invert) 1f+(requestedSaturation-1f)*positiveControl else requestedSaturation
        val reference=if(desktopPrint && invert) {
            val density=float3(field(scanner,recipe,"print_reference_density")) ?: floatArrayOf(1.54f,1.54f,1.54f)
            FloatArray(3) { c -> 10.0.pow(-density[c].toDouble()).toFloat() }
        } else null
        PhonePixelWork.ranges(pixels, reference != null || lift > 0f || softness > 0f) { first, end ->
            for (i in first until end) {
                var r = raw[i * 3]
                var g = raw[i * 3 + 1]
                var b = raw[i * 3 + 2]
                if (removeMask) {
                    r = (r / baseRaw[0]).coerceAtLeast(1e-6f)
                    g = (g / baseRaw[1]).coerceAtLeast(1e-6f)
                    b = (b / baseRaw[2]).coerceAtLeast(1e-6f)
                }
                if (reference!=null) {
                    // 10^(D - Dref) equals 10^(-Dref) / balanced transmission.
                    r=printReflectance(r,reference[0],gamma,gain)
                    g=printReflectance(g,reference[1],gamma,gain)
                    b=printReflectance(b,reference[2],gamma,gain)
                } else if(desktopPrint) {
                    r=(r*gain-.5f)*positiveContrast+.5f
                    g=(g*gain-.5f)*positiveContrast+.5f
                    b=(b*gain-.5f)*positiveContrast+.5f
                } else if (invert) {
                    if (removeMask) {
                        r = (1f / r) * PhoneReducedKernel.OBSERVE_GAIN
                        g = (1f / g) * PhoneReducedKernel.OBSERVE_GAIN
                        b = (1f / b) * PhoneReducedKernel.OBSERVE_GAIN
                    } else {
                        r = ((if(legacy) baseRaw[0] else 1f) / r) * PhoneReducedKernel.OBSERVE_GAIN
                        g = ((if(legacy) baseRaw[1] else 1f) / g) * PhoneReducedKernel.OBSERVE_GAIN
                        b = ((if(legacy) baseRaw[2] else 1f) / b) * PhoneReducedKernel.OBSERVE_GAIN
                    }
                    // Phone print-like proxy: clear film maps to zero image signal, not .18 grey.
                    // Legacy recipes without this explicit mapping retain the previous interpretation.
                    if(printlike) { r-=PhoneReducedKernel.OBSERVE_GAIN;g-=PhoneReducedKernel.OBSERVE_GAIN;b-=PhoneReducedKernel.OBSERVE_GAIN }
                }
                r = max(r, 0f)
                g = max(g, 0f)
                b = max(b, 0f)
                // Reciprocal negative readings are unbounded; the declared print
                // shoulder makes low/no normalization usable. Positive transmission stays direct.
                if(sigmoid && invert && !rangeFirst) { r/=1f+r;g/=1f+g;b/=1f+b }
                if(lift > 0f) {
                    val y=.2126f*r+.7152f*g+.0722f*b
                    val scale=if(y>1e-8f) 1f+lift*(1f/kotlin.math.sqrt(y)-1f) else 0f
                    r=(r*scale).coerceIn(0f,1f);g=(g*scale).coerceIn(0f,1f);b=(b*scale).coerceIn(0f,1f)
                }
                if(softness>0f) {
                    val y=.2126f*r+.7152f*g+.0722f*b
                    val knee=1f-softness
                    if(y>knee) {
                        val scale=(knee-softness*kotlin.math.expm1(-(y-knee)/softness))/y
                        r*=scale;g*=scale;b*=scale
                    }
                }
                val luma = 0.2126f * r + 0.7152f * g + 0.0722f * b
                raw[i * 3] = luma + (r - luma) * saturation
                raw[i * 3 + 1] = luma + (g - luma) * saturation
                raw[i * 3 + 2] = luma + (b - luma) * saturation
                if(desktopPrint) {
                    for(c in 0..2) raw[i*3+c]=raw[i*3+c].coerceIn(0f,1f)
                }
            }
        }
        val fixed=if(normalize) ScanNormalization.fixed(recipe) else null
        if (normalize && booleanOf(field(scanner, recipe, "scan_normalize"), true)) {
            if(fixed!=null) fixed.apply(raw,boundedInput=rangeFirst)
            else normalize(
                raw,
                pixels,
                numberOf(field(scanner, recipe, "scan_normalize_strength"), 0.45f).coerceIn(0f, 1f),
                field(scanner, recipe, "scan_normalize_mode")?.toString() ?: "luma",
                numberOf(field(scanner, recipe, "scan_black_percentile"), 0.3f),
                numberOf(field(scanner, recipe, "scan_white_percentile"), 99.7f),sampleStart,samplePixels,rangeFirst,sampleStride,sampleWidth,
            )
        } else if(normalize && rangeFirst) boundNegative(raw)
    }

    internal fun normalize(
        linear: FloatArray,
        pixels: Int,
        strength: Float,
        mode: String,
        blackPercentile: Float,
        whitePercentile: Float,
        sampleStart: Int=0,samplePixels: Int=pixels,
        boundedInput: Boolean=false,sampleStride: Int=pixels,sampleWidth: Int=pixels,
    ) {
        if (strength <= 0f || pixels <= 0) { if(boundedInput) boundNegative(linear);return }
        val measured = ScanNormalization.measure(linear, samplePixels, strength, mode, blackPercentile, whitePercentile,sampleStart,sampleStride,sampleWidth)
        // Only application is partitioned. Every block uses the same whole-frame measurements.
        val blockPixels = 262144
        for (start in 0 until pixels step blockPixels) measured.apply(linear, start, min(blockPixels, pixels - start),boundedInput)
    }

    /** Developer fallback retaining the previous full-sort execution, never a user quality mode. */
    internal fun normalizeReference(
        linear: FloatArray,
        pixels: Int,
        strength: Float,
        mode: String,
        blackPercentile: Float,
        whitePercentile: Float,
    ) {
        if (strength <= 0f || pixels <= 0) {
            return
        }
        if (mode == "rgb") {
            // Private scratch only: never sort the optical master or capture in place.
            val samples = FloatArray(pixels)
            for (channel in 0 until 3) {
                for (i in 0 until pixels) samples[i] = linear[i * 3 + channel]
                samples.sort()
                val lo = sortedPercentile(samples, blackPercentile)
                val hi = sortedPercentile(samples, whitePercentile)
                val span = hi - lo
                if (span <= 1e-6f) continue
                for (i in 0 until pixels) {
                    val src = linear[i * 3 + channel]
                    val stretched = ((src - lo) / span).coerceIn(0f, 1f)
                    linear[i * 3 + channel] = src * (1f - strength) + stretched * strength
                }
            }
            return
        }
        val luma = FloatArray(pixels) { i ->
            0.2126f * linear[i * 3] + 0.7152f * linear[i * 3 + 1] + 0.0722f * linear[i * 3 + 2]
        }
        luma.sort()
        val lo = sortedPercentile(luma, blackPercentile)
        val hi = sortedPercentile(luma, whitePercentile)
        val span = hi - lo
        if (span <= 1e-6f) {
            return
        }
        for (i in 0 until pixels) {
            // Recompute from untouched RGB rather than retaining a second full-frame array.
            val y = 0.2126f * linear[i * 3] + 0.7152f * linear[i * 3 + 1] + 0.0722f * linear[i * 3 + 2]
            val stretched = ((y - lo) / span).coerceIn(0f, 1f)
            val gain = if (y > 1e-6f) {
                (y * (1f - strength) + stretched * strength) / y
            } else {
                0f
            }
            for (channel in 0 until 3) {
                linear[i * 3 + channel] = max(linear[i * 3 + channel] * gain, 0f)
            }
        }
    }

    private fun printReflectance(transmission: Float,reference: Float,gamma: Float,gain: Float): Float {
        val dose=reference/transmission.coerceIn(1e-6f,1f)
        val shaped=if(gamma==1f) dose else dose.pow(gamma)
        return -Math.expm1((-gain*shaped).toDouble()).toFloat()
    }

    private fun calibratedExposure(recipe: Map<String,Any?>,viewer: Boolean)=!viewer &&
        (rangeFirstModel(recipe) || recipe[PhoneScanModels.OPTION]==PhoneScanModels.CALIBRATED)

    private fun rangeFirstModel(recipe: Map<String,Any?>)=!PhoneScanModels.linear(recipe) && !PhoneScanModels.transparency(recipe) &&
        recipe[PhoneScanModels.OPTION] in listOf(null,PhoneScanModels.CURRENT,PhoneScanModels.NEUTRAL)
    internal fun rangeFirstNegative(recipe: Map<String,Any?>,invert: Boolean)=rangeFirstModel(recipe) && invert && field(scannerMap(recipe),recipe,"print_mapping_mode")=="sigmoid"
    internal fun boundNegative(raw: FloatArray) { for(i in raw.indices) raw[i]=ScanNormalization.bounded(raw[i]) }

    internal fun openGateLamp(recipe: Map<String,Any?>): FloatArray {
        val scanner = scannerMap(recipe)
        val device=if(observeMode(recipe)=="scanner") PhoneScannerCapture(scanner,recipe) else null
        val ev = device?.reflection?.ev ?: numberOf(field(scanner,recipe,"transmission_light_ev"),0f)
        val kelvin = device?.reflection?.kelvin ?: numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f)
        val tint = float3(field(scanner,recipe,"scanner_light_color")) ?: floatArrayOf(1f,1f,1f)
        val color = if (field(scanner,recipe,SpectralOptics.OBSERVER_KEY) != null)
            FloatArray(3) { tint[it]*2.0.pow(ev.toDouble()).toFloat() }
        else illuminantRgb(recipe,false,ev,kelvin)
        if (device!=null) {
            device.reflection?.let { reflection ->
                val open=(device.slab?.open ?: reflection.returned(0.0)).toFloat()
                for(c in color.indices) color[c]*=open
            }
            if(device.sensor!=null) device.sensor.read(color,floatArrayOf(1f,1f,1f)) else device.apply(color)
        }
        return FloatArray(3) { encodeSrgb(color[it]) }
    }

    private fun captureLight(recipe: Map<String,Any?>,viewer: Boolean,spectral: Boolean,ev: Float,kelvin: Float,
                             paper: Boolean=false): FloatArray {
        // The calibrated phone scanner measures its base/device/normalization at
        // neutral lamp exposure. The signed user EV is applied once after calibration.
        // Frozen v1/v2 retain illuminated capture and the preceding cancellation behavior.
        val samplingEv=if(calibratedExposure(recipe,viewer)) 0f else ev
        if(!spectral && !PhoneScanModels.free(recipe)) {
            val lamp=illuminantRgb(recipe,viewer,samplingEv,if(!viewer && rangeFirstModel(recipe)) 5500f else kelvin)
            if(paper) {
                val white=colorTemperatureRgb(6500f)
                for(c in 0..2) lamp[c]/=white[c]
            }
            return lamp
        }
        val residual=float3(field(scannerMap(recipe),recipe,"scanner_light_color")) ?: floatArrayOf(1f,1f,1f)
        val brightness=2.0.pow(samplingEv.toDouble()).toFloat()
        return FloatArray(3) { residual[it]*brightness }
    }

    private fun illuminantRgb(
        recipe: Map<String, Any?>,
        viewer: Boolean,
        ev: Float,
        kelvin: Float,
    ): FloatArray {
        val kind = recipe["viewer_illuminant"]?.toString() ?: "synthetic_light_table"
        if (viewer && kind == "scene_camera") {
            val scene = float3(recipe["scene_illuminant_rgb"])
                ?: throw KernelException("scene_camera illuminant requires scene_illuminant_rgb")
            val gain = 2.0.pow(ev.toDouble()).toFloat()
            return FloatArray(3) { max(scene[it] * gain, 1e-6f) }
        }
        if (kind !in DataKernel.PHONE_VIEWER_ILLUMINANT) {
            throw KernelException("unknown viewer_illuminant: $kind")
        }
        val cct = colorTemperatureRgb(kelvin)
        val gain = 2.0.pow(ev.toDouble()).toFloat()
        val tint = float3(field(scannerMap(recipe),recipe,"scanner_light_color")) ?: floatArrayOf(1f,1f,1f)
        return FloatArray(3) { max(cct[it] * gain * tint[it], 1e-6f) }
    }

    private fun observeMode(recipe: Map<String, Any?>): String {
        val mode = recipe["observe_mode"]?.toString() ?: "scanner"
        if (mode !in DataKernel.PHONE_OBSERVE_MODES) {
            throw KernelException("unknown observe_mode: $mode")
        }
        return mode
    }

    private fun present(optical: OpticalMaster, scanner: Map<String, Any?>?, recipe: Map<String, Any?>): OpticalGrid.Sized {
        val raw = field(scanner, recipe, "scan_grid_long_edge") ?: return OpticalGrid.Sized(optical, null)
        val shape = optical.opticalDensityRgb.shape
        val grid=PhoneObservationGrid.resolve(shape[1],shape[0],raw)
        return OpticalGrid.resize(optical,grid.width,grid.height,PhoneScanModels.relief(recipe))
    }

    private fun positive(optical: OpticalMaster): Boolean {
        val text = optical.metadata["image_polarity"]?.toString()?.trim()?.lowercase().orEmpty()
        return "positive" in text || text == "slide"
    }

    /** Local base correction, print-like black and sigmoid shoulder. No per-strip range estimates. */
    internal fun printPeel(raw: FloatArray,base: FloatArray,gain: Float,check: ()->Unit) {
        for(i in base.indices) {
            if(i and 4095==0) check()
            val clear=base[i]
            require(clear.isFinite() && clear>0f)
            for(c in 0..2) {
                val j=i*3+c
                val signal=((clear/raw[j].coerceAtLeast(1e-6f))-1f).coerceAtLeast(0f)*PhoneReducedKernel.OBSERVE_GAIN*gain
                raw[j]=signal/(1f+signal)
            }
        }
    }

    private fun projectNegative(raw: FloatArray, baseRaw: FloatArray, pixels: Int) {
        for (i in 0 until pixels) {
            raw[i * 3] = ((baseRaw[0] / raw[i * 3]) * PhoneReducedKernel.OBSERVE_GAIN).coerceAtLeast(0f)
            raw[i * 3 + 1] = ((baseRaw[1] / raw[i * 3 + 1]) * PhoneReducedKernel.OBSERVE_GAIN).coerceAtLeast(0f)
            raw[i * 3 + 2] = ((baseRaw[2] / raw[i * 3 + 2]) * PhoneReducedKernel.OBSERVE_GAIN).coerceAtLeast(0f)
        }
    }

    private fun gridRecord(source: OpticalMaster, presented: OpticalMaster, sampler: String?): Map<String, Any?> {
        if (sampler == null) return emptyMap()
        val before = source.opticalDensityRgb.shape
        val after = presented.opticalDensityRgb.shape
        return mapOf("observation_grid" to mapOf(
            "model" to "scan_grid_v1", "sampler" to sampler,
            "source_width" to before[1], "source_height" to before[0],
            "width" to after[1], "height" to after[0]))
    }

    private fun observationMetadata(
        mode: String,
        lightTable: Boolean,
        projection: Boolean,
        positive: Boolean,
        removeBaseDefault: Boolean,
        scanner: Map<String, Any?>?,
        recipe: Map<String, Any?>,
        curveApplied: Boolean,
        toneApplied: Boolean,
    ): Map<String, Any?> {
        val viewer = lightTable || projection
        val payload = linkedMapOf<String, Any?>(
            "observation_mode" to mode,
            "observation_model" to when {
                projection -> DataKernel.PHONE_PROJECTION_MODEL_ID
                lightTable -> DataKernel.PHONE_VIEWER_MODEL_ID
                else -> DataKernel.PHONE_SCANNER_MODEL_ID
            },
            "transmission_capture" to DataKernel.PHONE_TRANSMISSION_CAPTURE_ID,
            "negative_interpretation" to when {
                !viewer && PhoneScanModels.transparency(recipe) -> PhoneScanModels.TRANSPARENCY
                !viewer && PhoneScanModels.desktopPrint(recipe) -> PhoneScanModels.NEUTRAL
                !viewer && field(scanner,recipe,"print_mapping_mode")=="sigmoid" -> "phone_bounded_negative_print_v1"
                !viewer && field(scanner,recipe,"print_mapping_mode")=="printlike" -> "phone_negative_print_v1"
                else -> "legacy_reciprocal_v0"
            },
            "remove_base_mask" to when {
                projection -> !positive
                viewer -> false
                else -> booleanOf(field(scanner, recipe, "remove_base_mask"), removeBaseDefault)
            },
            "invert_transmission" to when {
                projection -> !positive
                viewer -> false
                else -> booleanOf(field(scanner, recipe, "invert_transmission"), !positive)
            },
            "scanner_color_response" to mapOf(
                "model" to "simple_channel_adjust_v1",
                "curve" to if (curveApplied) "color_curve_rgb" else "omitted_v0",
                "tone" to if (toneApplied) "piecewise_output_luma_v1" else "none",
                "device" to "omitted_v0",
            ),
            "viewer_illuminant" to if (viewer) {
                recipe["viewer_illuminant"]?.toString() ?: "synthetic_light_table"
            } else {
                "synthetic_light_table"
            },
        )
        if(PhoneScanModels.reflected(recipe)) {
            payload.remove("transmission_capture")
        } else if(!viewer) {
            val ev=numberOf(field(scanner,recipe,"transmission_light_ev"),0f)
            val invert=booleanOf(field(scanner,recipe,"invert_transmission"),!positive)
            val calibrated=calibratedExposure(recipe,false)
            payload["scanner_light_exposure"]=if(PhoneScanModels.linear(recipe)) mapOf(
                "model" to "nominal_base_capture_ev_v2","parameter" to "scanner.transmission_light_ev",
                "stage" to "transmission_capture","lamp_ev" to ev,"effective_ev" to ev,"calibration_ev" to 0f,
                "temperature_k" to if(field(scanner,recipe,SpectralOptics.OBSERVER_KEY)==null)
                    numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f) else null
            ) else mapOf(
                "model" to if(calibrated) "neutral_calibration_then_signed_ev_v1" else "illuminated_capture_ev_v1",
                "parameter" to "scanner.transmission_light_ev",
                "stage" to if(calibrated) "post_normalization" else "transmission_capture",
                "lamp_ev" to ev,"effective_ev" to if(calibrated && invert) -ev else ev,
                "calibration_ev" to if(calibrated) 0f else ev)
        }
        if(!viewer) payload["interpretation_defaults"]=mapOf("model" to (recipe[PhoneScanModels.OPTION] ?: when {
            PhoneScanModels.relief(recipe) -> PhoneScanModels.RELIEF
            PhoneScanModels.free(recipe) -> PhoneScanModels.FREE
            PhoneScanModels.slab(recipe) -> PhoneScanModels.SLAB
            PhoneScanModels.reflected(recipe) -> PhoneScanModels.REFLECTION
            PhoneScanModels.linear(recipe) -> PhoneScanModels.LINEAR
            PhoneScanModels.transparency(recipe) -> PhoneScanModels.TRANSPARENCY
            PhoneScanModels.desktopPrint(recipe) -> PhoneScanModels.NEUTRAL
            else -> PhoneScanModels.CURRENT }),
            "remove_base_mask" to removeBaseDefault,"invert_transmission" to !positive,"basis" to "final_medium_polarity_and_base_v1")
        if(!viewer && rangeFirstModel(recipe)) payload["scanner_lamp_color"]=mapOf("model" to "relative_cct_rgb_calibration_v1",
            "temperature_k" to numberOf(field(scanner,recipe,"transmission_light_temperature_k"),5500f),
            "reference_k" to 5500,"stage" to "post_normalization","inverted" to booleanOf(field(scanner,recipe,"invert_transmission"),!positive),
            "spectral_illuminant" to "observer_profile_unchanged")
        if (viewer && recipe["viewer_illuminant"]?.toString() == "scene_camera") {
            payload["viewer_illuminant_reduction"] = recipe["viewer_illuminant_reduction"]
                ?: if (recipe[DataKernel.PHONE_SCENE_ILLUMINANT_IMAGE_KEY] != null) {
                    DataKernel.PHONE_VIEWER_ILLUMINANT_REDUCTION[1]
                } else {
                    DataKernel.PHONE_VIEWER_ILLUMINANT_REDUCTION[0]
                }
        }
        return payload
    }

    private fun sceneImage(recipe: Map<String, Any?>): FloatNd? {
        val raw = recipe[DataKernel.PHONE_SCENE_ILLUMINANT_IMAGE_KEY] ?: return null
        return raw as? FloatNd
            ?: throw KernelException("scene_illuminant_rgb_image must be HxWx3.")
    }

    private fun parseToneCurve(raw: Any?): List<Pair<Float, Float>>? {
        if (raw == null) return null
        val points = raw as? List<*> ?: error("scanner.tone_curve must contain points")
        require(points.size >= 2) { "scanner.tone_curve needs at least two points" }
        val parsed = points.map { item ->
            val pair = item as? List<*> ?: error("scanner.tone_curve points must be pairs")
            require(pair.size == 2)
            val x = (pair[0] as? Number)?.toFloat() ?: error("Invalid tone x")
            val y = (pair[1] as? Number)?.toFloat() ?: error("Invalid tone y")
            require(x.isFinite() && y.isFinite() && x in 0f..1f)
            x to y
        }
        require(parsed.zipWithNext().all { (a, b) -> a.first < b.first }) { "Tone x must increase" }
        return parsed
    }

    private fun parseCurve(raw: Any?): Array<List<Pair<Float, Float>>>? {
        if(raw == null) return null
        val channels=raw as? List<*> ?: error("RGB curve must have three channels")
        require(channels.size == 3) { "RGB curve must have three channels" }
        return Array(3) { channel -> com.filmfoundry.interchange.PiecewiseCurve.parse(channels[channel],sort=true).points.map { it.x.toFloat() to it.y.toFloat() } }
    }

    private fun applyCurve(value: Float, points: List<Pair<Float, Float>>): Float {
        if (value <= points.first().first) {
            return points.first().second
        }
        if (value >= points.last().first) {
            return points.last().second
        }
        for (index in 0 until points.size - 1) {
            val left = points[index]
            val right = points[index + 1]
            if (value <= right.first) {
                val span = right.first - left.first
                val t = if (span <= 1e-6f) 0f else (value - left.first) / span
                return left.second + t * (right.second - left.second)
            }
        }
        return value
    }

    private fun sortedPercentile(sorted: FloatArray, percentile: Float): Float {
        if (sorted.isEmpty()) {
            return 0f
        }
        val t = (percentile.coerceIn(0f, 100f) / 100f) * (sorted.lastIndex)
        val lo = t.toInt().coerceIn(0, sorted.lastIndex)
        val hi = min(lo + 1, sorted.lastIndex)
        val frac = t - lo
        return sorted[lo] * (1f - frac) + sorted[hi] * frac
    }

    private fun transmittanceOf(density: Float,linear: Boolean=false): Float {
        val transmission=10.0.pow((-max(density, 0f)).toDouble()).toFloat()
        return if(linear) transmission else transmission.coerceAtLeast(1e-6f)
    }

    internal fun encodeDisplaySample(linear: Float)=encodeSrgb(linear.coerceAtLeast(0f)).coerceIn(0f,1f)
    private fun encodeSrgb(linear: Float): Float {
        val u = linear.coerceIn(0f, 1f)
        return if (u <= 0.0031308f) {
            12.92f * u
        } else {
            (1.055 * u.toDouble().pow(1.0 / 2.4) - 0.055).toFloat()
        }
    }

    private fun scannerMap(recipe: Map<String, Any?>): Map<String, Any?>? {
        val raw = recipe["scanner"] as? Map<*, *>
        val defaults=PhoneScanModels.lightDefaults(recipe)
        if(raw==null) return defaults.ifEmpty { null }
        return raw.entries.associateTo(LinkedHashMap()) { it.key.toString() to it.value }.apply { putAll(defaults) }
    }

    private fun field(scanner: Map<String, Any?>?, recipe: Map<String, Any?>, key: String): Any? {
        return scanner?.get(key) ?: recipe[key]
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

    private fun float3(value: Any?): FloatArray? {
        val list = value as? List<*> ?: return null
        if (list.size != 3) {
            return null
        }
        return FloatArray(3) { index ->
            val item = list[index]
            if (item is Number) max(item.toFloat(), 0f) else return null
        }
    }
}

