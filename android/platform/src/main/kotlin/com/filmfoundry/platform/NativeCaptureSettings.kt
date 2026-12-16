package com.filmfoundry.platform

/** Explicit native requests. Null ISO/shutter/focus leaves the corresponding native automation on. */
data class NativeCaptureSettings(val flash: String="off",val torch: Boolean=false,val lockAe: Boolean=false,
    val lockAwb: Boolean=false,val whiteBalance: Int=1,val iso: Int?=null,val exposureNs: Long?=null,
    val focusDiopters: Float?=null,val format: String="jpeg",val colorTemperatureK: Int?=null,
    val priorityNs: Long?=null) {
    init {
        require(flash in listOf("off","auto","on") && format in listOf("jpeg","ultra_hdr","raw"))
        require((iso==null)==(exposureNs==null))
        require(priorityNs==null || priorityNs>0 && iso==null && flash=="off")
        require(iso==null || iso>0);require(exposureNs==null || exposureNs>0)
        require(focusDiopters==null || focusDiopters.isFinite() && focusDiopters>=0f)
        require(colorTemperatureK==null || colorTemperatureK in 2_000..10_000)
        require(!(iso!=null && (lockAe || flash!="off"))) { "Manual exposure cannot use AE lock or automatic flash" }
        require(!(torch && flash!="off")) { "Choose torch or photo flash" }
        require(colorTemperatureK==null || !lockAwb) { "Color temperature replaces AWB lock" }
    }
    fun metadata(): Map<String,Any?> = mapOf("model" to "phone_native_capture_requests_v1","flash" to flash,"torch" to torch,
        "ae_lock" to lockAe,"awb_lock" to lockAwb,"awb_mode" to if(colorTemperatureK==null) whiteBalance else 0,"color_temperature_k" to colorTemperatureK,"iso" to iso,
        "exposure_time_ns" to shutterNs,"focus_diopters" to focusDiopters,"format" to format,
        "exposure_mode" to when { priorityNs!=null -> "S";iso!=null -> "M";else -> "auto" })
    val shutterNs get()=priorityNs ?: exposureNs
    fun automatic()=copy(iso=null,exposureNs=null,priorityNs=null)
    fun priority(ns: Long)=copy(iso=null,exposureNs=null,priorityNs=ns,flash="off",lockAe=false)

    /** Hold the metered exposure product at fixed aperture. AE already includes EV compensation. */
    fun forMeteredShot(meterIso: Int,meterNs: Long,range: IntRange): NativeCaptureSettings {
        val ns=requireNotNull(priorityNs)
        require(meterIso>0 && meterNs>0 && !range.isEmpty())
        val chosen=Math.round(meterIso.toDouble()*meterNs/ns).coerceIn(range.first.toLong(),range.last.toLong()).toInt()
        return copy(priorityNs=null,iso=chosen,exposureNs=ns,lockAe=false)
    }
    fun illuminationChoices(available: Boolean): List<String> = if(!available) listOf("off")
        else listOf("off")+(if(shutterNs==null) listOf("auto","on") else emptyList())+"torch"
    fun withIllumination(mode: String): NativeCaptureSettings {
        require(mode in listOf("off","auto","on","torch"))
        return copy(flash=if(mode=="torch") "off" else mode,torch=mode=="torch")
    }
}
