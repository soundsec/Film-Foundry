package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.content.Intent
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.Button
import android.widget.CheckBox
import android.content.Context
import com.filmfoundry.workflow.SheetSize
import android.widget.Spinner
import android.widget.TextView
import com.filmfoundry.platform.NativeCameraCatalog.Lens
import com.filmfoundry.workflow.ExperimentalMaterialShot.Choice
import com.filmfoundry.workflow.StillResolutionPlan
import com.filmfoundry.workflow.SheetAspect

internal data class SheetCameraSetup(val lensKey: String,val format: String,val size: Pair<Int,Int>,val automatic: Boolean,
    val aspect: SheetAspect=SheetAspect.FOUR_THREE) {
    fun attach(intent: Intent)=intent.putExtra("lens",lensKey).putExtra("format",format)
        .putExtra("width",size.first).putExtra("height",size.second).putExtra("automatic",automatic)
        .putExtra(SheetAspect.KEY,aspect.id)

    companion object {
        fun read(intent: Intent): SheetCameraSetup? {
            val lens=intent.getStringExtra("lens") ?: return null
            val format=intent.getStringExtra("format") ?: return null
            return SheetCameraSetup(lens,format,intent.getIntExtra("width",0) to intent.getIntExtra("height",0),
                intent.getBooleanExtra("automatic",false),SheetAspect.stored(intent.getStringExtra(SheetAspect.KEY)))
        }
    }
}

/** Values are edited on the stock page. Only the confirmation commits a new box. */
internal class SheetSetupPanel(context: Context,private val shell: MobileShell) : LinearLayout(context) {
    private fun t(zh:String,en:String)=shell.copy(zh,en)
    private fun label(size:Pair<Int,Int>)="${size.first} × ${size.second}"
    private val prefs=context.getSharedPreferences("sheet_camera",Context.MODE_PRIVATE)
    private val output=context.getSharedPreferences("sheet_output",Context.MODE_PRIVATE)
    private val guides=context.getSharedPreferences("capture_conditions",Context.MODE_PRIVATE)
    private var lenses=emptyList<Lens>()
    private var stock: Choice?=null
    private var loaded: SheetBox?=null
    // Keep an unconfirmed plan with its own family. A new pack never inherits an old draft.
    private data class Draft(val box:SheetBox?,val lens:String?,val format:String,val fixed:String?,
                             val aspect:SheetAspect,val capacity:Int)
    private val drafts=mutableMapOf<String,Draft>()
    private val Choice.scope get()=if(usesPack) "$familyId:" else ""
    private fun stored(key:String)=prefs.getString(stock?.scope.orEmpty()+key,prefs.getString(key,null))
    private fun currentAspect()=SheetAspect.entries.getOrNull(ratio.selectedItemPosition) ?: SheetAspect.FOUR_THREE
    private fun selectedFixed()=plans.getOrNull(precision.selectedItemPosition)?.takeUnless { it.automatic }?.size?.let(::label)
    private var rememberedFixed:String?=null
    private var plans=emptyList<SheetCameraSetup>()
    private var preferredKey=prefs.getString("lens",null)
    private var format=prefs.getString("format","jpeg") ?: "jpeg"
    private val edges=listOf(1280,SheetSize.DEFAULT_EDGE,SheetSize.MAX_EDGE)
    private var edge=output.getInt("edge",SheetSize.DEFAULT_EDGE).takeIf { it in edges } ?: SheetSize.DEFAULT_EDGE
    private val keep=CheckBox(context).apply { isChecked=true }
    private fun items(labels: List<String>)=ArrayAdapter(context,android.R.layout.simple_spinner_item,labels).apply {
        setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
    }
    private fun row(label:String,control:View):LinearLayout {
        val row=LinearLayout(context).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        val caption=TextView(context).apply { text=label;setTextColor(shell.ink);textSize=14f }
        row.addView(caption,LayoutParams(shell.dp(98),-2))
        control.contentDescription=label
        row.addView(control,LayoutParams(0,shell.dp(48),1f))
        addView(row,LayoutParams(-1,-2))
        return row
    }
    private val lensPicker=Spinner(context)
    private val bar=CaptureFormatBar(context,shell) { format=it;refresh() }
    private val precision=Spinner(context)
    private val ratio=Spinner(context)
    private val capacity=Spinner(context)
    private val packRow:LinearLayout
    private fun buttons(names:List<String>,initial:Int,onPick:(Int)->Unit):LinearLayout {
        val row=LinearLayout(context)
        for((i,name) in names.withIndex()) {
            val pick=Button(context).apply {
                text=name;tag="editor_tab";shell.styleButton(this)
                isSelected=i==initial
                setPadding(shell.dp(3),0,shell.dp(3),0)
                setSingleLine(true)
                setAutoSizeTextTypeUniformWithConfiguration(10,14,1,android.util.TypedValue.COMPLEX_UNIT_SP)
                setOnClickListener {
                    for(j in 0 until row.childCount) row.getChildAt(j).isSelected=j==i
                    onPick(i)
                }
            }
            row.addView(pick,LayoutParams(0,shell.dp(48),1f).apply { if(i>0) marginStart=shell.dp(4) })
        }
        return row
    }
    private val guideNames=listOf(t("简洁","Simple"),t("中心","Center"),t("黄金","Golden"),t("三分","Thirds"))
    private var style=guides.getString("viewfinder_style","golden")?.takeIf { it in OpticalFinderGeometry.styles } ?: "golden"
    private val guideButtons=buttons(guideNames,OpticalFinderGeometry.styles.indexOf(style)) { i ->
        style=OpticalFinderGeometry.styles[i]
        guides.edit().putString("viewfinder_style",style).apply()
    }
    private val edgeButtons=buttons(edges.map { it.toString() },edges.indexOf(edge)) { i ->
        edge=edges[i]
        output.edit().putInt(stock?.scope.orEmpty()+"edge",edge).apply()
    }
    init {
        orientation=VERTICAL
        row(t("镜头","Lens"),lensPicker)
        row(t("采集格式","Format"),bar)
        row(t("采集尺寸","Capture size"),precision)
        ratio.adapter=items(SheetAspect.entries.map { if(it==SheetAspect.ORIGINAL)t("原始画幅","Full sensor") else it.id })
        ratio.setSelection(SheetAspect.stored(prefs.getString(SheetAspect.KEY,SheetAspect.FOUR_THREE.id)).ordinal)
        row(t("画幅比例","Aspect ratio"),ratio)
        packRow=row(t("每盒张数","Pack size"),capacity)
        row(t("框线","Guides"),guideButtons)
        addView(TextView(context).apply {
            text=t("出片长边上限（像素）","Maximum print edge (px)")
            setTextColor(shell.ink);textSize=14f;setPadding(0,shell.dp(6),0,shell.dp(3))
        })
        addView(edgeButtons)
        addView(keep,LayoutParams(-1,-2))
        shell.decorate(keep)
        lensPicker.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?)=Unit
            override fun onItemSelected(parent: AdapterView<*>?,view:View?,position:Int,id:Long) {
                val key=lenses.getOrNull(position)?.key ?: return
                if(key!=preferredKey){preferredKey=key;refresh()}
            }
        }
        bar.bind(emptyList(),null)
    }
    fun cameras(available:List<Lens>,initial:String?) {
        if(available.isEmpty()) return
        lenses=available
        val wanted=preferredKey
        val lens=lenses.firstOrNull { it.key==wanted } ?: lenses.firstOrNull { it.key==initial } ?: lenses.first()
        preferredKey=lens.key
        lensPicker.adapter=items(lenses.map { it.label(shell.words.chineseFallback) })
        lensPicker.setSelection(lenses.indexOf(lens))
        refresh()
    }
    fun bind(choice:Choice,pack:SheetBox?) {
        val changed=choice.familyId!=stock?.familyId || loaded!=pack
        if(changed) stock?.let { old ->
            drafts[old.scope]=Draft(loaded,preferredKey,format,if(plans.isEmpty()) rememberedFixed else selectedFixed(),
                currentAspect(),capacity.selectedItemPosition)
        }
        if(choice.id!=stock?.id) keep.isChecked=true
        stock=choice
        keep.text=if(choice.pairedNegative)t("保留母版和回收负片","Keep master and recovered negative") else t("保留材料母版","Keep material master")
        val stored=guides.getString("viewfinder_style","golden")
        if(stored!=null && stored in OpticalFinderGeometry.styles) style=stored
        for(i in 0 until guideButtons.childCount) guideButtons.getChildAt(i).isSelected=OpticalFinderGeometry.styles[i]==style
        if(!changed) return
        loaded=pack
        val draft=drafts[choice.scope]?.takeIf { it.box==pack }
        val committed=pack?.setup
        format=draft?.format ?: committed?.format ?: stored("format") ?: "jpeg"
        preferredKey=draft?.lens ?: committed?.lensKey ?: stored("lens")
        rememberedFixed=when {
            draft!=null -> draft.fixed
            committed!=null -> if(committed.automatic) null else label(committed.size)
            else -> stored("fixed")
        }
        plans=emptyList()
        val defaultAspect=SheetAspect.stored(stored(SheetAspect.KEY) ?: SheetAspect.FOUR_THREE.id)
        ratio.setSelection((draft?.aspect ?: committed?.aspect ?: defaultAspect).ordinal)
        edge=output.getInt(choice.scope+"edge",output.getInt("edge",SheetSize.DEFAULT_EDGE))
            .takeIf { it in edges } ?: SheetSize.DEFAULT_EDGE
        for(i in edges.indices) edgeButtons.getChildAt(i).isSelected=edges[i]==edge
        packRow.visibility=if(choice.usesPack && pack==null) VISIBLE else GONE
        capacity.adapter=items(listOf("8","10"))
        capacity.setSelection(draft?.capacity ?: if(choice.defaultPackSize==8) 0 else 1)
        if(lenses.isNotEmpty()) {
            val i=lenses.indexOfFirst { it.key==preferredKey }.coerceAtLeast(0)
            preferredKey=lenses[i].key
            lensPicker.setSelection(i);refresh()
        }
    }
    private fun refresh() {
        val lens=lenses.firstOrNull { it.key==preferredKey } ?: return
        // Only the capture-size policy is frozen after exposure. Max follows both lens and format.
        val locked=loaded?.takeIf { it.pack.remaining<it.pack.capacity }?.setup
        val fixed=locked?.takeUnless { it.automatic }?.size
        val available=lens.compatibleFormats(fixed)
        if(format !in available && available.isNotEmpty()) format=available.first()
        bar.bind(available,format.takeIf { it in available })
        val sizes=lens.outputs(format).distinct().sortedByDescending { it.first.toLong()*it.second }
        val chosen=runCatching { StillResolutionPlan.forLens(fixed,sizes,null,fixed==null) }.getOrNull()
        if(plans.isNotEmpty()) rememberedFixed=selectedFixed()
        plans=when {
            chosen==null -> emptyList()
            locked!=null -> listOf(locked.copy(lensKey=lens.key,format=format,size=chosen))
            else -> listOf(SheetCameraSetup(lens.key,format,chosen,true))+sizes.map { SheetCameraSetup(lens.key,format,it,false) }
        }
        precision.adapter=items(plans.map {
            (if(it.automatic)t("最大 · ","Max · ") else "")+label(it.size)
        }.ifEmpty { listOf(t("不支持，请换镜头","Change lens")) })
        precision.setSelection(plans.indexOfFirst { !it.automatic && label(it.size)==rememberedFixed }.coerceAtLeast(0))
        precision.isEnabled=plans.size>1
    }
    fun confirm(choice:Choice,selection:SheetSelection,start:(SheetCameraSetup,SheetBox?,Int,Boolean)->Unit) {
        if(stock?.id!=choice.id) return
        val aspect=SheetAspect.entries.getOrNull(ratio.selectedItemPosition) ?: return
        val plan=plans.getOrNull(precision.selectedItemPosition)?.copy(aspect=aspect)
        if(plan==null) { shell.status.text=t("不支持此格式或尺寸，请换镜头","Unsupported format or size. Change lens.");return }
        val expected=loaded
        val size=if(choice.usesPack && expected==null) capacity.selectedItem.toString().toInt() else null
        val keepMaster=keep.isChecked
        val summary=listOfNotNull(
            lensPicker.selectedItem.toString(),
            t("采集","Capture")+" · "+shortFormat(plan.format)+" · "+label(plan.size),
            ratio.selectedItem.toString()+" · "+guideNames[OpticalFinderGeometry.styles.indexOf(style)],
            size?.let { t("每盒张数","Pack size")+" · "+it },
            loaded?.let { t("本盒剩余 ","Remaining in pack ")+"${it.pack.remaining} / ${it.pack.capacity}" },
            t("出片长边上限（像素）","Maximum print edge (px)")+" · "+edge,
            if(keepMaster) keep.text.toString() else if(choice.pairedNegative)t("仅正片，不保留负片","Positive only, no negative") else t("仅成片，不保留母版","Photo only, no master"),
            if(selection.inverted(choice)) t("初始曝光反相","Invert exposure") else null,
            if(selection.background(choice))t("后台处理","Background print") else t("前台试印","Manual proof")
        )
        AlertDialog.Builder(context).setTitle(t(choice.zh,choice.en)).setMessage(summary.joinToString("\n"))
            .setNegativeButton(android.R.string.cancel,null)
            .setPositiveButton(if(size!=null)t("装盒拍摄","Load pack") else t("进入取景","Open camera")) { _,_ ->
                if(stock?.id!=choice.id) return@setPositiveButton
                val box=if(choice.usesPack) SheetBox.prepare(context,choice,plan,expected,size) else null
                if(choice.usesPack && box==null) {
                    shell.capturePages.restoreSelection()
                    android.widget.Toast.makeText(context,t("片盒已变化，请重新确认","Pack changed. Check again."),android.widget.Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val key=choice.scope
                prefs.edit().putString(key+"lens",plan.lensKey).putString(key+"format",plan.format)
                    .putString(key+SheetAspect.KEY,aspect.id).putString(key+"fixed",if(plan.automatic) "" else label(plan.size)).apply()
                start(plan,box,edge,keepMaster)
            }.show()
    }
}
