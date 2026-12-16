package com.filmfoundry.app.session

import com.filmfoundry.platform.NativeCaptureSettings
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class CaptureAutomationPolicyTest {
    @Test fun changingSpeedInPriorityDoesNotTurnItIntoManualIso() {
        val s=NativeCaptureSettings(whiteBalance=5).priority(8_000_000L)
        assertEquals(s.priority(4_000_000L),CaptureAutomationPolicy.shutter(s,limits,4_000_000L,400))
        assertEquals(s.automatic(),CaptureAutomationPolicy.simple(s))
    }
    @Test fun leavingProRestoresAutomaticExposureAndFocusButKeepsWhiteBalanceAndFormat() {
        val manual=NativeCaptureSettings(iso=400,exposureNs=5_000_000L,focusDiopters=4f,whiteBalance=5,format="raw")
        val simple=NativeCaptureSettings(whiteBalance=5,format="raw")
        assertEquals(simple,CaptureAutomationPolicy.simple(manual))
        assertEquals(simple,CaptureAutomationPolicy.simple(simple.copy(lockAe=true)))
    }
    private val limits=com.filmfoundry.platform.NativeControlLimits(50..800,1000L..500_000_000L,10f,listOf(1,5))
    @Test fun shutterUsesMeteredIsoThenKeepsExplicitSensitivityAndIndependentControls() {
        val source=NativeCaptureSettings(flash="auto",lockAe=true,focusDiopters=2f,whiteBalance=5,format="raw")
        val first=CaptureAutomationPolicy.shutter(source,limits,10_000_000L,320)
        assertEquals(source.copy(flash="off",lockAe=false,iso=320,exposureNs=10_000_000L),first)
        val second=CaptureAutomationPolicy.shutter(first,limits,5_000_000L,100)
        assertEquals(first.copy(exposureNs=5_000_000L),second)
        assertEquals(source.copy(flash="off",lockAe=false),CaptureAutomationPolicy.shutter(second,limits,null,null))
    }

    @Test fun manualExposureValidatesThePairAndDoesNotResetWbOrFocus() {
        val source=NativeCaptureSettings(lockAwb=true,focusDiopters=0f)
        assertEquals(source.copy(iso=400,exposureNs=5_000_000L),CaptureAutomationPolicy.exposure(source,limits,400,5_000_000L))
        assertThrows(IllegalArgumentException::class.java) { CaptureAutomationPolicy.exposure(source,limits,900,5_000_000L) }
        assertThrows(IllegalArgumentException::class.java) { CaptureAutomationPolicy.exposure(source,limits,400,null) }
        assertThrows(IllegalArgumentException::class.java) { CaptureAutomationPolicy.exposure(source,limits,400,1L) }
    }
}
