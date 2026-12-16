package com.filmfoundry.platform

import com.filmfoundry.workflow.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import javax.imageio.ImageIO
import kotlin.math.pow

class SheetPrintTest {
    @Test fun centeredWindowUsesUprightPixelsForBothJpegAndLinearBands() {
        val source=object: StoredExposurePixels {
            override val width=12
            override val height=8
            override fun encodedRows(start: Int,count: Int): FloatArray=error("Unexpected fallback")
            override fun linearWindowRows(left: Int,top: Int,windowWidth: Int,count: Int,kind: CaptureKind)=
                FloatArray(windowWidth*count*3) { (top+it/3/windowWidth)*width+left+(it/3%windowWidth).toFloat() }
            override fun close()=Unit
        }
        val saved=StoredStillInfo(12,8,CaptureRecord(CaptureKind.ULTRA_HDR_GAINMAP,true,
            sourceEncoding="stored_ultra_hdr_jpeg_r_v1"),mapOf(SheetAspect.KEY to SheetAspect.SQUARE.id))
        val linear=FloatArray(8*8*3)
        SheetCapture.linearBands(source,saved,8,3,{}) { y,part -> part.values.copyInto(linear,y*8*3) }
        val upright=IntArray(64)
        val map=CapturePixelOrientation(8,12,6)
        val rotated=IntArray(96)
        for(y in 0 until 8) for(x in 0 until 12) rotated[8*map.y(x,y)+map.x(x,y)]=y*12+x
        SheetCapture.copyUpright(rotated,0,0,8,map,0,8,upright,2,8)
        for(i in upright.indices) {
            assertEquals(i/8*12+2+i%8,upright[i])
            assertEquals(upright[i].toFloat(),linear[i*3])
        }
    }

    @Test fun sheetHdrReducesReconstructedLinearLightAndRollsBackFailedIndex(@TempDir root: File) {
        val w=19;val h=11
        val gain=HdrGainMap(2,2,FloatArray(12) { (it+1)/12f },FloatArray(3){1f},FloatArray(3){8f},
            FloatArray(3){1f},FloatArray(3),FloatArray(3))
        val expected=FloatArray(w*h*3){.8f}
        gain.applyRowsInPlace(expected,w,0,h)
        val source=object: StoredExposurePixels {
            override val width=w
            override val height=h
            override fun encodedRows(start: Int,count: Int): FloatArray=error("SDR fallback")
            override fun linearWindowRows(left: Int,top: Int,windowWidth: Int,count: Int,kind: CaptureKind): FloatArray {
                assertEquals(CaptureKind.ULTRA_HDR_GAINMAP,kind)
                return FloatArray(windowWidth*count*3){.8f}.also { gain.applyWindowRowsInPlace(it,w,h,left,top,windowWidth) }
            }
            override fun close()=Unit
        }
        val saved=StoredStillInfo(w,h,CaptureRecord(CaptureKind.ULTRA_HDR_GAINMAP,true,sourceEncoding="stored_ultra_hdr_jpeg_r_v1"))
        val size=SheetSize.fit(w,h,13)
        val output=FloatArray(size.width*size.height*3)
        val rows=SheetRows { _,check,emit -> SheetCapture.linearBands(source,saved,13,2,check,emit) }
        rows.read(2,{}) { y,part -> part.values.copyInto(output,y*size.width*3) }
        assertArrayEquals(ExperimentalMaterialShot.fit(w,h,expected,13).values,output,0f)
        assertTrue(output.any { it>1f })
        val memory=MemoryStorageAdapter()
        val written=mutableSetOf<String>()
        val storage=object: StorageAdapter by memory {
            override fun rowScratchRoot()=root
            override fun writePrivate(relative: String,beforeCommit: ()->Unit,writer: (java.io.OutputStream)->Unit) {
                if(relative=="phone_scan_index.json") throw java.io.IOException("ENOSPC")
                memory.writePrivate(relative,beforeCommit,writer)
                written.add(relative)
            }
        }
        val gallery=PrivateScanStore(storage)
        val print=SheetPrint.initial(size,"wet",4,false,rows)
        assertThrows(java.io.IOException::class.java) { gallery.savePrint(print) }
        assertEquals(3,written.size)
        assertTrue(written.none { memory.existsPrivate(it) })
        assertEquals(0,gallery.count())
        assertTrue(root.walkTopDown().none { it.isFile })
    }

    @Test fun rotatedCameraBandsAndGalleryRollback(@TempDir root: File) {
        val pixels=IntArray(17*13) { it*0x12345 }
        val memory=MemoryStorageAdapter()
        val storage=object: StorageAdapter by memory {
            override fun rowScratchRoot()=root
        }
        val store=PrivateScanStore(storage)
        for(exif in 1..8) {
            val map=CapturePixelOrientation(17,13,exif)
            val size=SheetSize.fit(map.width,map.height,11)
            val reference=ExperimentalMaterialShot.fitArgb(map.width,map.height,11) { y,count,out ->
                for(i in 0 until count*map.width) out[i]=pixels[17*map.y(i%map.width,y+i/map.width)+map.x(i%map.width,y+i/map.width)]
            }
            TransferFunctions.srgbToLinearInPlace(reference.values)
            val source=SheetRows { _,_,emit ->
                for(start in 0 until size.height step 3) {
                    val band=ExperimentalMaterialShot.fitArgbRows(map.width,map.height,11,start,minOf(3,size.height-start)) { y,count,out ->
                        val x0=map.x(0,y);val x1=map.x(map.width-1,y+count-1)
                        val y0=map.y(0,y);val y1=map.y(map.width-1,y+count-1)
                        val w=kotlin.math.abs(x1-x0)+1
                        val cropped=IntArray(w*(kotlin.math.abs(y1-y0)+1)) { i ->
                            pixels[(minOf(y0,y1)+i/w)*17+minOf(x0,x1)+i%w]
                        }
                        SheetCapture.copyUpright(cropped,minOf(x0,x1),minOf(y0,y1),w,map,y,count,out)
                    }
                    TransferFunctions.srgbToLinearInPlace(band.values)
                    emit(start,band)
                }
            }
            val print=SheetPrint.initial(size,"wet",2,false,source,mapOf("kind" to "display_referred_srgb",
                "applied_exif_orientation" to exif,"exif_aperture" to 1.8,"exposure_time_ns" to 8000000L))
            val saved=store.savePrint(print)
            val image=ImageIO.read(storage.readPrivate(saved.imagePath).inputStream())
            val expected=ExperimentalMaterialShot.develop(reference,"wet",2,false).image.values
            for(i in expected.indices) {
                val v=expected[i].toDouble().coerceIn(0.0,1.0)
                val encoded=if(v<=.0031308) 12.92*v else 1.055*v.pow(1/2.4)-.055
                val pixel=image.getRGB(i/3%size.width,i/3/size.width)
                assertEquals((encoded*255+.5).toInt(),(pixel ushr (16-8*(i%3))) and 255)
            }
            val flat=store.savePrint(print,keepMaster=false)
            val reloaded=PrivateScanStore(storage).listNewest().first()
            assertEquals(flat,reloaded)
            assertEquals(exif,reloaded.sheet?.capture?.get("applied_exif_orientation"))
            assertTrue(flat.sheetImageOnly && !flat.hasSheet && !storage.existsPrivate(flat.materialPath))
            assertEquals(saved.sheet,flat.sheet)
            assertArrayEquals(storage.readPrivate(saved.imagePath),storage.readPrivate(flat.imagePath))
            val count=store.count()
            var abort=false
            assertThrows(InterruptedException::class.java) {
                store.savePrint(print,{ if(abort) throw InterruptedException() }) { abort=true }
            }
            assertEquals(count,store.count())
            assertTrue(root.walkTopDown().none { it.isFile })
        }
    }
}
