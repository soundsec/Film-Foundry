package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.hardware.camera2.CameraCharacteristics as C
import android.view.View
import android.widget.*
import androidx.activity.ComponentActivity
import com.filmfoundry.platform.NativeCameraCatalog
import com.filmfoundry.platform.NativeCaptureSettings

internal fun captureFormats(lens: NativeCameraCatalog.Lens?, motion: Boolean): List<String> = buildList {
    add("jpeg")
    if (!motion && lens != null) {
        if (lens.ultraHdr) add("ultra_hdr")
        if (lens.rawCapture) add("raw")
    }
}

internal fun captureFormatLabel(format: String) = when (format) {
    "raw" -> "RAW / DNG"
    "ultra_hdr" -> "Ultra HDR"
    else -> "JPEG"
}

/** Device controls stay separate from film defects and processing recipes. */
fun showNativeCameraDialog(activity: ComponentActivity,shell: MobileShell,lenses: List<NativeCameraCatalog.Lens>,
    selected: NativeCameraCatalog.Lens,settings: NativeCaptureSettings,shooting: Boolean=false,isoUnlocked: Boolean=false,motion: Boolean=false,professional: Boolean=false,
    apply: (NativeCameraCatalog.Lens,NativeCaptureSettings,Boolean)->Unit) {
    fun text(zh: String,en: String)=shell.copy(zh,en)
    val panel=LinearLayout(activity).apply { orientation=LinearLayout.VERTICAL;setPadding(shell.dp(16),shell.dp(8),shell.dp(16),shell.dp(16)) }
    val picker=Spinner(activity).apply { minimumHeight=shell.dp(48);adapter=ArrayAdapter(activity,android.R.layout.simple_spinner_dropdown_item,lenses.map { it.label(shell.words.chineseFallback) }) }
    panel.addView(picker)
    shell.note(panel,"自动镜头由系统选择或融合；固定镜头按系统开放能力使用。切换不改变胶卷，采集期间不能切换。","Auto lenses may switch or fuse in the system. Fixed lenses depend on device access. The roll stays loaded; switching is disabled during capture.")
    val body=LinearLayout(activity).apply { orientation=LinearLayout.VERTICAL };panel.addView(body)
    var read: ()->NativeCaptureSettings={ settings }
    var forceUnlock=false
    fun populate(lens: NativeCameraCatalog.Lens,initial: NativeCaptureSettings) {
        body.removeAllViews();val chars=lens.characteristics
        shell.note(body,"${lens.sizes().size} 种 JPEG 尺寸 · RAW ${if(lens.rawCapture) "可留存 DNG" else "当前选择不可用"} · Ultra HDR ${if(lens.ultraHdr) "支持" else "不可用"}",
            "${lens.sizes().size} JPEG sizes · RAW ${if(lens.rawCapture) "DNG capture available" else "unavailable for this selection"} · Ultra HDR ${if(lens.ultraHdr) "available" else "unavailable"}")
        var target=body
        fun spinner(zh: String,en: String,labels: List<String>): Spinner {
            shell.note(target,zh,en);return Spinner(activity).also { it.minimumHeight=shell.dp(48);it.adapter=ArrayAdapter(activity,android.R.layout.simple_spinner_dropdown_item,labels);target.addView(it) }
        }
        fun check(zh: String,en: String,value: Boolean,enabled: Boolean=true)=CheckBox(activity).also {
            it.text=text(zh,en);it.isChecked=value && enabled;it.isEnabled=enabled;target.addView(it)
            if(!enabled) { it.visibility=View.GONE;shell.note(target,"$zh · 本镜头不支持","$en · unavailable on this lens") }
        }
        val formats=captureFormats(lens,motion)
        val format=if(shooting) null else spinner("采集格式","Capture format",formats.map(::captureFormatLabel)).apply { setSelection(formats.indexOf(initial.format).coerceAtLeast(0)) }
        shell.note(body,"RAW 保留传感器原片，冲洗时再解码；支持未压缩 8／16 位 Bayer 和三通道交错 LinearRaw DNG。需装填相机原生精度或匹配 RAW 尺寸的静照卷，已入卷的原片可单独导出。","RAW retains the sensor file for deferred development. The decoder reads uncompressed 8/16-bit Bayer and interleaved three-channel LinearRaw DNG. Use native or RAW-compatible still resolution; saved originals can be exported separately.")
        shell.note(body,"Ultra HDR 保留原文件，形成潜影时恢复增益图高光；目前支持 sRGB 基图。缺少增益图或不支持的色彩空间会提示，原片保留。它不是 RAW，也不是应用内多帧 HDR 合成；扫描输出仍为普通照片。","Ultra HDR keeps the original and reconstructs gain-map highlights during latent formation; sRGB base images are supported. Missing gain maps or unsupported color spaces are reported while originals are kept. This is neither RAW nor in-app HDR bracketing; scans remain standard photos.")
        val flashAvailable=chars.get(C.FLASH_INFO_AVAILABLE)==true
        val flash=spinner("照片闪光","Photo flash",listOf(text("关闭","Off"),text("自动","Auto"),text("开启","On"))).apply {
            isEnabled=flashAvailable;setSelection(if(flashAvailable) listOf("off","auto","on").indexOf(initial.flash).coerceAtLeast(0) else 0)
        }
        val torch=check("常亮补光（与闪光分开使用）","Continuous torch (separate from photo flash)",initial.torch,flashAvailable)
        val ae=if(professional && initial.shutterNs==null && chars.get(C.CONTROL_AE_LOCK_AVAILABLE)==true)
            check("锁定自动曝光 AE","Lock auto exposure (AE)",initial.lockAe) else null
        fun update() { flash.isEnabled=flashAvailable && initial.shutterNs==null && !torch.isChecked }
        torch.setOnCheckedChangeListener { _,on->if(on) flash.setSelection(0);update() }
        update()
        read={
            forceUnlock=isoUnlocked
            initial.copy(flash=listOf("off","auto","on")[if(flash.isEnabled) flash.selectedItemPosition else 0],
                torch=torch.isChecked,lockAe=ae?.isChecked ?: initial.lockAe,
                format=if(format==null) settings.format else formats[format.selectedItemPosition])
        }
        shell.decorate(body)
    }
    picker.setSelection(lenses.indexOfFirst { it.key==selected.key }.coerceAtLeast(0))
    populate(selected,settings)
    picker.onItemSelectedListener=object: AdapterView.OnItemSelectedListener {
        var previous=selected.key
        override fun onNothingSelected(parent: AdapterView<*>?)=Unit
        override fun onItemSelected(parent: AdapterView<*>?,view: View?,position: Int,id: Long) { val lens=lenses[position];if(previous!=lens.key) { previous=lens.key;populate(lens,NativeCaptureSettings()) } }
    }
    val dialog=AlertDialog.Builder(activity).setTitle(text("镜头与原生相机","Lenses & native camera")).setView(ScrollView(activity).apply { addView(panel) })
        .setNegativeButton(text("取消","Cancel"),null).setPositiveButton(text("应用","Apply"),null).create()
    dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        runCatching { read() }.onSuccess { value -> dialog.dismiss();apply(lenses[picker.selectedItemPosition],value,forceUnlock) }
            .onFailure { Toast.makeText(activity,it.message,Toast.LENGTH_LONG).show() }
    } };shell.decorate(panel);dialog.show()
}
