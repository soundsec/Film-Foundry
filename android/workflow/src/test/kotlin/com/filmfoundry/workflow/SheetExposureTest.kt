package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.ByteArrayOutputStream

class SheetExposureTest {
    private val light=StillPixels(16,8,FloatArray(16*8*3) { if(it/3%16<8) .01f else .85f })
    private fun red(p: MaterialPicture,x: Int)=p.image.values[3*(x+16*4)]
    @Test fun inversionBelongsOnlyToTheInputAndSurvivesReprinting() {
        val original=light.values.copyOf()
        val camera=ExperimentalMaterialShot
        assertFalse(camera.choice("paper-direct_positive").negativeResponse)
        assertFalse(camera.choice("wet-ambrotype").negativeResponse)
        for(id in listOf("wet","paper","platinum","cyanotype")) {
            val direct=camera.develop(light,id,42)
            val negative=camera.develop(light,id,42,false)
            assertTrue(red(direct,2)<red(direct,13),id)
            assertTrue(red(negative,2)>red(negative,13),id)
        }
        val plate=camera.develop(light,"wet",17,false)
        val bytes=ByteArrayOutputStream()
        MaterialProductArchive.write(plate.products,bytes)
        val master=MaterialProductArchive.read(bytes.toByteArray().inputStream())
        val source=SheetExposure.sheet(master,"a","wet","wet_negative")
        val print=source.expose("paper",0.0,11)
        assertTrue(red(print,2)<red(print,13))
        val branch=source.expose("cyanotype",1.0,12)
        val next=SheetExposure.sheet(print.products,"b","paper","paper_print").expose("platinum",-.25,13)
        val path=SheetHistory.from(next.products)
        assertEquals(listOf("transmission","reflection"),path.steps.map { it.mode })
        assertEquals(listOf("a","b"),path.steps.map { it.sourceId })
        assertEquals(false,path.steps.first().inverted)
        assertNull(path.inverted)
        assertEquals(path,SheetHistory.read(path.toJson()))
        assertNotEquals(branch.products.groupId,print.products.groupId)
        assertTrue(SheetHistory.from(master).steps.isEmpty())
        assertArrayEquals(original,light.values,0f)
    }

    @Test fun silverPairProvidesBothPortsAndFilmProjectsFromItsOpticalDensity(@TempDir temp: File) {
        val pair=ExperimentalMaterialShot.develop(light,"peel-silver",55).products
        assertEquals("transmission",SheetExposure.sheet(pair,"p","peel-silver","silver_negative").mode)
        assertEquals("reflection",SheetExposure.sheet(pair,"p","peel-silver","receiver").mode)
        val film=DevelopedOpticalArchive(FloatNd(intArrayOf(8,16,3),light.values),mapOf("image_polarity" to "negative",
            "view_mode" to "transmissive","compatible_interpreters" to listOf("negative_scan")),FloatArray(3))
        val projection=SheetExposure.film(NpzMediumArchive().writeDevelopedOptical(film).inputStream(),temp,"film1")
        val print=projection.expose("paper",0.0,8)
        assertTrue(red(print,2)<red(print,13))
        assertEquals("film1",SheetHistory.from(print.products).steps.single().sourceId)
    }
}
