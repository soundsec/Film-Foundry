package com.filmfoundry.workflow

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class SheetPackTest {
    @Test fun stockAndConsumption() {
        val stocks=ExperimentalMaterialShot.choices
        assertEquals(3,stocks.filter { it.canChangeWhileShooting }.map { it.family }.distinct().size)
        val packed=stocks.filter { it.usesPack }.distinctBy { it.family }
        assertEquals(setOf(8,10),packed.map { it.defaultPackSize }.toSet())
        for(stock in packed) {
            val box=SheetPack(stock.id,stock.defaultPackSize)
            assertThrows(IllegalArgumentException::class.java) { box.expose(stocks.first { it.id!=stock.id }) }
            val last=box.copy(remaining=1).expose(stock)
            assertEquals(0,last.remaining)
            assertThrows(IllegalArgumentException::class.java) { last.expose(stock) }
        }
    }

    @Test fun maximumFollowsTheLensButFixedAndHeldSizesDoNot() {
        val sizes=listOf(4032 to 3024,1280 to 720)
        val old=8000 to 6000
        for(format in listOf("135",null)) {
            assertEquals(sizes.first(),StillResolutionPlan.forLens(old,sizes,format,true))
            assertThrows(IllegalArgumentException::class.java) { StillResolutionPlan.forLens(old,sizes,format,false) }
            assertEquals(sizes.last(),StillResolutionPlan.forLens(old,sizes,format,true,720 to 1280))
            assertEquals(sizes.first(),StillResolutionPlan.forLens(sizes.last(),sizes,format,true))
            assertThrows(IllegalStateException::class.java) { StillResolutionPlan.forLens(old,sizes,format,true,old) }
        }
    }
}
