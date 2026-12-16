package com.filmfoundry.app.session

import com.filmfoundry.platform.NativeCaptureSettings
import com.filmfoundry.platform.NativeControlLimits

/** Manual sensor exposure always sends a pair. Other native controls are independent. */
object CaptureAutomationPolicy {
    fun simple(base: NativeCaptureSettings)=base.automatic().copy(focusDiopters=null,lockAe=false)

    fun exposure(base: NativeCaptureSettings,limits: NativeControlLimits,iso: Int?,ns: Long?): NativeCaptureSettings {
        if(iso==null && ns==null) return base.automatic()
        require(limits.supportsExposure(iso,ns))
        return base.copy(iso=iso,exposureNs=ns,priorityNs=null,flash="off",lockAe=false)
    }
    fun shutter(base: NativeCaptureSettings,limits: NativeControlLimits,ns: Long?,metered: Int?): NativeCaptureSettings {
        if(ns==null) return exposure(base,limits,null,null)
        if(base.priorityNs!=null) {
            require(limits.exposureNs?.contains(ns)==true)
            return base.priority(ns)
        }
        val range=requireNotNull(limits.iso)
        return exposure(base,limits,base.iso ?: (metered ?: 100).coerceIn(range),ns)
    }
}
