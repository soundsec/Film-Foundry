package com.filmfoundry.app.ui

/** Vocabulary only. Program selection and reaction predictions come from workflow inspection. */
object ProcessPresentation {
    fun result(inspection: com.filmfoundry.workflow.RecipeDrafts.ProcessInspection,copy: (String,String)->String): String {
        if(!inspection.variableImage) return copy("可能没有可辨认影像","May leave no recognizable image")
        val colour="dye" in inspection.components
        val image=when {
            colour && inspection.positive -> copy("彩色正像","Color positive")
            colour -> copy("彩色负像","Color negative")
            inspection.positive -> copy("黑白正像","B&W positive")
            else -> copy("黑白负像","B&W negative")
        }
        return image + if(colour && "metallic_silver" in inspection.components) copy(" · 留银"," · retained silver") else ""
    }
    fun action(key: Any?,copy: (String,String)->String)=when(key) {
        "develop_silver"->copy("黑白显影","Silver development")
        "develop_color"->copy("彩色显影","Color development")
        "activate_remaining_halide"->copy("反转激活","Reversal activation")
        "bleach_silver"->copy("银影漂白","Silver bleach")
        "fix_halide"->copy("定影","Fixing")
        "remove_silver"->copy("去除银影","Remove silver")
        "destroy_dye"->copy("染料损伤","Dye loss")
        "bleach_mask_dye"->copy("片基色罩漂除","Base-mask bleach")
        "remove_auxiliary"->copy("去除附加层","Remove auxiliary layer")
        else->key?.toString().orEmpty()
    }
    fun program(key: String?,copy: (String,String)->String)=when(key) {
        "color_negative"->copy("彩色负片工艺","Color negative process")
        "bw_negative"->copy("黑白负片工艺","B&W negative process")
        "color_reversal"->copy("彩色反转工艺","Color reversal process")
        "bw_reversal"->copy("黑白反转工艺","B&W reversal process")
        "color_negative_bleach_bypass"->copy("彩色负片工艺 · 留银","Color negative · retain silver")
        "custom"->copy("自由药浴组合","Custom bath sequence")
        else->copy("自动匹配胶卷","Match this film")
    }
}
