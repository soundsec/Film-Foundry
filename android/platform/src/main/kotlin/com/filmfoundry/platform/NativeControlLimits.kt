package com.filmfoundry.platform

import android.hardware.camera2.CameraCharacteristics as C
import android.hardware.camera2.CaptureRequest as R
import android.os.Build

/** One advertised capability set for the editor, lens changes and Camera2 validation. */
data class NativeControlLimits(
    val iso: IntRange?=null, val exposureNs: LongRange?=null,
    val focusMax: Float?=null, val whiteBalances: List<Int> = listOf(1),
    val kelvin: IntRange?=null, val lockAwb: Boolean=false, val lockAe: Boolean=false,
    val flash: Boolean=false, val aeRegion: Boolean=false, val afRegion: Boolean=false,
    val nativeShutterPriority: Boolean=false
) {
    val manualExposure get()=iso!=null && exposureNs!=null
    val adjustableWb get()=whiteBalances.size>1 || lockAwb || kelvin!=null
    fun supportsExposure(sensitivity: Int?,ns: Long?)=
        sensitivity!=null && ns!=null && iso?.contains(sensitivity)==true && exposureNs?.contains(ns)==true

    fun forLens(value: NativeCaptureSettings): NativeCaptureSettings {
        val manual=supportsExposure(value.iso,value.exposureNs)
        val temperature=value.colorTemperatureK?.takeIf { kelvin?.contains(it)==true }
        val wb=value.whiteBalance.takeIf { it in whiteBalances && temperature==null } ?: 1
        return value.copy(iso=if(manual) value.iso else null,exposureNs=if(manual) value.exposureNs else null,
            priorityNs=value.priorityNs?.takeIf { manualExposure && exposureNs?.contains(it)==true },
            flash=if(flash) value.flash else "off",torch=flash && value.torch,
            lockAe=lockAe && value.lockAe && !manual,
            whiteBalance=wb,colorTemperatureK=temperature,lockAwb=lockAwb && value.lockAwb && wb==1 && temperature==null,
            focusDiopters=value.focusDiopters?.takeIf { focusMax!=null && it<=focusMax })
    }

    companion object {
        fun from(c: C): NativeControlLimits {
            val keys=c.availableCaptureRequestKeys.orEmpty()
            val modes=c.get(C.CONTROL_AWB_AVAILABLE_MODES).orEmptyModes()
            val manual=c.get(C.REQUEST_AVAILABLE_CAPABILITIES).orEmptyModes().contains(C.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR)
                && c.get(C.CONTROL_AE_AVAILABLE_MODES).orEmptyModes().contains(R.CONTROL_AE_MODE_OFF)
                && R.CONTROL_AE_MODE in keys && R.SENSOR_SENSITIVITY in keys && R.SENSOR_EXPOSURE_TIME in keys
            val focus=c.get(C.LENS_INFO_MINIMUM_FOCUS_DISTANCE)?.takeIf { it>0f && it.isFinite() &&
                R.CONTROL_AF_MODE in keys && R.LENS_FOCUS_DISTANCE in keys &&
                c.get(C.CONTROL_AF_AVAILABLE_MODES).orEmptyModes().contains(R.CONTROL_AF_MODE_OFF) }
            val wb=if(R.CONTROL_AWB_MODE in keys) modes.filter { it in 2..8 }.distinct() else emptyList()
            val temperature=if(Build.VERSION.SDK_INT>=36 && R.CONTROL_AWB_MODE_OFF in modes &&
                R.CONTROL_AWB_MODE in keys && R.COLOR_CORRECTION_MODE in keys && R.COLOR_CORRECTION_COLOR_TEMPERATURE in keys &&
                R.COLOR_CORRECTION_MODE_CCT in c.get(C.COLOR_CORRECTION_AVAILABLE_MODES).orEmptyModes())
                c.get(C.COLOR_CORRECTION_COLOR_TEMPERATURE_RANGE)?.let { maxOf(2000,it.lower)..minOf(10000,it.upper) }?.takeUnless { it.isEmpty() }
            else null
            return NativeControlLimits(
                if(manual) c.get(C.SENSOR_INFO_SENSITIVITY_RANGE)?.let { it.lower..it.upper } else null,
                if(manual) c.get(C.SENSOR_INFO_EXPOSURE_TIME_RANGE)?.let { it.lower..it.upper } else null,
                focus,listOf(1)+wb,temperature,
                c.get(C.CONTROL_AWB_LOCK_AVAILABLE)==true && R.CONTROL_AWB_LOCK in keys,
                c.get(C.CONTROL_AE_LOCK_AVAILABLE)==true && R.CONTROL_AE_LOCK in keys,
                c.get(C.FLASH_INFO_AVAILABLE)==true,
                (c.get(C.CONTROL_MAX_REGIONS_AE) ?: 0)>0 && R.CONTROL_AE_REGIONS in keys,
                (c.get(C.CONTROL_MAX_REGIONS_AF) ?: 0)>0 && R.CONTROL_AF_REGIONS in keys,
                Build.VERSION.SDK_INT>=36 && R.CONTROL_AE_PRIORITY_MODE in keys &&
                    R.CONTROL_AE_PRIORITY_MODE_SENSOR_EXPOSURE_TIME_PRIORITY in c.get(C.CONTROL_AE_AVAILABLE_PRIORITY_MODES).orEmptyModes())
        }
        private fun IntArray?.orEmptyModes()=this ?: intArrayOf()
    }
}
