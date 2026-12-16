package com.filmfoundry.workflow

import com.filmfoundry.kernel.PhoneReducedKernel
import com.filmfoundry.interchange.PhoneScanModels

/** Private output provenance; portable recipe fields remain unchanged. */
object ObservationImplementation {
    /** Query the scan kernel for the unedited front lamp without preparing image buffers. */
    fun reliefLampEv(recipe: Map<String,Any?>) = PhoneReducedKernel.reliefLampEv(recipe)

    const val LEGACY="phone_scan_observation_v0"
    const val DEVICE_RESPONSE="phone_scan_device_response_v1"
    const val RESULT_DEFAULTS="phone_scan_result_defaults_v2"
    const val RESULT_DEVICE="phone_scan_result_device_v3"
    const val CALIBRATED="phone_scan_calibrated_light_v4"
    const val CALIBRATED_DEVICE="phone_scan_calibrated_device_v5"
    const val RANGE_FIRST="phone_scan_range_first_v6"
    const val RANGE_FIRST_DEVICE="phone_scan_range_first_device_v7"
    const val DESKTOP_PRINT="phone_scan_desktop_print_v8"
    const val DESKTOP_PRINT_DEVICE="phone_scan_desktop_print_device_v9"
    const val TRANSPARENCY="phone_scan_transparency_v10"
    const val TRANSPARENCY_DEVICE="phone_scan_transparency_device_v11"
    const val LINEAR="phone_scan_linear_v12"
    const val LINEAR_DEVICE="phone_scan_linear_device_v13"
    const val REFLECTION="phone_scan_white_backed_v14"
    const val REFLECTION_DEVICE="phone_scan_white_backed_device_v15"
    const val SLAB="phone_scan_dielectric_slab_v16"
    const val SLAB_DEVICE="phone_scan_dielectric_slab_device_v17"
    const val FREE="phone_scan_free_reflection_v18"
    const val FREE_DEVICE="phone_scan_free_reflection_device_v19"
    const val RELIEF="phone_scan_slab_relief_v20"
    const val RELIEF_DEVICE="phone_scan_slab_relief_device_v21"
    fun forRecipe(recipe: Map<String,Any?>): String {
        PhoneScanModels.validate(recipe)
        val device=PhoneReducedKernel().usesScannerDeviceResponse(recipe)
        if(PhoneScanModels.relief(recipe)) return if(device) RELIEF_DEVICE else RELIEF
        if(PhoneScanModels.free(recipe)) return if(device) FREE_DEVICE else FREE
        if(PhoneScanModels.slab(recipe)) return if(device) SLAB_DEVICE else SLAB
        if(PhoneScanModels.reflected(recipe)) return if(device) REFLECTION_DEVICE else REFLECTION
        if(PhoneScanModels.linear(recipe)) return if(device) LINEAR_DEVICE else LINEAR
        if(PhoneScanModels.transparency(recipe)) return if(device) TRANSPARENCY_DEVICE else TRANSPARENCY
        if(PhoneScanModels.desktopPrint(recipe)) return if(device) DESKTOP_PRINT_DEVICE else DESKTOP_PRINT
        return when(recipe[PhoneScanModels.OPTION]) {
            PhoneScanModels.LEGACY -> if(device) DEVICE_RESPONSE else LEGACY
            PhoneScanModels.RESULT_BASE -> if(device) RESULT_DEVICE else RESULT_DEFAULTS
            PhoneScanModels.CALIBRATED -> if(device) CALIBRATED_DEVICE else CALIBRATED
            else -> if(device) RANGE_FIRST_DEVICE else RANGE_FIRST
        }
    }
    fun frozenRuntime(recipe: Map<String,Any?>,model: String): Map<String,Any?> {
        val implementation=when(model) {
            RELIEF,RELIEF_DEVICE -> PhoneScanModels.RELIEF
            FREE,FREE_DEVICE -> PhoneScanModels.FREE
            SLAB,SLAB_DEVICE -> PhoneScanModels.SLAB
            REFLECTION,REFLECTION_DEVICE -> PhoneScanModels.REFLECTION
            LINEAR,LINEAR_DEVICE -> PhoneScanModels.LINEAR
            LEGACY,DEVICE_RESPONSE -> PhoneScanModels.LEGACY
            RESULT_DEFAULTS,RESULT_DEVICE -> PhoneScanModels.RESULT_BASE
            CALIBRATED,CALIBRATED_DEVICE -> PhoneScanModels.CALIBRATED
            RANGE_FIRST,RANGE_FIRST_DEVICE -> PhoneScanModels.CURRENT
            TRANSPARENCY,TRANSPARENCY_DEVICE -> PhoneScanModels.TRANSPARENCY
            DESKTOP_PRINT,DESKTOP_PRINT_DEVICE -> PhoneScanModels.NEUTRAL
            else -> throw IllegalArgumentException("Frozen scanner implementation unavailable")
        }
        return (recipe+(PhoneScanModels.OPTION to implementation)).also {
            require(forRecipe(it)==model) { "Frozen scanner response differs" }
        }
    }
    fun matches(recorded: String?,expected: String)=recorded==expected || recorded==null && expected==LEGACY
}
