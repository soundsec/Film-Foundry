package com.filmfoundry.app.ui

import android.graphics.*
import android.view.View
import android.widget.LinearLayout
import android.widget.Button

enum class GuideTopic(val zh: String,val en: String,val leadZh: String,val leadEn: String) {
    CAPTURE("拍摄","Capture","左右翻页，点名称展开本页款式。单张可先试印，开启后台处理后按快门直接排队。","Swipe to switch pages. Tap a stock to see variants. Proof a sheet or enable background printing to queue it at capture."),
    DEVELOP("冲洗","Develop","拍完后从相机菜单封卷，再到胶卷库打开它。点冲洗方案，左右滑动列表浏览分类，点一行采用。回到准备页确认药浴，再开始冲洗。","Seal the roll from the camera menu and open it in Rolls. In the process chooser, swipe across the list to browse categories and tap a recipe. Check the baths on the preparation screen before starting."),
    VIEW("观片与扫描","View & scan","打开冲洗结果，选一格底片进入扫描。上滑或点按底栏展开调整，拖到所需高度后松手，点按收起看大图。横滑工具正文可翻页；拖动滑钮调整，长按再拖动进入精调，双击可复位。长按照片看初始预览，松手返回。顶部保存会把这次扫描存入软件图库。","Open a development result and pick a frame to scan. Swipe up or tap the bottom bar to open the controls. Release at any height or tap to collapse. Swipe across the tool body to change tools. Drag a slider, hold then drag for fine control, or double-tap to reset. Hold the photo for the initial preview and release to return. Save at the top adds the scan to Library."),
    RESOURCES("资源保留","Storage","想换药浴，保留原卷曝光；想重新调色，保留底片。清理之前先看确认框中的资源类型和数量。","Keep the roll exposures to try another process. Keep the negative to make another scan. Before deleting anything, check the resource type and count in the confirmation."),
    ORGANIZE("浏览整理","Browse","点缩略图看大图，左右滑动换张。双指放大后可拖动查看细节；回到列表，长按缩略图可多选。","Tap a thumbnail to open it and swipe to browse. Pinch to zoom, then drag to inspect. Back in the list, hold a thumbnail to select multiple items.");
    companion object {
        fun forPage(key: String)=when(key) {
            "rolls","roll_detail","develop","settings_recipes" -> DEVELOP
            "roll_batch","scan","viewer" -> VIEW
            "settings_process","settings_tools" -> RESOURCES
            "observe" -> ORGANIZE
            else -> CAPTURE
        }
    }
}

/** Offline, project-drawn diagrams. No external images, live camera frames or stored photos. */
object MobileGuide {
    fun install(shell: MobileShell) {
        var step=0
        val cards=mutableListOf<LinearLayout>()
        val tabs=mutableListOf<Button>()
        var selected=GuideTopic.CAPTURE
        fun show(topic: GuideTopic) {
            selected=topic
            cards.forEachIndexed { i,card -> card.visibility=if(i==topic.ordinal) View.VISIBLE else View.GONE }
            shell.selectEditorTab(tabs,topic.ordinal)
            shell.guideContent.scrollTo(0,0)
        }
        for(topic in GuideTopic.entries) tabs+=shell.editorTab(shell.guideTabs,topic.zh,topic.en) { show(topic) }
        shell.guideContent.turnPage={ delta -> GuideTopic.entries.getOrNull(selected.ordinal+delta)?.let(::show) }
        fun lesson(zh: String,en: String,names: List<Pair<String,String>>,zhText: String,enText: String) {
            val card=shell.card(MobileShell.Page.SETTINGS_GUIDE,zh,en)
            cards+=card
            val labels=names.map { shell.copy(it.first,it.second) }
            val topic=GuideTopic.entries[step]
            val drawing=GuideDiagram.scene(step++,shell.copy("zh","en")=="zh")
            shell.note(card,topic.leadZh,topic.leadEn).textSize=16f
            card.addView(object: View(shell.root.context) {
                val p=Paint(Paint.ANTI_ALIAS_FLAG)
                init { contentDescription=labels.joinToString(" → ") }
                override fun onDraw(c: Canvas) {
                    val scale=minOf(width/360f,height/152f)
                    c.save();c.translate((width-360*scale)/2,(height-152*scale)/2);c.scale(scale,scale)
                    for(mark in drawing) {
                        p.color=GuideDiagram.color(mark.ink,shell.ivory);p.style=Paint.Style.FILL;p.strokeWidth=1.6f
                        when(mark) {
                            is GuideDiagram.Box -> { p.style=if(mark.fill) Paint.Style.FILL else Paint.Style.STROKE;c.drawRoundRect(mark.x,mark.y,mark.x+mark.w,mark.y+mark.h,mark.radius,mark.radius,p) }
                            is GuideDiagram.Circle -> { p.style=if(mark.fill) Paint.Style.FILL else Paint.Style.STROKE;c.drawCircle(mark.x,mark.y,mark.r,p) }
                            is GuideDiagram.Line -> c.drawLine(mark.x,mark.y,mark.x2,mark.y2,p)
                            is GuideDiagram.Label -> {
                                p.typeface=Typeface.create("sans-serif",Typeface.BOLD);p.textAlign=Paint.Align.CENTER;p.textSize=mark.size
                                if(p.measureText(mark.value)>mark.width) p.textSize*=mark.width/p.measureText(mark.value)
                                c.drawText(mark.value,mark.x,mark.y,p)
                            }
                            is GuideDiagram.Triangle -> {
                                val path=Path();path.moveTo(mark.points[0],mark.points[1]);path.lineTo(mark.points[2],mark.points[3]);path.lineTo(mark.points[4],mark.points[5]);path.close();c.drawPath(path,p)
                            }
                        }
                    };c.restore()
                }
            },LinearLayout.LayoutParams(-1,shell.dp(152)))
            shell.explanation(card,"操作细节","More details") { shell.note(it,zhText,enText) }
        }
        lesson("01 · 拍摄","01 · Capture",listOf("装卷" to "Load","曝光" to "Expose","过片" to "Advance"),
            "点页头可直达胶卷或任一材料页，也可左右滑动翻页。拍立得与撕拉片分盒计数。点「卸盒」确认后可换款，剩余片作废。点材料名称展开横向选材栏。在拍摄页选好镜头、采集格式和尺寸、画幅、框线与出片选项，点「拍摄」核对设置。画幅默认 4∶3。取景时，快门左侧可切换支持换款的材料，右侧滑钮切换框线。单张可先试印再保存，也可开后台处理，快门恢复即可继续拍。设置里的「材料预览图」可换标靶、红果绿叶或自己的图片。银版显影后点「银版观片」，倾斜手机或手动拖动。保存后可在图库照片的更多菜单重开。\n胶卷页区分当前在机胶卷、机身设置与下一卷默认值。当前卷的材料与规格已锁定；颗粒、老化和片边只影响新装卷。「默认拍摄模式」可选简易或专业。简易模式自动设置 ISO 与快门，可调 EV、白平衡及测光。专业模式另有 Auto、S 和 M 档。先选材料和规格，再进入横向取景。手动过片时，拍完快门会锁住：过片拍下一格，或用多曝上弦继续曝光当前格。未拍完可退出，下次继续。\n按住 EV 或快门上下滑，倍率左右滑。双击按钮复位。专业模式按住左栏对焦格直接上下滑，上近下远，松手保留。轻点可展开竖向对焦环，双击对焦格恢复 AF。取景中点击对焦测光、双指缩放。首次横屏有短暂手势提示，点按收起提示，右侧滑钮菜单中的「取景帮助」可重开。",
            "Tap the page title to jump to film or any sheet family, or swipe between pages. Instant and peel-apart packs count separately. Unload discards the remaining sheets so you can change stock. Tap the stock name to browse variants. Choose the lens, format, capture size, aspect ratio (4:3 by default), guides and print options. Tap Shoot to review. In the finder, the left button switches compatible stocks and the right button changes guides. Proof before saving or queue shots with Background print. Change the sample in Settings → Material previews. For a silver plate, tap View silver plate and tilt or drag. Reopen it from the saved photo’s More menu.\nThe roll page separates the loaded roll, camera settings and next-roll defaults. Material and format stay frozen; grain, aging and edge defaults affect new rolls only. In Default shooting mode, choose Simple for auto ISO and shutter with EV, white balance and metering controls. Pro adds Auto, S and M. Choose stock and format, then shoot in landscape. With manual advance, the shutter locks after capture: Advance moves to the next frame; Multi re-cocks this frame. Leave and resume anytime.\nSlide vertically on EV or shutter and horizontally on zoom. Double-tap to reset. In Pro, slide up on Focus for near or down for far. Release to keep focus. Tap to show the vertical ring. Double-tap Focus to restore AF. Tap the finder to meter/focus; pinch to zoom. A brief guide appears on the first landscape visit; tapping only closes it. Reopen Finder help from the sliders on the right.")
        lesson("02 · 冲洗","02 · Develop",listOf("封卷" to "Seal","选药液" to "Baths","底片" to "Negative"),
            "拍摄菜单封卷后，到胶卷库打开这一卷。先选工艺并查看顺序和预期底片；药浴条件、事故、追加片基漂白和扫描保存从准备页分别进入。打开「自由冲洗台」选一浴再编辑，或从工序页进入共用条件；系统返回先回上一层。交叉冲洗会与材料产生不同反应；支持的手机可主动记录摇晃。单浴点「完成」更新草稿，外层「应用到本次冲洗」才带回准备页。离开外层有未应用修改时，可选应用并返回、放弃修改或继续编辑；应用无效时保留草稿。每次冲洗保留独立底片，完成后可查看数量、观片、扫描或导出。",
            "Seal from the camera menu, then open the roll in Rolls. Choose a process and review its order and expected film. Preparation opens bath conditions, incidents, additional base bleaching and scan/save as child pages. In Free processing, select a bath to edit it or open shared conditions from the sequence; system Back goes up a level. Cross-processing reacts with the stock; supported phones can record agitation. Done in a bath updates the draft; Apply to this development returns it to preparation. Leaving with pending changes offers Apply & return, Discard, or Keep editing; invalid settings keep the draft open. Completion shows counts with viewing, scanning and export entries.")
        lesson("03 · 观片与扫描","03 · View and scan",listOf("底片" to "Negative","扫描" to "Scan","照片" to "Photo"),
            "灯台保留底片原极性，旁边「灯光」可调亮度和色温。选择「实景透射」可透过底片看相机画面。握稳后勾选「浮雕」，向任意方向轻倾约 3° 至 5° 观察反光。回到起始角度恢复纯透射。点 ↻ 将当前姿态设为正视。「正像投射」将负片转成正像。点按或上滑「扫描调整」展开抽屉，下滑收起即可看大图。先在「底片」选扫描风格，再调光源、明暗（增益／对比度）、归一化、饱和度和曲线；修改后显示风格名与「自定义」。去片基和反相由最终底片自动匹配，也可手动开关，切换风格不改变它们。新版扫描光源曝光独立于自动定标：反相时EV降低更亮，不反相时EV升高更亮；明暗增益始终同向。预览角落的直方图可用顶部工具栏按钮开关，显示当前成片预览的亮度与RGB分布；顶部保存生成软件图库照片，并保留当前编辑；撤销／重做可退回调整。风格可连续试选，取消恢复原状。照片菜单的「继续调整」从本照片保存参数开始；「输出」中可刷新或扫描本批。冲洗批次可「调整扫描参数」后扫描单张或本批。照片可导出文件；「保存投射到相册」写入手机相册。",
            "Light table preserves film polarity. Use Light to adjust brightness and temperature. Choose Scene transmission to look through the film. Hold steady and enable Relief. Tilt 3–5° in any direction to see reflections. Return to the starting angle for pure transmission. Tap ↻ to set a new starting angle. Positive projection interprets negatives as positives. Tap or swipe up on Scan controls to open the drawer. Release at any height or tap to collapse. Choose a style under Film, then adjust light, tone (gain/contrast), normalization, saturation and curves; edited style parameters add Custom to its name. Final film sets base correction and inversion automatically; override either switch independently. Style changes keep both. New scans calibrate at neutral light exposure: lower Light EV brightens inverted scans; higher EV brightens non-inverted scans. Gain always brightens in the same direction. The histogram button in the top toolbar toggles a corner overlay of brightness and RGB distributions from the displayed output preview. Save at the top creates a Library photo and keeps this edit open; Undo/Redo reverse edits. Try styles repeatedly, then cancel to restore the opening state. Continue editing on a saved photo restores its settings. Output contains Refresh and Scan batch. A development batch offers Adjust scan settings for one frame or the batch. Export saves a file; Save projection to gallery writes to the phone gallery.")
        lesson("04 · 三层资源","04 · Three resource layers",listOf("曝光" to "Exposure","底片" to "Negative","照片" to "Photo"),
            "删除胶卷会从列表移除这一卷，并删除整卷拍摄原片和潜影。底片与照片可逐张管理，删除其中一层不连带删除其他层。保留曝光可重新冲洗，保留底片可重新扫描；上游已删会提示缺失，已有照片仍能看。删除无法撤销，请核对确认框。",
            "Delete roll removes it from the list along with all captures and latents. Negatives and photos can be managed individually; deleting one layer keeps the others. Retained exposures can be developed again; negatives can be rescanned. Missing sources are reported while existing photos remain viewable. Deletion cannot be undone.")
        lesson("05 · 浏览与整理","05 · Browse and organize",listOf("长按" to "Hold","勾选" to "Select","管理" to "Manage"),
            "长按胶卷或缩略图进入多选，也可点「选择」。勾选可跨分页保留；全选针对当前筛选范围。删除前会显示数量和保留范围，返回键先退出选择。照片左右滑动切换，双指或双击缩放；放大时拖动查看细节。",
            "Hold a roll or thumbnail, or tap Select. Selection persists across pages; Select all uses the current filter. Deletion confirms the count and retained layers. Back exits selection first. Swipe photos to browse; pinch or double-tap to zoom, then drag to inspect.")
        for(card in cards) shell.action(card,"返回刚才的页面","Back to what I was doing") { shell.back() }
        shell.onHelpRequested={ from ->
            if(shell.selected!=MobileShell.Page.SETTINGS_GUIDE) shell.select(MobileShell.Page.SETTINGS_GUIDE)
            show(GuideTopic.forPage(from.key))
        }
        show(GuideTopic.CAPTURE)
    }
}
