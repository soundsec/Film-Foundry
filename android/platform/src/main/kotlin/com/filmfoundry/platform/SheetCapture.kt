package com.filmfoundry.platform

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapRegionDecoder
import android.graphics.Rect
import com.filmfoundry.workflow.ExperimentalMaterialShot
import com.filmfoundry.workflow.SheetPrint
import com.filmfoundry.workflow.SheetRows
import com.filmfoundry.workflow.SheetSize
import com.filmfoundry.workflow.SheetAspect
import com.filmfoundry.workflow.StillPixels
import java.io.File
import com.filmfoundry.interchange.FrameExposure

/** Reopen the private camera original on each save, including after cancellation. */
class SheetCapture internal constructor(internal val file: File,internal val saved: StoredStillInfo): AutoCloseable {
    private val kind=saved.record.kind
    private val orientation=(saved.extra["applied_exif_orientation"] as? Number)?.toInt() ?: 1
    private val metadata=saved.record.toMetadata()+saved.extra
    private var decoded=emptyMap<String,Any?>()
    val capture get()=FrameExposure.compact(metadata+decoded)
    private val aspect=SheetAspect.stored(saved.extra[SheetAspect.KEY])
    private val crop=aspect.crop(saved.width,saved.height)
    fun size(edge: Int)=SheetSize.fit(crop.width,crop.height,edge)
    override fun close() { file.delete() }
    init {
        require(saved.width in 1..65535 && saved.height in 1..65535 && saved.width.toLong()*saved.height<=Int.MAX_VALUE)
    }

    fun preview(): StillPixels {
        if(kind!=CaptureKind.DISPLAY_REFERRED_SRGB) {
            val target=size(SheetSize.PREVIEW_EDGE)
            val rgb=FloatArray(target.width*target.height*3)
            linear(SheetSize.PREVIEW_EDGE).read(target.height,{
                if(Thread.currentThread().isInterrupted) throw InterruptedException()
            }) { y,part -> part.values.copyInto(rgb,y*target.width*3) }
            return StillPixels(target.width,target.height,rgb)
        }
        val options=BitmapFactory.Options().apply {
            inPreferredConfig=Bitmap.Config.ARGB_8888
            inScaled=false
            inSampleSize=1
            while(maxOf(crop.width,crop.height)/(inSampleSize*2)>=SheetSize.PREVIEW_EDGE) inSampleSize*=2
        }
        val image=BitmapFactory.decodeFile(file.path,options) ?: error("Cannot decode the still")
        try {
            val map=CapturePixelOrientation(image.width,image.height,orientation)
            val pixels=IntArray(image.width*image.height)
            image.getPixels(pixels,0,image.width,0,0,image.width,image.height)
            val window=aspect.crop(map.width,map.height)
            val sample=ExperimentalMaterialShot.fitArgb(window.width,window.height,SheetSize.PREVIEW_EDGE) { y,count,dest ->
                copyUpright(pixels,0,0,image.width,map,y+window.top,count,dest,window.left,window.width)
            }
            TransferFunctions.srgbToLinearInPlace(sample.values)
            return sample
        } finally { image.recycle() }
    }

    private fun decodedMetadata(source: StoredExposurePixels) = when(kind) {
        CaptureKind.SENSOR_RAW_DNG -> source.decodedRawMetadata()
        CaptureKind.ULTRA_HDR_GAINMAP -> mapOf("hdr_gainmap" to "applied","source_encoding" to "ultra_hdr_gainmap_full_linear_srgb_v1")
        else -> error("Not a linear camera source")
    }+("applied_exif_orientation" to source.appliedExifOrientation)

    fun print(edge: Int,choice: String,seed: Long,invert: Boolean): SheetPrint {
        // A queued exposure skips the proof. Freeze the same decoded metadata before writing its history.
        if(kind!=CaptureKind.DISPLAY_REFERRED_SRGB && decoded.isEmpty()) {
            openStoredExposurePixels(file).use {
                it.configureCapture(metadata)
                decoded=decodedMetadata(it)
            }
        }
        val rows=if(kind==CaptureKind.DISPLAY_REFERRED_SRGB) jpegRows(edge) else linear(edge)
        return SheetPrint.initial(size(edge),choice,seed,invert,rows,capture)
    }

    private fun linear(edge: Int)=SheetRows { block,check,emit ->
        check()
        openStoredExposurePixels(file).use { source ->
            source.configureCapture(metadata)
            val actual=decodedMetadata(source)
            require(decoded.isEmpty() || decoded==actual)
            linearBands(source,saved,edge,block,check,emit)
            decoded=actual
        }
    }

    @Suppress("DEPRECATION")
    private fun jpegRows(edge: Int): SheetRows {
        val target=size(edge)
        val original=if(orientation>=5) CapturePixelOrientation(saved.height,saved.width,orientation)
            else CapturePixelOrientation(saved.width,saved.height,orientation)
        return SheetRows { block,check,emit ->
            check()
            val decoder=BitmapRegionDecoder.newInstance(file.path,false) ?: error("Cannot read camera JPEG")
            val w=crop.width
            // Amortise repeated JPEG region reads, including 90° shots. Bound the cache in source pixels.
            val sourceRows=maxOf(1,1572864/w)
            val chunk=minOf(block,maxOf(1,(sourceRows.toLong()*target.height/crop.height).toInt()))
            var pixels=IntArray(0)
            var cachedEnd=0
            var region=Rect()
            val options=BitmapFactory.Options().apply { inPreferredConfig=Bitmap.Config.ARGB_8888;inScaled=false }
            try {
                for(start in 0 until target.height step chunk) {
                    check()
                    val rows=minOf(chunk,target.height-start)
                    val band=ExperimentalMaterialShot.fitArgbRows(w,crop.height,edge,start,rows) { y,n,dest ->
                        if(y+n>cachedEnd) {
                            check()
                            cachedEnd=minOf(crop.height,y+maxOf(n,sourceRows))
                            val x0=original.x(crop.left,crop.top+y);val x1=original.x(crop.left+w-1,crop.top+cachedEnd-1)
                            val y0=original.y(crop.left,crop.top+y);val y1=original.y(crop.left+w-1,crop.top+cachedEnd-1)
                            region=Rect(minOf(x0,x1),minOf(y0,y1),maxOf(x0,x1)+1,maxOf(y0,y1)+1)
                            val bitmap=decoder.decodeRegion(region,options) ?: error("Cannot read camera rows")
                            try {
                                require(bitmap.width==region.width() && bitmap.height==region.height())
                                val length=bitmap.width*bitmap.height
                                if(pixels.size<length) pixels=IntArray(length)
                                bitmap.getPixels(pixels,0,bitmap.width,0,0,bitmap.width,bitmap.height)
                            } finally { bitmap.recycle() }
                        }
                        copyUpright(pixels,region.left,region.top,region.width(),original,crop.top+y,n,dest,crop.left,w)
                    }
                    TransferFunctions.srgbToLinearInPlace(band.values)
                    emit(start,band)
                }
            } finally { decoder.recycle() }
        }
    }

    companion object {
        fun take(session: StoredStillCamera,root: File,aspect: SheetAspect=SheetAspect.ORIGINAL): SheetCapture {
            check(root.isDirectory || root.mkdirs() || root.isDirectory)
            val suffix=if(session.sourceFileName().endsWith(".dng")) ".dng" else ".jpg"
            val file=File(root,"sheet-"+java.util.UUID.randomUUID()+suffix)
            try {
                val saved=session.saveStill(file)
                return SheetCapture(file,saved.copy(extra=saved.extra+(SheetAspect.KEY to aspect.id)))
            } catch(error: Throwable) {
                file.delete()
                throw error
            }
        }

        internal fun linearBands(source: StoredExposurePixels,saved: StoredStillInfo,edge: Int,block: Int,
                                 check: ()->Unit,emit: (Int,StillPixels)->Unit) {
            require(source.width==saved.width && source.height==saved.height)
            val window=SheetAspect.stored(saved.extra[SheetAspect.KEY]).crop(source.width,source.height)
            val w=window.width
            val h=window.height
            val target=SheetSize.fit(w,h,edge)
            val step=minOf(block,maxOf(1,(65536L*target.height/(w.toLong()*h)).toInt()))
            for(start in 0 until target.height step step) {
                check()
                val band=ExperimentalMaterialShot.fitLinearRows(w,h,edge,start,minOf(step,target.height-start)) { y,n ->
                    source.linearWindowRows(window.left,window.top+y,w,n,saved.record.kind)
                }
                // A colour matrix can produce signed working RGB. Average first,
                // then map it to nonnegative exposure without clipping highlights.
                val values=band.values
                for(i in values.indices) {
                    require(values[i].isFinite()) { "Non-finite exposure" }
                    if(values[i]<0f) values[i]=0f
                }
                check()
                emit(start,band)
            }
        }
        internal fun copyUpright(pixels: IntArray,left: Int,top: Int,stride: Int,map: CapturePixelOrientation,
                                 y: Int,rows: Int,dest: IntArray,xOffset: Int=0,width: Int=map.width) {
            val delta=if(map.width==1) 0 else map.x(1,y)-map.x(0,y)+(map.y(1,y)-map.y(0,y))*stride
            for(row in 0 until rows) {
                var i=(map.y(xOffset,y+row)-top)*stride+map.x(xOffset,y+row)-left
                if(delta==1) pixels.copyInto(dest,row*width,i,i+width)
                else for(x in 0 until width) { dest[row*width+x]=pixels[i];i+=delta }
            }
        }
    }
}
