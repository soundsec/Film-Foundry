package com.filmfoundry.platform

import com.filmfoundry.workflow.SheetHistory
import com.filmfoundry.workflow.SheetPrint
import java.io.File
import java.io.OutputStream

/** Encode the same rounded sRGB8 as the camera display directly into PNG rows. */
object SheetPhotoWriter {
    fun write(print: SheetPrint,root: File,master: OutputStream?,image: OutputStream,
              check: ()->Unit={},progress: (Int)->Unit={}): SheetHistory =
        encode(print.size,image,check,progress) { emit -> print.write(root,master,check,emit) }

    internal fun <T> encode(size: com.filmfoundry.workflow.SheetSize,image: OutputStream,
            check: ()->Unit,progress: (Int)->Unit={},
            render: ((Int,com.filmfoundry.workflow.StillPixels)->Unit)->T): T {
        val (width,height)=size
        val row=ByteArray(width*3)
        return RgbPngRows(image,check).use { png ->
            png.begin(width,height)
            val result=render { start,band ->
                for(y in 0 until band.height) {
                    val offset=y*row.size
                    for(i in row.indices) row[i]=TransferFunctions.sheetByte(band.values[offset+i]).toByte()
                    png.packedRow(start+y,row)
                }
                progress((start+band.height)*99/height)
            }
            png.finish()
            result
        }
    }
}
