"""桌面工作台的页面。

导航、各组控件和预览显示在这里。配方状态、批处理和任务线程在
`run_darkroom_gui.DarkroomPanel`。两边都不另写一套形成公式。
图库、各材料工序、观察和配置编辑器由同一工作区承载。
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
import sys
import zipfile
from threading import Thread

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import numpy as np
from film_foundry.tools import run_darkroom_gui as legacy
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets, ui, literal_caption
from film_foundry.ui.status_label import reserve_when_hidden
from film_foundry.ui.action_icons import IconButton
from film_foundry.ui.curve_editor import CurveEditor, text
from film_foundry.ui.i18n import tr, current_language, language_options, language_label
from film_foundry.ui.preferences import load_preferences, save_preferences
from film_foundry.ui.theme import current_theme, apply_theme, colors, THEME_KEYS
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.comparison_view import ComparisonView
from film_foundry.ui.color_mixer import ColorMixerEditor
from film_foundry.ui.histogram import Histogram, display_bins
from film_foundry.ui.workflow_text import (
    material_polarity_label, seed_strategy_labels, seed_strategy_label,
    light_leak_template_labels, light_leak_template_label,
    imprint_style_label, imprint_side_label,
)


class DesktopPanel(legacy.DarkroomPanel):
    """New presentation over the same state, configuration and task lifecycle."""
    PREVIEW_EDGE = 900
    PREVIEW_DEBOUNCE_MS = 350

    # Physical stock properties used directly by the exposure engine.
    _optical_stock_fields = ("halation_threshold", "halation_strength", "halation_gradient_suppression",
                             "emulsion_mtf_strength", "digital_artifact_suppression")

    def _show_stock_optics(self, film):
        from film_foundry.core.media import stock_reflection_only
        self._stock_reflective = stock_reflection_only(film)
        self._stock_pattern = film.halide_pattern
        for name in self._optical_stock_fields:
            getattr(self, name).set(getattr(film, name))
        if hasattr(self, 'apply_ei_button'):
            self._show_recommended_ei(film)

    def _show_recommended_ei(self, film):
        ev = film.recommended_capture_ev
        button = self.apply_ei_button
        # The numeric EV entry also supports values outside the slider's quick range.
        limits = np.finfo(np.float32)
        available = ev is not None and math.log2(limits.smallest_subnormal) <= ev <= math.log2(limits.max)
        button.setEnabled(available)
        button.setProperty('exposure_ev', ev if available else None)
        if ev is None:
            button.setText(text('材料未登记推荐 EI', 'No recommended EI for this stock'))
        else:
            button.setText(text('按推荐 EI {ei:g} 补正（{ev:+.2f} EV）',
                                'Set exposure for EI {ei:g} ({ev:+.2f} EV)').format(ei=film.recommended_ei, ev=ev))
        button.setToolTip(text('以 EI 64 为基准，替换当前曝光补偿。应用后可继续微调。',
                               'Replace the exposure EV relative to EI 64. You can then fine-tune it.')
                          if ev is None or available else text('曝光倍率超出数值范围。', 'Exposure factor outside the representable range.'))

    def _apply_recommended_ei(self):
        ev = self.apply_ei_button.property('exposure_ev')
        if ev is not None:
            self.exposure_ev.set(ev)

    def __init__(self):
        self._storage_book = None
        stock = legacy.DarkroomConfig().film
        for name in self._optical_stock_fields:
            setattr(self, name, ui.FloatValue(value=getattr(stock, name)))
        self._workspace_layout=load_preferences().get("workspace_layout","compact")
        self._scan_advanced=load_preferences().get('scan_advanced',False)
        self._material_windows={}
        preview_options = load_preferences().get('preview_options', {})
        for key, name, allowed in [('edge', 'PREVIEW_EDGE', (480,640,900,1200,1600)),
                                   ('debounce','PREVIEW_DEBOUNCE_MS',(100,200,350,500,800))]:
            if preview_options.get(key) in allowed:
                setattr(self, name, preview_options[key])
        from film_foundry.app.desktop_settings import initialize_compute, load_settings
        settings = load_settings()
        initialize_compute(settings)
        last_batch = settings.get("last_interrupted_batch")
        self._resume_record = Path(last_batch) if isinstance(last_batch,str) and Path(last_batch).is_file() else None
        self._frame_exposure_offsets={}
        self._preparation_preset=None
        self._selected_photos=[]
        self._active_roll=None
        self._expert_operating_mode='expected'
        self._principle_chemistry=None
        self.effect_intent_enabled=ui.BoolValue(value=True)
        self.link_scanner=ui.BoolValue(value=True)
        self.auto_develop=ui.BoolValue(value=True)
        self._applying_recommendations=False
        self._legacy_effect_controls=False
        self._effect_intent_model='process_effect_intent_v3'
        self._result_index_errors=[]
        self._embedded_editor_keys=set()
        self.layout_memory=None
        self._settings_dialog=None
        self._section_states={}
        self._task_serial=0
        self._close_after_process=False
        self._workspace_exit_pending=False
        self._workspace_io_busy=False
        self._latest_output=None
        self._film_task_context=None
        self._film_task_context_key=None
        self._scan_version_path=None
        self._task_stage=None
        self._preview_state_kind="empty"
        self._auto_preview_ready = False
        self._preview_revision = 0
        self._active_preview_revision = -1
        self._preview_cancel = None
        self._job_preview = False
        self._rerender_mode = False
        self._preview_omissions = ""
        self._dragging_preview = False
        self._active_coarse = False
        self._preview_pending = False
        self._quiet_auto_preview = False
        self._preview_activity_visible = False
        self._preview_error_detail = ""
        self.auto_preview = ui.BoolValue(value=load_preferences().get("auto_preview", True))
        from film_foundry.ui.control_reset import ControlResets
        self.control_resets=ControlResets(self._preview_edited)
        from film_foundry.app.camera_profile import CameraProfileStore
        self._camera_profile = CameraProfileStore()
        self._coating_choices = {"layered_response": False, "independent_coating_grain": False}
        super().__init__()
        self._recipe_base=self._config()
        self._recipe_base.film_border.imprint_font='seven_segment_narrow'
        self.control_resets.capture()
        for variable in (self.fast_mode, self.quality_mode):
            variable.trace_add('write', lambda *_: self.root.after(0, self._refresh_formation_status))
        self.enable_grain.trace_add('write', lambda *_: self._sync_coating_execution())
        self._refresh_formation_status()
        self._preview_timer = QtCore.QTimer(self.root.qt)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._run_auto_preview)
        self._preview_activity_timer = QtCore.QTimer(self.root.qt)
        self._preview_activity_timer.setSingleShot(True)
        self._preview_activity_timer.setInterval(600)
        self._preview_activity_timer.timeout.connect(self._show_preview_activity)
        self._auto_preview_ready = True
        for name in ('develop_time','develop_temperature','developer_concentration','agitation','push','chemical_stain','uneven_development','reticulation_strength','silver_plating','dye_damage_strength','silver_retention'):
            getattr(self,name).trace_add('write',lambda *_:self._mark_manual_development())
        from film_foundry.ui.material_workspace_io import MaterialWorkspaceFiles
        self._workspace_files=MaterialWorkspaceFiles(self)
        from film_foundry.ui.film_workspace_io import FilmWorkspaceFiles
        self._film_workspace_files=FilmWorkspaceFiles(self)
        from film_foundry.ui.close_guard import CloseGuard
        self._close_guard=CloseGuard(self.root.qt,self._allow_window_close)
        self._sync_activity_ui()

        self.edit_tools.initialize()
        for variable in (self.quality_mode,self.fast_mode,self.run_as_preview):
            variable.trace_add('write',lambda *_:self.edit_tools.schedule())
        from film_foundry.ui.workspace_sessions import WorkspaceSessions
        self.work_sessions=WorkspaceSessions(self)
        self.workspace_host.before_close=self._guard_page_close
        self._update_save_work_action()
        from film_foundry.ui.last_work import LastWork
        self.last_work=LastWork(self)
        from film_foundry.ui.work_shortcuts import WorkShortcuts
        self.work_shortcuts=WorkShortcuts(self,desktop=True)

    def _build(self):
        self._coating_widgets = {key: [] for key in self._coating_choices}
        self._histogram_placement=None
        if self.layout_memory is not None:
            self.layout_memory.dispose();self.layout_memory=None
        self._applied_layout=None
        self.root.title("Film Foundry · "+text("工作台", "Workbench"))
        available = self.root.qt.screen().availableGeometry()
        self.root.minsize(850, 480)
        self.root.qt.resize(min(1380, available.width()), min(900, available.height()-40))
        self.expert_groups=[];self.pages=[];self.fields={};self.sections={};self._impact_groups=[]
        self.control_resets.clear_widgets()
        shell=ui.Frame(self.root, padding=6);shell.pack(fill="both", expand=True)
        shell.qt.setObjectName("workbench")
        command_bar = QtWidgets.QFrame(shell.qt)
        command_bar.setObjectName("commandBar")
        from film_foundry.ui.flow_toolbar import FlowToolbar
        from film_foundry.ui.typography import ui_px
        command_layout = QtWidgets.QHBoxLayout(command_bar)
        command_layout.setContentsMargins(4, 1, 4, 2)
        command_layout.setSpacing(2)
        nav = FlowToolbar()
        nav.setSpacing(2)
        command_layout.addLayout(nav, 1)
        command_layout.addSpacing(ui_px(10))
        shell._ensure_pack_layout().addWidget(command_bar)
        library_button=QtWidgets.QPushButton(text('返回图库','Library'));self.library_navigation_button=library_button;library_button.clicked.connect(self.open_library);nav.addWidget(library_button)
        from film_foundry.ui.workspace_host import WorkspaceHost
        self.workspace_host=WorkspaceHost(shell.qt);shell._ensure_pack_layout().addWidget(self.workspace_host,1)
        library_button.setObjectName('libraryHome')
        back = IconButton('back', text('上一页', 'Back'),
                          text('返回上一个工作页，也可按鼠标后退侧键', 'Previous workspace or mouse Back button'), command_bar)
        self.previous_page_button = back
        from film_foundry.ui.shortcut_settings import bind_hint
        bind_hint(back,'back')
        back.setEnabled(False)
        back.clicked.connect(self.workspace_host.go_back)
        self.workspace_host.backAvailable.connect(back.setEnabled)
        nav.addWidget(back)
        self.workspace_host.tabBar().hide()
        size_grip = QtWidgets.QSizeGrip(shell.qt)
        size_grip.setToolTip(text('拖动调整窗口大小', 'Drag to resize the window'))
        shell._ensure_pack_layout().addWidget(size_grip, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        self.workspace_host.before_close=self._guard_page_close
        workspace_menu=QtWidgets.QToolButton();self.workspace_menu=workspace_menu;workspace_menu.setText(text('工作','Work'))
        workspace_menu.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.navigation_menu=menu=QtWidgets.QMenu(workspace_menu)
        menu.addAction(text('图库','Library'),self.open_library)
        menu.addAction(text('当前胶片工作','Current film work'),self.show_workbench)
        opened=QtWidgets.QMenu(text('已打开的工作','Open work'),menu);menu.addMenu(opened)
        def list_opened():
            opened.clear()
            for page,(title,key,_) in self.workspace_host._pages.items():
                if key not in ('library','editors'):
                    opened.addAction(literal_caption(title),lambda p=page:self.workspace_host.setCurrentWidget(p))
            opened.addSeparator()
            close=opened.addAction(text('关闭当前工作','Close current work'),lambda:self.workspace_host.close_page(self.workspace_host.currentIndex()))
            current=self.workspace_host.currentWidget()
            close.setEnabled(bool(self.workspace_host._pages.get(current,('',None,False))[2]) and not current.property('navigationLocked'))
            if current.property('navigationLocked'):close.setToolTip(text('请先在图库侧栏解锁此工作。','Unlock this work in the library sidebar first.'))
        opened.aboutToShow.connect(list_opened)
        menu.addAction(text('整卷暗房','Roll darkroom'),self.open_roll_workspace)
        menu.addAction(text('半格冲扫…','Half-frame darkroom…'),self._half_frame_work)
        menu.addAction(text('胶片分段冲洗','Film reaction stages'),self.open_film_process_workspace)
        menu.addAction(text('三色分离与合成','Three-colour separations'),self._open_separations)
        menu.addAction(literal_caption(text('印刷与制版','Print & plate studio')),self._open_print_workspace)
        menu.addSeparator()
        from film_foundry.ui.desktop_library import FAMILIES
        materials=QtWidgets.QMenu(text('实验材料','Experimental materials'),menu);menu.addMenu(materials)
        self._navigation_submenus=(opened,materials)
        for family,zh,en in FAMILIES[1:]:
            materials.addAction(text(zh,en),lambda family=family:self._show_material_workspace(family))
        workspace_menu.setMenu(menu);nav.addWidget(workspace_menu)
        files=QtWidgets.QToolButton();self.file_button=files;files.setText(text('文件','File'))
        files.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.file_menu=QtWidgets.QMenu(files);files.setMenu(self.file_menu);nav.addWidget(files)
        menu=QtWidgets.QMenu(text('实验材料工作区','Material workspace'),self.file_menu);self.file_menu.addMenu(menu)
        self._file_submenus=[menu]
        menu.addAction(text('保存材料工作区…','Save material workspace…'),lambda:self._workspace_files.save())
        menu.addAction(text('材料工作区另存为…','Save material workspace as…'),lambda:self._workspace_files.save(save_as=True))
        menu.addAction(text('打开材料工作区…','Open material workspace…'),lambda:self._workspace_files.open())
        menu.setToolTipsVisible(True)
        for action in menu.actions()[-3:]:action.setToolTip(text('保存七类材料状态、曝光、参数与观看设置，并携带全部批量来源和待载入的光学来源。胶片、整卷另行存取。','Saves seven-family states, exposure pixels, drafts, viewing settings, all batch sources and pending optical sources. Film and rolls use separate archives.'))
        menu.addAction(text('恢复材料批次…','Resume material batch…'),self._resume_material_batch)
        menu=QtWidgets.QMenu(text('胶片工作','Film work'),self.file_menu);self.file_menu.addMenu(menu)
        self._file_submenus.append(menu)
        menu.setToolTipsVisible(True)
        menu.addAction(text('保存胶片工作…','Save film work…'),lambda:self._film_workspace_files.save())
        menu.addAction(text('胶片工作另存为…','Save film work as…'),lambda:self._film_workspace_files.save(save_as=True))
        menu.addAction(text('打开胶片工作…','Open film work…'),lambda:self._film_workspace_files.open())
        for action in menu.actions()[-3:]:action.setToolTip(text('携带原始照片、潜影或扫描来源及完整配方，保留来源顺序和路径随机身份。重新执行所选流程；不保存冲洗中途状态。整卷使用电子胶卷。','Carries source photos, latents or scan sources and the complete recipe, source order and path seed identities. Re-runs the selected operation; not a mid-bath checkpoint. Rolls use electronic film rolls.'))
        if hasattr(self,'last_work'):self.last_work.attach_menu()
        config_label = text('材料与预设','Materials & presets')
        config_button=QtWidgets.QToolButton();config_button.setText(literal_caption(config_label))
        config_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.config_menu=config_menu=QtWidgets.QMenu(config_button)
        config_menu.addAction(text('预设管理…','Preset library…'),self.open_preset_library)
        share_current=config_menu.addAction(text('分享当前胶片配方…','Share current film recipe…'),self._share_current_presets)
        config_menu.addSeparator()
        for bank,zh,en in (('film','胶片材料','Film materials'),('develop','药水与流程','Chemistry & process'),('scanner','扫描预设','Scan presets')):
            config_menu.addAction(literal_caption(text(zh,en)),lambda b=bank:self.open_embedded_editor(b))
        config_menu.addAction(text('材料与药液保存批次…','Material and solution lots…'),self._edit_storage_lots)
        config_menu.addSeparator()
        for key,callback in (('import_recipe',self._import_recipe),('export_recipe',self._export_recipe)):
            config_menu.addAction(tr('button.'+key),callback)
        receive_code=config_menu.addAction(text('输入分享码…','Enter share code…'),self._enter_share_code)
        self.film_border_menu_action=config_menu.addAction(text('片材制备…','Film preparation…'),self._edit_film_preparation)
        self.film_border_menu_action.setToolTip(text('新曝光的涂布、预曝光、片内打印与边字齿孔。','Coating, pre-exposure, picture imprint and rebates for new exposures.'))
        utilities=QtWidgets.QToolButton();utilities.setText(text('工具','Tools'))
        utilities.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        tools_menu=QtWidgets.QMenu(utilities);utilities.setMenu(tools_menu);self.utilities_menu=tools_menu
        tools_menu.addAction(text('工作快捷键…','Work shortcuts…'),lambda:self.open_global_settings('shortcuts'))
        tools_menu.addAction(text('打开介质观片器…','Open medium viewer…'),self._open_medium_viewer)
        tools_menu.addAction(text('扫描材料成品…','Scan a material product…'), self._open_material_scan)
        config_button.setMenu(config_menu)
        share_button=QtWidgets.QToolButton()
        share_button.setText('FFC2')
        share_button.setAccessibleName(text('FFC2 分享码', 'FFC2 share codes'))
        share_button.setToolTip(text('FFC2 分享码 · 输入分享码或分享胶片预设', 'FFC2 share codes · Enter a code or share a film preset'))
        share_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        share_menu=QtWidgets.QMenu(share_button)
        share_menu.addAction(receive_code)
        share_menu.addAction(share_current)
        from film_foundry.ui.darkroom_preset import save_current
        save_room = config_menu.addAction(text('保存并分享暗房预设…', 'Save and share darkroom preset…'), lambda: save_current(self))
        share_menu.addAction(save_room)
        for menu in (share_menu, config_menu):
            menu.aboutToShow.connect(lambda: save_room.setEnabled(self._has_share_target() and self._is_photo_workflow() and not self._processing))
        share_menu.addAction(text('从预设库分享…','Share from preset library…'),self.open_preset_library)
        for menu in (share_menu,config_menu):
            menu.aboutToShow.connect(lambda:share_current.setEnabled(self._has_share_target()))
        share_button.setMenu(share_menu)
        nav.addWidget(config_button);nav.addWidget(share_button);nav.addWidget(utilities)
        divider = QtWidgets.QFrame()
        divider.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        divider.setFixedHeight(library_button.sizeHint().height())
        nav.addWidget(divider)
        self.workspace_heading=QtWidgets.QLabel();self.workspace_heading.setObjectName("sectionNote");nav.addWidget(self.workspace_heading)
        self.workspace_heading.setMinimumHeight(library_button.sizeHint().height())
        self.workspace_heading.setFixedWidth(ui_px(100))
        def current_workspace_changed(_):
            heading = self.workspace_host.tabText(self.workspace_host.currentIndex())
            self._set_workspace_heading(heading)
            self.library_navigation_button.setEnabled(self.workspace_host.currentWidget() is not getattr(self,'library_view',None))
            self.film_history_tools.setVisible(self.workspace_host.currentWidget() is getattr(self,"film_workspace",None))
            self._update_save_work_action()
            if getattr(self,'_offer_guides',False):
                from film_foundry.ui.context_guide import offer_first_guide
                page=self.workspace_host.currentWidget()
                if page is not None:self.root.after(0,lambda:offer_first_guide(self,page))
        self.workspace_host.currentChanged.connect(current_workspace_changed)
        self.film_history_tools = QtWidgets.QWidget()
        history_tools = QtWidgets.QHBoxLayout(self.film_history_tools)
        history_tools.setContentsMargins(0,0,0,0)
        history_tools.setSpacing(2)
        reserve_when_hidden(self.film_history_tools)
        nav.addWidget(self.film_history_tools)
        self.save_work_button = IconButton('save', text('保存工作', 'Save work'),
            text('可从图库的最近工作重新打开。', 'Reopen this work from the library.'))
        from film_foundry.ui.shortcut_settings import bind_hint
        bind_hint(self.save_work_button,'save')
        self.save_work_button.clicked.connect(lambda:self.work_sessions.save([self.workspace_host.currentWidget()]))
        reserve_when_hidden(self.save_work_button)
        nav.addWidget(self.save_work_button)
        self.save_work_button.hide()
        self.workspace_host.timer.timeout.connect(self._update_save_work_action)
        settings = IconButton('settings', text('全局设置', 'Settings'))
        settings.clicked.connect(self.open_global_settings)
        self.guide_button = IconButton('help', text('本页指南', 'Page guide'),
            text('查看当前工作页的步骤、冻结范围与保存方式', 'Steps, frozen settings and saving for the current page'))
        self.guide_button.clicked.connect(self._open_context_guide)
        bind_hint(self.guide_button,'guide')
        for button in (settings, self.guide_button):
            button.setProperty('toolbarAction', True)
            command_layout.addWidget(button, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        # Keep all film controls inside their page, so the document bar remains
        # available in every workflow without hiding or reparenting its toolbar.
        shell=ui.Frame(shell)
        self.film_workspace=shell.qt
        self.workspace_host.add_page(shell.qt,text('胶片工作','Film work'),key='film',closable=False)
        top=ui.Frame(shell);top.pack(fill="x", pady=(0,8));self.legacy_task_row=top.qt
        self.workflow_label=ui.Label(top, text=text("本次执行", "Task"));self.workflow_label.pack(side="left", padx=6)
        self.task_heading=ui.Label(top,text="",font="heading");self.task_heading.pack(side="left",fill='x',expand=True)
        self.task_heading.qt.hide()
        self.mode_display=ui.TextValue(value=tr("mode."+self.pipeline_mode.get()))
        self.workflow_labels={
            'full':text('照片 → 冲洗 → 扫描成片','Photo → develop → scan'),
            'develop':text('照片 → 冲洗底片','Photo → developed film'),
            'expose':text('照片 → 曝光潜影','Photo → exposed latent'),
            'develop_latent':text('潜影 → 冲洗底片','Latent → developed film'),
            'scan':text('图像 / 介质 → 仅扫描','Image / medium → scan only'),
        }
        self.mode_keys={label:key for key,label in self.workflow_labels.items()}
        mode=ui.Choice(top, textvariable=self.mode_display, values=tuple(self.mode_keys), state="readonly")
        self.mode_choice=mode
        mode.qt.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        mode.qt.setMinimumContentsLength(16)
        mode.pack(side="left", padx=6,fill='x',expand=True)
        mode.bind("<<ComboboxSelected>>", lambda _: self._select_mode())
        self.language.set(language_label(current_language()))
        language=ui.Choice(top, textvariable=self.language, values=language_options(), state="readonly", width=12)
        language.qt.setMaximumWidth(110)
        language.set_tooltip(tr("help.ui_language"))
        language.qt.hide();language.bind("<<ComboboxSelected>>",self._change_language)
        self.theme_display=ui.TextValue(value=tr("theme."+current_theme()))
        self.theme_keys={tr("theme."+key):key for key in THEME_KEYS}
        self.theme_combo=ui.Choice(top,textvariable=self.theme_display,values=tuple(self.theme_keys),state="readonly")
        self.theme_combo.qt.setMinimumWidth(90)
        self.theme_combo.qt.setMaximumWidth(110)
        self.theme_combo.qt.setAccessibleName(tr("label.theme"))
        self.theme_combo.qt.hide()
        self.theme_combo.bind("<<ComboboxSelected>>",self._change_theme)
        from film_foundry.ui.causal_pipeline import CausalPipelineBar
        pipeline_row=ui.Frame(shell);pipeline_row.pack(fill='x',pady=(0,8))
        self.pipeline_bar=CausalPipelineBar()
        pipeline_row._ensure_pack_layout().addWidget(self.pipeline_bar)
        self.pipeline_bar.stage_requested.connect(self._open_pipeline_stage)
        self.pipeline_bar.task_requested.connect(self._select_pipeline_endpoint)
        source_bar=ui.Frame(shell);source_bar.pack(fill="x",pady=(0,8))
        self.source_summary=ui.Label(source_bar, text="",status_lines=2);self.source_summary.pack(side="left",fill="x",expand=True)
        self.source_summary.qt.setMaximumWidth(440)
        self.source_record_button=ui.Button(source_bar,text=text('形成记录…','Formation record…'),command=self._show_formation_record);self.source_record_button.pack(side='left',padx=3)
        self.redevelop_button=ui.Button(source_bar,text=text('从潜影另做冲洗…','Develop again from latent…'),command=self._redevelop_from_latent);self.redevelop_button.pack(side='left',padx=3)
        self.related_results_button=ui.Button(source_bar,text=text('关联结果','Related results'),command=self._show_related_results);self.related_results_button.pack(side='left',padx=3)
        self.staged_develop_button=ui.Button(source_bar,text=text('分段冲洗…','Develop in stages…'),command=self._start_current_process);self.staged_develop_button.pack(side='left',padx=3)
        self.staged_develop_button.set_tooltip(text('用当前潜影和冲洗配方建立独立存档，再逐步执行药浴；本工作保持原样。','Create a separate checkpoint from this latent and recipe, then advance through the process. Retain this work.'))
        source_bar._ensure_pack_layout("left").addStretch(1)
        self.layout_button=QtWidgets.QToolButton(source_bar.qt)
        self.layout_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.layout_menu=layout_menu=QtWidgets.QMenu(self.layout_button)
        for mode,zh,en in (("compact","单侧布局","Compact layout"),("studio","双侧布局","Studio layout")):
            layout_menu.addAction(text(zh,en),lambda mode=mode:self.set_workspace_layout(mode))
        self.layout_button.setToolTip(text('单侧 / 双侧布局','Compact / studio layout'))
        self.layout_button.setMenu(layout_menu);source_bar._ensure_pack_layout("left").addWidget(self.layout_button)
        self.work_tools=QtWidgets.QToolButton();self.work_tools.setText(text('工作设置','Work settings'))
        self.work_tools.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        tools_menu=QtWidgets.QMenu(self.work_tools);self.work_tools.setMenu(tools_menu)
        for key,zh,en in (('compute','计算与尺寸','Compute & dimensions'),('resources','档案与资源','Profiles & resources')):
            tools_menu.addAction(literal_caption(text(zh,en)),lambda k=key:self.navigation.setCurrentRow(self.page_index[k]))
        tools_menu.addSeparator()
        tools_menu.addAction(text('本次来源 / 逐片曝光…','Sources / per-frame exposure…'),self._show_selected_sources)
        for expanded,zh,en in ((True,'展开当前页参数','Expand current controls'),(False,'收起当前页参数','Collapse current controls')):
            tools_menu.addAction(text(zh,en),lambda e=expanded:self._expand_current_sections(e))
        source_bar._ensure_pack_layout('left').addWidget(self.work_tools)
        from film_foundry.ui.raw_import_notice import RawImportNotice
        self.dng_note = RawImportNotice()
        shell._ensure_pack_layout().addWidget(self.dng_note)
        for variable in (self.input_path,self.negative_path,self.output_path,self.scan_output_near_source):
            variable._bind_view(lambda _: self._refresh_source_summary(),self.source_summary)

        self.library_view=None;self.editor_host=None;self.roll_view=None
        body=ui.Frame(shell);self.workbench_body=body;body.pack(fill='both',expand=True)
        layout=body._ensure_pack_layout()
        split=QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, body.qt);layout.addWidget(split)
        self.workspace_splitter=split
        self.navigation=QtWidgets.QListWidget()
        self.navigation.setObjectName("workbenchNavigation")
        self.navigation.setMinimumWidth(172)
        self.navigation.setMaximumWidth(200)
        self.navigation.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.navigation.setTextElideMode(QtCore.Qt.TextElideMode.ElideNone)
        self.navigator_panel=QtWidgets.QWidget();nav_layout=QtWidgets.QVBoxLayout(self.navigator_panel);nav_layout.setContentsMargins(0,0,0,0)
        nav_layout.addWidget(self.navigation)
        self.selection_list=QtWidgets.QListWidget();self.selection_list.setToolTip(text('本次选中的原图；批量处理使用当前同一组参数','Selected originals; the batch uses the same current settings'))
        self.studio_tabs=QtWidgets.QTabWidget();self.studio_tabs.addTab(self.selection_list,text('来源','Sources'));nav_layout.addWidget(self.studio_tabs,1)
        self.studio_placeholders={};self.studio_moved={}
        self.studio_navigation=QtWidgets.QComboBox();nav_layout.insertWidget(0,self.studio_navigation)
        self.selection_list.itemClicked.connect(lambda item:self._focus_selected_photo(item.data(QtCore.Qt.ItemDataRole.UserRole)))
        split.addWidget(self.navigator_panel)
        self.control_panel=QtWidgets.QWidget();self.control_layout=QtWidgets.QVBoxLayout(self.control_panel);self.control_layout.setContentsMargins(0,0,0,0);self.control_layout.setSpacing(6)
        self.task_navigation=QtWidgets.QComboBox();self.control_layout.addWidget(self.task_navigation);self.task_navigation.hide()
        self.task_navigation.currentIndexChanged.connect(lambda index:self.navigation.setCurrentRow(self.task_navigation.itemData(index)) if index>=0 else None)
        self.inspector_splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.control_layout.addWidget(self.inspector_splitter,1)
        self.stack=QtWidgets.QStackedWidget();self.stack.setMinimumSize(265,120);self.inspector_splitter.addWidget(self.stack);split.addWidget(self.control_panel)
        self.page_index={};self.page_notes={};self.mode_pickers={}
        for key,zh,en in (
            ("film","材料与曝光","Material & exposure"),
            ("develop","冲洗","Development"),
            ("scan","观察与调色","Observe & color"),
            ("output","输出","Output"),
            ("compute","计算设置","Computation"),
            ("resources","档案与资源","Profiles & resources"),
        ):
            self.page_index[key]=self.navigation.count()
            self.navigation.addItem(text(zh,en))
            self.studio_navigation.addItem(text(zh,en))
            page=ui.Frame(body, padding=8);page.qt.show()
            title = ui.Label(page, text=text(zh, en), font="heading")
            title.qt.setObjectName("pageTitle")
            title.qt.setWordWrap(True)
            title.pack(fill="x", pady=(0, 3))
            self.page_notes[key]=title
            scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(page.qt)
            self.stack.addWidget(scroll);self.pages.append(page)
        self.task_navigation.blockSignals(True)
        for key,zh,en in (('scan','扫描与调色','Scan & color'),('output','成片输出','Image output')):
            self.task_navigation.addItem(text(zh,en),self.page_index[key])
        self.task_navigation.blockSignals(False)
        self.navigation.currentRowChanged.connect(self._navigate_workspace)
        self.studio_navigation.currentIndexChanged.connect(self.navigation.setCurrentRow)
        self.studio_tabs.currentChanged.connect(self._studio_page_changed)
        self.studio_tabs.tabBarClicked.connect(self._studio_page_changed)
        self.navigation.setCurrentRow(0)
        sections=QtWidgets.QToolButton();sections.setText(text('展开 / 收起参数','Expand / collapse controls'));sections.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        section_menu=QtWidgets.QMenu(sections)
        for expanded,zh,en in ((True,'展开当前页','Expand current page'),(False,'收起当前页','Collapse current page')):
            section_menu.addAction(text(zh,en),lambda e=expanded:self._expand_current_sections(e))
        sections.setMenu(section_menu);nav_layout.addWidget(sections);sections.hide()
        preview=QtWidgets.QWidget();preview_layout=QtWidgets.QVBoxLayout(preview);preview_layout.setContentsMargins(8,0,0,0);preview_layout.setSpacing(4)
        self.preview_layout=preview_layout
        self.preview_caption=QtWidgets.QLabel(preview);self.preview_caption.hide()
        self.preview_tabs=QtWidgets.QTabWidget();self.input_view=ImageView();self.result_view=ComparisonView()
        from film_foundry.ui.film_probe import FilmProbe
        self.film_probe = FilmProbe(self)
        self.preview_tabs.setElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.preview_tabs.setUsesScrollButtons(False)
        self.preview_tabs.addTab(self.result_view, text("结果", "Result"))
        self.preview_tabs.addTab(self.input_view, text("来源", "Source"))
        self.preview_tabs.setTabToolTip(1, text("来源 / 介质", "Source / medium"))
        self.photo_actions = QtWidgets.QWidget()
        actions = QtWidgets.QHBoxLayout(self.photo_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.add_photos_button = IconButton('add_photo', text('追加照片…', 'Add photos…'))
        self.overview_button = IconButton('photos', text('工作照片', 'Work photos'),
            text('查看本工作全部照片的小样，追加或移出照片。', 'View work thumbnails, add or remove photos.'))
        actions.addWidget(self.add_photos_button)
        actions.addWidget(self.overview_button)
        self.preview_tabs.setCornerWidget(self.photo_actions)
        self.preview_histogram_splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.preview_histogram_splitter.addWidget(self.preview_tabs);preview_layout.addWidget(self.preview_histogram_splitter,1)
        self.preview_histogram=Histogram(compact=True)
        self.histogram_below_host=QtWidgets.QWidget();below=QtWidgets.QVBoxLayout(self.histogram_below_host);below.setContentsMargins(0,0,0,0)
        self.histogram_below_host.setMinimumHeight(self.preview_histogram.minimumHeight());self.preview_histogram_splitter.addWidget(self.histogram_below_host)
        self.preview_histogram_splitter.setStretchFactor(0,1);self.preview_histogram_splitter.setStretchFactor(1,0)
        self.inspector_view=ImageView();self.preview_tabs.addTab(self.inspector_view,text("阶段检查", "Stages"));self.preview_tabs.setTabVisible(2,False)
        self.histogram_sidebar_host=QtWidgets.QWidget();side=QtWidgets.QVBoxLayout(self.histogram_sidebar_host);side.setContentsMargins(0,0,0,0)
        self.histogram_sidebar_host.setMinimumHeight(self.preview_histogram.minimumHeight());self.inspector_splitter.insertWidget(0,self.histogram_sidebar_host)
        side.addWidget(self.preview_histogram)
        self.inspector_splitter.setStretchFactor(0,0);self.inspector_splitter.setStretchFactor(1,1)
        self.inspector_splitter.setSizes([154,530])
        for view in (self.input_view,self.result_view,self.inspector_view):
            view.setMinimumHeight(80)
            view.enable_clipping(self.preview_histogram.settings)
            view.histogram_bins=None
            def accept_pixels(pixels, target=view):
                target.histogram_bins=display_bins(pixels)
                if target is self.preview_tabs.currentWidget():
                    self.preview_histogram.bins=target.histogram_bins;self.preview_histogram.update()
                if target is self.result_view:
                    for editor in getattr(self,'curve_editors',{}).values():editor.set_histogram(target.histogram_bins)
            view.pixels_changed.connect(accept_pixels)
        def update_histogram_tab(_):
            bins=self.preview_tabs.currentWidget().histogram_bins
            self.preview_histogram.bins=bins;self.preview_histogram.update()
        self.preview_tabs.currentChanged.connect(update_histogram_tab)
        from film_foundry.ui.flow_toolbar import CanvasToolbar, FlowToolbar
        canvas_bar = QtWidgets.QWidget()
        tools = CanvasToolbar(canvas_bar)
        preview_layout.addWidget(canvas_bar)
        zoom_steps=[]
        self.preview_zoom_label = QtWidgets.QLabel("—")
        self.preview_zoom_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.preview_zoom_label.setFixedWidth(self.preview_zoom_label.fontMetrics().horizontalAdvance("1000%") + 4)
        for label,zh,en,callback in (
            ("−","缩小","Zoom out",lambda view:view.zoom(1/1.2)),
            (None,"适合窗口","Fit to window",lambda view:view.fit()),
            ("100%","预览图实际像素","Actual preview pixels",lambda view:view.actual_size()),
            ("+","放大","Zoom in",lambda view:view.zoom(1.2)),
        ):
            if label is None:
                button = IconButton('fit', text(zh, en))
            else:
                button = QtWidgets.QPushButton(label)
                button.setToolTip(text(zh, en))
                button.setAccessibleName(text(zh, en))
            button.clicked.connect(lambda _=False,action=callback:action(self.preview_tabs.currentWidget()))
            tools.addWidget(button)
            if label in ("−","+"):zoom_steps.append(button)
        tools.addWidget(self.preview_zoom_label)
        histogram_toggle = IconButton('histogram', text("直方图", "Histogram"))
        histogram_toggle.setCheckable(True)
        histogram_toggle.setChecked(True)
        self.histogram_toggle=histogram_toggle
        histogram_toggle.toggled.connect(self._sync_histogram_layout);tools.addWidget(histogram_toggle)
        self.preview_histogram.settings_changed.connect(self._sync_histogram_layout)
        self._sync_histogram_layout()
        for view in (self.input_view,self.result_view,self.inspector_view):view.zoom_changed.connect(self._preview_zoom_changed)
        self.preview_tabs.currentChanged.connect(lambda _:self._preview_zoom_changed())
        from film_foundry.ui.film_edit_tools import FilmEditTools
        self.edit_tools=FilmEditTools(self,tools,history_tools)
        tools.install_menu(zoom_steps,self.histogram_toggle,self.edit_tools)
        preview_help=text("滚轮缩放 · 拖动平移 · 双击适合窗口。预览尺寸小于正式输出。", "Scroll to zoom · drag to pan · double-click to fit. Preview dimensions are smaller than the final output.")
        self.preview_caption.setToolTip(preview_help)
        for view in (self.input_view,self.result_view,self.inspector_view):view.setToolTip(preview_help)
        from film_foundry.ui.shortcut_settings import bind_hint
        bind_hint(self.result_view,'hold_source')
        self.preview_state_label=QtWidgets.QLabel(text("尚未生成预览","No preview yet"));self.preview_state_label.setObjectName("sectionNote")
        self.preview_state_label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Preferred)

        self.preview_actions=ui.Frame(shell)
        preview_layout.addWidget(self.preview_actions.qt);self.preview_actions.qt.show()
        auto=ui.Toggle(self.preview_actions,text=text("自动", "Auto"),variable=self.auto_preview,command=self._change_auto_preview)
        preview_tools=FlowToolbar(self.preview_actions.qt)
        auto.qt.setAccessibleName(text("自动刷新预览","Auto-refresh preview"))
        auto.set_tooltip(auto.qt.accessibleName())
        auto.qt.show()
        preview_tools.addWidget(auto.qt)
        self.preview_model = QtWidgets.QComboBox()
        self.preview_model.addItems([text("快速预览", "Quick preview"), text("按正式设置", "Job settings")])
        self.preview_model.setCurrentIndex(int(self._job_preview))
        self.preview_model.setAccessibleName(text("预览计算方式", "Preview processing"))
        self.preview_model.setToolTip(text("按正式设置保留本次算法和质量，画面仍按预览边长缩小。",
                                           "Use the job’s algorithm and quality at preview dimensions."))
        self.preview_model.currentIndexChanged.connect(self._select_preview_model)
        self.preview_state_label.linkActivated.connect(lambda _:self.preview_model.setCurrentIndex(1))
        self.preview_state_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                                         QtCore.Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        preview_tools.addWidget(self.preview_model)
        from film_foundry.ui.photo_overview import PhotoOverview
        self.preview_pages=QtWidgets.QStackedWidget()
        self.preview_pages.addWidget(preview)
        self.overview=PhotoOverview(self)
        self.preview_pages.addWidget(self.overview)
        self.add_photos_button.clicked.connect(self.overview.add)
        self.overview_button.clicked.connect(lambda:self.preview_pages.setCurrentWidget(self.overview))
        split.addWidget(self.preview_pages);split.setChildrenCollapsible(False)
        self.preview_surface=self.preview_pages
        split.setStretchFactor(0,0);split.setStretchFactor(1,0);split.setStretchFactor(2,1)
        split.setSizes([180,470,710])
        self.set_workspace_layout(self._workspace_layout,persist=False)
        self._build_output(self.pages[self.page_index["output"]]);self._build_film(self.pages[self.page_index["film"]])
        self._build_develop(self.pages[self.page_index["develop"]]);self._build_scan(self.pages[self.page_index["scan"]])
        self._build_compute(self.pages[self.page_index["compute"]]);self._build_resources(self.pages[self.page_index["resources"]])
        self._update_material_filter_summary()
        for key,names in {
            "film.ageing":("material_degradation",),
            "film.gate":("exposure_occlusion_dust","exposure_occlusion_hair","exposure_occlusion_insect","exposure_occlusion_debris"),
            "film.leak":("light_leak",),
            "develop.accidents":("chemical_stain","uneven_development","reticulation_strength","dye_damage_strength"),
            "output.exports":("save_sidecar","debug_output","comparison_grid","save_scanner_raw","export_transparent_plate","export_plate_set","export_layer_pack"),
        }.items():self._bind_section_count(key,names)
        for page in self.pages:
            page._ensure_pack_layout().addStretch(1)
        bottom=ui.Frame(shell);bottom.pack(fill="x")
        activity=ui.Frame(shell);activity.pack(fill="x",pady=(6,0))
        self.activity_label=ui.Label(activity,text=text("就绪","Ready"),wraplength=900);self.activity_label.qt.setObjectName("sectionNote");self.activity_label.pack(side="left")
        self.activity_progress=QtWidgets.QProgressBar();self.activity_progress.setFixedWidth(128);self.activity_progress.setFixedHeight(14);self.activity_progress.setTextVisible(False)
        self.activity_progress.setAccessibleName(text('任务进度','Task progress'))
        activity._ensure_pack_layout().addWidget(self.activity_progress)
        detail = ui.Label(activity,wraplength=1180)
        detail.pack(side="left",fill="x",expand=True)
        def show_detail(value):
            stage = self._task_stage if self._processing else None
            duplicate = stage and value == tr('mode.'+stage.command)+' · '+tr('progress.'+stage.stage)
            detail.configure(text='' if duplicate else value)
        self.status._bind_view(show_detail, detail)
        self.open_output_button=ui.Button(activity,text=text("最近结果…","Recent output…"),command=self._open_latest_output);self.open_output_button.pack(side="right")
        activity._ensure_pack_layout().insertWidget(1,self.preview_state_label,2)
        self.activity_label.qt.setWordWrap(False)
        activity._ensure_pack_layout().setStretchFactor(self.activity_label.qt,0)
        self.activity_label.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum,QtWidgets.QSizePolicy.Policy.Fixed)
        self._set_preview_state(self._preview_state_kind)
        self.preview_state_label.setFixedHeight(self.preview_state_label.fontMetrics().height()+4)
        detail.qt.setWordWrap(False)
        detail.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
        self.preview_button=ui.Button(self.preview_actions,text=text("更新预览","Update"),command=self._start_preview)
        self.preview_button.qt.show()
        preview_tools.addWidget(self.preview_button.qt)
        self.test_strip_button=ui.Button(self.preview_actions,text=text('试条…','Test strip…'),command=self._open_test_strip)
        self.test_strip_button.qt.show()
        preview_tools.addWidget(self.test_strip_button.qt)
        self.preview_history.button(preview_tools)
        self.preview_button.set_tooltip(tr("button.preview"))
        bind_hint(self.preview_button.qt,'preview')
        self.clear_preview_cache_button=None
        resume=ui.Button(bottom,text=text("恢复批次…","Resume batch…"),command=lambda:self._start_resume(self._resume_record));resume.pack(side="left",padx=6);resume.set_tooltip(tr("button.resume_batch"))
        self.expert_operation=QtWidgets.QComboBox()
        self.expert_operation.addItem(text('按效果','By effect'),'expected');self.expert_operation.addItem(text('按药浴','By bath'),'principle')
        self.expert_operation.setCurrentIndex(max(0,self.expert_operation.findData(self._expert_operating_mode)))
        self.expert_operation.setToolTip(text('按效果指定期望响应；按药浴使用药浴与操作条件。切换保留各自草稿。','By effect specifies intended responses; By bath uses bath and operation conditions. Switching keeps both drafts.'))
        self.expert_operation.currentIndexChanged.connect(self._set_expert_operation);bottom._ensure_pack_layout().addWidget(self.expert_operation)
        self.expert_operation.hide()  # Mode pickers in the parameter pages own the visible controls.
        from film_foundry.ui.formation_execution import FormationExecutionBadge
        self.formation_badge = FormationExecutionBadge(formal_job=True)
        self.formation_badge.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        formation_menu = QtWidgets.QMenu(self.formation_badge)
        self.full_algorithm=formation_menu.addAction(text('完整形成', 'Full formation'), lambda: self.fast_mode.set(False))
        self.reduced_algorithm=formation_menu.addAction(text('启用当前降阶方案', 'Enable current reduced profile'), lambda: self.fast_mode.set(True))
        self.full_algorithm.setCheckable(True);self.reduced_algorithm.setCheckable(True)
        formation_menu.addSeparator()
        formation_menu.setToolTipsVisible(True)
        for key in self._coating_choices:
            action = formation_menu.addAction(self._coating_label(key))
            action.setCheckable(True)
            self._bind_coating_widget(key, action)
        formation_menu.aboutToShow.connect(self._sync_coating_execution)
        formation_menu.addSeparator()
        formation_menu.addAction(text('计算与输出设置…', 'Compute and output settings…'), self._open_runtime_settings)
        self.formation_badge.setMenu(formation_menu)
        bottom._ensure_pack_layout().addStretch(1)
        bottom._ensure_pack_layout().addWidget(self.formation_badge)
        bottom._ensure_pack_layout().addWidget(self.edit_tools.quick)
        self.resume_button=resume
        for button in (self.preview_button,resume):button.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed,QtWidgets.QSizePolicy.Policy.Fixed)
        self.process_button=ui.Button(bottom,text=tr("button.process"),command=self._start_process)
        self.process_button.qt.setObjectName("primaryAction")
        self.process_button.pack(side="right")
        self.process_button.qt.setMinimumWidth(192)
        self.process_button.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        job_buttons = (self.formation_badge, self.edit_tools.quick, self.process_button.qt)
        job_height = max(38, *(button.sizeHint().height() for button in job_buttons))
        for button in job_buttons:
            button.setMinimumHeight(job_height)
        from film_foundry.ui.about import show_about
        from film_foundry.ui.parameter_pins import open_pins
        def pins():
            page=self.workspace_host.currentWidget()
            if page in self._material_windows.values():open_pins(page,film=False)
            else:open_pins(self,film=True)
        from film_foundry.ui.formal_region import open_formal_region
        from film_foundry.ui.first_tour import open_tour
        self.utilities_menu.addAction(text('第一次暗房工作…','Your first darkroom session…'),lambda:open_tour(self))
        self.utilities_menu.addAction(text("局部正式尺度预览…","Formal-scale region preview…"),lambda:open_formal_region(self))
        self.utilities_menu.addAction(text("钉选参数…","Pinned parameters…"),pins)
        self.clear_cache_action=self.utilities_menu.addAction(text('清理胶片预览缓存','Clear film preview cache'),self._clear_preview_cache)
        self.utilities_menu.addAction(text('关于 Film Foundry','About Film Foundry'),lambda:show_about(self.root.qt))
        self.resume_action=self.file_menu.addAction(text('从记录恢复胶片批次…','Resume film batch from record…'),lambda:self._start_resume())
        self.workbench_chrome=[top.qt,pipeline_row.qt,source_bar.qt,activity.qt]
        self._sync_selected_photos()
        if self._preview_running:
            self.preview_button.state(["disabled"]);self.clear_cache_action.setEnabled(False)
        if self._processing:
            self._set_process_button_mode("cancelling" if self._cancel_flag and self._cancel_flag.requested() else "cancel")
        self._update_expert_visibility()
        self._bind_auto_preview(shell)
        self._sync_activity_ui()
        for variable in (self.film_preset_display,self.develop_preset_display,self.scanner_preset_display):
            variable._bind_view(lambda _:self._sync_pipeline_bar(),shell)
        from film_foundry.ui.parameter_pins import CommonControls
        self.common_controls=CommonControls(self,True,self.control_layout)
        from film_foundry.ui.layout_memory import LayoutMemory
        self.layout_memory=LayoutMemory(self.root.qt,'desktop',(1380,900))
        self.layout_memory.bind('workspace',self.workspace_splitter,self._layout_variant,self._default_pane_sizes,responsive=True)
        self.layout_memory.bind('inspector',self.inspector_splitter,
            lambda:'vertical' if self.preview_histogram.settings.values['layout']=='sidebar' else 'below',
            self._default_inspector_sizes, responsive=True)
        self.layout_memory.bind('histogram_preview',self.preview_histogram_splitter,
            lambda:self.preview_histogram.settings.values['layout'],
            lambda:[max(220,self.preview_histogram_splitter.height()-min(154,max(112,self.preview_histogram_splitter.height()-270))-9),
                    min(154,max(112,self.preview_histogram_splitter.height()-270))]
            if self.preview_histogram.settings.values['layout']=='below' else [1,0],responsive=True)

    def _sync_histogram_layout(self,*_):
        mode=self.preview_histogram.settings.values['layout'];shown=self.histogram_toggle.isChecked()
        if self._histogram_placement==(mode,shown):return
        self._histogram_placement=(mode,shown)
        target=self.histogram_sidebar_host if mode=='sidebar' else self.histogram_below_host
        target.layout().addWidget(self.preview_histogram)
        self.histogram_sidebar_host.setVisible(shown and mode=='sidebar')
        self.histogram_below_host.setVisible(shown and mode=='below')
        self.preview_histogram.setVisible(shown)
        if self.layout_memory is not None:
            self.layout_memory.apply('inspector',force=True);self.layout_memory.apply('histogram_preview',force=True)

    def _default_inspector_sizes(self):
        if self.preview_histogram.settings.values['layout'] != 'sidebar':
            return [0, 1]
        from film_foundry.ui.typography import ui_px

        available = self.inspector_splitter.height() - self.inspector_splitter.handleWidth()
        histogram = max(
            self.preview_histogram.minimumHeight(),
            min(self.preview_histogram.sizeHint().height(), available - ui_px(112)),
        )
        return [histogram, max(1, available - histogram)]

    def _layout_variant(self):
        scanning = self.pipeline_mode.get() == 'scan'
        if self._workspace_layout == 'compact' and self.navigation.currentRow() == self.page_index['scan']:
            scanning = True
        return self._workspace_layout + ('.scan' if scanning else '')

    def _sync_workspace_panes(self):
        variant = self._layout_variant()
        preview_first = variant != 'compact'
        first = self.preview_surface if preview_first else self.control_panel
        split = self.workspace_splitter
        if split.widget(1) is not first:
            split.insertWidget(1, first)
        split.setStretchFactor(1, int(preview_first))
        split.setStretchFactor(2, int(not preview_first))
        if self.layout_memory is not None:
            self.layout_memory.apply('workspace')
        elif getattr(self, '_pane_variant', None) != variant:
            split.setSizes(self._default_pane_sizes())
        self._pane_variant = variant

    def _default_pane_sizes(self):
        variant = self._layout_variant()
        if variant == 'compact':
            return [0, 470, 700]

        def page_width(key):
            index = self.page_index[key]
            scroll = self.studio_moved.get(index) or self.stack.widget(index)
            gutter = scroll.verticalScrollBar().sizeHint().width() + 2 * scroll.frameWidth()
            return self.pages[index].qt.minimumSizeHint().width() + gutter

        # Only size the initial split. LayoutMemory gives a saved divider
        # position priority, and narrow user-selected panes remain scrollable.
        width = self.workspace_splitter.width()
        handle = self.workspace_splitter.handleWidth()
        if variant.endswith('.scan'):
            controls = min(420, max(340, round(width * .32), page_width('scan')))
            return [0, max(240, width - controls - handle), controls]
        side = max(300, round(width * .30))
        left = min(380, max(side, page_width('film')))
        right = min(380, max(side, page_width('scan')))
        return [left, max(240, width - left - right - 2 * handle), right]

    def _navigate_workspace(self,index):
        if index<0:return
        if self.navigation.item(index).isHidden():
            target=self.page_index['scan' if self.pipeline_mode.get()=='scan' else 'develop']
            self.navigation.setCurrentRow(target)
            if index!=target:return
        self.navigation.blockSignals(True);self.navigation.setCurrentRow(index);self.navigation.blockSignals(False)
        self.task_navigation.blockSignals(True);self.task_navigation.setCurrentIndex(self.task_navigation.findData(index));self.task_navigation.blockSignals(False)
        self.studio_navigation.blockSignals(True);self.studio_navigation.setCurrentIndex(index);self.studio_navigation.blockSignals(False)
        if index in self.studio_moved:
            self.studio_tabs.blockSignals(True);self.studio_tabs.setCurrentWidget(self.studio_moved[index]);self.studio_tabs.blockSignals(False)
            mode=self.pipeline_mode.get()
            self.stack.setCurrentIndex(self.page_index['scan' if mode in ('full','scan') else 'compute' if mode=='expose' else 'output'])
        else:self.stack.setCurrentIndex(index)
        self._sync_workspace_panes()
        self._sync_pipeline_bar()

    def _studio_page_changed(self,index):
        if self._workspace_layout!='studio' or getattr(self,'_changing_workspace_layout',False):return
        page=self.studio_tabs.widget(index)
        target=next((key for key,value in self.studio_moved.items() if value is page),self.page_index['scan'])
        self.navigation.blockSignals(True);self.navigation.setCurrentRow(target);self.navigation.blockSignals(False)
        self._navigate_workspace(target)

    def _show_selected_sources(self):
        from film_foundry.ui.frame_exposure import source_dialog
        return source_dialog(self)

    def set_workspace_layout(self, mode, *, persist=True):
        if mode not in ("compact","studio"):raise ValueError("Unknown workspace layout")
        previous=getattr(self,'_applied_layout',None)
        if previous==mode:return
        selected=self.navigation.currentRow()
        self._changing_workspace_layout=True
        self._applied_layout=mode
        self._workspace_layout=mode
        self.preview_histogram.setVisible(self.histogram_toggle.isChecked())
        if mode=='studio':
            for key,zh,en in (('film','材料','Material'),('develop','冲洗','Develop')):
                index=self.page_index[key]
                if index not in self.studio_moved:
                    scroll=self.stack.widget(index);placeholder=QtWidgets.QWidget()
                    self.stack.removeWidget(scroll);self.stack.insertWidget(index,placeholder)
                    self.studio_placeholders[index]=placeholder;self.studio_moved[index]=scroll
                    self.studio_tabs.addTab(scroll,literal_caption(text(zh,en)))
            if self.stack.currentIndex() in self.studio_moved:self.stack.setCurrentIndex(self.page_index['scan'])
        else:
            for index,scroll in sorted(self.studio_moved.items()):
                self.studio_tabs.removeTab(self.studio_tabs.indexOf(scroll))
                placeholder=self.studio_placeholders[index];self.stack.removeWidget(placeholder);placeholder.deleteLater()
                self.stack.insertWidget(index,scroll)
            self.studio_moved.clear();self.studio_placeholders.clear();self.stack.setCurrentIndex(self.navigation.currentRow())
        self.studio_tabs.setVisible(mode=='studio');self.studio_tabs.tabBar().hide()
        self.studio_navigation.hide();self.navigation.hide()
        self.navigator_panel.setMinimumWidth(280 if mode=='studio' else 172)
        self.navigator_panel.setMaximumWidth(16777215)
        self.control_panel.setMaximumWidth(16777215)
        self.preview_surface.setMinimumWidth(240)
        self._changing_workspace_layout=False
        self._navigate_workspace(selected)
        self._sync_task_navigation()
        self.layout_button.setText(text("视图 · 单侧","View · Compact") if mode=="compact" else text("视图 · 双侧","View · Studio"))
        self.layout_button.setToolTip(text("切换面板位置；保留当前参数、图像和任务","Switch panel positions; retain settings, images and tasks"))
        for window in self._material_windows.values():
            if not window._closing:window.set_workspace_layout(mode)
        if persist:save_preferences(workspace_layout=mode)

    def show_workbench(self):
        self.workspace_host.setCurrentWidget(self.film_workspace)

    def open_library(self):
        from film_foundry.ui.desktop_library import DesktopLibrary
        try:
            if self.library_view is None:
                self.library_view=DesktopLibrary(self._open_catalog_source,self.open_embedded_editor,self.show_workbench,open_batch=self._open_catalog_batch,open_roll=self.open_roll_workspace,open_artifact=self._open_result_artifact,open_stack=self._open_result_stack,print_asset=self._print_catalog_asset,
                    open_scan=self._open_scan_version,create_work=self._choose_catalog_material,from_preset=self._choose_darkroom_preset,
                    open_browser=self._open_library_browser,open_settings=self.open_global_settings,open_work=lambda p,k:self.work_sessions.open_work(p,k),
                    live_work=lambda:[(v[0],p) for p,v in self.workspace_host._pages.items() if v[1] not in ('library','editors','browser')])
                from film_foundry.ui.first_tour import install_invitation
                install_invitation(self,self.library_view)
                if hasattr(self, "last_work"):
                    self.last_work.attach_library(self.library_view)
                self.workspace_host.add_page(self.library_view,text('图库','Library'),key='library',closable=False)
                self.workspace_host.tabBar().moveTab(self.workspace_host.indexOf(self.library_view),0)
            self.workspace_host.setCurrentWidget(self.library_view)
            self.library_view.return_to_photos()
            self.library_navigation_button.setEnabled(False)
        except Exception as exc:self.status.set(str(exc))

    def _open_library_browser(self,entries,identity):
        from film_foundry.ui.library_browser import LibraryBrowser
        old=self.workspace_host.find_page('browser')
        if old is not None:
            old.close();self.workspace_host.remove_page(old)
        page=LibraryBrowser(entries,identity,self.library_view.catalog,annotations_changed=self.library_view.refresh)
        self.workspace_host.add_page(page,text('图像浏览','Image browser'),key='browser')

    def _change_preview_option(self, key, value):
        if key == 'edge':
            self.PREVIEW_EDGE = value
            self._preview_edited()
        elif key == 'debounce':
            self.PREVIEW_DEBOUNCE_MS = value
        elif key == 'recovery_minutes':
            self.last_work.store.interval_minutes = value
        elif key == 'generations':
            self.last_work.store.generations = value
            self.last_work.last = None
            self.last_work.capture()
            self.last_work.update_action()
        else:
            from film_foundry.ui.preview_history import history_budget
            history_budget.configure()

    def _set_workspace_heading(self, title):
        label = self.workspace_heading
        label.setText(label.fontMetrics().elidedText(title, QtCore.Qt.TextElideMode.ElideRight, label.contentsRect().width()))
        label.setToolTip(title)
        label.setAccessibleName(title)

    def open_global_settings(self,section=None):
        if self._settings_dialog is not None:
            if section=='shortcuts':self._settings_dialog.tabs.setCurrentWidget(self._settings_dialog.shortcut_settings)
            self._settings_dialog.raise_();self._settings_dialog.activateWindow();return
        from film_foundry.ui.desktop_settings_dialog import DesktopSettingsDialog
        dialog=DesktopSettingsDialog(self.root.qt,clear_cache=self._release_caches,change_theme=self._apply_global_theme,change_language=self._apply_global_language,change_preview=self._change_preview_option);self._settings_dialog=dialog
        if section=='shortcuts':dialog.tabs.setCurrentWidget(dialog.shortcut_settings)
        def finished(result):
            self._settings_dialog=None
            if result and self.library_view:self.library_view.sidebar.refresh();self.library_view.sidebar.index_folders()
            dialog.deleteLater()
        dialog.finished.connect(finished);dialog.open()

    def _apply_global_theme(self,key):
        self.theme_display.set(tr('theme.'+key));self._change_theme()

    def _apply_global_language(self,key):
        if key!=current_language():
            self.language.set(language_label(key));self._change_language()
        return current_language()==key

    def _release_caches(self):
        self.preview_history.clear()
        for page in self._material_windows.values():page.preview_history.clear()
        from film_foundry.ui.image_cache import preview_images
        from film_foundry.model.config import _config_file_cache
        preview_images.clear();_config_file_cache.clear()
        from film_foundry.app.workflow import _preset_summary_cache
        _preset_summary_cache.clear()
        if self.library_view:
            self.library_view.clear_thumbnail_cache()
        self.film_probe.publish(None)
        if not self._preview_running:self._preview_session.clear()

    def _expand_current_sections(self,expanded):
        current=self.pages[self.navigation.currentRow()].qt
        for section in self.sections.values():
            if current.isAncestorOf(section.qt):section.set_expanded(expanded)

    def _guard_page_close(self,page):
        if not hasattr(self,'work_sessions') or self.work_sessions.bypass:return True
        if getattr(page,'busy',False):return True  # The page defers close until its worker completes.
        def close():
            if page not in self.workspace_host._pages:return
            self.work_sessions.bypass=True
            try:self.workspace_host.close_page(self.workspace_host.indexOf(page))
            finally:self.work_sessions.bypass=False
        self.work_sessions.protect(lambda:self.root.after(0,close),pages=[page]);return False

    def _apply_new_work_defaults(self):
        from film_foundry.app.desktop_settings import load_settings
        values=load_settings()
        self._coating_choices.update(layered_response=False, independent_coating_grain=False)
        self._sync_coating_execution()
        self.fast_mode.set(values['fast_mode']);self.quality_mode.set(values['quality'])
        self.run_as_preview.set(values['resize']);self.preview_long_edge.set(str(values['long_edge']))
        self.expert_mode.set(values['expert']);self._expert_operating_mode=values['expert_mode']
        self.expert_operation.setCurrentIndex(self.expert_operation.findData(values['expert_mode']));self._update_expert_visibility()

    def _save_session(self):
        self.work_sessions.save([self.film_workspace])

    def _load_session(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self.root.qt,text('打开会话','Open session'),'','Film Foundry session (*.json)')
        if path:self.work_sessions.open_work(path,'session')

    def _mount_material_workspace(self,window,key,title=None):
        from film_foundry.ui.desktop_library import FAMILIES
        from uuid import uuid4
        window.mount_checkpoint=lambda page,name:self._mount_material_workspace(page,'branch:'+str(uuid4()),name)
        self._material_windows[key]=window
        guide=getattr(window,'guide_button',None)
        if guide is not None:guide.hide()
        if hasattr(self,'work_sessions'):
            from film_foundry.ui.close_guard import CloseGuard
            window._work_close_guard=CloseGuard(window,lambda:True if window.busy else self._guard_page_close(window))
            window.protect_replacement=lambda action:self.work_sessions.protect(action,pages=[window])
            self.work_sessions.material_saved[window]=self.work_sessions.material_snapshot(window)
        window.result_ready.connect(self._record_result)
        window.print_requested.connect(self._receive_print_source)
        window.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose,True)
        def forget(*_):
            if self._material_windows.get(key) is window:self._material_windows.pop(key,None)
            if hasattr(self,'work_sessions'):self.work_sessions.material_saved.pop(window,None)
            if hasattr(self,'last_work'):self.last_work.materials.pop(window,None)
        window.closed.connect(forget);window.destroyed.connect(forget)
        window.set_workspace_layout(self._workspace_layout)
        label=next(text(zh,en) for family,zh,en in FAMILIES if family==window.kind)
        self.workspace_host.add_page(window,title or label,key=key)
        return window

    def _open_print_workspace(self):
        from film_foundry.ui.printmaking_workspace import PrintmakingWorkspace
        page=self.workspace_host.find_page('print-studio')
        if page is None:
            page=PrintmakingWorkspace()
            self._attach_print_guard(page)
            page.result_ready.connect(self._record_result)
            self.workspace_host.add_page(page,text('印刷与制版','Print & plate studio'),key='print-studio')
        self.workspace_host.setCurrentWidget(page)
        return page

    def _attach_print_guard(self,page):
        page.setProperty('guideTopic','print')
        from film_foundry.ui.close_guard import CloseGuard
        page.protect_replacement=lambda action:self.work_sessions.protect(action,pages=[page])
        page._work_close_guard=CloseGuard(page,lambda:self._guard_page_close(page))
        page.closed.connect(lambda:self.work_sessions.print_saved.pop(page,None))

    def _receive_print_source(self,payload):
        from film_foundry.ui.printmaking_workspace import PrintmakingWorkspace
        page=PrintmakingWorkspace()
        self._attach_print_guard(page)
        page.result_ready.connect(self._record_result)
        page.set_source(payload['image'],payload.get('provenance'),payload.get('components'))
        name=payload.get('provenance',{}).get('name') or text('材料','Material')
        self.workspace_host.add_page(page,text('制版 · ','Print · ')+name)
        return page

    def _print_catalog_asset(self,asset):
        from film_foundry.ui.printmaking_workspace import PrintmakingWorkspace
        page=PrintmakingWorkspace();page.result_ready.connect(self._record_result)
        self._attach_print_guard(page)
        self.workspace_host.add_page(page,text('制版 · ','Print · ')+Path(asset['path']).name)
        page.load_asset(asset,film_config=self._config() if asset.get('family')=='film' or asset['kind']=='scanner_raw' else None)

    def _show_material_workspace(self,family):
        from film_foundry.ui.material_lab_window import create_material_window
        window=self._material_windows.get(family)
        if window is None:window=self._mount_material_workspace(create_material_window(family),family)
        self.workspace_host.setCurrentWidget(window)
        return window

    def _choose_darkroom_preset(self, paths, initial=None, *, parent=None):
        from film_foundry.ui.darkroom_preset import DarkroomPresetDialog
        dialog = DarkroomPresetDialog(self, paths, initial, parent=parent)
        dialog.accepted.connect(dialog.create)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()
        return dialog

    def _choose_catalog_material(self, paths):
        from film_foundry.ui.material_chooser import MaterialChooser
        # A modal selector owns no document. Cancelling never changes the old work.
        def choose_room(chooser):
            chooser.preview.set_suspended(True)
            presets = self._choose_darkroom_preset(chooser.paths, parent=chooser)
            presets.rejected.connect(lambda: chooser.preview.set_suspended(False))
            presets.accepted.connect(chooser.reject)

        dialog=MaterialChooser(self.root.qt,paths=paths,current_key=self.film_preset.get(),
                               choose_room=choose_room)
        self._material_chooser=dialog
        def chosen():
            selection=dialog.selection
            if selection is None:return
            try:
                if any(not Path(path).is_file() for path in paths):raise ValueError(text('源文件已移动或不存在','Source file moved or missing'))
                if len(paths)==1:self._open_catalog_source(paths[0],selection['family'],selection=selection)
                else:self._open_catalog_batch(paths,selection['family'],selection=selection)
            except (OSError,ValueError,TypeError,KeyError) as exc:
                QtWidgets.QMessageBox.warning(self.root.qt,text('无法创建工作','Cannot create work'),str(exc))
        dialog.accepted.connect(chosen);dialog.finished.connect(dialog.deleteLater);dialog.open()
        return dialog

    def _open_catalog_source(self, path, family, *, selection=None):
        if selection is not None:
            from film_foundry.app.material_selection import validate_selection
            selection=validate_selection(selection)
            if selection['family']!=family:raise ValueError('Material family mismatch')
        if family=="film":
            if self._processing:raise ValueError(text("胶片任务仍在运行，请完成后切换来源","Wait for the current film task before replacing its source"))
            return self.work_sessions.protect(lambda:self._replace_film_sources([str(path)],material_key=selection['key'] if selection else None,
                invert_photo=bool(selection and selection.get('invert_photo'))),pages=[self.film_workspace])
        from film_foundry.ui.material_lab_window import create_material_window
        # A new selection creates a new work document; older material work stays reachable.
        key=family if family not in self._material_windows else 'source:'+family+':'+str(len(self._material_windows))
        window=create_material_window(family)
        try:
            if selection:
                window.apply_material_definition(selection['material'], invert_photo=selection.get('invert_photo', False))
        except Exception:
            window.close();window.deleteLater();raise
        self._mount_material_workspace(window,key)
        window.config_tabs.setCurrentWidget(window.process_group)
        size=window.work_size.value()
        window._submit(lambda:window.session.open_image(path,size),text("读取图像…","Reading image…"),body_index=0)
        window.dng_note.offer([path])

    def _replace_film_sources(self,paths,*,material_key=None,invert_photo=False):
        self._storage_book = None
        self._preparation_preset = None
        self._film_workspace_files.unrecorded_presets.clear()
        self.preview_pages.setCurrentIndex(0)
        self._scan_version_path=None
        self._frame_exposure_offsets={}
        self._active_roll=None;self._selected_photos=list(paths);self._sync_selected_photos()
        self.mode_choice.qt.setEnabled(True);self.pages[self.page_index['film']].qt.setEnabled(True)
        self._apply_new_work_defaults()
        self._recipe_base.exposure.invert_photo = invert_photo
        self.input_path.set(paths[0]);self.pipeline_mode.set('full')
        self.link_scanner.set(True);self.auto_develop.set(True)
        if material_key is not None:
            self.material_color_filter='all';self.material_origin_filter='all'
            self.material_color_display.set(next(label for label,key in self._color_filter_labels.items() if key=='all'))
            self.material_origin_display.set(next(label for label,key in self._origin_filter_labels.items() if key=='all'))
            self._applying_recommendations=True
            try:
                self.film_preset.set(material_key)
            finally:
                self._applying_recommendations=False
        self._apply_recommended_development();self._apply_matching_scanner()
        self._update_mode_visibility();self.navigation.setCurrentRow(self.page_index['film']);self.show_workbench()
        self.dng_note.offer(paths)
        self.edit_tools.timer.stop();self.edit_tools.initialize()
        if self.last_work.unclean:self.last_work.capture()

    def _sync_selected_photos(self):
        self.selection_list.clear()
        for path in self._selected_photos:
            item=QtWidgets.QListWidgetItem(Path(path).name);item.setToolTip(path);item.setData(QtCore.Qt.ItemDataRole.UserRole,path);self.selection_list.addItem(item)

    def _focus_selected_photo(self,path):
        if not self._processing and path:
            self.input_path.set(path)
            if self.pipeline_mode.get()=='scan':self.negative_path.set(path)

    def _open_catalog_batch(self,paths,family,*,selection=None):
        if selection is not None:
            from film_foundry.app.material_selection import validate_selection
            selection=validate_selection(selection)
            if selection['family']!=family:raise ValueError('Material family mismatch')
        if family!='film':
            from film_foundry.ui.material_batch_dialog import MaterialBatchDialog
            from film_foundry.app.material_lab_session import SHEET_FAMILIES
            from film_foundry.ui.sheet_lab_window import SheetBatchWindow
            dialog=SheetBatchWindow(family,paths,load_source=False) if family in SHEET_FAMILIES else MaterialBatchDialog(family,paths,self.root.qt,load_source=False)
            try:
                if selection:
                    dialog.apply_material_definition(selection['material'], invert_photo=selection.get('invert_photo', False))
            except Exception:
                dialog.close();dialog.deleteLater();raise
            from film_foundry.ui.desktop_library import FAMILIES
            label=next(text(zh,en) for key,zh,en in FAMILIES if key==family)
            self._mount_material_workspace(dialog,'batch:'+str(id(dialog)),text('批量 · ','Batch · ')+label)
            dialog.config_tabs.setCurrentWidget(dialog.process_group)
            size=dialog.work_size.value()
            dialog._submit(lambda:dialog.session.open_image(paths[0],size),text('读取首张图像','Reading first image'))
            return
        if self._processing:raise ValueError(text('请等待当前任务完成','Wait for the current task'))
        self.work_sessions.protect(lambda:self._replace_film_sources(paths,material_key=selection['key'] if selection else None,
                invert_photo=bool(selection and selection.get('invert_photo'))),pages=[self.film_workspace])

    def _record_generated_result(self,record):
        self.root.after(0,lambda:self._record_result(record))

    def _record_result(self,record):
        from film_foundry.app.desktop_catalog import DesktopCatalog
        catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
        try:catalog.register_result(record)
        except (OSError,ValueError) as exc:
            self._result_index_errors.append(str(exc));self.status.set(text('结果已保存，图库索引写入失败：','Results saved; catalog update failed: ')+str(exc));return
        if self.library_view:
            self.library_view.refresh()
        self._film_task_context_key=None
        self._refresh_source_summary()
        for stack in catalog.results:
            page=self.workspace_host.find_page('result:'+stack['id'])
            if page is not None:
                selected=page.selected_asset()
                page.load(dict(stack,focus_asset=selected['id'] if selected else None))

    def open_film_process_workspace(self,path=None,*,new=False,config=None):
        from film_foundry.ui.film_process_workspace import FilmProcessWorkspace
        pages=[p for p in self.workspace_host._pages if isinstance(p,FilmProcessWorkspace)]
        page=None
        if path:
            from film_foundry.app.catalog_assets import path_key
            page=next((p for p in pages if p.final_path is None and path_key(p.path or getattr(p,'_opening_path',None))==path_key(path)),None)
        elif not new:page=pages[-1] if pages else None
        if page is None:
            # New drafts keep the recipe of their originating work. Continuing
            # a checkpoint uses its own frozen recipe, never this provider.
            snapshot=copy.deepcopy(config if config is not None else legacy.DarkroomConfig() if path else self._config())
            page=FilmProcessWorkspace(lambda:copy.deepcopy(snapshot))
            page.result_ready.connect(self._record_result)
            page.view_result.connect(lambda path:self._open_result_artifact(path,'film'))
            def remember(checkpoint):
                from film_foundry.app.desktop_settings import remember_work
                remember_work(checkpoint,'process',Path(checkpoint).name)
                old_title,key,closable=self.workspace_host._pages[page]
                title=text('冲洗完成 · ','Developed · ') if page.final_path else text('分段冲洗 · ','Reaction stages · ')
                title+=Path(page.final_path or checkpoint).name
                self.workspace_host._pages[page]=(title,key,closable)
                index=self.workspace_host.indexOf(page);self.workspace_host.setTabText(index,title);self.workspace_host.setTabToolTip(index,title)
                if self.workspace_host.currentWidget() is page:self._set_workspace_heading(title)
                if self.library_view:self.library_view.sidebar.refresh()
            page.checkpoint_ready.connect(remember)
            title=text('分段冲洗','Reaction stages')+((' · '+Path(path).name) if path else '')
            self.workspace_host.add_page(page,title,key='film-process' if not pages else 'film-process:'+str(id(page)))
            if path:
                page._opening_path=path;page.open_from(path)
        self.workspace_host.setCurrentWidget(page)
        return page

    def _start_current_process(self):
        if self._processing or self._active_roll is not None:return
        try:
            from film_foundry.app.film_task import available_latent
            from film_foundry.app.output_destination import default_output_directory
            source=Path(self.negative_path.get())
            if self.pipeline_mode.get()!='develop_latent' or not available_latent(source):return
            config=copy.deepcopy(self._config())
            name=source.name.removesuffix('.darkroom_latent.npz')+'.ffprocess.npz'
            output,_=QtWidgets.QFileDialog.getSaveFileName(self.film_workspace,text('保存分段冲洗起点','Save reaction-stage starting point'),str(default_output_directory()/name),'Process (*.ffprocess.npz)')
            if not output:return
            page=self.open_film_process_workspace(new=True,config=config)
            from film_foundry.app.source_seed import offset_for
            page.start_from(source,output,config=config,path_seed_offset=offset_for(source,self._path_seed_offsets))
        except (ValueError,OSError,KeyError) as exc:self.status.set(str(exc))

    def _open_result_artifact(self,path,family,*,body_id=None,rework=False,stage=None,_approved=False,config=None,scan_version=None):
        if family=='film' and (stage=='state' or path.endswith('.ffprocess.npz')):
            self.open_film_process_workspace(path);return
        if family=='film':
            if self._processing:raise ValueError(text('请等待当前任务完成','Wait for the current task'))
            if not _approved:
                return self.work_sessions.protect(lambda:self._open_result_artifact(path,family,body_id=body_id,rework=rework,stage=stage,_approved=True,config=config,scan_version=scan_version),pages=[self.film_workspace])
            if not Path(path).is_file():raise ValueError(text('文件已移动或不存在','File moved or missing'))
            self._preview_timer.stop();self._preview_pending=False
            self._film_task_context_key=None
            self._scan_raw_path=None
            self.scan_raw.set_source(None)
            self._scan_version_path=scan_version
            self._frame_exposure_offsets={}
            self._active_roll=None;self._selected_photos=[];self._sync_selected_photos()
            latent=stage=='latent' or path.endswith('.darkroom_latent.npz')
            self.negative_path.set(path);self.pipeline_mode.set('develop_latent' if latent else 'scan');self._update_mode_visibility()
            if not latent and config is None:
                from film_foundry.app.film_task import initial_scan_settings
                context = self._current_film_context() or {}
                settings = initial_scan_settings(path, context.get('metadata') or {})
                if settings is not None:
                    key, negative = settings
                    self.scanner_preset.set(key)
                    self.scan_invert.set(negative)
                    self.scan_remove_base.set(negative)
                    self._clear_scan_base_pick = True
            if scan_version or (config is not None and config.scanner.material_role):
                self.scanner_preset.set('')
            if config is not None:self._apply_loaded_config(config)
            self.mode_choice.qt.setEnabled(True);self.pages[self.page_index['film']].qt.setEnabled(True);self.show_workbench()
            self.navigation.setCurrentRow(self.page_index['develop' if latent else 'scan'])
            self.edit_tools.timer.stop();self.edit_tools.initialize()
            self._preview_edited();self._start_preview();return
        from film_foundry.ui.material_lab_window import create_material_window
        key='inspect:'+str(Path(path).resolve())
        window=self._material_windows.get(key)
        if window is not None:
            self.workspace_host.setCurrentWidget(window)
            if body_id:window.select_catalog_body(body_id,rework=rework)
            return
        window=self._mount_material_workspace(create_material_window(family),key,text('材料 · ','Material · ')+Path(path).name)
        window._catalog_body_selection=(body_id,rework)
        window.open_archive(path)

    def _open_scan_version(self,path):
        from film_foundry.app.film_task import scan_version_context, rescan_config
        from film_foundry.app.desktop_catalog import DesktopCatalog
        from film_foundry.ui.film_task_context import scan_version_hint
        if self._processing:raise ValueError(text('请等待当前任务完成','Wait for the current task'))
        catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
        # Check before asking to replace work, and again after an asynchronous save.
        context=scan_version_context(path,catalog)
        if context['problem']:raise ValueError(scan_version_hint(context))
        def open_now():
            context=scan_version_context(path,catalog)
            if context['problem']:
                self.status.set(scan_version_hint(context));return
            config=rescan_config(context,self._config())
            self._open_result_artifact(context['medium'],'film',config=config,
                                       scan_version=context['path'],_approved=True)
            self.status.set(text('已载入此版本的扫描设置；执行后另存新成片。','Scan settings restored; execution saves a new image.'))
        return self.work_sessions.protect(open_now,pages=[self.film_workspace])

    def _open_catalog_asset(self,asset,action,target=None):
        path=asset['path']
        if not Path(path).is_file():raise ValueError(text('文件已移动或不存在','File moved or missing'))
        if action=='image':return self._open_catalog_source(path,target or 'film')
        if action=='scan' and asset['kind'] in ('material', 'auxiliary', 'group'):
            return self._scan_product(path, asset.get('body_id'))
        if action=='reexpose':return self._send_result_to_material(path,target,body_id=asset.get('body_id'))
        return self._open_result_artifact(path,asset.get('family','film'),body_id=asset.get('body_id'),rework=action=='continue',stage=asset['kind'])

    def _open_result_stack(self,entry):
        from film_foundry.ui.desktop_library import ResultStackView
        key='result:'+entry['id'];page=self.workspace_host.find_page(key)
        if page is None:
            from film_foundry.app.desktop_catalog import DesktopCatalog
            catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
            page=ResultStackView(entry,self._open_result_artifact,send_medium=self._send_result_to_material,
                open_scan=self._open_scan_version,
                catalog=catalog,open_asset=self._open_catalog_asset,print_asset=self._print_catalog_asset,
                annotations_changed=lambda:self.library_view.refresh() if self.library_view else None)
            self.workspace_host.add_page(page,text('结果 · ','Result · ')+entry['label'],key=key)
        else:
            page.load(entry);self.workspace_host.setCurrentWidget(page)

    def _resume_material_batch(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self.root.qt,text('打开材料批次','Open material batch'),'','Material batch (material_batch.json)')
        if not path:return
        try:
            from film_foundry.app.material_batch_run import load_plan
            from film_foundry.ui.material_batch_dialog import MaterialBatchDialog
            from film_foundry.ui.sheet_lab_window import SheetBatchWindow
            from film_foundry.ui.material_batch_io import resume
            _,plan=load_plan(path);kind=plan['settings']['kind']
            factory=MaterialBatchDialog if kind in ('peel','integral','plate') else SheetBatchWindow
            page=factory(kind,[item['source'] for item in plan['items']],load_source=False)
            self._mount_material_workspace(page,'batch-resume:'+str(id(page)),text('恢复批次','Resume batch'))
            resume(page,path)
        except Exception as exc:self.status.set(str(exc))

    def _send_result_to_material(self,path,family,*,body_id=None):
        if family=='film':return self._expose_result_on_film(path,body_id=body_id)
        window=self._show_material_workspace(family)
        if window.busy:raise ValueError(text('该材料正在处理，请稍后重试','This material is busy; try again when it completes'))
        window.choose_optical_source(path,body_id=body_id)

    def _expose_result_on_film(self,path,*,body_id=None):
        if self._processing:raise ValueError(text('请等待当前任务完成','Wait for the current task'))
        from film_foundry.ui.optical_source_panel import OpticalSourcePanel
        from film_foundry.app.optical_cascade import source_choices,expose_medium_file
        from film_foundry.app.output_destination import default_output_directory
        from film_foundry.ui.inline_editor import present_inline_editor
        dialog=QtWidgets.QDialog(self.film_workspace);dialog.setWindowTitle(text('胶片光学曝光','Optical exposure onto film'))
        layout=QtWidgets.QVBoxLayout(dialog);panel=OpticalSourcePanel(path,source_choices(path),dialog);layout.addWidget(panel)
        if body_id is not None:panel.body.setCurrentIndex(panel.body.findData(body_id))
        panel.cancelled.connect(dialog.reject)
        def apply():
            if self._processing:return
            try:
                selected,relay=panel.selection();config=self._config()
                target,_=QtWidgets.QFileDialog.getSaveFileName(dialog,text('保存未冲洗潜影','Save undeveloped exposure'),
                    str(default_output_directory()/(Path(path).stem+'.darkroom_latent.npz')),'Latent (*.darkroom_latent.npz)')
                if not target:return
                if not target.endswith('.darkroom_latent.npz'):target+='.darkroom_latent.npz'
            except (ValueError,OSError) as exc:self.status.set(str(exc));return
            self._active_roll=None
            def work():return expose_medium_file(path,target,config,relay,body_id=selected,control=self._workflow_control(self._cancel_flag))
            def done(_):
                self._record_result({'key':'photo:'+str(Path(path).resolve()),'source':str(Path(path).resolve()),'label':Path(path).name,
                    'family':'film','medium':str(target),'artifacts':{}})
                self._open_result_artifact(str(target),'film')
            self._submit_workspace_job(work,done);dialog.accept()
        panel.applied.connect(apply);self.show_workbench();present_inline_editor(self.film_workspace,dialog)

    def _half_frame_work(self, paths=None, *, formed=False):
        if self._processing:return
        from film_foundry.ui.half_frames import HalfFrameDialog
        from film_foundry.app.half_frames import half_frame_work
        from film_foundry.ui.inline_editor import present_inline_editor
        owner=self.workspace_host.currentWidget()
        if paths is None or isinstance(paths, bool):
            paths = self._workspace_photos(pair=True) or []
        config = self._config()
        first_slot = (config.film_border.strip_frame_index or 1) if config.film.halide_pattern else None
        dialog=HalfFrameDialog(paths[:2],formed=formed,first_stock_slot=first_slot,parent=owner)
        def accepted():
            mode=dialog.mode.currentData()
            inputs=tuple(dialog.paths)
            folder=QtWidgets.QFileDialog.getExistingDirectory(self.root.qt,text('保存半格冲扫结果','Save half-frame results'),self.output_path.get())
            if not folder:return
            if dialog.stock_slot is not None:
                config.film_border.strip_frame_index = dialog.stock_slot.value()
            def register(record):
                self.root.after(0, lambda: self._record_result(record))
            self._submit_workspace_job(lambda: half_frame_work(inputs, mode, config, folder,
                control=self._workflow_control(self._cancel_flag), on_result=register))
        present_inline_editor(owner,dialog,accepted)

    def open_roll_workspace(self):
        from film_foundry.ui.roll_workspace import RollWorkspace
        from film_foundry.app.desktop_settings import load_settings
        if self.roll_view is None:
            workspace = Path(load_settings()['workspace'])
            legacy = workspace / 'user_presets' / 'electronic_rolls'
            storage = legacy if legacy.is_dir() else workspace / 'electronic_rolls'
            self.roll_view=RollWorkspace(storage,self._submit_workspace_job,self._configure_roll,self.open_library,cancel=self._request_cancel,present=self._present_workspace_dialog,
                                         send_medium=self._send_result_to_material)
            self.workspace_host.add_page(self.roll_view,text('整卷暗房','Roll darkroom'),key='roll',closable=False)
        elif not self._processing:
            self.roll_view.refresh()
        self.workspace_host.setCurrentWidget(self.roll_view)
        self.roll_view.set_busy(self._processing)

    def _configure_roll(self,session,stage=None,*,destination=None,recovery_config=None):
        if self._processing:return
        if session is None:return
        if stage=='scan_pair':
            first=(self.roll_view.strips.selected-1)//2*2+1
            pair=[session.data['frames'].get(str(i)) for i in (first,first+1)]
            if any(r is None or r.get('unexposed') for r in pair):
                self.roll_view.status.setText(text('这一对中有未曝光格，可使用独立扫描。','This pair contains an unexposed frame. Use individual scanning.'))
                return
            self._half_frame_work([r['medium'] for r in pair],formed=True)
            return
        if stage in ('develop','scan') and destination is None:
            from film_foundry.ui.output_destination import OutputDestinationDialog
            from film_foundry.ui.inline_editor import present_inline_editor
            dialog=OutputDestinationDialog(session.data['roll'].get('label') or text('整卷','Whole roll'),self.roll_view or self.film_workspace)
            present_inline_editor(self.roll_view or self.film_workspace,dialog,lambda:self._configure_roll(session,stage,destination=dialog.directory))
            return
        if stage is None:
            if session.data['phase']!='sealed':return
            from film_foundry.ui.roll_process_dialog import RollProcessDialog
            from film_foundry.model.config import DarkroomConfig
            from dataclasses import asdict
            try:
                key='roll-recipe:'+str(session.path)
                existing=self.find_configuration_dialog(key)
                if existing is not None:existing.raise_();return
                config=(DarkroomConfig.from_dict(recovery_config) if recovery_config is not None else
                    DarkroomConfig.from_dict(session.data['recipe_draft']) if session.data.get('recipe_draft') else self._config())
                # Use the exposed material to choose native topology; never a currently selected photo stock.
                from film_foundry.app.roll_peek import RollPeek
                frames = [f['frame_index'] for f in session.data['roll']['frames'] if f['state']=='latent']
                dialog = RollProcessDialog(session.process_config(config), self.root.qt, frames=frames,
                    peek=lambda cfg, index=None: RollPeek(session.path, cfg, frame_index=index))
                dialog._recovery_roll_path=str(session.path)
                def apply_recipe():
                    # Another tab may have started the roll while this draft
                    # stayed open. Re-read its phase; never thaw frozen baths.
                    from film_foundry.app.electronic_roll import RollSession
                    current=RollSession(session.path)
                    if current.data['phase']!='sealed' or self._processing:
                        self.roll_view.status.setText(text('本卷已开始冲洗，药水已冻结；未应用草稿','Development has started; chemistry is frozen. Draft not applied.'));return
                    try:
                        current.data['recipe_draft']=asdict(dialog.config);current.save()
                        self.roll_view.refresh()
                    except (ValueError,OSError) as exc:self.roll_view.status.setText(str(exc))
                self._present_workspace_dialog(dialog,key=key,on_accept=apply_recipe)
            except Exception as exc:
                self.roll_view.status.setText(str(exc))
            return
        new_roll = (self._active_roll is None or self._active_roll.path != session.path
                    or getattr(self, '_roll_preview_index', None) is None)
        reference = None
        index = None
        if stage in ('settings_scan', 'scan'):
            index = self.roll_view.strips.selected if self.roll_view else 1
            reference = session.data['frames'].get(str(index))
            if not reference or not reference.get('medium'):
                self.status.set(text('这格没有已冲洗的介质。','The selected frame has no developed medium.'))
                return
        self._active_roll = session
        self._roll_preview_index = index
        if reference:
            self.negative_path.set(str(reference['medium']))
        self._frame_exposure_offsets={}
        self._selected_photos=[];self._sync_selected_photos()
        for view in (self.input_view,self.result_view,self.inspector_view):
            view.clear_image()
            view.histogram_bins=None
        self.preview_histogram.bins=None;self.preview_histogram.update()
        self.pipeline_mode.set('develop_latent' if session.data['phase'] in ('sealed','developing') else 'scan')
        self._update_mode_visibility();self.mode_choice.qt.setEnabled(False)
        if reference and new_roll:
            from film_foundry.app.film_task import initial_scan_settings
            context = self._current_film_context() or {}
            settings = initial_scan_settings(reference['medium'], context.get('metadata') or {})
            if settings:
                _, negative = settings
                self.scan_invert.set(negative)
                self.scan_remove_base.set(negative)
                self._clear_scan_base_pick = True
        self.pages[self.page_index['film']].qt.setEnabled(False)
        if stage in ('develop','scan'):
            try:
                if destination is None and not self.output_path.get().strip():raise ValueError(text('请选择输出目录','Choose an output directory'))
                config=self._config();output=Path(destination or self.output_path.get())
                if stage=='develop' and session.data.get('recipe_draft'):
                    from film_foundry.model.config import DarkroomConfig
                    config.chemistry=DarkroomConfig.from_dict(session.data['recipe_draft']).chemistry
            except Exception as exc:
                self.status.set(str(exc))
                if self.roll_view:self.roll_view.status.setText(str(exc))
                return
            def work():
                callback=lambda record:self.root.after(0,lambda record=record:self._record_result(record))
                control=self._workflow_control(self._cancel_flag)
                if stage=='develop':session.develop(config,output,control=control,on_result=callback)
                else:session.scan(config,control=control,on_result=callback,output=output)
            self._submit_workspace_job(work,refresh_roll=True)
        else:
            self.show_workbench();self.navigation.setCurrentRow(self.page_index['scan'])
            if stage == 'settings_scan' and reference:
                self.status.set(text(f'以第 {index} 格预览。锁定本帧后，整卷沿用这组黑白位。',
                                     f'Previewing frame {index}. Lock its endpoints to use them for the roll.'))
                self._start_preview()

    def _submit_workspace_job(self,work,done=None,*,refresh_roll=False):
        if self._processing:
            self.status.set(text('已有任务运行中','A task is already running'));return
        self._cancel_flag=legacy.CancelFlag();self._processing=True;self._task_serial+=1
        self._result_index_errors=[]
        self._preview_timer.stop();self._invalidate_preview();self._preview_pending=False
        self._set_process_button_mode('cancel');self._sync_activity_ui()
        def finish(value,error):
            try:
                if refresh_roll and self.roll_view:self.roll_view.refresh()
            finally:
                self._finish_process()
            if self._active_roll:
                self.pipeline_mode.set('develop_latent' if self._active_roll.data['phase'] in ('sealed','developing') else 'scan')
                self._update_mode_visibility();self._sync_activity_ui()
            if error is not None:
                cancelled = self._is_cancelled(error)
                message = text('任务已取消', 'Task cancelled') if cancelled else str(error)
                self.status.set(message)
                if self.roll_view:self.roll_view.status.setText(message)
                if not cancelled:
                    QtWidgets.QMessageBox.warning(self.root.qt,text('任务未完成','Task incomplete'),message)
            else:
                if done:done(value)
                self.status.set(text('结果已保存，图库索引写入失败：','Results saved; catalog update failed: ')+self._result_index_errors[0] if self._result_index_errors else text('任务完成','Task complete'))
        def run():
            value=None;error=None
            try:value=work()
            except Exception as exc:
                if not self._is_cancelled(exc):
                    from film_foundry.app.crash_journal import record_exception
                    record_exception('Desktop workspace task',exc)
                error=exc
            self.root.after(0,lambda:finish(value,error))
        Thread(target=run,daemon=True).start()

    def open_embedded_editor(self, bank):
        if bank=='runtime':
            from film_foundry.ui.runtime_settings import RuntimeSettings
            dialog=QtWidgets.QDialog(self.root.qt);dialog.setWindowTitle(text('运行与输出设置','Runtime & output settings'));dialog.resize(780,610)
            editor=RuntimeSettings(parent=self.root,config=self._config(),identity=self._frame_identity,embedded=True,
                on_apply=lambda config:(self._apply_editor_bank('runtime',config),setattr(self,'_frame_identity',editor.read_identity())))
            self._editor_windows['runtime']=editor
            def forget_runtime(*_):
                if self._editor_windows.get('runtime') is editor:self._editor_windows.pop('runtime',None)
            dialog.finished.connect(forget_runtime)
            layout=QtWidgets.QVBoxLayout(dialog);editor.root.qt.setParent(dialog,QtCore.Qt.WindowType.Widget);layout.addWidget(editor.root.qt)
            buttons=QtWidgets.QDialogButtonBox();layout.addWidget(buttons)
            buttons.addButton(text('应用并关闭','Apply and close'),QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
            buttons.addButton(text('取消','Cancel'),QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
            def apply_runtime():
                try:
                    config=editor._config_from_controls();identity=editor.read_identity()
                    self._apply_editor_bank('runtime',config);self._frame_identity=identity;dialog.accept()
                except (ValueError,TypeError) as exc:editor.status.set(str(exc))
            buttons.accepted.connect(apply_runtime);buttons.rejected.connect(dialog.reject)
            dialog._editor=editor
            self._present_workspace_dialog(dialog)
            return
        editor=self._editor_windows.get(bank)
        if editor is None or not editor.root.winfo_exists():
            try:
                from film_foundry.tools.run_film_material_editor import FilmMaterialEditor
                from film_foundry.tools.run_develop_process_editor import DevelopProcessEditor
                from film_foundry.tools.run_scanner_render_editor import ScannerRenderEditor
                from film_foundry.ui.runtime_settings import RuntimeSettings
                cls={'film':FilmMaterialEditor,'develop':DevelopProcessEditor,'scanner':ScannerRenderEditor,
                     'positive_scanner':ScannerRenderEditor,'runtime':RuntimeSettings}[bank]
                kwargs={'interpretation':'positive'} if bank=='positive_scanner' else {'identity':self._frame_identity} if bank=='runtime' else {}
                def apply(config):
                    identity=editor.read_identity() if bank=='runtime' else None
                    self._apply_editor_bank(bank,config)
                    if bank=='runtime':self._frame_identity=identity
                editor=cls(parent=self.root,config=self._config(),on_apply=apply,embedded=True,**kwargs)
                # Identify the base without loading it over the working adjustments.
                preset = getattr(self, ('scanner' if bank == 'positive_scanner' else bank) + '_preset')
                key = preset.get()
                label = next((name for name, value in editor.preset_display_to_key.items() if value == key), None)
                if label is not None:
                    editor.preset_name.set(key)
                    editor.preset_display.set(label)
                self._editor_windows[bank]=editor
                if hasattr(self,'work_sessions'):
                    from dataclasses import asdict
                    self.work_sessions.film_saved['desktop_work']['editors'][bank]=asdict(editor._config_from_controls())
            except Exception as exc:self.status.set(str(exc));return
        if bank == 'film' and self.workspace_host.currentWidget() is not getattr(self, 'editor_host', None):
            if self.workspace_host.currentWidget() is self.film_workspace:
                editor.coating_photo = self._material_preview_source
            else:
                photos = self._workspace_photos()
                sample = Path(photos[0]) if photos and Path(photos[0]).is_file() else None
                editor.coating_photo = lambda: sample
        if bank == 'develop' and self.workspace_host.currentWidget() is not getattr(self, 'editor_host', None):
            photos = self._workspace_photos()
            editor.insect_photo = photos[0] if photos else None
            editor.preview_photo = editor.insect_photo
            editor.bath_preview_context = self._bath_preview_context if self.workspace_host.currentWidget() is self.film_workspace else None
            editor.insect_preview_config = self._gate_preview_config if self.workspace_host.currentWidget() is self.film_workspace else None
        if hasattr(editor,'controls_scroller'):
            from film_foundry.ui.editor_navigator import install_editor_navigator
            install_editor_navigator(editor)
        if hasattr(editor, 'set_execution_context'):
            editor.set_execution_context(self._config())
        self._ensure_editor_host()
        if self.editor_tabs.indexOf(editor.root.qt)<0:
            editor.root.qt.hide();editor.root.qt.setWindowFlags(QtCore.Qt.WindowType.Widget)
            self.editor_tabs.addTab(editor.root.qt,text(*{'film':('材料','Material'),'develop':('流程','Process'),'scanner':('扫描','Scanner'),
                'positive_scanner':('正像扫描','Positive scanner'),'runtime':('运行设置','Runtime settings')}[bank]))
        self._embedded_editor_keys.add(bank)
        self.editor_tabs.setCurrentWidget(editor.root.qt);self.workspace_host.setCurrentWidget(self.editor_host)

    def _ensure_editor_host(self):
        if self.editor_host is None:
            self.editor_host=QtWidgets.QWidget();layout=QtWidgets.QVBoxLayout(self.editor_host)
            layout.setContentsMargins(0,6,0,0)
            self.editor_tabs=QtWidgets.QTabWidget();layout.addWidget(self.editor_tabs,1)
            self.workspace_host.add_page(self.editor_host,text('材料与预设','Materials & presets'),key='editors',closable=False)

    def _has_share_target(self):
        page=self.workspace_host.currentWidget()
        if page is self.film_workspace:return True
        if page is self.editor_host:return getattr(self,'_library_share_target',False)
        return page is self.library_view and self.work_sessions.has_content(self.film_workspace)

    def open_preset_library(self):
        from film_foundry.ui.preset_exchange import PresetLibrary
        self._library_share_target=self._has_share_target()
        self._ensure_editor_host()
        page=next((self.editor_tabs.widget(i) for i in range(self.editor_tabs.count()) if isinstance(self.editor_tabs.widget(i),PresetLibrary)),None)
        if page is None:
            page=PresetLibrary(current=self._recipe_export_config,apply=self._apply_shared_presets,
                can_apply=self._can_apply_preset,edit=self._edit_library_preset,changed=self._preset_library_changed)
            self.editor_tabs.insertTab(0,page,text('预设管理','Preset library'))
        else:page.refresh()
        page.set_film_target(self._library_share_target)
        self.editor_tabs.setCurrentWidget(page);self.workspace_host.setCurrentWidget(self.editor_host)
        return page

    def _preset_library_changed(self):
        # Changing catalogue files is not a request to change the active image.
        config=self._config();pairing=(self.link_scanner.get(),self.auto_develop.get())
        baselines={key:copy.deepcopy(value) for key,value in self.control_resets.baselines.items()}
        ready=self._auto_preview_ready;self._auto_preview_ready=False
        try:
            self._refresh_all_preset_combos();self._apply_loaded_config(config)
            self.link_scanner.set(pairing[0]);self.auto_develop.set(pairing[1])
            self.control_resets.baselines=baselines
        finally:self._auto_preview_ready=ready

    def _share_current_presets(self):
        from film_foundry.app.preset_exchange import current_items
        from film_foundry.ui.preset_exchange import SharePresetsDialog
        try:self._present_workspace_dialog(SharePresetsDialog(current_items(self._recipe_export_config()),self.root.qt))
        except (ValueError,TypeError) as exc:self.status.set(str(exc))

    def _import_recipe(self):
        self.open_preset_library().import_file()

    def _can_apply_preset(self,kind):
        mode=self.pipeline_mode.get()
        return kind!='solution' and not (kind in ('film','capture') and mode in ('scan','develop_latent') or kind=='develop' and mode in ('scan','expose'))

    def _apply_shared_presets(self,items,*,validate_only=False):
        from film_foundry.app.preset_exchange import apply_items
        if any(not self._can_apply_preset(item['kind']) for item in items):
            raise ValueError(text('该阶段已冻结，请仅保存为预设','This stage is frozen; save the preset for later'))
        config=apply_items(self._config(),items)
        from film_foundry.app.preset_validation import check_effective
        check_effective(config, self.pipeline_mode.get())
        if validate_only:return config
        paired=(self.link_scanner.get(),self.auto_develop.get());kinds={item['kind'] for item in items}
        self._apply_loaded_config(config)
        if not kinds.intersection(('film','scanner')):self.link_scanner.set(paired[0])
        if not kinds.intersection(('film','develop')):self.auto_develop.set(paired[1])
        self.status.set(text('已应用勾选的预设；运行与输出设置保留','Selected presets applied; runtime and output settings retained'))

    def _edit_library_preset(self,item):
        from film_foundry.app.preset_exchange import apply_items
        kind=item['kind']
        if kind=='solution':
            from film_foundry.ui.bath_solution_dialog import BathSolutionDialog
            self._present_workspace_dialog(BathSolutionDialog(item['payload']['action'],item['payload'],self.root.qt));return
        if kind=='capture':
            from film_foundry.ui.preset_exchange import ReceivePresetsDialog
            self._present_workspace_dialog(ReceivePresetsDialog([item],self.root.qt,on_apply=self._apply_shared_presets,can_apply=self._can_apply_preset,keep=False));return
        existing=self._editor_windows.get(kind)
        if existing is not None and existing.root.winfo_exists():
            if QtWidgets.QMessageBox.question(self.root.qt,text('载入预设副本','Load preset copy'),text('替换该编辑器中的草稿？当前工作区不会被更改。','Replace the draft in this editor? The working image is unchanged.'))!=QtWidgets.QMessageBox.StandardButton.Yes:return
        self.open_embedded_editor(kind)
        editor=self._editor_windows.get(kind)
        if editor is not None:editor._set_controls_from_config(apply_items(self._config(),[item]))

    def _open_runtime_settings(self):
        self.open_embedded_editor('runtime')

    @staticmethod
    def _coating_label(key):
        if key == "layered_response":
            return text("逐层计算响应", "Layered response")
        return text("每层独立颗粒", "Independent grain per coating")

    def _bind_coating_widget(self, key, widget):
        self._coating_widgets[key].append(widget)
        widget.toggled.connect(lambda checked: self._set_coating_choice(key, checked))

    def _set_coating_choice(self, key, checked):
        self._coating_choices[key] = checked
        self._refresh_formation_status()
        self._preview_edited()

    def _sync_film_preset_controls(self):
        super()._sync_film_preset_controls()
        path = legacy.film_preset_path(self.film_preset.get())
        if path.is_file():
            stock_config = self._recipe_base or legacy.DarkroomConfig.from_json(path)
            self._show_stock_optics(stock_config.film)
            self.force_bw.set(stock_config.mode == "bw_negative")
        self._sync_coating_execution()

    def _sync_coating_execution(self):
        from film_foundry.ui.coating_editor import separation_hint
        from film_foundry.contracts.roll_coating import has_layer_stock
        mode = self.pipeline_mode.get()
        capture = mode in ('full', 'develop', 'expose')
        supported = bool(self._recipe_base and self._recipe_base.film.supports_ordered_coatings)
        wet_light = bool(self._recipe_base and self._recipe_base.wet_light_requires_layers)
        masks = bool(self._recipe_base and has_layer_stock(self._recipe_base.film.halide_pattern))
        layered = supported and (self._coating_choices["layered_response"] or wet_light or masks) and capture
        if hasattr(self, 'preparation_status') and self._recipe_base:
            from film_foundry.ui.film_preparation import preparation_summary
            status = preparation_summary(self._recipe_base.film.halide_pattern, self._recipe_base.film_border)
            self.preparation_status.setText(status if capture else text("已随曝光冻结", "Frozen at exposure"))
        if capture and "spectral_exposure_profile" in self._profile_labels:
            self._profile_labels["spectral_exposure_profile"].set(
                self._exposure_spectrum_text(self._profiles["spectral_exposure_profile"]))
        frozen_roll = False
        if mode == 'develop_latent':
            if self._active_roll is not None:
                data = self._active_roll.data
                stack = data['material']['film'].get('coating_stack')
                layered = bool(stack and stack.get('mode', 'ordered') == 'ordered')
                frozen_roll = data['phase'] != 'sealed'
            else:
                try:
                    context = self._current_film_context() or {}
                except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                    context = {}
                layered = bool(context.get('metadata', {}).get('coating_ids'))
        grain = layered and mode != 'expose' and bool(self.enable_grain.get())
        response_hint = text("分别计算各乳剂的感光响应；关闭时使用整片等效记录。",
                             "Expose each emulsion separately. Clear to use effective stock records.")
        if not capture:
            response_hint = text("曝光已完成，沿用来源的感光记录。", "Exposure is complete. The source owns its records.")
        elif not supported:
            response_hint = separation_hint()
        elif masks:
            response_hint = text("片材制备的逐层遮版需要分层响应。", "Stock masks require a separate response for each coating.")
        elif wet_light:
            response_hint = text("湿片再曝光需要逐层潜影。", "Wet re-exposure requires a latent image for each coating.")
        if hasattr(self, 'coating_editor_link'):
            self.coating_editor_link.qt.setEnabled(capture and supported)
            self.coating_editor_link.qt.setToolTip(text("编辑层序、响应与透射", "Edit coating order, response and transmission") if capture and supported else response_hint)
        grain_hint = text("冲洗时为各乳剂独立生成颗粒，计算开销随层数增加。",
                          "Generate grain separately for each emulsion during development. Cost grows with layer count.")
        if mode in ('scan', 'expose'):
            grain_hint = text("冲洗时可设置颗粒。", "Grain is available during development.")
        elif frozen_roll:
            grain_hint = text("本卷已开始冲洗，沿用冻结设置。", "Development has begun with the saved roll settings.")
        elif not layered:
            grain_hint = text("需要逐层曝光形成的潜影。", "Requires a latent exposed by coating.")
        elif not self.enable_grain.get():
            grain_hint = text("先开启颗粒总开关。", "Enable grain first.")
        independent = self._coating_choices["independent_coating_grain"]
        if frozen_roll:
            saved = self._active_roll.data['config']
            grain = layered and saved['enable_grain']
            independent = saved['processing'].get('independent_coating_grain', False)
        for key, enabled, checked, hint in (
            ("layered_response", capture and supported and not (wet_light or masks), layered, response_hint),
            ("independent_coating_grain", grain and not frozen_roll, grain and independent, grain_hint),
        ):
            for widget in self._coating_widgets[key]:
                blocked = widget.blockSignals(True)
                widget.setChecked(checked)
                widget.blockSignals(blocked)
                widget.setEnabled(enabled)
                widget.setToolTip(hint)

    def _refresh_formation_status(self):
        if not self.root.winfo_exists():return
        from film_foundry.model.config import DarkroomConfig
        config = copy.deepcopy(self._recipe_base) if self._recipe_base is not None else DarkroomConfig()
        config.fast_mode = bool(self.fast_mode.get())
        config.processing.execution_mode = 'reduced_fast' if config.fast_mode else 'quality'
        config.processing.quality_mode = self.quality_mode.get()
        for key, value in self._coating_choices.items():
            setattr(config.processing, key, value)
        self._sync_coating_execution()
        self.formation_badge.set_config(config)
        self.full_algorithm.setChecked(not config.fast_mode)
        self.reduced_algorithm.setChecked(config.fast_mode)
        if self.pipeline_mode.get() in ('expose','develop','full') and config.film.supports_ordered_coatings:
            from film_foundry.contracts.roll_coating import has_layer_stock
            layered = config.processing.layered_response or config.wet_light_requires_layers or has_layer_stock(config.film.halide_pattern)
            label=text('逐层响应','Layered response') if layered else text('等效响应','Effective response')
            self.formation_badge.setText(self.formation_badge.text()+' · '+label)
        for key, action in zip(('draft','standard','high'),self.edit_tools.quality_actions):
            action.setCheckable(True);action.setChecked(key==config.processing.quality_mode)
            if action.isChecked():self.edit_tools.quick.setText(text('正式质量','Job quality')+' · '+action.text())
        for bank in ('film', 'develop'):
            editor = self._editor_windows.get(bank)
            if editor is not None and editor.root.winfo_exists():
                editor.set_execution_context(config)

    def _present_workspace_dialog(self,dialog,title=None,*,key=None,on_accept=None):
        if not key or not key.startswith('light-table:'):
            from film_foundry.ui.inline_editor import present_inline_editor
            if title:dialog.setWindowTitle(title)
            dialog.setProperty('configurationKey',key)
            return present_inline_editor(self.root.qt,dialog,on_accept)
        if on_accept is not None:dialog.accepted.connect(on_accept)
        self.workspace_host.add_page(dialog,title or dialog.windowTitle(),key=key)
        return dialog

    def find_configuration_dialog(self,key):
        return next((dialog for dialog in self.root.qt.findChildren(QtWidgets.QDialog)
                     if dialog.property('configurationKey')==key and dialog.isVisible()),None)

    def _open_editor(self, module_name):
        routes={"film_foundry.tools.run_film_material_editor":"film",
                "film_foundry.tools.run_develop_process_editor":"develop",
                "film_foundry.tools.run_scanner_render_editor":"scanner",
                "film_foundry.tools.run_positive_scanner_editor":"positive_scanner"}
        if module_name in routes:self.open_embedded_editor(routes[module_name])
        else:super()._open_editor(module_name)

    def run(self):
        self.open_library()
        self._offer_guides=True
        self.root.mainloop()

    def _end_preview_drag(self):
        self._dragging_preview=False
        if self.auto_preview.get():self._preview_edited()

    def _bind_auto_preview(self, owner):
        for slider in self.film_workspace.findChildren(QtWidgets.QSlider):
            slider.sliderPressed.connect(lambda:setattr(self,'_dragging_preview',True))
            slider.sliderReleased.connect(self._end_preview_drag)
        names = set(self.fields) | {
            "input_path", "negative_path", "pipeline_mode", "film_preset",
            "develop_preset", "scanner_preset", "frame_size", "developer_type",
            "fixer_type", "scan_remove_base", "scan_invert", "seed_strategy",
            "random_seed", "light_leak_template_display", "imprint_style_display",
            "imprint_side_display", "imprint_text", "imprint_time",
            "spatial_reference_mm", "frame_long_edge_mm",
        }
        # Export-only controls have no bearing on an interactive sample.
        names -= {"run_as_preview", "preview_long_edge", "fast_mode", "debug_output",
                  "comparison_grid", "save_sidecar", "save_scanner_raw",
                  "export_transparent_plate", "export_plate_set", "export_layer_pack"}
        names.update(("fast_mode", "quality_mode"))
        for name in names:
            variable=getattr(self,name)
            last=[variable.get()]
            def changed(value, last=last, name=name):
                if value != last[0]:
                    last[0]=value
                    if name in ("fast_mode", "quality_mode") and not self._job_preview:
                        return
                    frozen_source=self.pipeline_mode.get() in ("scan","develop_latent")
                    if name == "input_path" and frozen_source or name == "negative_path" and not frozen_source:
                        return
                    if name in ('input_path','negative_path','pipeline_mode'):
                        self._dragging_preview=False
                    if (name == 'reflection_light_ev' and self._auto_preview_ready
                            and not getattr(self, '_setting_reflection_ev', False)):
                        self._inherited_reflection_ev = None
                    if name in ('light_table_ev', 'light_table_temperature', 'reflection_light_ev',
                                'reflection_light_temperature_k', 'sensor_gain_ev') and self._auto_preview_ready:
                        # A selected region is resampled. A stored RGB value cannot be relit.
                        self._clear_scan_base_rgb = True
                    self._preview_edited()
            variable._bind_view(changed,owner)
        for editor in self.curve_editors.values():
            editor.changed.connect(self._preview_edited)

    def _invalidate_preview(self):
        self._preview_revision += 1
        if hasattr(self,"film_probe"):self.film_probe.publish(None)
        if self._preview_cancel is not None:
            self._preview_cancel.cancel()

    def _preview_edited(self):
        if not self._auto_preview_ready or not self.root.winfo_exists():
            return
        if hasattr(self,'overview') and self.overview.isVisible():self.overview.invalidate()
        if hasattr(self,'edit_tools'):self.edit_tools.schedule()
        if hasattr(self,'preview_history'):self.preview_history.synchronize()
        # Even in manual mode an edited recipe invalidates an in-flight frame.
        if self._active_coarse and self._dragging_preview:
            self._preview_revision += 1
        else:
            self._invalidate_preview()
        if not self._dragging_preview:self._sync_pipeline_bar()
        if self.auto_preview.get():
            self._preview_pending = True
            if self._dragging_preview:
                if not self._preview_timer.isActive():self._preview_timer.start(60)
            else:self._preview_timer.start(self.PREVIEW_DEBOUNCE_MS)
        self._set_preview_state("stale")

    def _change_auto_preview(self):
        if self.auto_preview.get():
            self._preview_edited()
        else:
            self._preview_timer.stop()
            self._preview_pending=False
        self._save_display_preferences(auto_preview=bool(self.auto_preview.get()))
        self._set_preview_state(self._preview_state_kind)

    def _run_auto_preview(self):
        if self.overview.isVisible():return
        if self._preview_pending and self.auto_preview.get() and not self._processing and not self._preview_running:
            self._start_preview(automatic=True)

    def _focused_frame_settings(self, path):
        source=str(path)
        index=self._selected_photos.index(source)+1 if source in self._selected_photos else 1
        ev=self._frame_exposure_offsets.get(str(Path(source).resolve()),0.) if self._frame_exposure_offsets else 0.
        roll_start=(self._frame_identity or {}).get("frame_index")
        return index,ev,(roll_start+index-1 if roll_start is not None else None)

    def _focused_incident_config(self,config,path):
        from film_foundry.core.incident_identity import bind_incident_frame
        from film_foundry.core.source_image import bind_imprint_source
        from film_foundry.app.frame_batch import frame_identity_for_item
        index=self._focused_frame_settings(path)[0]
        identity=frame_identity_for_item({"frame_identity":self._frame_identity},index-1,len(self._selected_photos) or 1)
        return bind_incident_frame(bind_imprint_source(config,path),identity=identity,path=path,source_offset=legacy.offset_for(path,self._path_seed_offsets))

    def _select_preview_model(self, index):
        self._job_preview = bool(index)
        self._preview_edited()
        self._preview_timer.stop()
        if self._preview_running:
            self._rerender_mode = True
        else:
            self._start_preview()

    def _fast_preview_config(self, *, follow_job=False, source_path=None, draft=None):
        source_path=source_path or self.input_path.get()
        config=self._freeze_incident_config(self._config() if draft is None else draft)
        if self.pipeline_mode.get() in ('full','develop','expose') and source_path:
            from film_foundry.app.workspace_jobs import apply_frame_settings
            apply_frame_settings(config,*self._focused_frame_settings(source_path))
        if source_path and self.pipeline_mode.get() in ("full","expose","develop"):
            config=self._focused_incident_config(config,source_path)
        config.debug_output=False;config.comparison_grid=False;config.save_sidecar=False
        if not (self._job_preview or follow_job):
            config.fast_mode=True
            config.processing.execution_mode="reduced_fast"
            config.processing.quality_mode="draft"
        config.output.render_long_edge=self.PREVIEW_EDGE
        config.output.preview_long_edge=self.PREVIEW_EDGE
        # Only this private preview recipe stabilizes random grain. The
        # selected formal random/fixed/path strategy remains untouched.
        if config.seed_strategy == "random":
            config.seed_strategy="path"
        return config

    def _start_preview(self, automatic=False):
        if getattr(self,'_test_strip_dialog',None) is not None:
            if self.auto_preview.get():self._preview_pending=True
            return
        if self._active_roll and self._active_roll.data['phase'] not in ('developed','scanned'):
            self._preview_pending=False
            if not automatic:self.status.set(text('整卷暗房请在冲洗完成后扫描观察','Develop the whole roll before observing it through scanning'))
            return
        if self._processing or self._preview_running:
            if self.auto_preview.get():self._preview_pending=True
            return
        if not self._required_paths(preview=True,quiet=automatic):return
        self._preview_timer.stop();self._preview_pending=False
        try:
            mode=self.pipeline_mode.get()
            if mode in ("full","develop","expose"):
                path=self._first_input_image()
            elif mode == "develop_latent":
                path=self._first_latent_file()
            else:
                path=self._first_negative_file()
            if path is None:
                self._set_preview_state("unavailable")
                if not automatic:self.status.set(tr("status.no_input" if mode in ("full","develop","expose") else "status.no_negative"))
                return
            config=self._fast_preview_config(source_path=path)
        except Exception as exc:
            self.status.set(text("预览失败：", "Preview failed: ")+str(exc))
            self._preview_failed();return
        self._preview_generation+=1
        self._active_preview_revision=self._preview_revision
        self._active_coarse = bool(automatic and self._dragging_preview)
        edge = min(self.PREVIEW_EDGE, 320) if self._active_coarse else self.PREVIEW_EDGE
        config.output.render_long_edge = config.output.preview_long_edge = edge
        self._preview_cancel = legacy.CancelFlag()
        from film_foundry.app.preview_probe import PreviewProbe
        alternate_edge=None
        if self.auto_preview.get() and config.processing.memory_budget_mb is None:
            alternate_edge=self.PREVIEW_EDGE if self._active_coarse else min(320,self.PREVIEW_EDGE)
        self._preview_display_readings = {}
        request=legacy.PreviewRequest(self._preview_generation,mode,config,path,edge,True,
            path_seed_offset=legacy.offset_for(path,self._path_seed_offsets), cancel=self._preview_cancel,probe=PreviewProbe() if self.film_probe.action.isChecked() else None,
            alternate_edge=alternate_edge, display_readings=self._preview_display_readings)
        from film_foundry.ui.formation_execution import preview_omissions
        self._preview_omissions = preview_omissions(config, mode)
        self._pending_probe = request.probe
        from film_foundry.ui.work_preview_history import prepare_film
        try:self._history_preview_request=prepare_film(self,request)
        except (OSError,ValueError,TypeError) as exc:
            self._history_preview_request=None
            self._active_coarse=False
            self._preview_cancel=None
            self.status.set(text('预览失败：','Preview failed: ')+str(exc))
            self._preview_failed();return
        self._preview_running=True
        source_key=(mode,self._history_preview_request['revision'])
        self._quiet_auto_preview = (automatic and self.result_view.source is not None
                                    and source_key == getattr(self,'_displayed_preview_source',None))
        self._preview_activity_visible = not self._quiet_auto_preview
        if self._quiet_auto_preview and not self._active_coarse:
            self._preview_activity_timer.start()
        self._set_preview_state("running")
        self._sync_activity_ui(preview_only=True)
        Thread(target=self._render_preview,args=(request,),daemon=True).start()

    def _show_preview_activity(self):
        if self._preview_running and not self._processing:
            self._preview_activity_visible = True
            self._sync_activity_ui(preview_only=True)

    def _clear_preview_cache(self):
        if not self._preview_running:
            self.film_probe.publish(None)
        super()._clear_preview_cache()

    def _open_test_strip(self):
        from film_foundry.ui.film_test_strip import open_test_strip
        return open_test_strip(self)

    def _post_preview(self, token, callback):
        def apply():
            if (self.root.winfo_exists() and token == self._preview_generation
                    and (self._active_preview_revision == self._preview_revision or
                         self._active_coarse and self._dragging_preview and not self._preview_cancel.requested())
                    and not self._processing):
                callback()
                if self._active_coarse:
                    return
                if self._preview_state_kind=='ready':
                    self.film_probe.publish(self._pending_probe)
                    from film_foundry.ui.work_preview_history import publish_film
                    try:publish_film(self,getattr(self,'_history_preview_request',None))
                    except (OSError,ValueError):pass  # Source changed after the completed computation.
        self.root.after(0,apply)

    def _finish_preview(self, token):
        if not self.root.winfo_exists() or token!=self._preview_generation:return
        self._preview_activity_timer.stop()
        self._preview_activity_visible = False
        self._quiet_auto_preview = False
        self._active_coarse = False
        self._pending_probe = None
        self._preview_cancel = None
        self._preview_running=False
        if not self.film_probe.action.isChecked():self._preview_session.clear_probe()
        self._history_preview_request=None
        self._sync_activity_ui(preview_only=True)
        if self._active_preview_revision!=self._preview_revision:
            self._set_preview_state("stale")
            if not self._processing and not self.auto_preview.get():
                self.status.set(text("参数已修改，请更新预览。","Settings changed; update the preview."))
        elif self._preview_state_kind=="running":
            self._preview_failed()
        if self._rerender_mode:
            self._rerender_mode = False
            self._start_preview()
        elif self.film_probe.refresh_pending:
            self.film_probe.refresh_pending = False
            self._start_preview()
        elif not self._preview_timer.isActive():
            self._run_auto_preview()

    def _start_process(self):
        if self._processing:
            super()._start_process();return
        if not self._active_roll and not self._required_paths(preview=True):return
        from film_foundry.ui.output_destination import FilmOutputOptions, OutputDestinationDialog
        from film_foundry.ui.inline_editor import present_inline_editor
        identity=(self.pipeline_mode.get(),self.input_path.get(),self.negative_path.get(),tuple(self._selected_photos),self._active_roll)
        try:export_config=self._config()
        except Exception as exc:self.status.set(str(exc));return
        options=FilmOutputOptions(self,export_config)
        dialog=OutputDestinationDialog(self.source_summary.qt.text(),self.film_workspace,options=options)
        dialog.setWindowTitle(text('确认处理与输出','Confirm processing and output'))
        dialog.setMinimumWidth(430)
        def start():
            current=(self.pipeline_mode.get(),self.input_path.get(),self.negative_path.get(),tuple(self._selected_photos),self._active_roll)
            if current!=identity:
                self.status.set(text('来源已改变，请重新执行','Source changed; start the task again'));return
            options.commit()
            self.output_path.set(str(dialog.directory))
            self.scan_output_near_source.set(False)
            self._execute_process()
        present_inline_editor(self.film_workspace,dialog,start)

    def _execute_process(self):
        if self._processing:return
        if self._active_roll:
            phase=self._active_roll.data['phase']
            self._configure_roll(self._active_roll,'develop' if phase in ('sealed','developing') else 'scan',destination=Path(self.output_path.get()));return
        source = self._work_source_path()
        paths = list(self._work_photo_selection()) or [source]
        self.dng_note.offer(paths)
        if self._selected_photos and self._is_photo_workflow() and Path(source).is_file():
            from film_foundry.app.workspace_jobs import process_photos
            try:config=self._freeze_incident_config(self._config())
            except Exception as exc:self.status.set(str(exc));return
            output=Path(self.output_path.get())
            scaled=bool(self.run_as_preview.get())
            path_seed_offsets=copy.deepcopy(self._path_seed_offsets)
            frame_offsets=dict(self._frame_exposure_offsets)
            frame_identity=copy.deepcopy(self._frame_identity)
            command=self.pipeline_mode.get()
            def work():
                run_root = None
                def started(root):
                    nonlocal run_root
                    run_root = Path(root)
                    self.root.after(0,lambda:self._remember_workspace_output(root))
                try:
                    failures=process_photos(paths,output,config,control=self._workflow_control(self._cancel_flag),scaled_override=scaled,
                        path_seed_offsets=path_seed_offsets,command=command,on_run=started,frame_exposure_offsets=frame_offsets,frame_identity=frame_identity,
                        on_result=lambda record:self.root.after(0,lambda record=record:self._record_result(record)))
                except Exception:
                    if run_root and (run_root/'film_foundry_run.json').is_file():self._offer_resume(run_root/'film_foundry_run.json')
                    raise
                if run_root:self._offer_resume(run_root/'film_foundry_run.json',bool(failures))
                if failures:raise ValueError('\n'.join(f"{f['source']}: {f['error']}" for f in failures))
            self._submit_workspace_job(work);return
        if not self._required_paths():return
        self._task_serial+=1;self._task_stage=None
        self._preview_timer.stop()
        self._preview_pending=False
        self._invalidate_preview()
        super()._start_process()
        self._sync_activity_ui()

    def _remember_workspace_output(self,path):
        self._latest_output=Path(path);self._sync_activity_ui()

    def _finish_process(self):
        super()._finish_process()
        self._sync_activity_ui()
        self._refresh_source_summary()
        if self._close_after_process:
            self._preview_pending=False;self._preview_timer.stop();self.root.after(0,self.root.qt.close);return
        if self._preview_pending and self.auto_preview.get():
            self._preview_timer.start(self.PREVIEW_DEBOUNCE_MS)

    def _set_generated_medium_root(self,value):
        # A completed development must not replace its latent input with a
        # folder of developed media while the task still says "Develop latent".
        # New results are reached explicitly through the related stack.
        if self.pipeline_mode.get()=='develop_latent':return
        ready=self._auto_preview_ready;self._auto_preview_ready=False
        try:super()._set_generated_medium_root(value)
        finally:self._auto_preview_ready=ready

    def _mark_resumable(self, path, pending=True):
        from film_foundry.app.desktop_settings import load_settings, save_settings
        path = Path(path)
        if pending and path.is_file():
            self._resume_record = path
        elif path == self._resume_record:
            self._resume_record = None
        else:
            return
        try:
            settings = load_settings()
            settings['last_interrupted_batch'] = str(self._resume_record) if self._resume_record else None
            save_settings(settings)
        except (OSError,ValueError) as exc:
            from film_foundry.app.crash_journal import record_exception
            record_exception('Remember interrupted batch',exc)
        self._sync_activity_ui()

    def _start_resume(self, path=None):
        was_processing=self._processing
        if not was_processing:self._task_serial+=1;self._task_stage=None
        super()._start_resume(path=path)
        if self._processing and not was_processing:
            self._preview_timer.stop();self._preview_pending=False;self._invalidate_preview()
        self._sync_activity_ui()

    def _resume_batch(self,plan,cancel_flag):
        try:
            from film_foundry.app.replay_batch import run_resume_batch
            result=run_resume_batch(plan,control=self._workflow_control(cancel_flag),on_result=lambda record:self.root.after(0,lambda record=record:self._record_result(record)))
            self._offer_resume(plan.manifest, result.cancelled or bool(result.failures))
            self.root.after(0,lambda:self._remember_workspace_output(plan.output_root))
            message=tr('status.resume_complete').format(completed=result.completed,reused=result.reused,failed=len(result.failures),output=plan.output_root)
            if result.cancelled:message+=' · '+tr('status.cancelling')
            if result.failures:message+=' · '+str(result.failures[0][1])
            if result.record_error:message+=' · '+str(result.record_error)
            self._post_status(message)
        except Exception as exc:self._post_status(str(exc))
        finally:self.root.after(0,self._finish_process)

    def _required_paths(self, *, preview=False, quiet=False):
        mode=self.pipeline_mode.get()
        source=self.negative_path if mode in ("scan","develop_latent") else self.input_path
        missing=not str(source.get()).strip()
        needs_output=not preview and not (mode=="scan" and self.scan_output_near_source.get())
        if not missing and (not needs_output or str(self.output_path.get()).strip()):return True
        if preview:self._preview_pending=False
        message=text("请先选择本次任务的来源。","Choose a source for this task first.") if missing else text("请选择输出文件夹。","Choose an output folder.")
        if not quiet:self.status.set(message)
        if preview:self._set_preview_state("unavailable")
        return False

    def _preview_failed(self):
        self._preview_error_detail = self.status.get()
        self._set_preview_state("failed")

    def _set_preview_state(self, kind):
        self._preview_state_kind=kind
        if hasattr(self, 'scan_levels'):
            current = kind == 'ready' and not self._active_coarse and self.pipeline_mode.get() in ('full', 'scan')
            self.scan_levels.preview(getattr(self, '_preview_display_readings', {}).get('levels') if current else None)
        waiting=self.auto_preview.get() and self._preview_pending
        if kind=="ready" and self._preview_error_detail:
            if self.status.get()==self._preview_error_detail:self.status.set("")
            self._preview_error_detail=""
        # Keep the gesture's feedback stable as coarse frames arrive and are superseded.
        if self._dragging_preview and self.auto_preview.get() and kind in ('stale','running','ready'):
            kind='dragging'
        elif (kind=='stale' and waiting) or (kind=='running' and self._quiet_auto_preview):
            kind='updating'
        messages={
            "empty":text("尚未生成预览","No preview yet"),
            "stale":text("参数已修改 · 请更新预览", "Settings changed · update the preview"),
            "dragging":text("拖动预览 · 松开后细化","Drag preview · release to refine"),
            "updating":text("参数已修改 · 正在更新预览","Settings changed · updating preview"),
            "running":text("正在生成预览…","Updating preview…"),
            "ready":text("预览与当前参数一致","Preview matches the current settings"),
            "unavailable":text("请选择可预览的来源","Choose a source with previewable content"),
            "failed":text("预览未更新 · 请查看错误信息","Preview did not update · check the error message"),
        }
        if kind=="ready" and self._preview_omissions:
            messages[kind] = text("略过：", "Omitted: ") + self._preview_omissions
        self.preview_state_label.setVisible(True)
        message = messages[kind]
        if kind=="ready" and self._preview_omissions and not self._job_preview and not self.fast_mode.get():
            from html import escape
            # Keep the action first so it remains reachable in a narrow preview.
            link = text("按正式设置预览","Use job settings")
            message = f'<a href="job" style="color:{colors().text}">{escape(link)}</a> · {escape(message)}'
        if self.preview_state_label.text()!=message:self.preview_state_label.setText(message)
        if self.preview_state_label.toolTip()!=messages[kind]:self.preview_state_label.setToolTip(messages[kind])

    def _update_save_work_action(self):
        if not hasattr(self,'save_work_button'):return
        sessions=getattr(self,'work_sessions',None)
        visible=bool(sessions and sessions.has_content(self.workspace_host.currentWidget()))
        self.save_work_button.setVisible(visible)
        self.save_work_button.setEnabled(bool(sessions and not sessions.pending and not self._workspace_io_busy))

    def _sync_activity_ui(self, *, preview_only=False):
        if not hasattr(self,"activity_label") or not self.root.winfo_exists():return
        busy=self._processing
        self.film_workspace.setProperty('workspaceBusy',busy or self._preview_running)
        strict=self._active_roll is not None
        if not preview_only:
            photo=self._is_photo_workflow()
            self.photo_actions.setVisible(photo)
            self.add_photos_button.setEnabled(not busy)
            self.overview.setEnabled(not busy)
            if not photo:self.preview_pages.setCurrentIndex(0)
            if self.roll_view:
                self.roll_view.setProperty('workspaceBusy',busy and strict)
                self.roll_view.set_busy(busy)
            self.mode_choice.qt.setEnabled(not busy and not strict)
            self._sync_pipeline_bar()
            self.resume_button.qt.setEnabled(not busy and not strict)
            self.resume_button.qt.setVisible(getattr(self,'_resume_record',None) is not None and not strict)
            self.resume_action.setEnabled(not busy and not strict)
            self.pages[self.page_index['film']].qt.setEnabled(not strict)
            self.pages[self.page_index['develop']].qt.setEnabled(not strict)
            self.open_output_button.qt.setEnabled(self._latest_output is not None)
            self.open_output_button.set_tooltip(str(self._latest_output) if self._latest_output is not None else text("完成任务后可打开实际结果目录","Open the actual result folder after a task"))
        self.clear_cache_action.setEnabled(not busy and not self._preview_running and not strict)
        previewable = not strict or self._active_roll.data['phase'] in ('developed','scanned')
        self.preview_button.qt.setEnabled(not busy and not self._preview_running and previewable)
        self.test_strip_button.qt.setEnabled(not busy and not self._preview_running and not strict)
        preview_activity=self._preview_running and self._preview_activity_visible
        self.activity_progress.setVisible(busy or preview_activity)
        if busy:
            cancelling=self._cancel_flag is not None and self._cancel_flag.requested()
            label=text("正在取消，等待任务安全结束…","Cancelling; waiting for the task to finish safely…") if cancelling else (
                tr("mode."+self._task_stage.command)+" · "+tr("progress."+self._task_stage.stage) if self._task_stage is not None else text("任务进行中 · 使用启动时的配置","Task running · using the starting configuration"))
            stage = self._task_stage
            if stage is not None and not cancelling:
                if stage.step_position:
                    label = f'{stage.step_position}  {label}'
                if stage.fraction is not None:
                    label += f'  {stage.fraction:.0%}'
            self.activity_label.configure(text=label)
            self.activity_label.set_tooltip(text("调整参数将用于下一次任务。","Parameter edits apply to the next task."))
            fraction=self._task_stage.fraction if self._task_stage is not None else None
            self.activity_progress.setRange(0,0 if fraction is None else 1000)
            if fraction is not None:self.activity_progress.setValue(round(fraction*1000))
            self.activity_progress.setToolTip(text("当前阶段进度，不是整批总进度","Current stage progress, not the whole batch"))
        elif preview_activity:
            self.activity_progress.setRange(0, 0)
            label = text('生成预览','Rendering preview')
            self.activity_label.configure(text=label)
            self.activity_label.set_tooltip('')
            self.activity_progress.setToolTip(label)
        elif self.activity_label.qt.text()!=text("就绪","Ready"):
            self.activity_label.configure(text=text("就绪","Ready"));self.activity_label.set_tooltip("")

    def _workflow_control(self, cancel_flag):
        if cancel_flag is None:return None
        from film_foundry.app.control import WorkflowControl
        serial=self._task_serial
        def report(progress):
            self.root.after(0,lambda:self._present_progress(serial,progress))
        return WorkflowControl(cancel_requested=cancel_flag.requested,on_progress=report)

    def _present_progress(self, serial, progress):
        if serial!=self._task_serial or not self._processing:return
        self._task_stage=progress;self._sync_activity_ui()
        if self._cancel_flag is None or not self._cancel_flag.requested():
            self.status.set(tr("mode."+progress.command)+" · "+tr("progress."+progress.stage))
            if self.roll_view and self.workspace_host.currentWidget() is self.roll_view:self.roll_view.status.setText(self.status.get())

    def _remember_output(self, path, serial):
        if serial==self._task_serial and Path(path).is_dir():
            self._latest_output=Path(path);self._sync_activity_ui()

    def _batch_status(self, operation, completed, failures, output_root):
        serial=self._task_serial
        self.root.after(0,lambda:self._remember_output(output_root,serial))
        return super()._batch_status(operation,completed,failures,output_root)

    def _open_latest_output(self):
        if self._latest_output is None:return
        if not self._latest_output.is_dir():
            self.status.set(text("结果目录已移动或不存在。","The result folder has moved or is missing."));return
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self._latest_output.resolve()))):
            self.status.set(text("无法打开结果目录：","Unable to open the result folder: ")+str(self._latest_output))

    def _confirm_cancel_close(self):
        dialog=QtWidgets.QMessageBox(self.root.qt);dialog.setWindowTitle(text("任务正在运行","Task in progress"))
        dialog.setIcon(QtWidgets.QMessageBox.Icon.Question)
        dialog.setText(text("取消当前任务后退出？","Cancel the current task and exit?"))
        dialog.setInformativeText(text("已完成的输出会保留。窗口将在任务结束后关闭。","Completed outputs are retained. The window closes after the task has finished."))
        stop=dialog.addButton(text("取消任务后退出","Cancel task and exit"),QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        keep=dialog.addButton(text("继续处理","Keep processing"),QtWidgets.QMessageBox.ButtonRole.RejectRole);dialog.setDefaultButton(keep)
        dialog.exec();return dialog.clickedButton()==stop

    def _allow_window_close(self):
        if self._workspace_exit_pending:return False
        def previews():return [d for d in self.root.qt.findChildren(QtWidgets.QDialog) if d.property('disposablePreview')]
        def preview_busy():return any(d.busy for d in previews())
        pending=self._processing or self._preview_running or self._workspace_io_busy or self.workspace_host.busy_pages() or preview_busy()
        if pending:
            if self._processing:
                if not self._confirm_cancel_close():return False
            else:
                answer=QtWidgets.QMessageBox.question(self.root.qt,text('后台任务正在运行','Background tasks running'),
                    text('等待当前操作完成后退出？批量任务将停止在下一张。','Exit after active operations finish? Batches stop before the next image.'),
                    QtWidgets.QMessageBox.StandardButton.Yes|QtWidgets.QMessageBox.StandardButton.No,QtWidgets.QMessageBox.StandardButton.No)
                if answer!=QtWidgets.QMessageBox.StandardButton.Yes:return False
            self._workspace_exit_pending=True;self._preview_pending=False;self._preview_timer.stop()
            self.workspace_host.setEnabled(False)
            if self._processing:self._request_cancel()
            for dialog in previews():dialog.reject()
            for window in self._material_windows.values():
                cancel=getattr(window,'_batch_cancel',None)
                if cancel is not None:cancel.cancel()
            def finish_exit():
                if self._processing or self._preview_running or self._workspace_io_busy or self.workspace_host.busy_pages() or preview_busy():
                    self.root.after(100,finish_exit);return
                self._workspace_exit_pending=False;self.root.qt.close()
            self.root.after(100,finish_exit)
            return False
        for dialog in previews():dialog.reject()
        if hasattr(self,'work_sessions') and not self.work_sessions.bypass:
            def close_saved():
                self.work_sessions.bypass=True
                try:self.root.qt.close()
                finally:self.work_sessions.bypass=False
            self.work_sessions.protect(lambda:self.root.after(0,close_saved))
            return False
        if hasattr(self,'last_work') and not self.last_work.begin_close():return False
        self.preview_history.dispose()
        # Parent destruction does not deliver closeEvent to embedded children.
        # Let each page stop its timers and release its executor first.
        for page in list(self._material_windows.values()):page.close()
        for page in list(self.workspace_host._pages):
            if isinstance(page,QtWidgets.QDialog) or page.__class__.__name__=='PrintmakingWorkspace':page.close()
        self._workspace_files.shutdown()
        self._film_workspace_files.shutdown()
        return True

    def group(self, page, zh, en, expert=False, *, key=None, collapsed=False):
        if key is None:
            group=ui.Group(page,text=text(zh,en),padding=10)
        else:
            from film_foundry.ui.disclosure import Disclosure
            group=Disclosure(page,text(zh,en),expanded=self._section_states.get(key,not collapsed),
                on_toggle=lambda value:self._section_states.__setitem__(key,value))
            self.sections[key]=group
            group.reset_button.show()
            group.reset_button.clicked.connect(lambda:self.control_resets.reset_group(group.qt))
        group.pack(fill="x",pady=(0,8));group.columnconfigure(1,weight=1);group.columnconfigure(2,weight=1)
        if expert:self.expert_groups.append(group)
        stage=next((k for k in ('film','develop','scan','output') if page is self.pages[self.page_index[k]]),None)
        if stage:self._impact_groups.append((group,stage,text(zh,en)))
        return group

    def choice(self, group, label, variable, values, row=0, callback=None):
        caption=ui.Label(group,text=label,wraplength=120);caption.qt.setMinimumWidth(62);caption.qt.setMaximumWidth(120);caption.grid(row=row,column=0,sticky="ew")
        choice=ui.Choice(group,textvariable=variable,values=values,state="readonly");choice.grid(row=row,column=1,columnspan=3,sticky="ew")
        choice.qt.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        choice.qt.setMinimumContentsLength(4)
        choice.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
        if callback:choice.bind("<<ComboboxSelected>>",callback)
        def reset(value):
            variable.set(value)
            if callback:callback()
        reset_button=self.control_resets.button(group.qt,variable,variable.get,reset)
        group._ensure_grid_layout().addWidget(reset_button,row,4)
        return choice

    def preset_choice(self, group, label, variable, callback, row=0):
        choice=self.choice(group,label,variable,(),row,callback)
        choice.grid(row=row,column=1,columnspan=2,sticky="ew")
        variable._bind_view(lambda value:choice.qt.setToolTip(str(value)),choice)
        button=ui.Button(group,text=text("选择","Choose"),command=lambda:self._browse_presets(choice,label))
        button.grid(row=row,column=3,sticky="e");button.set_tooltip(text("搜索并选择预设","Search and choose a preset"))
        return choice

    def _browse_presets(self, choice, title):
        if choice is self.film_preset_combo:return self._choose_work_material()
        from film_foundry.ui.preset_picker import PresetPicker
        combo=choice.qt
        labels=tuple(combo.itemText(index) for index in range(combo.count()))
        records=[]
        preview_bank=None
        for bank in ('film','develop','scanner'):
            if choice is not getattr(self,bank+'_preset_combo',None):continue
            preview_bank=bank
            mapping=getattr(self,'_'+bank+'_display_key_map',{})
            for label in labels:
                key=mapping.get(label,'');record=getattr(legacy,bank+'_preset_record')(key) or {}
                path=getattr(legacy,bank+'_preset_path')(key)
                user_dir=getattr(legacy,'USER_'+bank.upper()+'_PRESET_DIR')
                records.append({**record,'key':key,'origin':'custom' if path.resolve().is_relative_to(user_dir.resolve()) else 'builtin'})
        source=self._work_source_path() if self._is_photo_workflow() else None
        if source and not Path(source).is_file():source=None
        try:preview_base=self._config()
        except (ValueError,TypeError) as exc:
            self.status.set(text('请先修正当前参数：','Correct the current settings first: ')+str(exc));return
        picker=PresetPicker(self.root.qt,title,labels,combo.currentIndex(),records=records or None,
            preview_bank=preview_bank,preview_base=preview_base,source=source)
        def apply():
            if picker.selected_index is not None:
                combo.setCurrentIndex(picker.selected_index)
                combo.activated.emit(picker.selected_index)
        self._present_workspace_dialog(picker,on_accept=apply)

    def _material_preview_source(self):
        paths = self.overview.paths() if self._is_photo_workflow() else []
        return Path(paths[0]) if paths and Path(paths[0]).is_file() else None

    def _choose_work_material(self):
        if self._processing or not self.film_source_group.qt.isEnabled():return
        from film_foundry.ui.material_chooser import MaterialChooser
        paths=self.overview.paths() if self._is_photo_workflow() else []
        dialog=MaterialChooser(self.root.qt,paths=paths,family='film',current_key=self.film_preset.get(),fixed_family=True,
                               invert_photo=self._config().exposure.invert_photo)
        self._material_chooser=dialog
        def apply():
            if self._processing or not self.film_source_group.qt.isEnabled():return
            self._recipe_base.exposure.invert_photo = dialog.selection.get('invert_photo', False)
            self.film_preset.set(dialog.selection['key'])
            self._on_film_preset_display_selected()
        self._present_workspace_dialog(dialog,on_accept=apply)

    def _preset_source_note(self, group, variable, row):
        note=ui.Frame(group);note.grid(row=row,column=0,columnspan=4,sticky="ew")
        ui.Label(note,text=text("来源：","Source: ")).pack(side="left")
        source=ui.Label(note,textvariable=variable,wraplength=360)
        source.qt.setObjectName("sectionNote");source.pack(side="left",fill="x",expand=True)
        source.set_tooltip(text("在上方预设列表或“浏览…”中选择。","Choose a preset from the list above or Browse…"))
        return source

    def _bind_section_count(self, key, names):
        section=self.sections[key]
        def update(_=None):
            relevant=('save_sidecar',) if key=='output.exports' and self.pipeline_mode.get()=='scan' else names
            count=sum(bool(getattr(self,name).get()) for name in relevant)
            section.set_summary(text(f"已选 {count} 项",f"{count} selected") if count else "")
        for name in names:getattr(self,name)._bind_view(update,section)

    def _editor_link(self, group, zh, en, module, row):
        button=ui.Button(group,text=text(zh,en),command=lambda:self._open_editor("film_foundry.tools."+module))
        button.qt.setObjectName("editorShortcut");button.grid(row=row,column=0,columnspan=4,sticky="ew",pady=(3,0))
        return button

    def _update_curve_summary(self):
        active=[label for key,label in (("tone_curve",text("影调","Tone")),("color_curve_rgb","RGB"),("device_response_rgb",text("设备","Device"))) if self.curve_editors[key].enabled.isChecked()]
        self.sections["scan.curves"].set_summary(" / ".join(active))

    def sliders(self, group, specs, start=0):
        short_labels={"exposure_ev":text("曝光补偿 EV","Exposure EV"),"print_exposure":text("成片曝光 EV","Output exposure EV"),
            "scanner_raw_border":text("参考边宽度 %","Reference margin %"),"anti_banding":text("防色带","Anti-banding"),
            "transmission_light_ev":text("背光亮度 EV","Backlight EV"),"transmission_light_temperature":text("背光色温 K","Backlight K"),
            "print_contrast":text("对比度","Contrast"),"scan_saturation":text("饱和度","Saturation"),"scan_strength":text("黑白位强度","Endpoint strength")}
        for row,(name,label,low,high,*precision) in enumerate(specs,start):
            from film_foundry.ui.numeric_units import label_and_suffix
            caption_text,suffix=label_and_suffix(short_labels.get(label,tr("label."+label)))
            caption=ui.Label(group,text=caption_text,wraplength=120)
            caption.qt.setMinimumWidth(min(120, max(62, caption.qt.fontMetrics().horizontalAdvance(caption_text)+4)))
            caption.qt.setMaximumWidth(120)
            caption.grid(row=row,column=0,sticky="ew",pady=4)
            variable=getattr(self,name)
            slider=ui.Slider(group,from_=low,to=high,variable=variable);slider.grid(row=row,column=1,columnspan=2,sticky="ew")
            slider.qt.setMinimumWidth(32);slider.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
            entry=ui.NumberInput(group,from_=-1e9,to=1e9,increment=10**-(precision[0] if precision else 2),textvariable=variable)
            entry.qt.setSuffix(suffix);entry.qt.setAccessibleName(caption_text)
            entry.qt.setFixedWidth(max(72,entry.qt.fontMetrics().horizontalAdvance("-000.00"+suffix)+36));entry.grid(row=row,column=3,sticky="e")
            help_label="exposure_occlusion" if label.startswith("exposure_occlusion_") else "print_color_shift" if label.startswith("filter_") else "highlight_color_bias" if label.startswith("highlight_") else label
            for widget in (caption,slider,entry):legacy.attach_tooltip(widget,"help."+help_label)
            self.fields[name]=(slider,entry)
            reset_button=self.control_resets.button(group.qt,variable,variable.get,variable.set)
            group._ensure_grid_layout().addWidget(reset_button,row,4)

    def _path_row(self,parent,label,var,file_cmd,folder_cmd,row):
        frame=ui.Frame(parent);frame.grid(row=row,column=0,columnspan=4,sticky="ew",pady=4)
        frame.columnconfigure(0,weight=1)
        caption=ui.Label(frame,text=label,wraplength=360);caption.grid(row=0,column=0,columnspan=2,sticky="ew")
        entry=ui.TextInput(frame,textvariable=var);entry.grid(row=1,column=0,sticky="ew");entry.qt.setClearButtonEnabled(True)
        entry.qt.setAccessibleName(label)
        var._bind_view(lambda value:entry.qt.setToolTip(str(value)),entry)
        buttons=ui.Frame(frame);buttons.grid(row=1,column=1,sticky="e")
        for key,command in (("file",file_cmd),("folder",folder_cmd)):
            if command:ui.Button(buttons,text=tr("button."+key),command=command).pack(side="left",padx=2)
        return frame,caption,entry

    def toggles(self, group, pairs, start=0):
        for row,(name,label) in enumerate(pairs,start):
            self.fields[name]=self.wrapped_toggle(group,tr("label."+label),getattr(self,name),row)
            if name.startswith("exposure_occlusion_"):
                self.fields[name].set_tooltip(tr("help.exposure_occlusion"))

    def wrapped_toggle(self,group,label,variable,row,command=None):
        frame=ui.Frame(group);frame.grid(row=row,column=0,columnspan=4,sticky="ew",pady=3)
        toggle=ui.Toggle(frame,text="",variable=variable,command=command);toggle.pack(side="left")
        toggle.qt.setAccessibleName(label)
        def reset(value):
            variable.set(value)
            if command:command()
        reset_button=self.control_resets.button(group.qt,variable,variable.get,reset)
        group._ensure_grid_layout().addWidget(reset_button,row,4)
        caption=ui.Label(frame,text=label,wraplength=300);caption.pack(side="left",fill="x",expand=True)
        caption.qt.mousePressEvent=lambda event:toggle.qt.click() if event.button() == QtCore.Qt.MouseButton.LeftButton else None
        return frame

    def _text_row(self,parent,label,var,row,help_key=None):
        super()._text_row(parent,label,var,row,help_key)
        button=self.control_resets.button(parent.qt,var,var.get,var.set)
        parent._ensure_grid_layout().addWidget(button,row,4)

    def _build_film(self,page):
        self.film_source_group=self.group(page,"材料与画幅","Material & format")
        # Keep the legacy selection model for session / editor callbacks. Its
        # filters now live in the shared chooser rather than four work rows.
        self.material_selection_model=ui.Frame(self.film_source_group)
        g=self.material_selection_model
        self.material_color_filter=getattr(self,"material_color_filter","all")
        self.material_origin_filter=getattr(self,"material_origin_filter","all")
        color_choices=(("all",text("色彩不限","Any color")),("color",text("彩色","Color")),("monochrome",text("黑白","Black & white")),("special",tr("material.special")))
        origin_choices=(("all",text("来源不限","Any source")),("official",text("内置","Built-in")),("custom",text("自己保存的","Saved by me")))
        self._color_filter_labels={label:key for key,label in color_choices}
        self._origin_filter_labels={label:key for key,label in origin_choices}
        self.material_color_display=ui.TextValue(value=dict(color_choices)[self.material_color_filter])
        self.material_origin_display=ui.TextValue(value=dict(origin_choices)[self.material_origin_filter])
        self.material_polarity_combo=self.choice(g,tr("label.material_category"),self.material_polarity_display,(material_polarity_label("negative"),material_polarity_label("positive")),callback=self._on_material_category_selected)
        filters=ui.Frame(g);self.material_filter_row=filters;filters.grid(row=1,column=0,columnspan=4,sticky='ew',pady=3)
        self.material_filter_choices=[]
        for variable,values,caption in ((self.material_color_display,color_choices,text('色彩筛选','Color filter')),(self.material_origin_display,origin_choices,text('来源筛选','Source filter'))):
            choice=ui.Choice(filters,textvariable=variable,values=tuple(label for _,label in values),state='readonly')
            choice.pack(side='left',fill='x',expand=True,padx=(0,3));choice.bind('<<ComboboxSelected>>',self._on_material_list_filter)
            choice.qt.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            choice.qt.setMinimumContentsLength(4);choice.qt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
            choice.qt.setAccessibleName(caption);choice.set_tooltip(caption);self.material_filter_choices.append(choice)
        self.film_preset_combo=self.preset_choice(g,tr("label.film_preset"),self.film_preset_display,self._on_film_preset_display_selected,2)
        self.wrapped_toggle(g,text("显示更多风格变体", "Show more style variants"),self.show_preset_variants,3,self._change_preset_visibility)
        self.material_selection_model.qt.hide()
        g=self.film_source_group
        card=ui.Frame(g);card.grid(row=0,column=0,columnspan=5,sticky='ew',pady=(0,6));card.columnconfigure(0,weight=1)
        ui.Label(card,text=text('当前材料','Current material')).grid(row=0,column=0,sticky='w')
        self.current_material_name=ui.Label(card,textvariable=self.film_preset_display,status_lines=2)
        self.current_material_name.qt.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.current_material_name.grid(row=1,column=0,sticky='ew')
        self.film_preset_source._bind_view(lambda value:self.current_material_name.qt.setToolTip(text('基于所选材料；编辑过的参数仍然保留。\n','Based on the selected material; edited settings are retained.\n')+str(value)),self.current_material_name)
        self.change_material_button=ui.Button(card,text=text('更换…','Change…'),command=self._choose_work_material)
        self.change_material_button.grid(row=0,column=1,rowspan=2,sticky='e',padx=(8,0))
        self.choice(g,tr("label.frame_size"),self.frame_size,("half_frame","35mm","6x6","6x7","4x5"),1)
        links=ui.Frame(g)
        links.grid(row=2,column=0,columnspan=5,sticky="ew",pady=(3,0))
        self.material_editor_link=ui.Button(links,text=text("材料编辑器…","Material editor…"),command=lambda:self.open_embedded_editor("film"))
        self.coating_editor_link=ui.Button(links,text=text("层结构…","Coatings…"),command=self._edit_workspace_coatings)
        for link in (self.material_editor_link,self.coating_editor_link):
            link.qt.show()
            links._ensure_pack_layout("left").addWidget(link.qt,1)
        box=QtWidgets.QCheckBox(self._coating_label("layered_response"))
        g._ensure_grid_layout().addWidget(box,3,0,1,5)
        self._bind_coating_widget("layered_response",box)
        self.toggles(g, [("force_bw", "bw_negative")], 4)
        g=self.film_border_group=self.group(page,"片材制备","Film preparation",key="film.preparation")
        self.preparation_status=QtWidgets.QLabel()
        self.preparation_status.setWordWrap(True)
        g._ensure_grid_layout().addWidget(self.preparation_status,0,0,1,4)
        self.film_border_button=ui.Button(g,text=text("涂布、片内打印与边字齿孔…","Artwork, imprint & rebates…"),command=self._edit_film_preparation)
        self.film_border_button.grid(row=1,column=0,columnspan=4,sticky='ew')
        self.control_resets.add(g.qt,'imprint.placement',self._imprint_placement,self._restore_imprint_placement)
        self.control_resets.add(g.qt,'film.preparation',self._preparation_values,self._restore_preparation)
        g.set_tooltip(text("涂布与预曝光、片内打印和片边可分别使用，应用前可一起冲扫小样。","Preview artwork, in-picture printing and rebates together. Each can be used independently."))
        self.capture_exposure_group=self.group(page,"单张／批次曝光","Single / batch exposure")
        self.sliders(self.capture_exposure_group,[("exposure_ev","exposure_ev",-5,5)])
        self.apply_ei_button = QtWidgets.QPushButton()
        self.apply_ei_button.clicked.connect(self._apply_recommended_ei)
        self.capture_exposure_group._ensure_grid_layout().addWidget(self.apply_ei_button, 1, 0, 1, 5)
        self._show_recommended_ei((self._recipe_base or legacy.DarkroomConfig()).film)
        from film_foundry.ui.film_exposure_editor import FILTER_LABELS
        quick=ui.Frame(self.capture_exposure_group)
        quick.grid(row=2,column=0,columnspan=5,sticky="ew")
        line=quick._ensure_pack_layout("left")
        self.quick_filter=QtWidgets.QComboBox()
        self.quick_filter.setAccessibleName(text("镜前滤镜","Lens filter"))
        for key,names in FILTER_LABELS.items():self.quick_filter.addItem(text(*names),key)
        self.quick_facing=QtWidgets.QComboBox()
        self.quick_facing.setAccessibleName(text("装片方向","Film orientation"))
        self.quick_facing.addItem(text("正装","Emulsion first"),"emulsion")
        self.quick_facing.addItem(text("反装","Base first"),"base")
        for control in (self.quick_filter,self.quick_facing):
            control.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            control.setMinimumContentsLength(3)
            line.addWidget(control,1)
            control.activated.connect(self._quick_exposure)
        self.exposure_conditions_button=ui.Button(quick,text=text("更多…","More…"),command=self._edit_exposure_conditions)
        self.exposure_conditions_button.pack(side="left")
        self.exposure_optics_group = self.group(page, "曝光光学", "Exposure optics")
        optics = self.exposure_optics_group
        self.toggles(optics, [("enable_halation", "enable_halation")])
        self.sliders(optics, [("halation_threshold", "halation_threshold", .05, 1.25, 3)], 1)
        self.toggles(optics, [("enable_mtf", "enable_mtf")], 2)
        self.optical_adjustments = ui.Frame(optics)
        self.optical_adjustments.grid(row=3, column=0, columnspan=5, sticky="ew")
        self.sliders(self.optical_adjustments, [
            ("halation", "halation", 0, 5), ("halation_sensitivity", "halation_sensitivity", -1, 1),
            ("halation_edge", "halation_edge", 0, 1), ("emulsion_mtf", "emulsion_mtf", 0, 1),
            ("artifact_suppression", "artifact_suppression", 0, 1)])
        self.stock_optical_adjustments = ui.Frame(optics)
        self.stock_optical_adjustments.grid(row=4, column=0, columnspan=5, sticky="ew")
        self.sliders(self.stock_optical_adjustments, [
            ("halation_strength", "stock_halation_strength", 0, 1, 3),
            ("halation_gradient_suppression", "halation_edge", 0, 1),
            ("emulsion_mtf_strength", "emulsion_mtf", 0, 1),
            ("digital_artifact_suppression", "artifact_suppression", 0, 1)])
        for frame in (self.stock_optical_adjustments, self.optical_adjustments):
            frame.columnconfigure(1, weight=1)
        self.film_condition_group=self.group(page,"储存与老化","Storage & ageing",key="film.ageing",collapsed=False)
        self.sliders(self.film_condition_group,[("material_degradation","material_degradation",0,1)])
        self.film_gate_group=self.group(page,"片门脏物","Gate dirt",key="film.gate",collapsed=True)
        self.toggles(self.film_gate_group,[(key,key) for key in ("exposure_occlusion_dust","exposure_occlusion_hair","exposure_occlusion_insect","exposure_occlusion_debris")])
        self.insect_library_button = ui.Button(self.film_gate_group, text=text('飞虫库…', 'Insect library…'), command=self._open_insect_library)
        self.insect_library_button.grid(row=4, column=0, columnspan=4, sticky="ew")
        self.film_gate_group.set_tooltip(text("作用于曝光，与机身漏光独立保持。", "Applied during exposure; retained independently of the body leak."))
        ui.Button(self.film_gate_group,text=text("重设片门脏物身份（保留漏光）", "Reset gate dirt identity (keep the leak)"),command=lambda:self._replace_camera_identity(gate=True)).grid(row=5,column=0,columnspan=4,sticky="ew")
        self.film_effect_group=self.group(page,"机身漏光","Camera-body light leak",key="film.leak",collapsed=True)
        self.sliders(self.film_effect_group,[("light_leak","light_leak",0,1)])
        self.light_leak_template_display.set(light_leak_template_label(self.light_leak_template.get()))
        self.choice(self.film_effect_group,tr("label.light_leak_template"),self.light_leak_template_display,tuple(light_leak_template_labels().values()),1)
        self.film_effect_group.set_tooltip(text("漏光在形成密度之前加进曝光。更换胶卷不会改这条机身身份。更细的组合仍在工艺编辑器。", "Light leak is extra exposure before density forms. Changing film does not replace this body identity. Finer combinations stay in the process editor."))
        ui.Button(self.film_effect_group,text=text("更换机身漏光身份（保留片门）", "Replace leak identity (keep the gate)"),command=lambda:self._replace_camera_identity(structure=True)).grid(row=3,column=0,columnspan=4,sticky="ew")
        page.set_tooltip(text("光谱升维在独立配置里直接开启，不需要附带的 JSON。", "Spectral lift is switched on under Resource editors and does not need a bundled JSON file."))

    def _gate_preview_config(self, config, source):
        config = self._freeze_incident_config(config)
        return self._focused_incident_config(config, source) if source else config

    def _open_insect_library(self):
        from film_foundry.ui.insect_library import InsectLibraryDialog
        existing = self.find_configuration_dialog('insect-library')
        if existing is not None:
            existing.raise_()
            existing.activateWindow()
            return
        photos = self._workspace_photos()
        source = photos[0] if photos else None
        config = self._gate_preview_config(self._config(), source)
        dialog = InsectLibraryDialog(config.chemistry.exposure_occlusion_insect_shape, self.root.qt, config=config, source_path=source)
        def apply():
            self._show_insect_shape(dialog.value, dialog.size_choice.currentData())
            self._preview_edited()
        self._present_workspace_dialog(dialog, key='insect-library', on_accept=apply)

    def _show_insect_shape(self, shape, size='normal'):
        from film_foundry.ui.insect_library import INSECT_SIZE_NAMES
        self._insect_shape = copy.deepcopy(shape)
        self._insect_size = size
        if hasattr(self, 'insect_library_button'):
            name = shape['name'] if shape else text('内置虫形', 'Built-in insect')
            self.insect_library_button.set_tooltip(name + ' · ' + text(*INSECT_SIZE_NAMES[size]))

    def _preparation_values(self):
        config=self._recipe_base or legacy.DarkroomConfig()
        return config.film.halide_pattern, config.film_border

    def _restore_preparation(self, values):
        if self.pipeline_mode.get() not in ('full','expose','develop'):
            return
        if self._recipe_base is None:
            self._recipe_base=self._config()
        pattern,border=copy.deepcopy(values)
        from film_foundry.contracts.roll_coating import validate_layer_stock
        try:
            validate_layer_stock(pattern,self._recipe_base.film)
        except ValueError as exc:
            self.status.set(str(exc))
            return
        ready=self._auto_preview_ready
        self._auto_preview_ready=False
        try:
            self._recipe_base.film.halide_pattern=pattern
            self._recipe_base.film_border=border
            self._stock_pattern=pattern
            self.scan_surface.rig.stock=pattern
            self.imprint_style.set(border.imprint_style)
            self.imprint_style_display.set(imprint_style_label(border.imprint_style))
            self.imprint_side.set(border.imprint_side)
            self.imprint_side_display.set(imprint_side_label(border.imprint_side))
            self.imprint_text.set(border.imprint_text)
            self.imprint_time.set(border.imprint_time)
            self._refresh_formation_status()
        finally:
            self._auto_preview_ready=ready

    def _edit_film_preparation(self):
        if self.pipeline_mode.get() not in ('full','expose','develop'):
            return
        from film_foundry.ui.film_preparation import FilmPreparationDialog
        photo=self._material_preview_source()
        offset=legacy.offset_for(photo,self._path_seed_offsets) if photo else None
        def recipe(draft):
            return self._fast_preview_config(follow_job=True,source_path=photo,draft=draft)
        editor=FilmPreparationDialog(self._config(apply_storage=False),self.root.qt,
                                     preset=self._preparation_preset,
                                     photo=photo,photo_seed_offset=offset,photo_recipe=recipe,
                                     frame_settings=self._focused_frame_settings(photo) if photo else None,
                                     source_preview=self.result_view.original if photo else None)
        def apply():
            self._restore_preparation((editor.draft.film.halide_pattern,editor.draft.film_border))
            self._preparation_preset=editor.preset
            self._preview_edited()
        return self._present_workspace_dialog(editor,key='film-preparation',on_accept=apply)

    def _restore_imprint_placement(self,value):
        if self._recipe_base is None:self._recipe_base=self._config()
        border=self._recipe_base.film_border
        border.imprint_font,border.imprint_position_xy,border.imprint_scale=value[:3]
        if len(value)>=5:border.imprint_light_color_rgb,border.imprint_exposure_ev=value[3:5]
        border.imprint_gate_locked=value[5] if len(value)>5 else True
        border.imprint_optics=value[6] if len(value)>6 else None

    def _imprint_placement(self):
        border=(self._recipe_base or legacy.DarkroomConfig()).film_border
        return (border.imprint_font, border.imprint_position_xy, border.imprint_scale,
                border.imprint_light_color_rgb, border.imprint_exposure_ev, border.imprint_gate_locked,
                border.imprint_optics)

    def _edit_imprint(self):
        if self.pipeline_mode.get() not in ('full','expose','develop'):
            return
        from film_foundry.ui.imprint_dialog import ImprintDialog
        from film_foundry.core.film_border import picture_imprint_border
        source = self._work_source_path() if self._is_photo_workflow() else None
        dialog=ImprintDialog(picture_imprint_border(self._config()),self.root.qt,source_path=source)
        def apply():
            pattern,border=self._preparation_values()
            self._restore_preparation((pattern,dialog.value(border)))
            self._preview_edited()
        self._present_workspace_dialog(dialog,key='imprint',on_accept=apply)

    def _workspace_photos(self, *, pair=False):
        """Resolve tool inputs from the visible document. None means it has no photo context."""
        from film_foundry.ui.desktop_library import ResultStackView
        from film_foundry.ui.material_lab_window import MaterialLabWindow
        page = self.workspace_host.currentWidget()
        if page is self.film_workspace:
            if not self._is_photo_workflow():
                return []
            if pair:
                return self.overview.paths()[:2]
            current = self._work_source_path()
            if current and Path(current).is_dir():
                return self.overview.paths()[:1]
            return [current] if current and Path(current).is_file() else []
        if isinstance(page, MaterialLabWindow):
            if pair and getattr(page, '_planning_batch', False):
                return page.paths[:2]
            path = page.session.photo_source_path()
            return [path] if path else []
        if page is self.library_view:
            if pair:
                grid = page.grid
                entries = [item.data(QtCore.Qt.ItemDataRole.UserRole)
                           for item in sorted(grid.selectedItems(), key=grid.row)]
            else:
                entries = [page.selected()]
        elif isinstance(page, ResultStackView):
            entries = [page.selected_asset()]
        else:
            return None
        return [entry['path'] for entry in entries if entry and 'runs' not in entry
                and entry.get('kind', 'source') in ('source', 'scan', 'preview')]

    def _open_separations(self):
        from film_foundry.ui.separations import SeparationDialog
        paths = self._workspace_photos()
        photo = Path(paths[0]) if paths and Path(paths[0]).is_file() else None
        existing = self.workspace_host.find_page('separations')
        if existing is not None:
            if paths is not None and existing.future is None:
                existing.use_photo(photo)
            self.workspace_host.setCurrentWidget(existing)
            return
        dialog = SeparationDialog(self._config(), photo, self.root.qt)
        self.workspace_host.add_page(dialog, dialog.windowTitle(), key='separations')

    def _quick_exposure(self, *_):
        if self.pipeline_mode.get() not in ("full","develop","expose"):
            return
        from film_foundry.contracts.lens_filters import lens_filter
        from film_foundry.core.lens_filters import filter_loss_ev
        config=self._config()
        setting=config.exposure.lens_filter or {}
        key=self.quick_filter.currentData()
        side=self.quick_facing.currentData()
        if key=="custom" and setting.get("key")!="custom":
            self._show_exposure_setting(config.exposure)
            self._edit_exposure_conditions(custom=True)
            return
        value=lens_filter(key,False,setting.get("transmission")) if key else None
        if value and setting.get("compensate"):
            value["compensate"]=filter_loss_ev(config.formation_film(),value,side)!=float("inf")
        config.exposure.lens_filter=value
        config.exposure.film_side=side
        if self._recipe_base is None:self._recipe_base=config
        else:self._recipe_base.exposure=config.exposure
        self._show_exposure_setting(config.exposure)
        self._preview_edited()

    def _edit_exposure_conditions(self, *, custom=False):
        from film_foundry.ui.film_exposure_editor import FilmExposureDialog
        try:
            existing=self.find_configuration_dialog('film-exposure')
            if existing is not None:
                existing.raise_()
                existing.activateWindow()
                return
            dialog=FilmExposureDialog(self._config(),self.root.qt)
            if custom:dialog.filters.setCurrentIndex(dialog.filters.findData("custom"))
            def apply():
                config=self._config()
                config.exposure.duration_seconds=dialog.duration
                config.exposure.lens_filter=dialog.lens_filter
                config.exposure.film_side=dialog.facing.currentData()
                config.exposure.rear_optics=dialog.rear
                self._recipe_base=config
                self._show_exposure_setting(config.exposure)
                self._preview_edited()
            self._present_workspace_dialog(dialog,key='film-exposure',on_accept=apply)
        except ValueError as exc:self.status.set(str(exc))

    def _show_exposure_setting(self, exposure):
        from film_foundry.ui.film_exposure_editor import FILTER_LABELS
        label = text('镜前滤镜与曝光条件', 'Lens filter and exposure')
        if exposure.film_side == 'base':
            label += ' · ' + text('片基朝镜头', 'Base toward lens')
        if exposure.lens_filter:
            label += ' · ' + text(*FILTER_LABELS[exposure.lens_filter['key']])
            if exposure.lens_filter['compensate']:
                label += text('（已补偿）', ' (compensated)')
        self.quick_filter.setCurrentIndex(self.quick_filter.findData((exposure.lens_filter or {}).get('key')))
        self.quick_facing.setCurrentIndex(self.quick_facing.findData(exposure.film_side))
        self.quick_filter.setToolTip(label)
        self.quick_facing.setToolTip(self.quick_facing.accessibleName())
        self.exposure_conditions_button.set_tooltip(label)

    def _edit_edge_stencil(self):
        if self.pipeline_mode.get() not in ('full','expose','develop'):
            return
        from film_foundry.ui.edge_mark_editor import EdgeMarkEditor
        config = self._config()
        editor = EdgeMarkEditor(config.film_border, self.root.qt)
        def apply():
            try:
                editor.apply_to(config.film_border)
            except ValueError as exc:
                self.status.set(str(exc))
                return
            self._recipe_base = config
            self._preview_edited()
        self._present_workspace_dialog(editor,on_accept=apply)

    def _edit_film_border(self):
        if self.pipeline_mode.get() not in ('full','expose','develop'):
            return
        from film_foundry.ui.film_border_dialog import FilmBorderDialog
        from film_foundry.core.io_utils import probe_image_dimensions
        size=None
        if self._is_photo_workflow() and self.input_path.get():
            try:
                size=probe_image_dimensions(self.input_path.get())
            except (OSError, ValueError):
                pass
        editor=FilmBorderDialog(self._config().film_border,self.root.qt,source_size=size,
                                frame_settings=self._focused_frame_settings(self.input_path.get()) if size else None,
                                source_path=self.input_path.get() if size else None,
                                source_preview=self.result_view.original if size else None)
        def apply():
            self._restore_preparation((self._preparation_values()[0],editor.value()))
            self._preview_edited()
        self._present_workspace_dialog(editor,key='film-border',on_accept=apply)

    def _build_develop(self,page):
        self._build_mode_picker(page,'develop')
        self.principle_group=self.group(page,'药浴与操作条件','Baths & operations')
        ui.Button(self.principle_group,text=text('编辑工艺条件…','Edit process conditions…'),command=self._edit_principle_process).pack(fill='x')
        self.principle_group.set_tooltip(text('药浴控制物质反应；操作页记录浸润、清洗、变温、硬化和含银液接触。材料响应在材料编辑器中设置，潜影曝光后冻结。','Baths drive material reactions. Operations record contact, washing, temperature, hardening and silver solution. Material responses are configured in the material editor and frozen at exposure.'))
        self.develop_source_group=self.group(page,"本次冲洗程序","Development process")
        self.develop_preset_combo=self.preset_choice(self.develop_source_group,tr("label.develop_preset"),self.develop_preset_display,self._on_develop_preset_display_selected)
        self._preset_source_note(self.develop_source_group,self.develop_preset_source,1)
        self.process_editor_link=self._editor_link(self.develop_source_group,"配置药浴与工艺步骤…","Configure baths & process steps…","run_develop_process_editor",2)
        self.process_editor_link.configure(text=text('编辑步骤与药浴…','Edit steps & baths…'),command=self._edit_current_process)
        self.wrapped_toggle(self.develop_source_group,text("显示更多药浴方案","Show more bath recipes"),self.show_preset_variants,3,self._change_preset_visibility)
        self.wrapped_toggle(self.develop_source_group,text('自动 · 材料推荐冲洗','Auto · recommended development'),self.auto_develop,4,self._apply_recommended_development)
        self.develop_source_group.set_tooltip(text('自动档采用材料所属工艺的标准药浴。手动调整即转为手动；不代替特殊交叉冲洗，也不改曝光和材料特色。','Auto uses the standard baths for the material process. Editing switches to manual; exposure and material character are retained.'))
        self.develop_effect_group=self.group(page,"冲洗操作","Process controls")
        self.sliders(self.develop_effect_group,[("develop_time","develop_time",0,60),("develop_temperature","temperature",4,45),("developer_concentration","concentration",.05,5),("agitation","agitation",0,5),("push","push",-4,6),("process_variation","process_variation",0,1)])
        accidents=self.group(page,"冲洗事故","Process accidents",key="develop.accidents",collapsed=True)
        self.sliders(accidents,[("chemical_stain","chemical_stain",0,1),("uneven_development","uneven_development",0,1),("reticulation_strength","reticulation_strength",0,1),("silver_plating","silver_plating",0,1),("dye_damage_strength","dye_damage_strength",0,1),("silver_retention","silver_retention",0,1)])
        self.effect_master_control=self.wrapped_toggle(accidents,text('期望事故总开关','Expected incidents enabled'),self.effect_intent_enabled,6,self._preview_edited)
        self.effect_inspector_button=ui.Button(accidents,text=text('查看实际工艺参数…','Inspect actual process parameters…'),command=self._inspect_effect_intent)
        self.effect_inspector_button.grid(row=7,column=0,columnspan=4,sticky='ew')
        self.effect_upgrade_button=ui.Button(accidents,text=text('将旧版事故转换为工艺映射','Convert legacy incidents to process mapping'),command=self._upgrade_effect_controls)
        self.effect_upgrade_button.grid(row=8,column=0,columnspan=4,sticky='ew');self._sync_effect_mapping_ui()
        ui.Button(accidents,text=text('关联影响…','Linked effects…'),command=self._inspect_effect_couplings).grid(row=9,column=0,columnspan=4,sticky='ew')
        accidents.set_tooltip(text('效果由实际材料与操作形成，可能同时改变密度、反差或色彩。总开关保留数值，手工药浴/操作仍执行。线性对象为材料量，非屏幕RGB；关联影响入口显示当前条件。','Actual materials and operations may also change density, contrast or colour. The master switch keeps values; manual baths remain. Linearity concerns material quantities, not display RGB. Linked effects shows current conditions.'))
        formation=self.group(page,"显影颗粒","Development grain",key="develop.formation",collapsed=True)
        self.sliders(formation,[("grain","grain",0,5),("grain_size","grain_size",.1,4)])
        grain=QtWidgets.QCheckBox(self._coating_label("independent_coating_grain"))
        formation._ensure_grid_layout().addWidget(grain,2,0,1,5)
        self._bind_coating_widget("independent_coating_grain",grain)
        self.toggles(formation, [("enable_grain", "enable_grain")], 3)
        dry = self.group(page, "乳剂干层几何", "Dry emulsion geometry", key="develop.geometry", collapsed=True)
        self.form_geometry = QtWidgets.QCheckBox(text("随成片保存厚度与粗糙度", "Archive thickness and roughness"))
        self.dry_seconds = QtWidgets.QDoubleSpinBox()
        self.dry_seconds.setRange(0., 86400.)
        self.dry_seconds.setSuffix(" s")
        self.dry_seconds.setSingleStep(30.)
        self.dry_seconds.setKeyboardTracking(False)
        self.dry_seconds.setValue(legacy.DarkroomConfig().chemistry.emulsion_dry_s)
        self.dry_seconds.setEnabled(False)
        self.form_geometry.toggled.connect(self.dry_seconds.setEnabled)
        self.form_geometry.toggled.connect(self._preview_edited)
        self.dry_seconds.valueChanged.connect(self._preview_edited)
        grid = dry._ensure_grid_layout()
        grid.addWidget(self.form_geometry, 0, 0, 1, 2)
        grid.addWidget(QtWidgets.QLabel(text("干燥时间", "Drying time")), 1, 0)
        grid.addWidget(self.dry_seconds, 1, 1)
        dry.set_tooltip(text("按逐层材料量和湿处理历史估计，用于乳剂面反光。每像素额外保存 8 字节。",
                             "Estimate relief from layer inventories and wet history. Adds 8 bytes per pixel."))
        self.control_resets.add(dry.qt, "chemistry.form_emulsion_geometry", self.form_geometry.isChecked, self.form_geometry.setChecked)
        self.control_resets.add(dry.qt, "chemistry.emulsion_dry_s", self.dry_seconds.value, self.dry_seconds.setValue)
        self.develop_additional_groups=[accidents,formation,dry]
        identity=self.group(page,"单张／批次瑕疵身份","Single / batch defect identity",key="develop.identity",collapsed=True);self.develop_identity_group=identity
        identity.set_tooltip(text("此处更换冲洗批次瑕疵；相机漏光与片门身份独立保持。颗粒沿用所选随机策略。已保存潜影和冲洗结果不会改变。", "Change process-batch defects here; camera leak and gate identities stay separate. Grain keeps its selected random strategy. Saved latents and results stay unchanged."))
        ui.Button(identity,text=text("更换本次冲洗批次瑕疵", "New process-batch defects"),command=self._new_incident_identity).pack(fill="x")
        self.control_resets.add(identity.qt,'chemistry.incident_identity_seed',lambda:getattr(self,'_incident_batch_seed',None),self._restore_incident_identity)
        self.develop_detail_group=self.group(page,"冲洗与形成细调","Development & formation details",True,key="develop.details")
        g=self.develop_detail_group
        self.sliders(g,[("negative_contrast","negative_contrast",.3,3),("exhaustion","developer_exhaustion",0,1),("fixer_exhaustion","fixer_exhaustion",0,1),("compensation","compensation",0,1),("development_adjacency_strength","development_adjacency_strength",0,1),("development_adjacency_radius","development_adjacency_radius",.0002,.02,4)])
        self.choice(g,tr("label.developer"),self.developer_type,("standard","fine_grain","compensating","high_acutance","high_contrast","monobath","experimental_reversal"),6)
        self.choice(g,tr("label.fixer"),self.fixer_type,("standard","rapid","hardening","monobath","experimental_mask_bleach"),7)

    def _build_scan(self,page):
        from film_foundry.ui.scan_framing import open_framing

        tools = QtWidgets.QHBoxLayout()
        for zh, en, calibration in (('裁切与拉直…', 'Crop & straighten…', False),
                                    ('片底取样…', 'Sample film base…', True)):
            button = QtWidgets.QPushButton(literal_caption(text(zh, en)))
            button.clicked.connect(lambda checked=False, sample=calibration: open_framing(self, calibration=sample))
            tools.addWidget(button)
        page._ensure_pack_layout().addLayout(tools)

        g=self.group(page,"扫描预设","Scan preset",key="scan.preset")
        from film_foundry.ui.scan_surface import CaptureGeometry, SurfaceControls, SensorControls, FilmOpticsControls
        from film_foundry.ui.scan_display import DisplayLevels, RawInterpretation
        self.scan_surface = SurfaceControls()
        g._ensure_grid_layout().addWidget(self.scan_surface, 0, 0, 1, 5)
        self.scan_surface.body_changed.connect(self._change_scan_body)
        self.scanner_preset_combo=self.preset_choice(g,text("预设","Preset"),self.scanner_preset_display,self._on_scanner_preset_display_selected,row=1)
        self._preset_source_note(g,self.scanner_preset_source,2)
        self.scan_recommendation._bind_view(lambda value,target=g:target.set_tooltip(str(value)),g)
        self.scan_link_row=self.wrapped_toggle(g,text('随材料匹配扫描','Link scan to material'),self.link_scanner,3,self._apply_matching_scanner)
        self.scan_link_reset=g._ensure_grid_layout().itemAtPosition(3,4).widget()

        g=self.group(page,"光源与采集","Lighting & capture",key="scan.lighting")
        geometry_row = QtWidgets.QHBoxLayout()
        layout = g._ensure_grid_layout()
        self.scan_geometry = CaptureGeometry()
        geometry_row.addWidget(QtWidgets.QLabel(text("采集光路", "Capture geometry")))
        geometry_row.addWidget(self.scan_geometry,1)
        self.captured_geometry_label = QtWidgets.QLabel()
        geometry_row.addWidget(self.captured_geometry_label,1)
        self.captured_geometry_label.hide()
        layout.addLayout(geometry_row,0,0,1,5)
        self.scan_raw = RawInterpretation()
        self._scan_raw_path = None
        layout.addWidget(self.scan_raw, 1, 0, 1, 5)
        self.scan_raw.currentIndexChanged.connect(self._change_raw_mode)
        self.scan_geometry.currentIndexChanged.connect(self._change_scan_geometry)
        self.scan_optics = FilmOpticsControls(g, self.control_resets)
        layout.addWidget(self.scan_optics, 1, 0, 1, 5)
        self.scan_optics.changed.connect(self._change_scan_geometry)
        layout.addWidget(self.scan_surface.build_lighting(g, self.control_resets), 2, 0, 1, 5)
        self.scan_surface.angles_changed.connect(self._change_scan_geometry)
        self.reflection_light_ev = ui.FloatValue(value=0.)
        self._inherited_reflection_ev = 0.
        self.reflection_light_temperature_k = ui.FloatValue(value=6500.)
        self.sensor_gain_ev = ui.FloatValue(value=0.)
        def lamp_rows(row, specs):
            frame = ui.Frame(g)
            frame.grid(row=row,column=0,columnspan=5,sticky="ew")
            for col in (1,2):
                frame.columnconfigure(col,weight=1)
            self.sliders(frame,specs)
            for name, *_ in specs:
                box = self.fields[name][1].qt
                if name in ("light_table_temperature", "reflection_light_temperature_k"):
                    box.setDecimals(0)
                    box.setRange(1000, 40000)
                elif name == "sensor_gain_ev":
                    box.setRange(-16, 16)
                else:
                    box.setRange(-32, 32)
                box.setFixedWidth(box.fontMetrics().horizontalAdvance("-00.00 EV")+56)
            return frame
        self.scan_lamp_controls = lamp_rows(3,[("light_table_ev","transmission_light_ev",-4,4),
                                              ("light_table_temperature","transmission_light_temperature",2400,10000,0)])
        self.reflection_lamp_controls = lamp_rows(3,[("reflection_light_ev","reflection_light_ev",-4,4),
                                                    ("reflection_light_temperature_k","reflection_light_temperature",2400,10000,0)])
        self.scan_gain_controls = lamp_rows(5,[("sensor_gain_ev","sensor_gain_ev",-5,5)])
        self.scan_spectral_lamp = QtWidgets.QLabel(text("色温由光谱观察档案决定", "Light spectrum from observation profile"))
        layout.addWidget(self.scan_spectral_lamp, 4, 0, 1, 5)
        self._sync_scan_lighting()

        g=self.group(page,"基本调整","Basic adjustments",key="scan.basic")
        self.sliders(g,[("print_exposure","print_exposure",-5,5),("print_contrast","print_contrast",.3,3),("saturation","scan_saturation",0,3)])
        self.fields["scan_normalize"]=self.wrapped_toggle(g,text("调整黑白位","Adjust black & white points"),self.scan_normalize,3)
        self.scan_levels = DisplayLevels()
        self.scan_levels.changed.connect(self._preview_edited)
        self.control_resets.add(g.qt, 'scanner.scan_fixed_range', self.scan_levels.read, self.scan_levels.load)
        g._ensure_grid_layout().addWidget(self.scan_levels, 4, 0, 1, 5)
        self.sliders(g,[("scan_strength","scan_strength",0,1)],start=5)
        grid=g._ensure_grid_layout()
        strength_widgets=[grid.itemAt(i).widget() for i in range(grid.count()) if grid.getItemPosition(i)[0]==5]
        def sync_strength(enabled):
            self.scan_levels.setVisible(bool(enabled))
            for widget in strength_widgets:
                widget.setEnabled(bool(enabled))
        self.scan_normalize._bind_view(sync_strength,g)
        mixer_group=self.group(page,"分色 HSL","Color Mixer · HSL",key="scan.hsl",collapsed=True)
        self.color_mixer=ColorMixerEditor(mixer_group.qt);mixer_group._ensure_pack_layout().addWidget(self.color_mixer)
        self.color_mixer.load(self._recipe_base.scanner.color_mixer if self._recipe_base else None)
        self.color_mixer.changed.connect(self._preview_edited)
        self.control_resets.add(mixer_group.qt,'scanner.color_mixer',self.color_mixer.read,self.color_mixer.load)
        self.curve_editors={}
        curves_group=self.group(page,"影调与 RGB 曲线","Tone & RGB curves",key="scan.curves",collapsed=True)
        self.curve_tabs=QtWidgets.QTabWidget(curves_group.qt)
        self.curve_tabs.setMinimumHeight(300)
        curves_group._ensure_pack_layout().addWidget(self.curve_tabs)
        for key,zh,en in [("tone_curve","影调","Tone"),("color_curve_rgb","RGB","RGB"),("device_response_rgb","设备响应","Device")]:
            editor=CurveEditor(key,self.curve_tabs);self.curve_editors[key]=editor
            editor.load(getattr(self._recipe_base.scanner,key) if self._recipe_base else None)
            self.curve_tabs.addTab(editor,text(zh,en))
            editor.changed.connect(self._update_curve_summary)
            self.control_resets.add(curves_group.qt,'scanner.'+key,editor.read,lambda value,e=editor:(e.load(value),self._update_curve_summary()))
            editor.canvas.setToolTip(text('背景是当前成片的分布，供调节参照；不是该曲线之前的独立测量。','Background shows the current output distribution for reference, not a separate measurement before this curve.'))
        self._update_curve_summary()
        g=self.group(page,"片底与极性","Film base & polarity",key="scan.interpretation",collapsed=True)
        for row,(name,label) in enumerate((("scan_remove_base",text("按空白片底校正","Correct using blank film base")),
                                           ("scan_invert",text("负片转正","Invert negative")))):
            self.wrapped_toggle(g,label,getattr(self,name),row,self._sync_manual_scan_controls)
        self.scan_interpretation_group=g
        self.scan_pipeline_description._bind_view(lambda value,target=g:target.set_tooltip(str(value)),g)
        self.sliders(g,[("positive_color_control","positive_color_control",0,1)],start=2)
        self.scan_advanced_toggle=QtWidgets.QCheckBox(text('显示进阶参数','Show advanced controls'))
        from film_foundry.ui.shortcut_settings import bind_hint
        bind_hint(self.scan_advanced_toggle,'advanced')
        self.scan_advanced_toggle.setToolTip(text('显示采集设备、观察细调和设备响应曲线，保留所有参数。','Show capture device, observation details and response curve. Settings are retained.'))
        self.scan_advanced_toggle.setChecked(self._scan_advanced)
        self.scan_advanced_toggle.toggled.connect(self._set_scan_advanced)
        page._ensure_pack_layout().addWidget(self.scan_advanced_toggle)
        g=self.group(page,"采集设备","Capture device",key="scan.sensor")
        self.scan_sensor = SensorControls()
        g._ensure_pack_layout().addWidget(self.scan_sensor)
        self.scan_sensor.changed.connect(self._change_scan_geometry)
        for name, (box, _) in self.scan_sensor.fields.items():
            self.control_resets.add(g.qt, 'scanner.'+name, box.value, box.setValue)
        g=self.group(page,"观察细调","Observation details",key="scan.details")
        self.sliders(g,[("print_shift_r","filter_r",-.5,.5),("print_shift_g","filter_g",-.5,.5),("print_shift_b","filter_b",-.5,.5),("highlight_green","highlight_green",.1,2),("highlight_blue","highlight_blue",.1,2),("projection_white_softness","projection_white_softness",0,1),("projection_black_adaptation","projection_black_adaptation",0,1)])
        g=self.group(page,"预设管理","Preset management",key="scan.library",collapsed=True)
        self.wrapped_toggle(g,text("显示更多风格变体","Show more style variants"),self.show_preset_variants,0,self._change_preset_visibility)
        self.scanner_editor_link=self._editor_link(g,"完整扫描设置…","Full scanner settings…","run_scanner_render_editor",1)

    def _change_raw_mode(self):
        self._sync_scan_lighting()
        self._preview_edited()

    def _sync_scan_lighting(self):
        live = not self.scan_geometry.isHidden()
        raw_mode = self.scan_raw.currentData() if self.scan_raw.source else None
        for key in ('scan.basic','scan.hsl','scan.curves','scan.details'):
            if key in self.sections:
                self.sections[key].qt.setEnabled(raw_mode != 'direct')
        if 'scan.interpretation' in self.sections:
            self.sections['scan.interpretation'].qt.setEnabled(raw_mode in (None, 'manual'))
        reflected = self.scan_geometry.currentData() == "reflection"
        silver = reflected and self.scan_surface.silver_surface and self.pipeline_mode.get() == "scan"
        self.scan_optics.sync(live and not self.scan_geometry.opaque and not silver, reflected,
                              film=not self.scan_surface.body.currentData())
        self.scan_surface.show_lighting(live and reflected)
        # Pinned copies follow the original control's enabled state.
        for controls, active in ((self.scan_lamp_controls, live and not reflected),
                                 (self.reflection_lamp_controls, live and reflected),
                                 (self.scan_gain_controls, live)):
            controls.qt.setVisible(active)
            controls.qt.setEnabled(active)
        spectral = self._profiles.get('spectral_observation_profile') is not None
        self.scan_spectral_lamp.setVisible(live and spectral)
        self.scan_surface.rig.spectral = spectral
        for lamp in (self.scan_lamp_controls, self.reflection_lamp_controls):
            grid = lamp._ensure_grid_layout()
            for i in range(grid.count()):
                if grid.getItemPosition(i)[0] == 1:
                    widget = grid.itemAt(i).widget()
                    widget.setVisible(not spectral)
                    widget.setEnabled(not spectral)
        summary = ""
        if live and reflected:
            summary = text("表面反射", "Surface") if self.scan_geometry.opaque or silver else text("背板反射", "Backed")
        elif live:
            summary = text("透射背光", "Backlight")
        self.sections['scan.lighting'].set_summary(summary)

    def _load_scan_lighting(self, scanner):
        from film_foundry.core.scanner import reflection_light_parameters
        opaque = self.scan_geometry.opaque if self.pipeline_mode.get() == 'scan' else getattr(self, '_stock_reflective', False)
        backed = not opaque and scanner.interpreter_key != 'reflective_scan'
        ev, kelvin = reflection_light_parameters(scanner, backed=backed)
        self._inherited_reflection_ev = None
        if backed and scanner.reflection_light_ev is None:
            unmetered = copy.copy(scanner)
            unmetered.emulsion_relief = False
            self._inherited_reflection_ev = reflection_light_parameters(unmetered, backed=True)[0]
        self._display_reflection_ev(ev)
        self.reflection_light_temperature_k.set(kelvin)
        self.sensor_gain_ev.set(scanner.sensor_gain_ev)

    def _display_reflection_ev(self, ev):
        self._setting_reflection_ev = True
        try:
            self.reflection_light_ev.set(ev)
        finally:
            self._setting_reflection_ev = False

    def _meter_scan_surface(self):
        inherited = getattr(self, '_inherited_reflection_ev', None)
        if inherited is None or not self._auto_preview_ready:
            return
        ev = inherited
        if (self.scan_geometry.currentData() == 'reflection' and not self.scan_geometry.opaque
                and not self.scan_surface.body.currentData() and self.scan_optics.front.isChecked()
                and self.scan_optics.model.currentData() != 'effective'
                and self.scan_surface.lighting.currentData() == 'directional'):
            from film_foundry.model.config import ScannerConfig
            from film_foundry.core.scanner import reflection_light_parameters
            scanner = ScannerConfig(capture_geometry='reflection', transmission_light_ev=inherited)
            self.scan_optics.write(scanner)
            scanner.emulsion_relief = True
            scanner.film_optics = self.scan_optics.model.currentData()
            scanner.reflection_light_angle = self.scan_surface.light.value()
            scanner.reflection_view_angle = self.scan_surface.view.value()
            ev = reflection_light_parameters(scanner, backed=True)[0]
        if ev != self.reflection_light_ev.get():
            self._display_reflection_ev(ev)

    def _change_scan_geometry(self):
        # A fixed RGB reading belongs to its original optical path.
        self._clear_scan_base_pick = True
        self._meter_scan_surface()
        self._preview_edited()

    def _change_scan_body(self, negative):
        self.scan_remove_base.set(negative)
        self.scan_invert.set(negative)
        self._change_scan_geometry()

    def _build_output(self,page):
        g=self.group(page,"成片格式","Image format")
        self.output_format_group=g
        self.choice(g,tr("label.output_format"),self.output_format,("jpg","png","tiff","webp"))
        g=self.group(page,"扫描输出选项","Scan output options",key="output.scan",collapsed=False)
        self.toggles(g,[("include_clear_base_border","include_clear_base_border")])
        self.sliders(g,[("scanner_raw_border","scanner_raw_border",0,30),("anti_banding","anti_banding",0,1)],start=1)
        g.set_tooltip(text("片基参考边用于扫描测光或展示，不属于底片齿孔、厂标或画面打印。防色带用于成片编码前的微弱抖动。", "The clear-base reference margin is for scan observation, not sprockets, factory marks or an in-picture imprint. Anti-banding applies subtle dither before image encoding."))
        g=self.group(page,"附属文件与诊断输出","Additional files & diagnostics",key="output.exports",collapsed=True)
        self.toggles(g,[("save_sidecar","sidecar"),("debug_output","debug"),("comparison_grid","grid"),("save_scanner_raw","save_scanner_raw")])
        for row,name,label in [(4,"export_transparent_plate","export_transparent_plate"),(5,"export_plate_set","export_plate_set"),(6,"export_layer_pack","export_layer_pack")]:
            w=self.wrapped_toggle(g,tr("label."+label),getattr(self,name),row,self._update_export_option_state)
            if name=="export_transparent_plate":self.transparent_export_check=w
            if name=="export_plate_set":self.plate_set_export_check=w
        self._update_export_option_state()

    def _enter_share_code(self):
        value,accepted=QtWidgets.QInputDialog.getMultiLineText(self.root.qt,text("输入分享码","Enter share code"),"FFC2:")
        if not accepted or not value.strip():return
        try:
            from film_foundry.app.seasonal_collection import try_unlock
            if try_unlock(value):
                self._refresh_all_preset_combos()
                self.status.set(text("四季合集已解锁：4 款负片与 4 款反转片。","Seasons unlocked: 4 negative and 4 reversal stocks."))
            else:
                from film_foundry.app.preset_exchange import read_items
                from film_foundry.ui.preset_exchange import ReceivePresetsDialog
                from film_foundry.ui.preset_repair import reviewed
                items = reviewed(self.root.qt, lambda plan: read_items(value.strip(), repairs=plan))
                if items is None:
                    return
                self._present_workspace_dialog(ReceivePresetsDialog(items,self.root.qt,
                    on_apply=self._apply_shared_presets if self._has_share_target() else None,
                    can_apply=self._can_apply_preset,on_saved=self._preset_library_changed))
        except (ValueError,TypeError,OSError) as exc:
            QtWidgets.QMessageBox.warning(self.root.qt,text("分享码","Share code"),str(exc))

    def _on_film_preset_display_selected(self, _event=None):
        self._applying_recommendations=True
        try:super()._on_film_preset_display_selected(_event)
        finally:self._applying_recommendations=False
        self._apply_recommended_development()
        self._apply_matching_scanner()
        self.control_resets.capture(self.pages[self.page_index['film']].qt)

    def _apply_matching_scanner(self):
        if not self.link_scanner.get() or self.pipeline_mode.get()=='scan':return
        from film_foundry.app.preset_pairing import recommended_scanner
        from film_foundry.core.media import developed_medium_contract
        config=self._config()
        key=recommended_scanner(self.film_preset.get(),config)
        self.scanner_preset.set(key)
        negative=developed_medium_contract(config)['image_polarity']=='negative'
        self.scan_invert.set(negative);self.scan_remove_base.set(negative)
        self.control_resets.capture(self.pages[self.page_index['scan']].qt)
        self._preview_edited()

    def _on_scanner_preset_display_selected(self,_event=None):
        self.link_scanner.set(False)
        super()._on_scanner_preset_display_selected(_event)
        path=legacy.scanner_preset_path(self.scanner_preset.get())
        if path.exists():
            requested=legacy.DarkroomConfig.from_json(path)
            mode=requested.scanner.interpretation_mode
            if mode in ('negative','positive','direct','manual'):
                from film_foundry.core.scan_runtime import configure_scan_interpretation
                configure_scan_interpretation(requested,mode)
                self.scan_invert.set(requested.scanner.invert_transmission);self.scan_remove_base.set(requested.scanner.remove_base_mask)
        self.control_resets.capture(self.pages[self.page_index['scan']].qt)

    def _on_develop_preset_display_selected(self,_event=None):
        self.auto_develop.set(False)
        super()._on_develop_preset_display_selected(_event)
        self._apply_matching_scanner()
        self.control_resets.capture(self.pages[self.page_index['develop']].qt)

    def _mark_manual_development(self):
        if self._auto_preview_ready and not self._applying_recommendations:self.auto_develop.set(False)

    def _apply_recommended_development(self):
        if not self.auto_develop.get() or self.pipeline_mode.get() not in ('full','develop','expose'):return
        self._applying_recommendations=True
        try:
            from film_foundry.app.workflow import recommended_standard_develop_preset
            self.develop_preset.set(recommended_standard_develop_preset(self._config()))
            self._principle_chemistry=None
            self.control_resets.capture(self.pages[self.page_index['develop']].qt)
        finally:self._applying_recommendations=False
        self._preview_edited()

    def _session_payload(self):
        payload=super()._session_payload()
        if self._preparation_preset is not None and payload["pipeline_mode"] in ("full", "expose", "develop"):
            payload['preparation_preset']=copy.deepcopy(self._preparation_preset)
        if 'frame_data' in payload['config']['film_border']:
            payload['config']['film_border']['frame_data']=None
        if getattr(self,'_storage_book',None):
            payload['storage_book']=copy.deepcopy(self._storage_book)
        payload["frame_exposure_offsets"]=dict(self._frame_exposure_offsets)
        payload.setdefault('ui_options',{}).update(link_scanner=self.link_scanner.get(),auto_develop=self.auto_develop.get(),
            scan_version_path=self._scan_version_path if self.pipeline_mode.get()=='scan' else None)
        return payload

    def _apply_session_payload(self,payload):
        from dataclasses import asdict
        from film_foundry.app.preparation_preset import normalize_preparation
        preset = payload.get('preparation_preset')
        if preset is not None:
            preset = normalize_preparation(preset)
        from film_foundry.app.storage_book import validate_book
        from film_foundry.app.storage_targets import resolve_film
        book = payload.get('storage_book')
        if book is not None:
            validate_book(book)
            raw = resolve_film(legacy.DarkroomConfig.from_dict(payload['config']), book, baseline=True)
            payload = {**payload, 'config': asdict(raw)}
        self._storage_book = copy.deepcopy(book)
        from film_foundry.app.workspace_jobs import exposure_offsets
        offsets=exposure_offsets(payload.get('frame_exposure_offsets'))
        self._scan_version_path=payload.get('ui_options',{}).get('scan_version_path') if payload.get('pipeline_mode')=='scan' else None
        self._film_task_context_key=None
        super()._apply_session_payload(payload)
        self._preparation_preset=preset
        self._frame_exposure_offsets=offsets
        options=payload.get('ui_options',{})
        self.link_scanner.set(bool(options.get('link_scanner',False)));self.auto_develop.set(bool(options.get('auto_develop',False)))

    def _build_compute(self,page):
        g=self.group(page,"处理质量","Processing quality")
        self.toggles(g,[("run_as_preview","preview_output"),("fast_mode","fast_mode")])
        quality=self.choice(g,tr("label.quality"),self.quality_mode,("draft","standard","high"),2)
        quality.set_tooltip(text(
            "低档降低内部细节采样，保留全部已开启的现象；中档平衡细节与速度；高档保留更多细节。此选项不缩小输出，也不启用降阶算法。自定义模块尺寸优先。",
            "Draft uses coarser internal detail sampling while keeping all enabled phenomena; standard balances detail and speed; high retains more detail. This setting does not resize the output or enable reduced algorithms. Explicit module sizes take precedence."))
        from film_foundry.ui.precision_labels import PRECISION_TOOLTIP
        quality.set_tooltip(quality.qt.toolTip()+'\n'+text(*PRECISION_TOOLTIP))
        g=self.group(page,"正式处理边长","Processing dimensions")
        self.sliders(g,[("preview_long_edge","preview_long_edge",0,12000,0)])
        g.set_tooltip(text("缩放、降阶和采样档位独立组合。预览不改变正式设置。", "Scaling, reduction and sampling can be combined independently. Preview keeps export settings."))
        g=self.group(page,"随机性与身份","Randomness & identity",key="compute.random",collapsed=True)
        self.seed_strategy_display.set(seed_strategy_label(self.seed_strategy.get()))
        self.choice(g,tr("label.seed_strategy"),self.seed_strategy_display,tuple(seed_strategy_labels().values()),callback=self._on_seed_strategy_selected)
        ui.Label(g,text=tr("label.random_seed")).grid(row=1,column=0,sticky="w")
        self.random_seed_entry=ui.TextInput(g,textvariable=self.random_seed);self.random_seed_entry.grid(row=1,column=1,columnspan=3,sticky="ew");self._update_seed_strategy_state()
        g._ensure_grid_layout().addWidget(self.control_resets.button(g.qt,self.random_seed,self.random_seed.get,self.random_seed.set),1,4)
        ui.Button(page,text=tr("button.runtime_settings"),command=self._open_runtime_settings).pack(fill="x",pady=6)

    def _build_resources(self,page):
        g=self.group(page,"档案与物理画幅","Profiles & physical frame",key="resources.geometry",collapsed=True)
        self._text_row(g,tr("label.spatial_reference_mm"),self.spatial_reference_mm,0);self._text_row(g,tr("label.frame_long_edge_mm"),self.frame_long_edge_mm,1)
        self.resource_source_group=g
        self._build_exposure_spectrum(page)
        for key in ("spectral_material_profile","spectral_observation_profile"):
            h=self.group(page,tr("profile."+key),tr("profile."+key),key="resources."+key,collapsed=True)
            self.control_resets.add(h.qt,key,lambda k=key:self._profiles[k],lambda value,k=key:self._set_profile(k,value))
            if key != "spectral_observation_profile":
                if not hasattr(self,"material_profile_groups"):self.material_profile_groups=[]
                self.material_profile_groups.append(h)
            h.set_tooltip(text("没有附带这类档案。不载入时，计算仍用材料自己的数据。", "No file of this kind is included. Leaving it unused keeps the material's own data."))
            ui.Label(h,textvariable=self._profile_labels[key],wraplength=380).grid(row=1,column=0,columnspan=4,sticky="w")
            ui.Button(h,text=text("载入自己的档案","Load your own file"),command=lambda k=key:self._load_profile(k)).grid(row=2,column=0,columnspan=2,sticky="ew")
            ui.Button(h,text=text("不使用额外档案","Use no extra profile"),command=lambda k=key:self._set_profile(k,None)).grid(row=2,column=2,columnspan=2,sticky="ew")
        g=self.group(page,"保存与刷新预设","Save & refresh presets")
        for row,key,callback in [(0,"save_film_preset",self._save_film_preset),(1,"save_scanner_preset",self._save_scanner_preset),(2,"refresh_presets",self._refresh_all_preset_combos)]:
            ui.Button(g,text=tr("button."+key),command=callback).grid(row=row,column=0,columnspan=4,sticky="ew",pady=3)

    def _restore_incident_identity(self,value):
        self._incident_batch_seed=value
        if self._recipe_base is None:self._recipe_base=self._config()
        self._recipe_base.chemistry.incident_identity_seed=value

    def _build_exposure_spectrum(self, page):
        group=self.group(page,"曝光光谱升维","Exposure spectral lift")
        self.exposure_spectrum_group=group
        group.set_tooltip(text("恢复材料自带感光可取回装片时的响应，包括全色、正色和蓝敏档案。", "Restore the loaded stock's response, including panchromatic, orthochromatic and blue-sensitive profiles."))
        ui.Label(group,textvariable=self._profile_labels["spectral_exposure_profile"],wraplength=380).grid(row=1,column=0,columnspan=4,sticky="ew")
        ui.Button(group,text=text("使用材料自带感光","Use the material's own sensitivity"),command=self._use_material_sensitivity).grid(row=2,column=0,columnspan=4,sticky="ew",pady=(6,2))
        ui.Button(group,text=text("开启七色升维","Turn on seven-color lift"),command=self._enable_smits_exposure).grid(row=3,column=0,columnspan=4,sticky="ew",pady=2)
        ui.Button(group,text=text("载入自己的光谱","Load your own spectrum"),command=lambda:self._load_profile("spectral_exposure_profile")).grid(row=4,column=0,columnspan=4,sticky="ew",pady=2)
        ui.Button(group,text=text("使用 RGB 感度（关闭升维）","Use RGB sensitivity (lift off)"),command=self._disable_spectral_exposure).grid(row=5,column=0,columnspan=4,sticky="ew",pady=2)
        self._profile_labels["spectral_exposure_profile"].set(self._exposure_spectrum_text(self._profiles["spectral_exposure_profile"]))

    def _exposure_spectrum_text(self, profile):
        if profile is None:
            return text("RGB 曝光 · 使用 RGB 感度。","RGB exposure · using RGB sensitivities.")
        base = getattr(self, "_recipe_base", None)
        if (base and base.film.physical_coating_optics and
                (base.wet_light_requires_layers or self._coating_choices["layered_response"])):
            rows = [row for row in base.film.coating_stack["layers"] if row["kind"] == "emulsion"]
            if rows and all("sensitivity_rgb" in row and not row.get("spectrum") and not row.get("band_nm")
                            for row in rows):
                return text(f"光谱已启用 · {len(rows)} 层乳剂均使用各自的 RGB 感度。",
                            f"Spectrum on · all {len(rows)} emulsions use their own RGB sensitivities.")
        if profile.profile_id == "ff_stock_rgb_calibrated_v1":
            return text("七色升维 · 按材料 RGB 分色估计感光谱。","Seven-color lift · sensitivity estimated from the stock's RGB calibration.")
        if profile == self._stock_exposure_profile:
            return text("材料自带光谱已启用，可用于逐层响应和夹层透射。","Stock spectrum active for coating response and transmission.")
        if "smits" in str(getattr(profile,"model","")):
            return text("当前：七色升维已开启。","Current: seven-color lift is on.")
        return text("当前：已载入自己的光谱。","Current: using a spectrum you loaded.")

    def _smits_profile(self):
        from film_foundry.core.spectral_exposure import stock_lift_profile
        return stock_lift_profile(self._config().film, self._paused_exposure_profile or self._stock_exposure_profile)

    def _disable_spectral_exposure(self):
        active = self._profiles["spectral_exposure_profile"]
        if active is None:
            return
        self._paused_exposure_profile = active
        self._set_profile("spectral_exposure_profile", None)

    def _use_material_sensitivity(self):
        self._paused_exposure_profile = None
        if self._profiles["spectral_exposure_profile"] != self._stock_exposure_profile:
            self._set_profile("spectral_exposure_profile", self._stock_exposure_profile)
        self.status.set(text("已回到材料自带感光。","Restored the material's own sensitivity."))

    def _enable_smits_exposure(self):
        from film_foundry.core.spectral_exposure import SMITS_EXPOSURE_MODEL_ID
        current = self._profiles["spectral_exposure_profile"]
        if (current is not None and current.model == SMITS_EXPOSURE_MODEL_ID and self._recipe_base
                and current.layer_count == self._recipe_base.film.effective_record_count):
            return
        try:
            self._set_profile("spectral_exposure_profile", self._smits_profile())
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.status.set(self._profile_labels["spectral_exposure_profile"].get())

    def _film_origin(self, key):
        return "custom" if (legacy.USER_FILM_PRESET_DIR / f"{key}.json").exists() else "official"

    def _narrow_film_records(self, records):
        color=getattr(self,"material_color_filter","all")
        origin=getattr(self,"material_origin_filter","all")
        if color != "all":
            records=[record for record in records if record["group"] == color]
        if origin != "all":
            records=[record for record in records if self._film_origin(record["key"]) == origin]
        return records

    def _on_material_list_filter(self, _event=None):
        self.material_color_filter=self._color_filter_labels.get(self.material_color_display.get(),"all")
        self.material_origin_filter=self._origin_filter_labels.get(self.material_origin_display.get(),"all")
        self._set_material_ui_from_key(self.film_preset.get())
        self._update_material_filter_summary()

    def _update_material_filter_summary(self):
        labels=[]
        if self.material_color_filter!="all":labels.append(self.material_color_display.get())
        if self.material_origin_filter!="all":labels.append(self.material_origin_display.get())
        if self.show_preset_variants.get():labels.append(text("更多变体","More variants"))
        self.material_filter_row.set_tooltip(text('筛选下方材料列表；保留当前已选材料与参数。','Filter the material list below; keep the selected material and its settings.')+('\n'+' / '.join(labels) if labels else ''))

    def _select_mode(self):
        key=self.mode_keys.get(self.mode_display.get())
        if key is None:return
        previous=self.pipeline_mode.get()
        if key=='scan' and previous in ('full','develop','expose'):
            self.negative_path.set(self.input_path.get())
            self.scan_invert.set(False);self.scan_remove_base.set(False)
        elif previous=='scan' and key in ('full','develop','expose') and self._is_photo_workflow():
            self.input_path.set(self.negative_path.get())
            self.scan_invert.set(self._expected_scan_polarity()=='negative')
            self.scan_remove_base.set(True)
        self.pipeline_mode.set(key);self._update_mode_visibility()
        if key=='expose':self.navigation.setCurrentRow(self.page_index['film'])
        elif key in ('develop','develop_latent'):self.navigation.setCurrentRow(self.page_index['develop'])
        elif key=='scan':self.navigation.setCurrentRow(self.page_index['scan'])
        self._navigate_workspace(self.navigation.currentRow())
        self._preview_edited()

    def _select_pipeline_endpoint(self,mode):
        if self._processing or not self._is_photo_workflow() or self._active_roll is not None:
            self._sync_pipeline_bar();return
        if mode not in ('expose','develop','full','scan'):return
        if mode==self.pipeline_mode.get():self._sync_pipeline_bar();return
        self.mode_display.set(self.workflow_labels[mode]);self._select_mode()

    def _preview_zoom_changed(self, _percent=None):
        view=self.preview_tabs.currentWidget()
        self.preview_zoom_label.setText(f"{view.zoom_percent}%" if view is not None and view.source is not None else "—")

    def _set_process_button_mode(self, mode):
        super()._set_process_button_mode(mode)
        if mode not in ("cancel","cancelling") and self.process_button is not None and self.process_button.winfo_exists():
            labels={"full":text("冲洗并扫描","Develop & scan"),"develop":text("冲洗并保存介质","Develop medium"),
                "scan":text("扫描并保存成片","Scan to image"),"expose":text("保存曝光潜影","Expose latent"),"develop_latent":text("冲洗并保存底片","Develop and save film")}
            self.process_button.configure(text=labels[self.pipeline_mode.get()])
        if hasattr(self,"resume_button"):self._sync_activity_ui()

    def _change_preset_visibility(self):
        # Rebuild choices only: never re-select a recipe or reset edited values.
        self._set_material_ui_from_key(self.film_preset.get())
        self._refresh_scanner_catalog()
        self._set_develop_ui_from_key(self.develop_preset.get())
        self._update_material_filter_summary()
        try:
            save_preferences(show_preset_variants=bool(self.show_preset_variants.get()))
        except OSError:
            self.status.set(text("列表已切换，但偏好保存失败。", "Preset list updated, but the preference could not be saved."))

    def _new_incident_identity(self):
        from film_foundry.app.incident_batch import new_incident_seed
        self._incident_batch_seed=new_incident_seed()
        # An explicit user request replaces an inherited common identity too.
        if self._recipe_base is None:self._recipe_base=self._config()
        self._recipe_base.chemistry.incident_identity_seed=self._incident_batch_seed
        self._preview_edited()
        self.status.set(text("已更换冲洗批次身份；相机漏光与片门身份保持。", "Process-batch identity changed; camera leak and gate identities retained."))

    def _replace_camera_identity(self, *, structure=False, gate=False):
        try:
            identity=self._camera_profile.replace(structure=structure,gate=gate)
        except (OSError,ValueError) as error:
            self.status.set(text("相机设置未保存：", "Camera settings could not be saved: ")+str(error));return
        if self._recipe_base is None:self._recipe_base=self._config()
        if structure:self._recipe_base.chemistry.light_leak_identity_seed=identity.structure_seed
        if gate:self._recipe_base.chemistry.exposure_occlusion_identity_seed=identity.gate_seed
        self._preview_edited()
        self.status.set(text("已更新之后曝光使用的相机身份；原潜影和冲洗结果保持。", "Camera identity updated for future exposures; saved latents and results retained."))

    def _freeze_incident_config(self,config):
        prepared=super()._freeze_incident_config(config)
        if self.pipeline_mode.get() not in ("full","develop","expose"):return prepared
        chemistry=prepared.chemistry
        if chemistry.light_leak_identity_seed is not None and chemistry.exposure_occlusion_identity_seed is not None:return prepared
        from film_foundry.app.camera_profile import prepare_camera_config
        return prepare_camera_config(prepared,self._camera_profile.current())

    def _recipe_export_config(self):
        config=self._config()
        if self.pipeline_mode.get() not in ("full","develop","expose"):return config
        chemistry=config.chemistry
        if chemistry.light_leak_identity_seed is not None and chemistry.exposure_occlusion_identity_seed is not None:return config
        from film_foundry.app.camera_profile import prepare_camera_config
        return prepare_camera_config(config,self._camera_profile.current())

    def _build_mode_picker(self,page,key):
        from film_foundry.ui.operating_mode import OperatingModePicker
        picker=OperatingModePicker(page.qt)
        picker.mode_changed.connect(self._set_panel_operation)
        page._ensure_pack_layout().addWidget(picker)
        self.mode_pickers[key]=picker

    def _set_panel_operation(self,mode):
        self.expert_mode.set(mode!='normal')
        if mode!='normal':
            self._expert_operating_mode=mode
            self.expert_operation.blockSignals(True)
            self.expert_operation.setCurrentIndex(self.expert_operation.findData(mode))
            self.expert_operation.blockSignals(False)
        self._update_expert_visibility();self._preview_edited()

    def _update_expert_visibility(self):
        for group in getattr(self,"expert_groups",[]):
            group.qt.setVisible(bool(self.expert_mode.get()))
        if hasattr(self,"curve_tabs"):
            self.curve_tabs.setTabVisible(2,self._scan_advanced)
        if 'scan.details' in self.sections:self.sections['scan.details'].qt.setVisible(self._scan_advanced)
        if 'scan.sensor' in self.sections:
            self.sections['scan.sensor'].qt.setVisible(self._scan_advanced and not self.scan_geometry.isHidden())
        expert=bool(self.expert_mode.get());principle=expert and self._expert_operating_mode=='principle'
        if hasattr(self, "optical_adjustments"):
            for group, active in ((self.optical_adjustments, not principle),
                                  (self.stock_optical_adjustments, principle)):
                group.qt.setVisible(active)
                group.qt.setEnabled(active)
        mode=self._expert_operating_mode if expert else 'normal'
        for key,picker in getattr(self,'mode_pickers',{}).items():
            editable=self.pipeline_mode.get() in (('full','develop','expose') if key=='film' else ('full','develop','develop_latent'))
            picker.sync(mode,editable=editable)
        if hasattr(self,'expert_operation'):self.expert_operation.hide()
        if hasattr(self,'principle_group'):
            self.principle_group.qt.setVisible(principle)
            for group in (self.develop_source_group,self.develop_effect_group):group.qt.setVisible(not principle)
            for group in (self.develop_detail_group,self.develop_identity_group,*self.develop_additional_groups):group.qt.setVisible(expert and not principle)

    def _set_scan_advanced(self,shown):
        self._scan_advanced=bool(shown)
        blocked=self.scan_advanced_toggle.blockSignals(True)
        self.scan_advanced_toggle.setChecked(self._scan_advanced)
        self.scan_advanced_toggle.blockSignals(blocked)
        self._update_expert_visibility()
        self._save_display_preferences(scan_advanced=self._scan_advanced)

    def _toggle_page_advanced(self):
        if self.workspace_host.currentWidget() is not self.film_workspace:return
        focused=QtWidgets.QApplication.focusWidget()
        scan=self.pages[self.page_index['scan']].qt
        if self.navigation.currentRow()==self.page_index['scan'] or focused is not None and scan.isAncestorOf(focused):
            self._set_scan_advanced(not self._scan_advanced)
        elif self.navigation.currentRow()==self.page_index['develop'] and self.mode_pickers['develop'].buttons['normal'].isEnabled():
            self._set_panel_operation('normal' if self.expert_mode.get() else self._expert_operating_mode)

    def _set_expert_operation(self,*_):
        self._expert_operating_mode=self.expert_operation.currentData()
        self._update_expert_visibility();self._preview_edited()

    def _bath_preview_context(self, draft):
        """Read the current frame at dialog open, keeping the editor draft separate."""
        from film_foundry.app.config_assets import apply_recipe_bank
        mode = self.pipeline_mode.get()
        if mode == 'scan' or self._active_roll is not None:
            return draft, None, False
        source = self._work_source_path()
        if source and Path(source).is_dir() and self._is_photo_workflow():
            source = next(iter(self.overview.paths()), None)
        if not source or not Path(source).is_file():
            return draft, None, False
        return apply_recipe_bank(self._config(), draft, 'develop'), source, mode == 'develop_latent'

    def _edit_principle_process(self):
        from film_foundry.ui.roll_process_dialog import RollProcessDialog
        try:
            existing=self.workspace_host.find_page('principle-process')
            if existing is not None:self.workspace_host.setCurrentWidget(existing);return
            dialog=RollProcessDialog(self._config(),self.root.qt,
                   node_source=self._work_source_path() if self.pipeline_mode.get() != 'scan' else None,
                   node_latent=self.pipeline_mode.get() == 'develop_latent')
            dialog.setWindowTitle(text('按药浴 · 药浴与步骤','By bath · Baths & steps'))
            def apply():
                self._principle_chemistry=copy.deepcopy(dialog.config.chemistry);self._preview_edited()
            self._present_workspace_dialog(dialog,key='principle-process',on_accept=apply)
        except ValueError as exc:self.status.set(str(exc))

    def _edit_current_process(self):
        from film_foundry.ui.roll_process_dialog import RollProcessDialog
        try:
            existing=self.find_configuration_dialog('current-process')
            if existing is not None:existing.raise_();return
            dialog=RollProcessDialog(self._config(),self.root.qt,principle_only=False,
                   node_source=self._work_source_path() if self.pipeline_mode.get() != 'scan' else None,
                   node_latent=self.pipeline_mode.get() == 'develop_latent')
            def apply():
                config=self._config();config.chemistry=copy.deepcopy(dialog.config.chemistry)
                self._apply_loaded_config(config)
            self._present_workspace_dialog(dialog,key='current-process',on_accept=apply)
        except (ValueError,TypeError) as exc:self.status.set(str(exc))

    def _effect_inspection_config(self):
        shape=(512,512)
        if self.input_view.source is not None:shape=(self.input_view.source.height(),self.input_view.source.width())
        source=Path(self.input_path.get())
        if source.is_file() and self.pipeline_mode.get() not in ('develop_latent','scan'):
            if source.suffix.lower() == '.dng':
                from film_foundry.core.source_image import dng_dimensions
                width, height = dng_dimensions(source)
            else:
                from PIL import Image
                with Image.open(source) as image:
                    width,height=image.size
                    if image.getexif().get(274) in (5,6,7,8):width,height=height,width
            shape = (height, width)
        config=self._config()
        if self.pipeline_mode.get()=='develop_latent':
            from film_foundry.core.latent_io import inspect_latent_material
            material,geometry,shape=inspect_latent_material(Path(self.negative_path.get()))
            config.film=legacy.DarkroomConfig.from_dict({'film':material.parameters()}).film
            config.film.spatial_reference_short_edge_mm=geometry.reference_short_edge_mm if geometry else None
            config.chemistry.frame_long_edge_mm=geometry.frame_long_edge_mm if geometry else None
        return config,shape

    def _inspect_effect_couplings(self):
        from film_foundry.ui.process_couplings_dialog import ProcessCouplingsDialog
        try:
            config,_=self._effect_inspection_config()
            self._present_workspace_dialog(ProcessCouplingsDialog(config,self.root.qt))
        except (ValueError,OSError) as exc:self.status.set(str(exc))

    def _inspect_effect_intent(self):
        from film_foundry.core.effect_intent import compile_effect_intent
        from film_foundry.ui.roll_process_dialog import RollProcessDialog
        try:
            existing=self.workspace_host.find_page('effect-process')
            if existing is not None:self.workspace_host.setCurrentWidget(existing);return
            config,shape=self._effect_inspection_config()
            config,audit=compile_effect_intent(config,shape)
            dialog=RollProcessDialog(config,self.root.qt,
                   node_source=self._work_source_path() if self.pipeline_mode.get() != 'scan' else None,
                   node_latent=self.pipeline_mode.get() == 'develop_latent')
            dialog.setWindowTitle(text('期望效果 · 实际工艺参数','Expected effects · Actual process parameters'))
            targets=(audit or {}).get('targets',{});notes=[]
            if 'silver_unreachable' in targets:notes.append(text('材料不响应还原，无法形成期望析银。','This material cannot reduce silver; the requested deposit is unavailable.'))
            if 'damage_unreachable' in targets:notes.append(text('可用温差无法越过材料损伤阈值。','The available temperature range cannot reach the material damage threshold.'))
            if 'retention_unreachable' in targets:notes.append(text('当前工艺无法通过减少漂白增加留银。','This process cannot increase retained silver by reducing bleach activity.'))
            if 'retention_note' in targets:notes.append(text('留银按末次显影后的参考银量标定；局部浸润和层选择性会改变实际影像比例。','Retention is calibrated to metal after final development; local contact and layer selectivity can alter image-weighted retention.'))
            if 'dye_unreachable' in targets:notes.append(text('当前材料／工艺不能产生期望染料损伤。','The material/process cannot produce the requested dye loss.'))
            if 'uneven_reachable_maximum' in targets:notes.append(text('已按抑制剂最大可达响应缩放。','Scaled to the maximum reachable inhibition response.'))
            if 'uneven_note' in targets:notes.append(text('已有携带液或清洗可能改变标定响应。','Existing carryover or washing may change the calibrated response.'))
            if notes:dialog.status.setText(' '.join(notes))
            def apply():
                self._principle_chemistry=copy.deepcopy(dialog.config.chemistry)
                self.expert_mode.set(True);self.expert_operation.setCurrentIndex(self.expert_operation.findData('principle'))
            self._present_workspace_dialog(dialog,key='effect-process',on_accept=apply)
        except (ValueError,OSError) as exc:self.status.set(str(exc))

    def _sync_effect_mapping_ui(self):
        if not hasattr(self,'effect_upgrade_button'):return
        from film_foundry.contracts.effect_intent import MODEL_V3
        self.effect_upgrade_button.qt.setVisible(self._legacy_effect_controls or self._effect_intent_model!=MODEL_V3)
        self.effect_upgrade_button.configure(text=text('将旧版事故转换为工艺映射','Convert legacy incidents to process mapping') if self._legacy_effect_controls else text('升级留银与染料工艺映射','Upgrade retention and dye process mapping'))
        self.effect_master_control.qt.setEnabled(not self._legacy_effect_controls)
        self.effect_inspector_button.qt.setEnabled(not self._legacy_effect_controls)
        self.effect_upgrade_button.set_tooltip(text('当前保持旧版事故算法。转换保留滑杆值，但改为材料量与真实操作映射，外观会改变；原配置文件不改写。','Legacy rendering is preserved. Conversion keeps slider values but changes their meaning to material quantities and operations; appearance will change. The original file is untouched.'))
        self.effect_master_control.set_tooltip(text('当前控制六项期望效果；手工条件产生的关联后果仍保留。','Controls six desired effects; consequences of manual conditions remain.') if self._effect_intent_model==MODEL_V3 else text('旧版意图保持原控制范围；新增项需点击升级才纳入总开关。','Legacy intent keeps its control scope; upgrade to include new controls.'))

    def _upgrade_effect_controls(self):
        self._effect_intent_model='process_effect_intent_v3'
        self._legacy_effect_controls=False;self.effect_intent_enabled.set(True)
        self._sync_effect_mapping_ui();self._preview_edited()

    def _load_effect_controls(self,recipe):
        from film_foundry.contracts.effect_intent import EFFECTS_V3,MODEL_V3,validate_effect_intent
        intent=validate_effect_intent(recipe.effect_intent)
        self._effect_intent_model=intent['model'] if intent else MODEL_V3
        self._legacy_effect_controls=intent is None and any(getattr(recipe,key)!=0 for key in EFFECTS_V3)
        self.effect_intent_enabled.set(intent['enabled'] if intent else True)
        if intent:
            for key,value in intent['amounts'].items():getattr(self,key).set(value)
        self._sync_effect_mapping_ui()

    def _sync_develop_preset_controls(self):
        # A bath change must not replace the capture conditions or stock texture.
        names=('force_bw','exposure_ev','negative_contrast','halation','halation_sensitivity','grain','grain_size','frame_size','light_leak','light_leak_template','light_leak_template_display','exposure_occlusion_dust','exposure_occlusion_hair','exposure_occlusion_insect','exposure_occlusion_debris')
        saved={name:getattr(self,name).get() for name in names}
        super()._sync_develop_preset_controls()
        for name,value in saved.items():getattr(self,name).set(value)
        path=legacy.develop_preset_path(self.develop_preset.get())
        if path.exists():
            self._load_effect_controls(legacy.DarkroomConfig.from_json(path).chemistry)
            # New explicitly scoped process presets own all of their declared
            # switches and formation controls. Historical bath presets retain
            # the older material/capture-preserving behaviour above.
            from film_foundry.app.preset_exchange import read_preset, is_scoped_process
            if hasattr(self,'color_mixer') and is_scoped_process(path):
                self._apply_shared_presets([read_preset(path,'develop')])

    def _update_scan_parameter_visibility(self, expert=None):
        if self.pipeline_mode.get() == 'scan':
            # Imported scans have no relationship to the last development preset.
            negative = self.scan_invert.get()
            if hasattr(self, 'scan_surface') and self.scan_surface.body.currentData():
                negative = self.scan_surface.negative_selected()
            elif hasattr(self, '_film_task_context_key') and self._film_task_context_key:
                polarity = (self._film_task_context.get('metadata') or {}).get('image_polarity')
                if polarity:
                    negative = polarity == 'negative'
        else:
            negative = self._expected_scan_polarity() == "negative"
        self.scan_recommendation.set(tr("scan.recommendation.negative" if negative else "scan.recommendation.positive"))
        key="scan.pipeline.manual."+("remove_" if self.scan_remove_base.get() else "preserve_")+("invert" if self.scan_invert.get() else "direct")
        self.scan_pipeline_description.set(tr(key))

    def _update_mode_visibility(self):
        if not hasattr(self,"pages"):return
        mode=self.pipeline_mode.get();capture=mode in ("full","develop","expose");develop=mode in ("full","develop","develop_latent");scan=mode in ("full","scan")
        choices=('full','develop','expose','scan') if self._is_photo_workflow() else (mode,)
        self.mode_choice.configure(values=tuple(self.workflow_labels[key] for key in choices))
        self.mode_display.set(self.workflow_labels[mode])
        self.sections['output.scan'].qt.setVisible(scan)
        self.sections['output.exports'].qt.setEnabled(mode!='expose')
        self.output_format_group.qt.setEnabled(mode!='expose')
        self.output_format_group.qt.setTitle(text('成片格式','Image format') if scan else text('材料预览图格式','Material preview format'))
        if hasattr(self,'film_border_group'):
            self.film_border_group.qt.setEnabled(capture)
            self.film_border_menu_action.setEnabled(capture)
        for group in [self.film_source_group,self.film_condition_group,self.capture_exposure_group,self.exposure_optics_group,self.film_gate_group,self.film_effect_group,self.resource_source_group,self.exposure_spectrum_group,*getattr(self,"material_profile_groups",[])]:group.qt.setEnabled(capture)
        for group in [self.develop_source_group,self.develop_effect_group,self.develop_detail_group,self.develop_identity_group,*self.develop_additional_groups]:group.qt.setEnabled(develop)
        self.pages[self.page_index["scan"]].qt.setEnabled(scan)
        self._refresh_source_summary()
        self._refresh_scanner_catalog();self._update_scan_parameter_visibility();self._update_expert_visibility()
        self._sync_task_navigation()
        self.preview_model.setVisible(mode != "scan" and self._active_roll is None)
        self._sync_coating_execution()
        if not self._processing:self._set_process_button_mode("process")
        descriptions={
            "output":text("来源信息与输出内容；执行时选择保存位置","Source information and output content; choose the destination when running"),
            "film":text("材料、画幅与曝光条件" if capture else "沿用来源中已保存的材料与曝光条件", "Stock, format and exposure" if capture else "Stock and exposure are inherited from the saved source"),
            "develop":text("选择程序，调整药浴与材料反应" if develop else "本次只曝光，稍后可冲洗潜影" if mode=="expose" else "介质已经冲洗，本次只读取与观察", "Choose a process and adjust the bath" if develop else "Expose now, develop the latent later" if mode=="expose" else "The medium is already developed; this task only observes it"),
            "scan":text("只读观察介质，调整成片" if scan else "本次保存材料；可在扫描任务中继续成片", "Observe the medium and adjust the image" if scan else "This task saves material; choose Scan to make an image later"),
            "compute":text("正式处理的尺寸、质量与资源设置","Dimensions, quality and resources for formal processing"),
            "resources":text("编辑材料、药水与扫描配置","Edit material, chemistry and scanner definitions"),
        }
        for key,title in self.page_notes.items():
            title.set_tooltip(descriptions[key])
            self.navigation.item(self.page_index[key]).setToolTip(descriptions[key])
        self.mode_choice.set_tooltip(tr("status."+mode))
        self._sync_group_impacts()
        if not self._processing:self.status.set("")

    def _work_source_path(self):
        if self.pipeline_mode.get() in ('scan', 'develop_latent'):
            return self.negative_path.get()
        return self.input_path.get()

    def _work_photo_selection(self):
        source = self._work_source_path()
        if self._is_photo_workflow() and source and source in self._selected_photos:
            return self._selected_photos
        return []

    def _is_photo_workflow(self):
        if self._active_roll is not None:return False
        if self.pipeline_mode.get() in ('full','develop','expose'):return True
        from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
        path = Path(self.negative_path.get())
        return self.pipeline_mode.get()=='scan' and path.suffix.lower() in SUPPORTED_EXTENSIONS and not legacy.is_scanner_raw_tiff(path)

    def _sync_task_navigation(self):
        """Only show stages editable in this task; saved facts have a read-only entry."""
        if not hasattr(self,'page_index') or not hasattr(self,'studio_tabs'):return
        mode=self.pipeline_mode.get();frozen=mode in ('scan','develop_latent') and not self._is_photo_workflow()
        hidden={'film','develop'} if mode=='scan' else {'film','scan'} if frozen else set()
        for key,index in self.page_index.items():
            self.navigation.item(index).setHidden(key in hidden)
            self.studio_navigation.model().item(index).setEnabled(key not in hidden)
            if index in self.studio_moved:
                self.studio_tabs.setTabVisible(self.studio_tabs.indexOf(self.studio_moved[index]),key not in hidden)
        scan=mode=='scan'
        if hasattr(self, 'scan_geometry'):
            from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
            file_is_capture = scan and Path(self.negative_path.get()).suffix.lower() in SUPPORTED_EXTENSIONS
            if not scan or file_is_capture:
                self.scan_surface.sync({}, self.scan_geometry)
            self.scan_geometry.setVisible(not file_is_capture)
            if 'scan.sensor' in self.sections:
                self.sections['scan.sensor'].qt.setVisible(self._scan_advanced and not file_is_capture)
            self.captured_geometry_label.setVisible(file_is_capture)
            raw_path = self.negative_path.get() if file_is_capture else None
            if raw_path != self._scan_raw_path:
                from film_foundry.app.film_task import raw_scan_source
                self._scan_raw_path = raw_path
                try:
                    self.scan_raw.set_source(raw_scan_source(raw_path) if raw_path else None)
                except (ValueError, OSError):
                    self.scan_raw.set_source(None)
            self._sync_scan_lighting()
            if file_is_capture:
                self.captured_geometry_label.setText(self.scan_raw.description() if self.scan_raw.source else
                                                     text("沿用文件采集", "As captured"))
        self.navigator_panel.setVisible(self._workspace_layout=='studio' and not scan)
        self.task_navigation.setVisible(self._active_roll is not None)  # Rolls have no single-frame stage bar.
        if hasattr(self,'formation_badge'):self.formation_badge.setVisible(not scan)
        if hasattr(self,'scan_link_row'):
            self.scan_link_row.qt.setVisible(not scan);self.scan_link_reset.setVisible(not scan)
        if 'output.exports' in self.sections:
            exports=self.sections['output.exports'];grid=exports._ensure_grid_layout()
            for index in range(grid.count()):
                row,_,_,_=grid.getItemPosition(index);widget=grid.itemAt(index).widget()
                if widget is not None and row>0:widget.setVisible(not scan)
            exports.title=text('扫描记录','Scan record') if scan else text('附属文件与诊断输出','Additional files & diagnostics')
            exports.header.setAccessibleName(exports.title);exports.set_summary('')
        self.studio_tabs.setTabVisible(self.studio_tabs.indexOf(self.selection_list),bool(self._work_photo_selection()))
        self.studio_tabs.setVisible(self._workspace_layout=='studio' and not scan)
        self.navigation.hide();self.studio_navigation.hide();self.studio_tabs.tabBar().hide()
        self.navigator_panel.setMinimumWidth(172 if scan or self._workspace_layout=='compact' else 280)
        self.navigator_panel.setMaximumWidth(16777215)
        self.workflow_label.qt.setVisible(not frozen);self.mode_choice.qt.setVisible(not frozen);self.task_heading.qt.setVisible(frozen)
        self.legacy_task_row.setVisible(self._active_roll is not None)
        self.task_heading.configure(text=text('底片 · 扫描','Film medium · Scan') if mode=='scan' else text('潜影 · 冲洗','Latent exposure · Develop'))
        if self.navigation.currentRow()>=0 and self.navigation.currentItem().isHidden():
            self.navigation.setCurrentRow(self.page_index['scan' if scan else 'develop'])
        if hasattr(self,'edit_tools'):self.edit_tools.sync_task()
        self._sync_workspace_panes()

    def _open_context_guide(self):
        from film_foundry.ui.context_guide import open_desktop_guide
        return open_desktop_guide(self)

    def _current_film_context(self,*,refresh=False):
        path=Path(self.negative_path.get())
        if self._active_roll is not None and self.pipeline_mode.get() != 'scan':return None
        if self.pipeline_mode.get() not in ('scan','develop_latent') or path.suffix.lower()!='.npz' or not path.is_file():return None
        sidecar=path.with_suffix(path.suffix+'.json')
        key=(str(path.resolve()),path.stat().st_mtime_ns,sidecar.stat().st_mtime_ns if sidecar.is_file() else None)
        if refresh or key!=self._film_task_context_key:
            from film_foundry.app.film_task import film_task_context
            from film_foundry.app.desktop_catalog import DesktopCatalog
            catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
            self._film_task_context=film_task_context(path,catalog);self._film_task_context_key=key
        return self._film_task_context

    def _sync_pipeline_bar(self):
        if not hasattr(self,'pipeline_bar') or not hasattr(self,'page_index'):return
        self.pipeline_bar.setVisible(self._active_roll is None)
        selected=next((key for key,index in self.page_index.items() if index==self.navigation.currentRow()),None)
        mode=self.pipeline_mode.get();photo=self._is_photo_workflow()
        summaries={key:text('基于 ','Based on ')+str(getattr(self,bank+'_preset_display').get())
                   for key,bank in (('film','film'),('develop','develop'),('scan','scanner'))}
        if self.expert_mode.get() and self._expert_operating_mode=='principle':summaries['develop']=text('当前药浴与操作条件','Current baths and operations')
        if mode in ('full', 'develop', 'expose') and hasattr(self, 'scan_geometry'):
            self.scan_surface.rig.stock = getattr(self, "_stock_pattern", None)
            opaque = getattr(self, '_stock_reflective', False)
            self.scan_geometry.lock_reflection(opaque)
        if not photo and mode in ('scan','develop_latent'):
            try:context=self._current_film_context()
            except (ValueError,OSError,KeyError,zipfile.BadZipFile):context=None
            if mode == 'scan' and hasattr(self, 'scan_geometry'):
                metadata = (context or {}).get('metadata') or {}
                self.scan_surface.sync(metadata, self.scan_geometry)
                if metadata.get('bodies'):
                    self.task_heading.configure(text=text('材料成品 · 扫描','Material product · Scan'))
                    if not self.scanner_preset.get():
                        route = text('反射', 'Reflection') if self.scan_geometry.currentData() == 'reflection' else text('透射','Transmission')
                        summaries['scan'] = self.scan_surface.body.currentText() + ' · ' + route
            stored=(context or {}).get('config') or {}
            stock=stored.get('film');chemistry=stored.get('chemistry')
            summaries['film']=str(stock.get('name') or text('来源材料记录','Source material record')) if isinstance(stock,dict) else text('来源材料记录','Source material record')
            if mode=='scan':summaries['develop']=str(chemistry.get('developer_name') or text('来源冲洗记录','Source development record')) if isinstance(chemistry,dict) else text('来源冲洗记录','Source development record')
        summaries['output']=text('潜影存档','Latent archive') if mode=='expose' else text('底片介质','Film medium') if mode in ('develop','develop_latent') else text('扫描成片','Scanned image')
        if hasattr(self, 'scan_gain_controls'):
            self._sync_scan_lighting()
        self.pipeline_bar.sync(mode,photo_source=photo,selected=selected,summaries=summaries,busy=self._processing)

    def _sync_group_impacts(self):
        from film_foundry.ui.recalculation_hint import recalculation_hint
        hints = {stage:recalculation_hint(stage,self.pipeline_mode.get(),self._is_photo_workflow())
                 for stage in ('film','develop','scan','output')}
        for stage,(label,detail) in hints.items():
            heading = self.page_notes[stage].qt
            title = self.navigation.item(self.page_index[stage]).text()
            heading.setText(title+" · "+label)
            heading.setToolTip(detail)
        for group,stage,title in self._impact_groups:
            label,detail=hints[stage]
            if label not in (text('已冻结','Frozen'),text('跳过','Skipped')):
                label = ""
            if hasattr(group,'impact_badge'):
                group.impact_badge.setText(hints[stage][0]);group.impact_badge.setToolTip(detail);group.impact_badge.setVisible(bool(label))
                group.header.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
            else:
                # Output titles change with the task, so retain their actual current title.
                old=getattr(group,'_impact_label','')
                actual=group.qt.title()
                if old and actual.endswith(' · '+old):actual=actual[:-len(' · '+old)]
                group.qt.setTitle(actual+' · '+label if label else actual);group._impact_label=label
                tip=group.qt.toolTip();old_hint=getattr(group,'_impact_hint','')
                if old_hint and tip==old_hint:tip=''
                elif old_hint and tip.endswith('\n\n'+old_hint):tip=tip[:-len('\n\n'+old_hint)]
                group.qt.setToolTip((tip+'\n\n' if tip else '')+detail);group._impact_hint=detail

    def _open_pipeline_stage(self,key):
        self._sync_pipeline_bar()
        state=self.pipeline_bar.states[key]
        if state not in ('frozen','skip'):
            self.navigation.setCurrentRow(self.page_index[key]);return
        from film_foundry.ui.causal_pipeline import PipelineStageDialog
        from film_foundry.ui.inline_editor import present_inline_editor
        try:context=self._current_film_context(refresh=True) if state=='frozen' else None
        except (ValueError,OSError,KeyError,zipfile.BadZipFile):context=None
        dialog=PipelineStageDialog(self.pipeline_bar.buttons[key].text().replace('\n',' · '),
            self.pipeline_bar.explanation(key),can_record=context is not None,
            can_branch=bool(context and context['latents']) and not self._processing,
            frozen=state=='frozen',latent=self.pipeline_mode.get()=='develop_latent',parent=self.film_workspace)
        def accepted():
            if dialog.action=='record':self._show_formation_record()
            elif dialog.action=='branch':self._redevelop_from_latent()
        present_inline_editor(self.film_workspace,dialog,accepted)

    def _show_formation_record(self):
        try:
            context=self._current_film_context(refresh=True)
            if context is None:return
            from film_foundry.ui.film_task_context import FilmSourceDialog
            from film_foundry.ui.inline_editor import present_inline_editor
            present_inline_editor(self.film_workspace,FilmSourceDialog(context,self.film_workspace))
        except (ValueError,OSError,KeyError,zipfile.BadZipFile) as exc:self.status.set(str(exc))

    def _show_related_results(self):
        try:
            from film_foundry.app.desktop_catalog import DesktopCatalog
            context=self._current_film_context(refresh=True)
            catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
            from film_foundry.app.film_task import related_film_stack
            source=context['path'] if context else self.negative_path.get() if self.pipeline_mode.get()=='scan' else self.input_path.get()
            stack=related_film_stack(source,catalog)
            if stack:
                from film_foundry.app.catalog_assets import path_key
                focus=source
                if context is None or context['kind']=='latent':
                    focus=next((run['medium'] for run in reversed(stack['runs'])
                                if path_key(run.get('source',''))==path_key(focus) and Path(run['medium']).is_file()),focus)
                self._open_result_stack(dict(stack,focus_asset='asset:'+path_key(focus)))
        except (ValueError,OSError,KeyError,zipfile.BadZipFile) as exc:self.status.set(str(exc))

    def _redevelop_from_latent(self):
        if self._processing or self._active_roll is not None:return
        try:
            from film_foundry.app.film_task import available_latent,redevelopment_config
            context=self._current_film_context(refresh=True)
            paths=context['latents'] if context else []
            if not paths:
                self.status.set(text('没有可用的原潜影；可从图库选择原图重新曝光。','No available original latent; choose the original image in the library to expose again.'));return
            path=paths[0]
            if len(paths)>1:
                path,accepted=QtWidgets.QInputDialog.getItem(self.film_workspace,text('选择原潜影','Choose original latent'),text('已记录来源','Recorded sources'),paths,0,False)
                if not accepted:return
            config=redevelopment_config(context,self._config())
            def open_branch():
                if not available_latent(path):
                    self.status.set(text('原潜影已不可用，未创建新工作。','The original latent is no longer available; no new work was created.'));return
                # Keep the original formation discoverable even when opened as
                # a standalone archive, without ever rewriting that archive.
                self._record_result(context['record'])
                self._open_result_artifact(path,'film',stage='latent',config=config,_approved=True)
                self.status.set(text('已从原潜影建立冲洗工作；原底片保留，执行后另存结果。','Development work starts from the original latent. The old medium is retained; execution saves a new result.'))
            self.work_sessions.protect(open_branch,pages=[self.film_workspace])
        except (ValueError,OSError,KeyError,zipfile.BadZipFile) as exc:self.status.set(str(exc))

    def _refresh_source_summary(self):
        self._sync_pipeline_bar()
        for name in ('source_record_button','redevelop_button','related_results_button','staged_develop_button'):
            if hasattr(self,name):getattr(self,name).qt.hide()
        if self._active_roll:
            self.dng_note.hide()
            roll=self._active_roll.data['roll']
            index = getattr(self, '_roll_preview_index', None)
            label = text('整卷 · ', 'Roll · ') + f"{roll.get('label') or roll['roll_id']} · {roll['capacity']}"
            if index is not None:
                label += text(f" · 参考第 {index} 格", f" · Reference frame {index}")
            self.source_summary.configure(text=label)
            return
        mode=self.pipeline_mode.get()
        frozen=mode in ("scan","develop_latent")
        source=self.negative_path.get() if frozen else self.input_path.get()
        name=Path(source).name if source else text("未选择", "Not selected")
        self.source_summary.configure(text=text("来源 · ", "Source · ")+name)
        count = len(self._work_photo_selection())
        if count > 1:
            self.source_summary.configure(text=text(f'已选 {count} 张 · ',f'{count} selected · ')+name)
        self.source_summary.qt.setToolTip(str(source))
        if mode=='scan' and self._scan_version_path:
            self.source_summary.configure(text=text('介质 · ','Medium · ')+name+text(' / 扫描版本 · ',' / Scan version · ')+Path(self._scan_version_path).name)
            self.source_summary.qt.setToolTip(str(source)+'\n'+text('扫描参数来源：','Scan settings from: ')+self._scan_version_path)
        if hasattr(self,'source_record_button'):
            try:context=self._current_film_context()
            except (ValueError,OSError,KeyError,zipfile.BadZipFile) as exc:
                context=None;self.source_summary.qt.setToolTip(str(source)+'\n'+str(exc))
            if context:
                self.related_results_button.qt.setVisible(context['stack_id'] is not None)
                self.redevelop_button.qt.setEnabled(bool(context['latents']) and not self._processing)
                self.staged_develop_button.qt.setVisible(context['kind']=='latent')
                self.staged_develop_button.qt.setEnabled(not self._processing)
                self.redevelop_button.set_tooltip(text('使用已记录的原潜影重新冲洗，另存结果；原底片及扫描不变。','Develop the recorded original latent again, saving a new medium; existing film and scans remain unchanged.') if context['latents'] else text('没有可用的原潜影。不会从底片或成片反推曝光；可回图库从原图重新开始。','No original latent is available. Exposure is not reconstructed from a medium or scan; start from the original image in the library.'))
            elif self._is_photo_workflow() and hasattr(self,'library_view'):
                from film_foundry.app.desktop_catalog import DesktopCatalog
                from film_foundry.app.film_task import related_film_stack
                catalog=self.library_view.catalog if self.library_view else DesktopCatalog()
                self.related_results_button.qt.setVisible(related_film_stack(source,catalog) is not None)

    def _show_source_information(self):
        dialog=QtWidgets.QDialog(self.film_workspace);dialog.setWindowTitle(text('来源信息','Source information'))
        layout=QtWidgets.QVBoxLayout(dialog)
        paths=self._work_photo_selection() or [self._work_source_path()]
        view=QtWidgets.QPlainTextEdit('\n'.join(paths));view.setReadOnly(True);layout.addWidget(view)
        button=QtWidgets.QPushButton(text('返回','Back'));button.clicked.connect(dialog.reject);layout.addWidget(button)
        from film_foundry.ui.inline_editor import present_inline_editor
        present_inline_editor(self.film_workspace,dialog)

    def _edit_storage_lots(self):
        from dataclasses import asdict
        from film_foundry.app.storage_targets import film_targets, resolve_film
        from film_foundry.ui.storage_lots_dialog import edit_lots
        config = self._config(apply_storage=False)
        data = asdict(config)
        book = edit_lots(self.root.qt, data, film_targets(data), getattr(self,'_storage_book',None),
                         lambda book: resolve_film(config, book))
        if book is not None:
            self._storage_book = book
            self._preview_edited()

    def _config(self, *, apply_storage=True):
        config=super()._config()
        if hasattr(self, "form_geometry"):
            config.chemistry.form_emulsion_geometry = self.form_geometry.isChecked()
            config.chemistry.emulsion_dry_s = self.dry_seconds.value()
        if hasattr(self,"scan_geometry"):
            config.scanner.capture_geometry = "auto" if self.scan_geometry.isHidden() else self.scan_geometry.currentData()
            self.scan_surface.write(config.scanner)
            self.scan_optics.write(config.scanner)
            config.scanner.reflection_light_ev = float(self.reflection_light_ev.get())
            config.scanner.reflection_light_temperature_k = float(self.reflection_light_temperature_k.get())
            config.scanner.sensor_gain_ev = float(self.sensor_gain_ev.get())
            config.scanner.scan_fixed_range = self.scan_levels.read()
            if self.scan_raw.source:
                legacy.configure_scan_interpretation(config, self.scan_raw.currentData())
            if hasattr(self, "scan_sensor"):
                self.scan_sensor.write(config.scanner)
            if getattr(self, "_clear_scan_base_rgb", False):
                config.scanner.base_reference_rgb = None
            if getattr(self, "_clear_scan_base_pick", False):
                config.scanner.base_reference_rgb = None
                config.scanner.base_sample_rect = None
        for name in self._optical_stock_fields:
            setattr(config.film, name, float(getattr(self, name).get()))
        if hasattr(self, '_insect_shape'):
            config.chemistry.exposure_occlusion_insect_shape = copy.deepcopy(self._insect_shape)
            config.chemistry.exposure_occlusion_insect_size = self._insect_size
        for key, value in self._coating_choices.items():
            setattr(config.processing, key, value)
        for key,editor in getattr(self,"curve_editors",{}).items():setattr(config.scanner,key,editor.read())
        if hasattr(self,"color_mixer"):config.scanner.color_mixer=self.color_mixer.read()
        config.process_control_mode=self._expert_operating_mode if self.expert_mode.get() else 'normal'
        if config.process_control_mode!='principle' and not self._legacy_effect_controls:
            from film_foundry.contracts.effect_intent import effects_for_model
            keys=effects_for_model(self._effect_intent_model)
            config.chemistry.effect_intent={'model':self._effect_intent_model,'enabled':bool(self.effect_intent_enabled.get()),
                'amounts':{key:float(getattr(config.chemistry,key)) for key in keys}}
        elif config.process_control_mode!='principle':config.chemistry.effect_intent=None
        if config.process_control_mode=='principle':
            if self._principle_chemistry is not None:
                capture=config.chemistry;config.chemistry=copy.deepcopy(self._principle_chemistry)
                for name in capture.__dataclass_fields__:
                    if name.startswith(('light_leak_','exposure_occlusion_')) or name=='incident_identity_seed':
                        setattr(config.chemistry,name,copy.deepcopy(getattr(capture,name)))
            from film_foundry.app.darkroom_process import condition_driven_config
            config=condition_driven_config(config)
        if apply_storage and getattr(self, '_storage_book', None):
            from film_foundry.app.storage_targets import resolve_film
            return resolve_film(config, self._storage_book)
        return config

    def _scan_product(self, path, body_id=None):
        from film_foundry.app.material_scan import product_scan_config
        config = product_scan_config(path, body_id=body_id, current=self._config())
        self._open_result_artifact(path, 'film', config=config)

    def _open_material_scan(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self.root.qt, text('扫描材料成品','Scan a material product'), '', 'Material (*.ffmaterial.npz *.npz)')
        if not path:
            return
        try:
            self._scan_product(path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            QtWidgets.QMessageBox.warning(self.root.qt, text('无法扫描','Cannot scan'), str(exc))

    def _open_medium_viewer(self):
        from film_foundry.ui.roll_strips import RollLightTableDialog
        path,_=QtWidgets.QFileDialog.getOpenFileName(self.root.qt,text('打开已冲洗介质','Open developed medium'),self.input_path.get(),'Film medium (*.npz)')
        if not path:return
        key='light-table:'+str(Path(path).resolve());window=self.workspace_host.find_page(key)
        if window is not None:self.workspace_host.setCurrentWidget(window);return
        window=RollLightTableDialog(parent=self.root.qt,medium_path=path)
        self._present_workspace_dialog(window,text('观片 · ','View · ')+Path(path).name,key=key)

    def _apply_loaded_config(self,config):
        from film_foundry.app.camera_profile import preserve_legacy_camera_identity
        config=preserve_legacy_camera_identity(config)
        ready=self._auto_preview_ready;self._auto_preview_ready=False
        try:
            for key in self._coating_choices:
                self._coating_choices[key] = getattr(config.processing, key)
            super()._apply_loaded_config(config)
            self.form_geometry.setChecked(config.chemistry.form_emulsion_geometry)
            self.dry_seconds.setValue(config.chemistry.emulsion_dry_s)
            self._clear_scan_base_pick = False
            self.scan_geometry.load(config.scanner.capture_geometry)
            self.scan_sensor.load(config.scanner)
            self.scan_optics.load(config.scanner)
            self.scan_levels.load(config.scanner.scan_fixed_range)
            if self.scan_raw.source:
                self.scan_raw.load(config.scanner.interpretation_mode)
            self.scan_surface.load(config.scanner)
            self._show_saved_scan_reference()
            self._show_stock_optics(config.film)
            self._load_scan_lighting(config.scanner)
            self._clear_scan_base_rgb = False
            self._show_insect_shape(config.chemistry.exposure_occlusion_insect_shape, config.chemistry.exposure_occlusion_insect_size)
            self._show_exposure_setting(config.exposure)
            self._load_effect_controls(config.chemistry)
            if config.process_control_mode=='principle':self._principle_chemistry=copy.deepcopy(config.chemistry)
            self._expert_operating_mode=config.process_control_mode if config.process_control_mode!='normal' else 'expected'
            self.expert_mode.set(config.process_control_mode!='normal')
            if hasattr(self,'expert_operation'):
                self.expert_operation.blockSignals(True);self.expert_operation.setCurrentIndex(self.expert_operation.findData(self._expert_operating_mode));self.expert_operation.blockSignals(False)
            self.color_mixer.load(config.scanner.color_mixer)
            for key,editor in self.curve_editors.items():editor.load(getattr(config.scanner,key))
            self._update_curve_summary()
            self._update_mode_visibility()
            self.result_view.set_rotation(config.output.rotation_quarters)
            self.link_scanner.set(False);self.auto_develop.set(False)
            self.control_resets.capture()
        finally:self._auto_preview_ready=ready
        self._preview_edited()

    def _set_profile(self,key,profile):
        super()._set_profile(key,profile)
        if key == "spectral_exposure_profile":
            self._profile_labels[key].set(self._exposure_spectrum_text(profile))
        self._preview_edited()

    def _sync_scanner_preset_controls(self):
        if not self.scanner_preset.get():
            self._refresh_scanner_catalog()
            return
        super()._sync_scanner_preset_controls()
        path=legacy.scanner_preset_path(self.scanner_preset.get())
        if path.exists():
            from film_foundry.core.atomic_io import strict_json_load
            definition = strict_json_load(path)
            scanner = legacy.DarkroomConfig.from_dict(definition).scanner
            if any(key in definition.get('scanner', {}) for key in self.scan_sensor.fields):
                self.scan_sensor.load(scanner)
            if {'film_optics', 'emulsion_relief', *self.scan_optics.fields, *self.scan_optics.relief.fields}.intersection(
                    definition.get('scanner', {})):
                self.scan_optics.load(scanner)
            self._clear_scan_base_pick = False
            if 'capture_geometry' in definition.get('scanner', {}) or scanner.base_reference_rgb is not None:
                self.scan_geometry.load(scanner.capture_geometry)
            self._load_scan_lighting(scanner)
            self.scan_levels.load(scanner.scan_fixed_range)
            self._clear_scan_base_rgb = False
            if any(k in definition.get('scanner', {}) for k in ('reflection_lighting','reflection_lights','reflection_light_angle','reflection_view_angle')):
                self.scan_surface.load(scanner)
            self.color_mixer.load(scanner.color_mixer)
            for key,editor in self.curve_editors.items():editor.load(getattr(scanner,key))
            self._update_curve_summary()
        self._show_saved_scan_reference()

    def _refresh_scanner_catalog(self):
        super()._refresh_scanner_catalog()
        self._show_saved_scan_reference()

    def _show_saved_scan_reference(self):
        if (self.pipeline_mode.get() == 'scan' and not self.scanner_preset.get() and not self._scan_version_path
                and self._recipe_base is not None and self._recipe_base.scanner.material_role):
            self.scanner_preset_combo.qt.setPlaceholderText(text('当前材料观察设置', 'Current material settings'))
            self.scanner_preset_display.set('')
            self.scanner_preset_source.set(text('已形成的片体', 'Finished body'))
            return
        if self.pipeline_mode.get()=='scan' and self._scan_version_path and not self.scanner_preset.get():
            self.scanner_preset_combo.qt.setPlaceholderText(text('已保存的扫描设置','Saved scan settings'))
            self.scanner_preset_display.set('')
            self.scanner_preset_source.set(text('扫描版本记录','Scan version record'))
            self.scanner_preset_combo.qt.setToolTip(self._scan_version_path)

    def _edit_workspace_coatings(self):
        from film_foundry.ui.coating_editor import CoatingEditor
        from film_foundry.ui.inline_editor import present_inline_editor
        photo = self._material_preview_source()
        config = self._fast_preview_config(follow_job=True, source_path=photo)
        if self.pipeline_mode.get() not in ('full','expose','develop') or not config.film.supports_ordered_coatings:
            return
        offset = legacy.offset_for(photo, self._path_seed_offsets) if photo else None
        editor = CoatingEditor(config.film, self.root.qt, preview_config=config, photo=photo, photo_seed_offset=offset)
        def apply():
            self._recipe_base.film.coating_stack = editor.result_stack
            from film_foundry.core.media import stock_reflection_only
            self._stock_reflective = stock_reflection_only(self._recipe_base.film)
            self._sync_pipeline_bar()
            self._refresh_formation_status()
            self._preview_edited()
        present_inline_editor(self.root.qt, editor, apply)

    def _apply_editor_bank(self,bank,edited):
        mode=self.pipeline_mode.get()
        if bank == "film" and mode in ("scan","develop_latent") or bank == "develop" and mode in ("scan","expose"):
            self.status.set(text("此任务的来源已冻结；请保存配置供新任务使用。", "This task's source is frozen; save the configuration for a new task."));return
        super()._apply_editor_bank(bank,edited)
        self._refresh_formation_status()

    def _change_language(self,event=None):
        from film_foundry.ui.inline_editor import InlineEditorHost
        if any(host.frames for host in self.root.qt.findChildren(InlineEditorHost)):
            self.language.set(language_label(current_language()))
            self.status.set(text('请先应用或返回当前编辑页，再切换语言','Apply or leave the current editor before changing language'))
            return
        self.edit_tools.record();edit_history=self.edit_tools.history
        pairing=(self.link_scanner.get(),self.auto_develop.get())
        reset_baselines={key:copy.deepcopy(value) for key,value in self.control_resets.baselines.items()}
        comparison=(self.result_view.original,self.result_view.result,self.result_view.mode,self.result_view.divider,self.result_view.rotation_quarters)
        ready=self._auto_preview_ready;self._auto_preview_ready=False
        # Save active and disabled point drafts before rebuilding native controls.
        mixer_draft=self.color_mixer.read()
        drafts={key:(copy.deepcopy(editor.points),editor.enabled.isChecked(),editor.channel.currentIndex()) for key,editor in self.curve_editors.items()}
        images=(self.input_view.source,self.result_view.source,self.inspector_view.source,self.preview_caption.text())
        size=self.root.qt.size();split_sizes=self.workspace_splitter.sizes()
        scroll_positions=[self.studio_moved.get(index,self.stack.widget(index)).verticalScrollBar().value() for index in range(self.stack.count())]
        page=self.navigation.currentRow();self.material_profile_groups=[]
        active=self.workspace_host.currentWidget()
        was_film=active is self.film_workspace
        library,roll,editors=self.library_view,self.roll_view,self.editor_host
        editor_tabs=getattr(self,'editor_tabs',None)
        preserved=self.workspace_host.detach_pages(self.root.qt,exclude=(self.film_workspace,))
        embedded=list(self._embedded_editor_keys)
        active_editor=next((bank for bank in embedded if self.editor_host is not None and
                            self._editor_windows[bank].root.qt is self.editor_tabs.currentWidget()),None)
        for bank in embedded:
            editor=self._editor_windows.get(bank)
            if editor and editor.root.winfo_exists():
                editor.root.qt.setParent(self.root.qt,QtCore.Qt.WindowType.Window);editor.root.qt.hide()
        super()._change_language(event)
        self.edit_tools.history=edit_history;self.edit_tools.sync()
        self.library_view,self.roll_view,self.editor_host=library,roll,editors
        if editor_tabs is not None:self.editor_tabs=editor_tabs
        for widget,title,key,closable in preserved:
            title=text(*{'library':('图库','Library'),'roll':('整卷暗房','Roll darkroom'),'editors':('配置','Configuration')}[key]) if key in ('library','roll','editors') else title
            self.workspace_host.add_page(widget,title,key=key,closable=closable)
        if library is not None:self.workspace_host.tabBar().moveTab(self.workspace_host.indexOf(library),0)
        for bank in embedded:self.open_embedded_editor(bank)
        if active_editor:self.open_embedded_editor(active_editor)
        if was_film:self.show_workbench()
        elif active is not None:self.workspace_host.setCurrentWidget(active)
        for key,user_dir,builtin_dir in (("film",legacy.USER_FILM_PRESET_DIR,legacy.FILM_PRESET_DIR),("develop",legacy.USER_DEVELOP_PRESET_DIR,legacy.DEVELOP_PRESET_DIR),("scanner",legacy.USER_SCANNER_PRESET_DIR,legacy.SCANNER_PRESET_DIR)):
            getattr(self,key+"_preset_source").set(legacy.preset_source_text(getattr(self,key+"_preset").get(),user_dir,builtin_dir))
        self.color_mixer.load(mixer_draft)
        for key,(points,enabled,channel) in drafts.items():
            editor=self.curve_editors[key];editor._loading=True;editor.points=points;editor.enabled.setChecked(enabled);editor.channel.setCurrentIndex(channel);editor._loading=False;editor.refresh()
        self._update_curve_summary()
        self.navigation.setCurrentRow(page)
        self.root.qt.resize(size)
        rebuilt_stack=self.stack
        def restore_layout():
            if self.stack is not rebuilt_stack:return
            self.workspace_splitter.setSizes(split_sizes)
            for index,position in enumerate(scroll_positions):
                self.studio_moved.get(index,self.stack.widget(index)).verticalScrollBar().setValue(position)
        self.root.after(0,restore_layout)
        self.input_view.source,self.result_view.source=images[:2]
        self.input_view.fit();self.result_view.fit()
        self.result_view.original,self.result_view.result,self.result_view.mode,self.result_view.divider,self.result_view.rotation_quarters=comparison
        self.result_view._frames_changed()
        self.edit_tools.comparison.setCurrentIndex(self.edit_tools.comparison.findData(comparison[2]))
        if any(image is not None for image in images[:2]):self.preview_caption.setText(images[3])
        self.inspector_view.source=images[2];self.inspector_view.fit()
        self.preview_tabs.setTabVisible(2,images[2] is not None)
        self._save_display_preferences(language=current_language())
        self.link_scanner.set(pairing[0]);self.auto_develop.set(pairing[1])
        self.control_resets.baselines.update(reset_baselines)
        self._auto_preview_ready=ready
        self._sync_activity_ui()
        if self._processing:
            if self._cancel_flag is not None and self._cancel_flag.requested():
                self.status.set(tr("status.cancelling"))
            elif self._task_stage is not None:
                self._present_progress(self._task_serial,self._task_stage)

    def _change_theme(self,event=None):
        apply_theme(self.theme_keys[self.theme_display.get()])
        self._save_display_preferences(theme=current_theme())

    def _save_display_preferences(self,**values):
        try:
            save_preferences(**values)
        except OSError as exc:
            self.status.set(f"{tr('status.ui_preferences_failed')}: {exc}")

    def _show_preview(self,source_name,left,right,left_title,right_title):
        self._display_film_preview(source_name,left,right,left_title,right_title)

    def _show_stage_preview(self,source_name,left,result,inspector,left_title,result_title,inspector_title):
        self._display_film_preview(source_name,left,result,left_title,result_title,inspector,inspector_title)

    def _display_film_preview(self, source_name, left, right, left_title, right_title,
                              inspector=None, inspector_title=''):
        request = getattr(self, '_history_preview_request', None)
        mode = self.pipeline_mode.get()
        source_key = (mode, request['revision'] if request else source_name)
        same_source = source_key == getattr(self, '_displayed_preview_source', None)
        rotation = self._config().output.rotation_quarters
        self.input_view.show_array(left, preserve_view=same_source)
        self.result_view.set_pair(self.input_view.source, right, rotation=rotation,
                                  preserve_view=same_source and rotation == self.result_view.rotation_quarters)
        if inspector is not None:
            self.inspector_view.show_array(inspector, preserve_view=same_source)
            self.preview_tabs.setTabText(2, text("阶段检查", "Stages"))
            self.inspector_view.setToolTip(inspector_title)
            self.preview_tabs.setTabVisible(2, True)
        elif self.preview_tabs.isTabVisible(2):
            if self.preview_tabs.currentIndex() == 2:
                self.preview_tabs.setCurrentIndex(0)
            self.preview_tabs.setTabVisible(2, False)
            self.inspector_view.clear_image()
        if mode in ('develop', 'develop_latent'):
            right_title = text('冲洗预览', 'Development preview')
        self.preview_tabs.setTabText(0, literal_caption(right_title))
        self.preview_tabs.setTabText(1, literal_caption(left_title))
        self.preview_tabs.setTabToolTip(1, left_title)
        self.preview_tabs.setTabToolTip(0, right_title + '\n' + text('按当前配方试算；执行并保存后才产生底片或成片。','A trial of the current recipe; executing and saving creates the medium or image.'))
        self.preview_caption.setText(source_name)
        if not same_source:
            self.preview_tabs.setCurrentIndex(0)
        self._displayed_preview_source = source_key
        if self.status.get()==tr("status.previewing"):
            self.status.set("")
        self._set_preview_state("ready")


def main():
    from film_foundry.app.last_work import recovery_directory
    from film_foundry.app.crash_journal import CrashJournal, record_exception
    journal=CrashJournal(recovery_directory())
    try:
        try:journal.install()
        except OSError as exc:print('Desktop diagnostics unavailable:',exc,file=sys.stderr)
        from film_foundry.ui.first_language import initialize_language
        if not initialize_language():return
        DesktopPanel().run()
    except BaseException as exc:
        record_exception('Desktop startup or event loop',exc)
        raise
    finally:journal.close()


if __name__ == "__main__":
    main()

