package com.filmfoundry.interchange

import java.util.Locale
import kotlin.math.abs

/** Only the measurements of this frame may reach its factory plate. Units match
 * contracts.edge_composition.frame_data. No requests, simulated ISO or GPS. */
object FrameExposure {
    val fields=listOf("aperture","shutter","focal_length","iso","film_size")

    fun read(record: Map<*,*>?): Map<String,Double> {
        record ?: return emptyMap()
        val stored=(record["stored_exposures"] ?: record["sources"]) as? List<*>
        if(stored!=null && stored.size!=1 || (record["frame_count"] as? Number)?.toInt()?.let { it>1 }==true)
            return emptyMap()
        val source=(stored?.singleOrNull() as? Map<*,*>)?.get("capture") as? Map<*,*> ?: record
        val result=source["native_capture_result"] as? Map<*,*>
        fun positive(vararg values: Any?)=values.firstNotNullOfOrNull {
            (it as? Number)?.toDouble()?.takeIf { v -> v.isFinite() && v>0 }
        }
        return buildMap {
            positive(source["exif_aperture"],result?.get("aperture"))?.let { put("aperture",it) }
            positive(source["exposure_time_ns"],result?.get("exposure_time_ns"),record["exposure_time_ns"])?.let { put("shutter",it/1e9) }
            positive(source["exif_focal_length_mm"],result?.get("focal_length_mm"))?.let { put("focal_length",it) }
            positive(source["iso"],result?.get("iso"),record["iso"])?.let { put("iso",it) }
        }.filterValues { it in 1e-10..1e9 }
    }

    /** Retain measured scalars only, independent of the original file and roll. */
    fun compact(record: Map<*,*>): Map<String,Any?> = buildMap {
        for(key in DataKernel.CAPTURE_RECORD_FIELDS+listOf("applied_exif_orientation","exif_equivalent_focal_length_mm")) {
            val value=record[key]
            if(value is Number || value is Boolean || value is String) put(key,value)
        }
        val data=read(record)
        data["aperture"]?.let { put("exif_aperture",it) }
        data["focal_length"]?.let { put("exif_focal_length_mm",it) }
        data["iso"]?.let { put("iso",it.toInt()) }
        data["shutter"]?.let { put("exposure_time_ns",Math.round(it*1e9)) }
    }

    fun dimensions(value: Any?): List<Double>? {
        if(value==null) return null
        require(value is List<*> && value.size==2)
        return value.map { require(it is Number && it.toDouble() in .001..10000.0); it.toDouble() }
    }

    private fun number(v: Double): String {
        val parts=String.format(Locale.ROOT,"%.6G",v).split('E')
        val digits=if('.' in parts[0]) parts[0].trimEnd('0').trimEnd('.') else parts[0]
        return digits+if(parts.size==2) "E"+parts[1] else ""
    }

    fun labels(data: Map<*,*>?,size: Any?=null): Map<String,String> = buildMap {
        fun value(key: String)=(data?.get(key) as? Number)?.toDouble()?.takeIf { it in 1e-10..1e9 }
        value("aperture")?.let { put("aperture","F/"+number(it)) }
        value("shutter")?.let {
            val reciprocal=1.0/it
            val whole=Math.rint(reciprocal)
            put("shutter",if(it<1 && abs(reciprocal-whole)<.0001) "1/"+whole.toLong()+"S" else number(it)+"S")
        }
        value("focal_length")?.let { put("focal_length",number(it)+"MM") }
        value("iso")?.let { put("iso","ISO "+number(it)) }
        dimensions(size)?.let { put("film_size",number(it[0])+"X"+number(it[1])+"MM") }
    }

    fun summary(record: Map<*,*>?): String {
        val label=when(record?.get("kind")) {
            "sensor_raw_dng" -> "RAW · DNG"
            "ultra_hdr_gainmap" -> "Ultra HDR"
            "display_referred_srgb" -> "JPEG"
            else -> null
        }
        return (listOfNotNull(label)+labels(read(record)).values).joinToString("  ·  ")
    }
}
