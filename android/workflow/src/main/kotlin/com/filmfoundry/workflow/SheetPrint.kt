package com.filmfoundry.workflow

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.MaterialRowReader
import com.filmfoundry.interchange.MaterialRowWriter
import com.filmfoundry.kernel.RgbVolume
import com.filmfoundry.kernel.materials.SheetLight
import java.io.File
import java.io.OutputStream
import java.util.UUID

/** Repeatable, synchronous source. A reader owns its streams and closes them before returning. */
fun interface SheetRows {
    fun read(blockRows: Int,check: ()->Unit,emit: (Int,StillPixels)->Unit)
}

data class SheetSize(val width: Int,val height: Int) {
    init { require(width in 1..MAX_EDGE && height in 1..MAX_EDGE) }
    companion object {
        const val MAX_EDGE=4096
        const val DEFAULT_EDGE=3072
        const val PREVIEW_EDGE=768
        const val PROOF_EDGE=192

        fun fit(width: Int,height: Int,edge: Int): SheetSize {
            require(width>0 && height>0 && edge in 1..MAX_EDGE)
            val scale=maxOf(1.0,maxOf(width,height).toDouble()/edge)
            return SheetSize(maxOf(1,(width/scale).toInt()),maxOf(1,(height/scale).toInt()))
        }
    }
}

/** One exposure and one record for the whole sheet, independent of partitioning. */
class SheetPrint internal constructor(val size: SheetSize,val choiceId: String,private val seed: Long,
    private val group: String,private val record: Map<String,Any?>,private val source: SheetRows,
    private val ev: Double,private val invert: Boolean) {

    fun write(root: File,master: OutputStream?,check: ()->Unit={},image: (Int,StillPixels)->Unit): SheetHistory {
        val stock=ExperimentalMaterialShot.choice(choiceId)
        val block=MaterialRowReader.bandRows(size.width)
        var history: SheetHistory?=null
        var next=0
        master?.let { MaterialRowWriter(root,size.width,size.height,check) }.use { archive ->
            if(archive!=null && size.height>4*block && Runtime.getRuntime().availableProcessors()>1)
                archive.overlapCompression()
            source.read(block,check) { start,band ->
                check()
                require(start==next && band.width==size.width && band.height in 1..block && start in 0..size.height-band.height)
                val light=RgbVolume(band.width,band.height,linearRgb=band.values)
                val dose=if(invert) SheetLight.inverted(light) else SheetLight.dose(light,ev)
                val product=ExperimentalMaterialShot.form(dose,stock,seed,record,group,check,start,size.height,false)
                if(history==null) history=SheetHistory.from(product.products)
                image(start,product.image)
                archive?.append(start,product.products)
                next+=band.height
            }
            check()
            require(next==size.height)
            if(master!=null) checkNotNull(archive).finish(master)
        }
        return checkNotNull(history)
    }

    companion object {
        fun initial(size: SheetSize,choiceId: String,seed: Long,invert: Boolean,source: SheetRows,capture: Map<String,Any?> = emptyMap()): SheetPrint {
            val stock=ExperimentalMaterialShot.choice(choiceId)
            return SheetPrint(size,choiceId,seed,UUID.randomUUID().toString(),
                ExperimentalMaterialShot.initialRecord(stock,invert)+
                    (if(capture.isEmpty()) emptyMap() else mapOf(DataKernel.CAPTURE_OBJECT_KEY to capture.toMap())),source,0.0,invert)
        }
    }
}
