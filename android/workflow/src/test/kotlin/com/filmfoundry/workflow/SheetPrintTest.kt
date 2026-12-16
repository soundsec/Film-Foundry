package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.ByteArrayOutputStream
import java.io.File

class SheetPrintTest {
    private fun bands(p: StillPixels)=SheetRows { _,_,emit ->
        for(y in 0 until p.height step 7) {
            val h=minOf(7,p.height-y)
            emit(y,StillPixels(p.width,h,p.values.copyOfRange(3*p.width*y,3*p.width*(y+h))))
        }
    }

    @Test fun bandCoordinatesMatchWholeImageAndArchive(@TempDir dir: File) {
        val w=31;val h=23
        val p=StillPixels(w,h,FloatArray(w*h*3){ (it%73)/72f })
        val stocks=ExperimentalMaterialShot.families.map { it.first() }+ExperimentalMaterialShot.choice("peel-silver")
        for(stock in stocks) {
            val reference=ExperimentalMaterialShot.develop(p,stock.id,17)
            val print=SheetPrint.initial(SheetSize(w,h),stock.id,17,stock.negativeResponse,bands(p))
            val master=dir.resolve("sheet.npz")
            val result=FloatArray(p.values.size)
            val trace=master.outputStream().use { stream ->
                print.write(dir,stream) { y,block -> block.values.copyInto(result,3*w*y) }
            }
            assertArrayEquals(reference.image.values,result,0f,stock.id)
            val output=master.inputStream().use { MaterialProductArchive.read(it) }
            assertEquals(trace,SheetHistory.from(output))
            val buffer=ByteArrayOutputStream()
            MaterialProductArchive.write(reference.products,buffer)
            val baseline=MaterialProductArchive.read(buffer.toByteArray().inputStream())
            for(body in baseline.bodies) {
                val actual=output.bodies.single { it.role==body.role }.fields()
                assertEquals(body.fieldNames,actual.keys)
                for((key,value) in body.fields())
                    assertArrayEquals(value.values,actual.getValue(key).values,0f,stock.id+"/"+key)
            }
        }
        assertEquals(listOf("sheet.npz"),dir.list()!!.toList())
    }

    @Test fun pendingCompressionIsOrderedAndDrainedOnFailure(@TempDir dir: File) {
        val w=19;val h=7
        val p=StillPixels(w,h,FloatArray(w*h*3){ (it%71)/70f })
        val stock=ExperimentalMaterialShot.develop(p,"platinum",11).products
        val caller=Thread.currentThread()
        fun archive(overlap: Boolean,fail: Boolean=false): ByteArray {
            val bytes=ByteArrayOutputStream()
            MaterialRowWriter(dir,w,h*2) { assertSame(caller,Thread.currentThread()) }.use { writer ->
                if(overlap) writer.overlapCompression()
                writer.append(0,stock)
                writer.append(if(fail) h+1 else h,stock)
                writer.finish(bytes)
            }
            return bytes.toByteArray()
        }
        assertArrayEquals(archive(false),archive(true))
        assertThrows(IllegalStateException::class.java) { archive(true,true) }
        assertThrows(InterruptedException::class.java) {
            MaterialRowWriter(dir,w,h*2).use { writer ->
                writer.overlapCompression()
                writer.append(0,stock)
                throw InterruptedException()
            }
        }
        assertTrue(dir.listFiles()!!.isEmpty())
    }

    @Test fun proofReadsExactCentresAcrossRgbAndHalfChunks(@TempDir dir: File) {
        val w=191;val h=173
        val p=StillPixels(w,h,FloatArray(w*h*3) { (it%101)/100f })
        val group=ExperimentalMaterialShot.develop(p,"platinum-out",7).products
        val file=dir.resolve("paper.npz")
        file.outputStream().use { MaterialProductArchive.write(group,it) }
        val full=file.inputStream().use { MaterialProductArchive.read(it) }.bodies.single()
        val fields=full.fields()
        for(edge in listOf(w,37)) {
            val proof=MaterialRowReader.sample(file,w,h,full.role,edge).bodies.single()
            for((key,part) in proof.fields()) {
                val plane=fields.getValue(key)
                val channels=plane.shape.getOrNull(2) ?: 1
                val expected=FloatArray(part.values.size) { i ->
                    val x=(2*(i/channels%proof.width)+1)*w/(2*proof.width)
                    val y=(2*(i/channels/proof.width)+1)*h/(2*proof.height)
                    plane.values[(y*w+x)*channels+i%channels]
                }
                assertArrayEquals(expected,part.values,0f,key)
            }
        }
    }

    @Test fun previewDoesNotLimitPrintOrFilmAndAncestry(@TempDir dir: File) {
        val w=211;val h=19
        val p=StillPixels(w,h,FloatArray(w*h*3){ (it%79)/78f })
        val size=SheetSize(w,h)
        val glass=dir.resolve("glass.npz")
        val source=glass.outputStream().use { stream ->
            SheetPrint.initial(size,"wet",13,false,bands(p)).write(dir,stream) { _,_ -> }
        }
        val light=SheetExposure.archive(glass,size,"plate","wet","wet_negative",source)
        assertEquals(192,light.expose("paper",1.0,5,true).image.width)
        val paper=dir.resolve("paper.npz")
        val output=FloatArray(p.values.size)
        val printed=paper.outputStream().use { stream ->
            light.print("paper",1.0,5).write(dir,stream) { y,block -> block.values.copyInto(output,y*w*3) }
        }
        val expected=SheetExposure.sheet(glass.inputStream().use { MaterialProductArchive.read(it) },"plate","wet","wet_negative")
        assertArrayEquals(expected.expose("paper",1.0,5).image.values,output,0f)
        val steps=SheetExposure.archive(paper,size,"print","paper","paper_print",printed)
            .print("platinum",-.25,7).write(dir,ByteArrayOutputStream()) { _,_ -> }
        assertEquals(listOf("plate","print"),steps.steps.map { it.sourceId })
        val film=DevelopedOpticalArchive(FloatNd(intArrayOf(h,w,3),p.values),mapOf("image_polarity" to "negative",
            "view_mode" to "transmissive","compatible_interpreters" to listOf("negative_scan")),FloatArray(3))
        val file=dir.resolve("film.npz")
        file.writeBytes(NpzMediumArchive().writeDevelopedOptical(film))
        val fromFilm=SheetExposure.filmFile(file,dir,"f")
        assertEquals(size,fromFilm.outputSize)
        fromFilm.print("paper",.25,3).write(dir,ByteArrayOutputStream()) { y,part -> part.values.copyInto(output,y*w*3) }
        val projected=file.inputStream().use { SheetExposure.film(it,dir,"f") }
        assertArrayEquals(projected.expose("paper",.25,3).image.values,output,0f)
    }
}
