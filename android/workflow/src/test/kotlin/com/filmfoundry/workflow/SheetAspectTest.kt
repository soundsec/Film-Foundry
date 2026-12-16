package com.filmfoundry.workflow

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class SheetAspectTest {
    @Test fun portraitAndLandscapeUseTheSameCenteredWindow() {
        assertEquals(SheetAspect.Window(0,160,720,960),SheetAspect.FOUR_THREE.crop(720,1280))
        assertEquals(SheetAspect.Window(160,0,960,720),SheetAspect.FOUR_THREE.crop(1280,720))
        assertEquals(SheetAspect.Window(0,375,4000,2250),SheetAspect.WIDE.crop(4000,3000))
        assertEquals(SheetAspect.Window(0,0,720,1280),SheetAspect.stored(null).crop(720,1280))
        for(aspect in SheetAspect.entries) {
            val a=aspect.crop(4033,3025)
            val b=SheetAspect.stored(aspect.id).crop(3025,4033)
            assertEquals(SheetAspect.Window(a.top,a.left,a.height,a.width),b)
            assertTrue(a.left>=0 && a.top>=0 && a.width+2*a.left in 4032..4033 && a.height+2*a.top in 3024..3025)
        }
    }
}
