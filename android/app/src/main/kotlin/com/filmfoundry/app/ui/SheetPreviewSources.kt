package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.Context
import android.graphics.*
import android.net.Uri
import android.os.Build
import android.view.Gravity
import android.view.View
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import java.io.File
import java.util.UUID
import java.util.concurrent.Executor

/** Scene IDs also partition the material preview cache. Custom sources are private thumbnails. */
internal object SheetPreviewSources {
    const val chart="color24"
    const val gray="grayscale"
    const val photo="fruit"
    private val userFile=Regex("photo-[0-9]+-[0-9a-f-]{36}\\.png")
    private fun dir(context: Context)=File(context.noBackupFilesDir,"sheet_samples")
    private fun prefs(context: Context)=context.getSharedPreferences("sheet_samples",Context.MODE_PRIVATE)
    fun current(context: Context)=prefs(context).getString("scene",null) ?: chart
    fun select(context: Context,id: String) { prefs(context).edit().putString("scene",id).apply() }
    fun list(context: Context)=listOf(chart,gray,photo)+dir(context).list().orEmpty().filter(userFile::matches).sorted()
    fun remove(context: Context,id: String) {
        require(userFile.matches(id))
        val file=File(dir(context),id)
        check(file.delete() || !file.exists())
        if(current(context)==id) select(context,chart)
    }

    // Desktop diagnostic_targets.py v1, digital sRGB swatches and grayscale bands.
    private val colors=intArrayOf(
        0x745242,0xc0927a,0x5e7a9d,0x5a6c3e,0x877eae,0x5aada4,
        0xd8802a,0x4c57a4,0xbc4c60,0x5c3b6f,0x96b837,0xe3a426,
        0x283e94,0x459148,0xb12b31,0xedcc2e,0xb74893,0x199db5,
        0xf5f5f5,0xcacaca,0x9e9e9e,0x747474,0x4e4e4e,0x202020)
    private fun target(grayscale: Boolean): Bitmap {
        val w=324
        val h=w*2/3
        val pixels=IntArray(w*h) { Color.rgb(31,31,31) }
        if(!grayscale) {
            val gap=w/120
            for((i,rgb) in colors.withIndex()) {
                val left=i%6*w/6
                val top=i/6*h/4
                for(y in top+gap until top+h/4-gap)
                    pixels.fill(Color.BLACK or rgb,y*w+left+gap,y*w+left+w/6-gap)
            }
        } else for(x in 0 until w) {
            val t=x.toFloat()/(w-1)
            for(y in 0 until h) {
                val v=when {
                    y<h/3 -> t
                    y<2*h/3 -> minOf(20,(t*21).toInt())/20f
                    y<5*h/6 -> t*.12f
                    else -> .88f+t*.12f
                }
                val gray=(v*255+.5f).toInt()
                pixels[y*w+x]=Color.rgb(gray,gray,gray)
            }
        }
        return Bitmap.createBitmap(pixels,w,h,Bitmap.Config.ARGB_8888)
    }

    fun bitmap(context: Context,id: String): Bitmap = when(id) {
        chart,gray -> target(id==gray)
        photo -> checkNotNull(javaClass.getResourceAsStream("/fruit-and-leaves.jpg")).use {
            checkNotNull(BitmapFactory.decodeStream(it,null,BitmapFactory.Options().apply { inSampleSize=2 }))
        }
        else -> {
            require(userFile.matches(id))
            checkNotNull(BitmapFactory.decodeFile(File(dir(context),id).path))
        }
    }

    private const val limit=480
    private fun decode(context: Context,uri: Uri): Bitmap {
        val resolver=context.contentResolver
        if(Build.VERSION.SDK_INT>=28) {
            val source=ImageDecoder.createSource(resolver,uri)
            return ImageDecoder.decodeBitmap(source) { decoder,info,_ ->
                val w=info.size.width
                val h=info.size.height
                val edge=maxOf(w,h)
                if(edge>limit) decoder.setTargetSize(maxOf(1,(w.toLong()*limit/edge).toInt()),maxOf(1,(h.toLong()*limit/edge).toInt()))
                decoder.allocator=ImageDecoder.ALLOCATOR_SOFTWARE
                decoder.setTargetColorSpace(ColorSpace.get(ColorSpace.Named.SRGB))
            }
        }
        fun stream()=checkNotNull(resolver.openInputStream(uri))
        val options=BitmapFactory.Options().apply { inJustDecodeBounds=true }
        stream().use { BitmapFactory.decodeStream(it,null,options) }
        val edge=maxOf(options.outWidth,options.outHeight)
        require(edge in 1..100000)
        options.inJustDecodeBounds=false
        options.inSampleSize=1
        while(edge/options.inSampleSize>limit) options.inSampleSize*=2
        val exif=runCatching { stream().use { android.media.ExifInterface(it).getAttributeInt("Orientation",1) } }.getOrDefault(1)
        val bitmap=stream().use { checkNotNull(BitmapFactory.decodeStream(it,null,options)) }
        if(exif !in 2..8) return bitmap
        val transform=Matrix().apply {
            if(exif in listOf(2,4,5,7)) setScale(-1f,1f)
            postRotate(when(exif) { 3,4->180f;5,8->270f;6,7->90f;else->0f })
        }
        return Bitmap.createBitmap(bitmap,0,0,bitmap.width,bitmap.height,transform,true).also { if(it!==bitmap) bitmap.recycle() }
    }

    fun add(context: Context,uri: Uri): String {
        val root=dir(context)
        check(root.isDirectory || root.mkdirs() || root.isDirectory)
        val id="photo-"+System.currentTimeMillis()+"-"+UUID.randomUUID()+".png"
        val temp=File(root,"$id.part")
        val image=decode(context,uri)
        try {
            temp.outputStream().use { check(image.compress(Bitmap.CompressFormat.PNG,100,it));it.fd.sync() }
            check(temp.renameTo(File(root,id)))
            return id
        } finally { image.recycle();temp.delete() }
    }
}

/** Uses the document picker only on an explicit tap. No access to the rest of the library. */
internal class SheetPreviewSettings(private val activity: ComponentActivity,private val shell: MobileShell,
                                   private val worker: Executor) {
    private val app=activity.applicationContext
    private val sources=SheetPreviewSources
    private fun t(zh: String,en: String)=shell.copy(zh,en)
    private fun dp(value: Int)=shell.dp(value)
    @Volatile private var generation=0
    private val picker=activity.registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if(uri!=null) update { sources.select(app,sources.add(app,uri)) }
    }
    private val rows=LinearLayout(activity).apply { orientation=LinearLayout.VERTICAL }
    private val panel=shell.settingsDisclosure("材料预览图","Material previews") { opened ->
        if(opened) refresh() else { generation++;rows.removeAllViews() }
    }
    private val add=shell.action(panel,"添加预览图","Add preview image") { picker.launch(arrayOf("image/*")) }
    init { panel.addView(rows,LinearLayout.LayoutParams(-1,-2)) }

    private fun update(work: ()->Unit) {
        add.isEnabled=false
        worker.execute {
            val result=runCatching(work)
            activity.runOnUiThread {
                if(activity.isDestroyed) return@runOnUiThread
                add.isEnabled=true
                if(result.isFailure) shell.status.text=t("预览图未更改，请检查图片和可用空间","Preview unchanged. Check the image and available storage.")
                else shell.capturePages.restoreSelection()
                refresh()
            }
        }
    }

    private fun refresh() {
        val token=++generation
        rows.removeAllViews()
        worker.execute {
            val ids=sources.list(app)
            val selected=sources.current(app)
            for((index,id) in ids.withIndex()) {
                if(token!=generation) break
                val sample=runCatching {
                    val image=sources.bitmap(app,id)
                    val ratio=minOf(1f,164f/maxOf(image.width,image.height))
                    Bitmap.createScaledBitmap(image,maxOf(1,(image.width*ratio).toInt()),maxOf(1,(image.height*ratio).toInt()),true)
                        .also { if(it!==image) image.recycle() }
                }.getOrNull()
                activity.runOnUiThread {
                    if(token==generation && !activity.isDestroyed) addRow(id,index,selected==id,sample)
                }
            }
        }
    }

    private fun addRow(id: String,index: Int,selected: Boolean,sample: Bitmap?) {
        val caption=when(id) {
            sources.chart -> t("24 色标靶","24 colour patches")
            sources.gray -> t("灰阶标靶","Grayscale")
            sources.photo -> t("红果绿叶","Fruit and leaves")
            else -> t("我的图片 ","My image ")+(index-2)
        }
        val row=LinearLayout(activity).apply { gravity=Gravity.CENTER_VERTICAL }
        val image=ImageView(activity).apply { setImageBitmap(sample);scaleType=ImageView.ScaleType.FIT_CENTER }
        row.addView(image,LinearLayout.LayoutParams(dp(78),dp(56)))
        val button=shell.action(row,caption,caption,selected) { update { sources.select(app,id) } }
        button.layoutParams=LinearLayout.LayoutParams(0,-2,1f)
        button.isSelected=selected
        button.isEnabled=sample!=null
        image.setOnClickListener { if(button.isEnabled) button.performClick() }
        if(index>=3) shell.action(row,"移除","Remove") {
            AlertDialog.Builder(activity).setMessage(t("移除这张预览图？原图会保留。","Remove this preview? The original stays in place."))
                .setPositiveButton(t("移除","Remove")) { _,_ -> update { sources.remove(app,id) } }
                .setNegativeButton(android.R.string.cancel,null).show()
        }
        rows.addView(row,LinearLayout.LayoutParams(-1,-2).apply { topMargin=dp(5) })
    }
}
