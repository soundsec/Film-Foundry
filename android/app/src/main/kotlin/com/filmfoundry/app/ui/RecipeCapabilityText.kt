package com.filmfoundry.app.ui

import com.filmfoundry.workflow.PhoneRecipeCapabilities
import com.filmfoundry.workflow.Roll

/** The coating belongs to the sealed roll. A later import may only change its process. */
internal fun developmentInputs(roll: Roll, recipe: Map<String, Any?>) =
    mapOf("film" to roll.filmRecipe, "develop" to recipe["develop"])

internal fun unsupportedSettings(recipe: Map<String, Any?>, stage: PhoneRecipeCapabilities.Stage) =
    PhoneRecipeCapabilities.inspect(recipe, stage).entries.filter {
        it.status == PhoneRecipeCapabilities.Status.UNSUPPORTED && it.path != "film.halation_strength"
    }

internal fun requirePhoneStage(shell: MobileShell, recipe: Map<String, Any?>, stage: PhoneRecipeCapabilities.Stage) {
    val blocked = unsupportedSettings(recipe, stage)
    require(blocked.isEmpty()) { capabilityText(shell, PhoneRecipeCapabilities.Report(blocked)) }
}

internal fun capabilityText(shell: MobileShell,report: PhoneRecipeCapabilities.Report): String {
    val warnings=report.warnings
    if(warnings.isEmpty()) return ""
    val labels=mapOf(
        "film_border" to ("桌面片边制备" to "Desktop film border"),
        "halide_pattern" to ("空间涂布与预曝光" to "Patterned coating and pre-exposure"),
        "coating_stack" to ("分层乳剂与染料" to "Coating stack and dyes"),
        "coating_program" to ("逐层冲洗工序" to "Layer-specific processing"),
        "form_emulsion_geometry" to ("冲洗干层几何" to "Dry emulsion geometry"),
        "relief_response" to ("乳剂起伏响应" to "Film relief response"),
        "capture_geometry" to ("扫描光路" to "Capture geometry"),
        "reflection_lighting" to ("反射照明方式" to "Reflection lighting"),
        "film_optics" to ("平行片光学模型" to "Parallel-slab optics"),
        "scan_fixed_range" to ("固定黑白位" to "Fixed black and white levels"),
        "material_role" to ("介质选片" to "Material role"),
        "sensor_gain_ev" to ("扫描器增益" to "Scanner gain"),
        "stray_light_fraction" to ("杂散光" to "Stray light"),
        "dark_signal" to ("暗信号" to "Dark signal"),
        "readout_bits" to ("传感器读出位深" to "Sensor readout depth"),
        "emulsion_relief" to ("乳剂浮雕（平行片定向或均匀光）" to "Relief (directional or diffuse slab)"),
        "reflection_lights" to ("反射灯位（最多四盏点灯或条灯）" to "Reflection lamps (up to four points or strips)"),
        "base_reference_space" to ("片底读数空间" to "Base reference space"),
        "base_sample_rect" to ("旧版片底选区，请改用 RGB 取样" to "Legacy base region, use an RGB sample"),
        "solution" to ("自定义工作液" to "Custom bath solution"),
        "duration_seconds" to ("曝光时长与互易律" to "Exposure duration and reciprocity"),
        "lens_filter" to ("镜前可见光滤镜" to "Visible-light lens filter"),
        "carbon_backing" to ("碳背层状态" to "Carbon backing state"),
        "time_response" to ("材料时效响应" to "Material time response"),
        "process_steps" to ("逐浴工艺步骤" to "Ordered process steps"),
        "process_events" to ("浴间事故与表面处理" to "Process events and surface treatments"),
        "bath_overrides" to ("逐浴条件覆盖" to "Per-bath overrides"),
        "effect_intent" to ("效果期望映射" to "Effect intent mapping"),
        "latent_wait" to ("潜影等待" to "Latent waiting"),
        "post_process_light" to ("处理后受光" to "Post-process light"),
        "formation_history_model" to ("桌面局部形成史" to "Desktop local formation history"),
        "dir_material_response_matrix" to ("DIR 层间响应" to "DIR interlayer response"),
        "development_adjacency_strength" to ("首显邻接" to "Development adjacency"),
        "light_piping_strength" to ("片基光导" to "Base light piping"),
        "silver_grain_strength" to ("独立银粒" to "Separate silver grain"),
        "emulsion_highlight_spread_strength" to ("乳剂层间高光扩散" to "Emulsion highlight spread"),
        "halation_strength" to ("所选 Halation 模型" to "Selected halation model"),
        "negative_channel_matrix" to ("负片通道矩阵" to "Negative channel matrix"),
        "negative_channel_gamma" to ("负片通道 Gamma" to "Negative channel gamma"),
        "print_gamma" to ("印相 Gamma" to "Print gamma"),
        "print_color_bias" to ("印相通道增益" to "Print channel gain"),
        "print_color_shift" to ("印相颜色偏移" to "Print color shift"),
        "highlight_color_bias" to ("高光通道增益" to "Highlight channel gain"))
    val blocked=warnings.filter { it.status==PhoneRecipeCapabilities.Status.UNSUPPORTED }
    val actions=buildList {
        if(blocked.any { it.path=="film.halide_pattern" })
            add(shell.copy("手机支持基础遮涂与最多四盏点灯或条灯。复杂制备请保留原码在桌面处理。",
                "Use basic masks and up to four point or strip lamps. Keep the original code for complex desktop designs."))
        if(blocked.any { it.path=="film.coating_stack" })
            add(shell.copy("请在桌面形成该材料，或在装卷时选择手机材料。", "Form this stock on desktop or choose a phone stock when loading."))
        if(blocked.any { it.path=="film_border" })
            add(shell.copy("请关闭片边或换用手机排版。", "Disable the border or use a phone layout."))
        if(blocked.any { it.path.startsWith("develop.") })
            add(shell.copy("冲洗前请选择手机工艺。", "Select a phone process before developing."))
        if(blocked.any { it.path.startsWith("scanner.") })
            add(shell.copy("请在「导入与分享配方」中选择「改用手机扫描预设」。", "Open Import & share recipes and choose a phone scanner."))
    }
    val heading=if(actions.isEmpty()) shell.copy("手机版支持提醒","Phone capability notes") else
        shell.copy("以下设置需要桌面处理，原码可保留和转发。", "These settings require desktop processing. You can keep and forward the original code.")
    return (listOf(heading)+actions+warnings.map { entry ->
        val key=entry.path.substringAfterLast('.');val label=labels[key]?.let { shell.copy(it.first,it.second) } ?: key
        label+when(entry.status) {
            PhoneRecipeCapabilities.Status.UNSUPPORTED -> shell.copy("（手机不支持）"," (unsupported on phone)")
            PhoneRecipeCapabilities.Status.OMITTED -> shell.copy("（轻量形成中省略，设置已保留）"," (omitted in lightweight formation, setting retained)")
            else -> shell.copy("（仅保留参数）"," (parameters retained)")
        }
    }).joinToString("\n")
}
