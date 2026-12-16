"""Small global preferences dialog; workspace defaults apply to new work only."""
from pathlib import Path
import os
from film_foundry.app.desktop_settings import load_settings, save_settings
from film_foundry.ui.i18n import tr
from film_foundry.ui.qt import QtCore, QtWidgets, QtGui, literal_caption
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.curve_editor import text


class DesktopSettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent=None, *, clear_cache=None, change_theme=None, change_language=None, change_preview=None):
        super().__init__(parent)
        self.setWindowTitle(text('全局设置', 'Global settings'));self.resize(760, 620)
        self.values = load_settings()
        root = QtWidgets.QVBoxLayout(self)
        self.tabs=tabs = QtWidgets.QTabWidget();root.addWidget(tabs)
        tabs.tabBar().setUsesScrollButtons(True)
        tabs.tabBar().setElideMode(QtCore.Qt.TextElideMode.ElideNone)
        locations = QtWidgets.QWidget();tabs.addTab(locations, literal_caption(text('工作区与图库', 'Workspace & library')))
        layout = QtWidgets.QVBoxLayout(locations)
        form = QtWidgets.QFormLayout();layout.addLayout(form)
        self.workspace = QtWidgets.QLineEdit(self.values['workspace'])
        row = QtWidgets.QHBoxLayout();row.addWidget(self.workspace)
        choose = QtWidgets.QPushButton(text('选择…', 'Choose…'));row.addWidget(choose)
        choose.clicked.connect(self.choose_workspace)
        form.addRow(text('工作区目录', 'Workspace folder'), row)
        self.workspace.setToolTip(text('会话保存在 sessions，默认结果保存在 outputs/日期。更改目录不搬动已有文件。',
            'Sessions go in sessions; default results go in outputs/date. Existing files are not moved.'))
        self.removed_works = set()
        self.forget_import_folder = False
        self.import_selection = QtWidgets.QComboBox()
        for key, zh, en in (('ask', '每次询问', 'Ask each time'),
                            ('select', '自动选中导入图像', 'Select imported images'),
                            ('skip', '不自动选中', 'Keep the current selection')):
            self.import_selection.addItem(text(zh, en), key)
        self.import_selection.setCurrentIndex(self.import_selection.findData(self.values.get('import_selection', 'ask')))
        form.addRow(text('导入图像后', 'After importing images'), self.import_selection)
        self.material_preview_source = QtWidgets.QComboBox()
        self.material_preview_source.addItem(text('合成色卡', 'Synthetic colour chart'), 'color24')
        self.material_preview_source.addItem(text('来源照片（第一张）', 'Source photograph (first)'), 'photo')
        self.material_preview_source.addItem(tr("target.rgb1024"), "rgb1024")
        self.material_preview_source.setCurrentIndex(self.material_preview_source.findData(self.values.get('material_preview_source', 'color24')))
        form.addRow(text('选材预览默认来源', 'Default material preview source'), self.material_preview_source)
        layout.addWidget(QtWidgets.QLabel(text('图库来源文件夹', 'Library source folders')))
        self.folders = QtWidgets.QListWidget();self.folders.addItems(self.values['source_folders']);layout.addWidget(self.folders,1)
        row = QtWidgets.QHBoxLayout();layout.addLayout(row)
        add = QtWidgets.QPushButton(text('添加文件夹…', 'Add folder…'));add.clicked.connect(self.add_folder);row.addWidget(add)
        remove = QtWidgets.QPushButton(text('移除来源', 'Remove source'));remove.clicked.connect(self.remove_folder);row.addWidget(remove);row.addStretch()
        history = QtWidgets.QPushButton(text('管理已记住的路径…', 'Manage remembered paths…'))
        history.clicked.connect(self.manage_paths)
        row.addWidget(history)
        self.folders.setToolTip(text('递归索引图片，不复制原文件；移除来源停止后续检索，已入库图片可在图库单独移除。',
            'Index recursively without copying. Removing a folder stops indexing; remove existing entries in the library.'))
        defaults = QtWidgets.QWidget();tabs.addTab(defaults,text('新工作默认值','New work defaults'))
        form = QtWidgets.QFormLayout(defaults)
        self.fast = QtWidgets.QCheckBox(text('启用降阶', 'Enable reduced formation'));self.fast.setChecked(self.values['fast_mode']);form.addRow(text('胶片形成','Film formation'),self.fast)
        self.quality = QtWidgets.QComboBox()
        for key,zh,en in (('draft','低','Low'),('standard','中','Medium'),('high','高','High')):self.quality.addItem(text(zh,en),key)
        self.quality.setCurrentIndex(self.quality.findData(self.values['quality']));form.addRow(text('处理质量','Processing quality'),self.quality)
        self.mode = QtWidgets.QComboBox()
        for key,zh,en in (('normal','常用','Common'),('expected','按效果','By effect'),('principle','按药浴','By bath')):self.mode.addItem(text(zh,en),key)
        self.mode.setCurrentIndex(self.mode.findData(self.values['expert_mode'] if self.values['expert'] else 'normal'));form.addRow(text('冲洗控制','Development controls'),self.mode)
        self.resize_enabled = QtWidgets.QCheckBox(text('限制形成长边','Limit formation long edge'));self.resize_enabled.setChecked(self.values['resize']);form.addRow(self.resize_enabled)
        self.edge = QtWidgets.QSpinBox();self.edge.setRange(64,65536);self.edge.setSuffix(' px');self.edge.setValue(self.values['long_edge']);form.addRow(text('默认长边','Default long edge'),self.edge)
        self.edge.setEnabled(self.resize_enabled.isChecked());self.resize_enabled.toggled.connect(self.edge.setEnabled)
        self.policy = QtWidgets.QComboBox()
        for key,zh,en in (('ask','询问保存／不保存','Ask: save or discard'),('save','自动保存工作','Always save work'),('discard','不保存，不再询问','Discard without asking')):self.policy.addItem(text(zh,en),key)
        self.policy.setCurrentIndex(self.policy.findData(self.values['leave_policy']));form.addRow(text('关闭或替换工作','Closing or replacing work'),self.policy)
        defaults.setToolTip(text('形成默认值只用于新建胶片工作；已有会话、其他实验材料与扫描设置保留。',
            'Formation defaults apply only to new film work. Existing sessions, experimental media and scanning retain their settings.'))
        appearance = QtWidgets.QWidget();tabs.addTab(appearance,literal_caption(text('外观与布局','Appearance & layout')))
        appearance_layout = QtWidgets.QVBoxLayout(appearance)
        appearance_layout.setContentsMargins(0, 0, 0, 0)
        appearance_scroll = QtWidgets.QScrollArea()
        appearance_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        appearance_scroll.setWidgetResizable(True)
        appearance_layout.addWidget(appearance_scroll)
        appearance_content = QtWidgets.QWidget()
        appearance_scroll.setWidget(appearance_content)
        layout = QtWidgets.QVBoxLayout(appearance_content)
        from film_foundry.ui.theme import current_theme, apply_theme, THEME_KEYS, saved_custom_colors, text_on
        from film_foundry.ui.i18n import current_language,language_label,available_languages
        from film_foundry.ui.preferences import load_preferences, save_preferences
        form=QtWidgets.QFormLayout();layout.addLayout(form)
        self.hover_help=QtWidgets.QCheckBox(text('停留后显示操作提示','Show hints after hovering'))
        self.hover_help.setChecked(self.values['hover_help'])
        form.addRow(self.hover_help)
        self.theme=QtWidgets.QComboBox()
        for key in THEME_KEYS:self.theme.addItem(tr('theme.'+key),key)
        self.theme.setCurrentIndex(self.theme.findData(current_theme()));form.addRow(text('主题','Theme'),self.theme)
        self.ui_size = QtWidgets.QComboBox()
        self.ui_size.addItem(text("标准", "Standard"), "standard")
        self.ui_size.addItem(text("大字", "Large"), "large")
        self.ui_size.setCurrentIndex(self.ui_size.findData(load_preferences().get("ui_size", "standard")))
        form.addRow(text("界面尺寸（重启生效）", "Interface size (after restart)"), self.ui_size)
        custom_row = QtWidgets.QWidget()
        custom_layout = QtWidgets.QHBoxLayout(custom_row)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        form.addRow(custom_row)
        self.color_buttons = {}
        labels = {"background": text("工作区底色", "Workspace color"), "accent": text("强调色", "Accent color")}

        def refresh_swatches():
            for role, color in saved_custom_colors().items():
                button = self.color_buttons[role]
                ink = text_on(color)
                button.setText(f"{labels[role]}  {color.upper()}")
                button.setStyleSheet(f"QPushButton {{background:{color};color:{ink};border:1px solid {ink};}} "
                                     f"QPushButton:focus {{border:2px solid {ink};}}")
            custom_row.setVisible(self.theme.currentData() == "custom")

        def edit_color(role):
            values = saved_custom_colors()
            chosen = QtWidgets.QColorDialog.getColor(QtGui.QColor(values[role]), self, labels[role])
            if not chosen.isValid():
                return
            values[role] = chosen.name()
            try:
                save_preferences(custom_colors=values)
            except OSError as exc:
                self.appearance_status.setText(str(exc))
                return
            apply_theme("custom")
            refresh_swatches()

        for role in labels:
            button = QtWidgets.QPushButton()
            button.clicked.connect(lambda checked=False, role=role: edit_color(role))
            custom_layout.addWidget(button)
            self.color_buttons[role] = button
        refresh_swatches()
        def apply_theme_choice():
            key=self.theme.currentData()
            if change_theme:change_theme(key)
            else:apply_theme(key);save_preferences(theme=key)
            refresh_swatches()
        self.theme.currentIndexChanged.connect(apply_theme_choice)
        self.language=QtWidgets.QComboBox()
        from film_foundry.ui.language_packs import refresh_packs, shared_directory
        refresh_packs()
        for key in available_languages():self.language.addItem(language_label(key),key)
        self.language.setCurrentIndex(self.language.findData(current_language()))
        self.language.setEnabled(change_language is not None)
        form.addRow(text('语言','Language'),self.language)
        self.appearance_status=StatusLabel(text('主题即时应用并保存。语言更新主工作台；已打开的材料页、编辑器和设置窗口重开后使用新语言。',
            'Theme changes apply and save immediately. Language updates the main workbench; reopen existing material pages, editors and settings to translate them.'))
        layout.addWidget(self.appearance_status)
        def save_ui_size():
            try:
                save_preferences(ui_size=self.ui_size.currentData())
            except OSError as exc:
                self.appearance_status.setText(str(exc))
                with QtCore.QSignalBlocker(self.ui_size):
                    saved = load_preferences().get("ui_size", "standard")
                    self.ui_size.setCurrentIndex(self.ui_size.findData(saved))
        self.ui_size.currentIndexChanged.connect(save_ui_size)
        def apply_language_choice():
            if change_language and not change_language(self.language.currentData()):
                self.appearance_status.setText(text('请先应用或返回当前编辑页，再切换语言。','Apply or leave the current editor before changing language.'))
                self.language.blockSignals(True);self.language.setCurrentIndex(self.language.findData(current_language()));self.language.blockSignals(False)
        self.language.currentIndexChanged.connect(apply_language_choice)
        from film_foundry.ui.flow_toolbar import FlowToolbar
        row=FlowToolbar();layout.addLayout(row)
        self.export_language_button=QtWidgets.QPushButton(text('导出翻译模板…','Export translation template…'));row.addWidget(self.export_language_button)
        self.import_language_button=QtWidgets.QPushButton(text('导入语言包…','Import language pack…'));row.addWidget(self.import_language_button)
        folder=QtWidgets.QPushButton(text('打开语言目录','Open languages folder'));row.addWidget(folder)
        def open_folder():
            from film_foundry.ui.qt import QtGui
            directory=shared_directory()
            try:directory.mkdir(parents=True,exist_ok=True)
            except OSError as exc:self.appearance_status.setText(str(exc));return
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(directory)))
        folder.clicked.connect(open_folder)
        def export_language():
            from film_foundry.ui.language_packs import export_template
            path,_=QtWidgets.QFileDialog.getSaveFileName(self,text('导出翻译模板','Export translation template'),'translation.json','JSON (*.json)')
            if not path:return
            try:export_template(path,current_language())
            except (OSError,ValueError) as exc:self.appearance_status.setText(str(exc));return
            self.appearance_status.setText(text('模板已导出。修改语言代码、名称及 translations，保留占位符；空白译文使用回退语言。','Template exported. Edit code, name and translations; keep placeholders unchanged. Blank entries use the fallback language.'))
        def import_language():
            from film_foundry.ui.language_packs import import_pack
            path,_=QtWidgets.QFileDialog.getOpenFileName(self,text('导入语言包','Import language pack'),'','JSON (*.json)')
            if not path:return
            try:code=import_pack(path)
            except (OSError,ValueError,TypeError,RecursionError) as exc:self.appearance_status.setText(str(exc));return
            self.language.blockSignals(True);self.language.clear()
            for key in available_languages():self.language.addItem(language_label(key),key)
            self.language.setCurrentIndex(self.language.findData(current_language()));self.language.blockSignals(False)
            self.appearance_status.setText(text('语言包已导入，请在语言列表中选择。更新正在使用的语言包后，请重新打开程序。','Language pack imported. Select it in the language list. Restart the app after updating the active pack.'))
        self.export_language_button.clicked.connect(export_language);self.import_language_button.clicked.connect(import_language)
        note = QtWidgets.QLabel(text('拖动图像与控件之间的分隔条调整宽度；胶片直方图下沿、材料预览下沿也可拖动调节高度。窗口大小、位置与最大化状态，以及单侧 / 双侧面板比例会自动记忆。',
            'Drag between image and controls to adjust widths; drag below the film histogram or material preview to adjust heights. Window size, position, maximized state and compact / studio pane sizes are saved automatically.'))
        note.setWordWrap(True);layout.addWidget(note)
        self.reset_layout_button = QtWidgets.QPushButton(text('重置窗口与面板布局','Reset window and panel layouts'));layout.addWidget(self.reset_layout_button)
        self.layout_status = QtWidgets.QLabel(text('立即恢复默认尺寸与比例；保留当前单侧 / 双侧模式、材料参数和工作内容。',
            'Immediately restore default sizes and proportions; keep the current compact / studio mode, parameters and work.'))
        self.layout_status.setWordWrap(True);layout.addWidget(self.layout_status);layout.addStretch()
        def reset_layout():
            from film_foundry.ui.layout_memory import reset_layouts
            try:reset_layouts()
            except OSError as exc:self.layout_status.setText(str(exc));return
            self.layout_status.setText(text('已恢复默认窗口与面板布局。','Default window and panel layouts restored.'))
        self.reset_layout_button.clicked.connect(reset_layout)
        from film_foundry.ui.histogram_settings import HistogramSettingsPanel
        self.histogram_settings=HistogramSettingsPanel();tabs.addTab(self.histogram_settings,text('直方图','Histogram'))
        from film_foundry.ui.shortcut_settings import ShortcutSettingsPanel
        self.shortcut_settings=ShortcutSettingsPanel();tabs.addTab(self.shortcut_settings,text('快捷键','Shortcuts'))
        preview = QtWidgets.QWidget()
        tabs.addTab(preview, literal_caption(text('预览与恢复', 'Preview & recovery')))
        form = QtWidgets.QFormLayout(preview)
        from film_foundry.ui.preferences import load_preferences
        options = load_preferences().get('preview_options', {})
        def update(key, value):
            save_preferences(preview_options={key: value})
            if change_preview:
                change_preview(key, value)
        for key, zh, en, choices, default in (
            ('edge', '胶片预览长边', 'Film preview edge', (480, 640, 900, 1200, 1600), 900),
            ('debounce', '自动预览等待（毫秒）', 'Auto preview delay (ms)', (100, 200, 350, 500, 800), 350),
            ('history', '每页预览历史条数', 'History entries per page', (3, 6, 12, 24), 6),
            ('memory', '历史图像总预算（MiB）', 'History image budget (MiB)', (16, 32, 64, 128), 32),
            ('generations', '自动保险保留份数', 'Recovery generations', (1, 3, 5), 1),
            ('recovery_minutes', '历史保险间隔（分钟）', 'Recovery history interval (min)', (1, 5, 10, 30), 5)):
            choice = QtWidgets.QComboBox()
            for value in choices:
                choice.addItem(str(value), value)
            choice.setCurrentIndex(choice.findData(options[key] if options.get(key) in choices else default))
            choice.currentIndexChanged.connect(lambda _, c=choice, k=key: update(k, c.currentData()))
            form.addRow(text(zh, en), choice)
        maintenance = QtWidgets.QWidget();tabs.addTab(maintenance,literal_caption(text('缓存与软件信息','Cache & information')))
        layout = QtWidgets.QVBoxLayout(maintenance)
        self.cache_status = QtWidgets.QLabel();layout.addWidget(self.cache_status)
        from film_foundry.ui.image_cache import preview_images
        usage=preview_images.statistics()
        self.cache_status.setText(text('预览缓存：{count} 项，{size:.1f} / {limit:.0f} MiB',
            'Preview cache: {count} entries, {size:.1f} / {limit:.0f} MiB').format(count=usage['entries'],size=usage['bytes']/1048576,limit=usage['limit']/1048576))
        clear = QtWidgets.QPushButton(text('释放缩略图、预设与预览缓存','Release thumbnail, preset and preview caches'));layout.addWidget(clear)
        def release():
            if clear_cache:clear_cache()
            self.cache_status.setText(text('已释放可清理的内存缓存；工作与原文件保留。','Released available memory caches. Work and source files are retained.'))
        clear.clicked.connect(release)
        from film_foundry.app.thumbnail_cache import ThumbnailCache
        self.disk_cache_status=QtWidgets.QLabel();layout.addWidget(self.disk_cache_status)
        def update_disk_usage():
            usage=ThumbnailCache().statistics()
            self.disk_cache_status.setText(text('磁盘缩略图：{count} 项，{size:.1f} / {limit:.0f} MiB','Disk thumbnails: {count} entries, {size:.1f} / {limit:.0f} MiB').format(count=usage['entries'],size=usage['bytes']/1048576,limit=usage['limit']/1048576))
        update_disk_usage()
        self.clear_thumbnails_button=QtWidgets.QPushButton(text('清理磁盘缩略图','Clear disk thumbnails'));layout.addWidget(self.clear_thumbnails_button)
        def clear_thumbnails():
            try:ThumbnailCache().clear()
            except Exception as exc:self.disk_cache_status.setText(str(exc));return
            update_disk_usage()
        self.clear_thumbnails_button.clicked.connect(clear_thumbnails)
        note=QtWidgets.QLabel(text('包含选材、预设和图库小图。需要时自动重建；不包含原图、介质或“上一次工作”。','Includes material, preset and library thumbnails. Rebuilt as needed; excludes originals, media and Last work.'));note.setWordWrap(True);layout.addWidget(note)
        from film_foundry.identity import PROJECT_NAME
        layout.addWidget(QtWidgets.QLabel(PROJECT_NAME))
        about = QtWidgets.QPushButton(literal_caption(text('版本、许可与致谢…','Version, licenses & credits…')));layout.addWidget(about)
        from film_foundry.ui.about import show_about
        about.clicked.connect(lambda:show_about(self));layout.addStretch()
        from film_foundry.ui.storage_settings import StorageSettings
        self.storage = StorageSettings()
        tabs.addTab(self.storage, literal_caption(text('个人资料与备份', 'Personal data & backup')))
        self.add_compute_tab()
        self.status = StatusLabel();root.addWidget(self.status)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save).setText(text('保存并关闭','Save and close'))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(text('关闭','Close'))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(text('放弃待保存的工作区、默认值、计算或快捷键编辑。',
            'Discard pending workspace, defaults, compute and shortcut edits.'))
        buttons.accepted.connect(self.apply);buttons.rejected.connect(self.reject);root.addWidget(buttons)

    def add_compute_tab(self):
        from film_foundry.core.desktop_compute import device_state
        from film_foundry.core.material_parallel import resolve_thread_count

        self.compute_page = QtWidgets.QWidget()
        self.tabs.addTab(self.compute_page, text('计算', 'Compute'))
        layout = QtWidgets.QVBoxLayout(self.compute_page)
        next_launch = QtWidgets.QGroupBox(text('下次启动', 'Next launch'))
        layout.addWidget(next_launch)
        form = QtWidgets.QFormLayout(next_launch)
        self.compute_backend = QtWidgets.QComboBox()
        from film_foundry.portable_cuda import component_status
        cuda_status = component_status()
        for key, zh, en in (('auto', '自动选择', 'Automatic'), ('cpu', '仅 CPU', 'CPU only'),
                            ('cuda', 'CUDA', 'CUDA'), ('opencl', 'OpenCL', 'OpenCL')):
            self.compute_backend.addItem(text(zh, en), key)
            if key == 'cuda' and cuda_status in ('missing', 'incompatible'):
                row = self.compute_backend.count() - 1
                self.compute_backend.setItemText(row, text('CUDA（未加装）', 'CUDA (not installed)') if cuda_status == 'missing'
                                                 else text('CUDA（组件不匹配）', 'CUDA (component mismatch)'))
                self.compute_backend.model().item(row).setEnabled(False)
        self.compute_backend.setCurrentIndex(self.compute_backend.findData(self.values['compute_backend']))
        form.addRow(text('硬件加速', 'Hardware acceleration'), self.compute_backend)

        def hint(message):
            note = QtWidgets.QLabel(message)
            note.setWordWrap(True)
            note.setObjectName('sectionNote')
            form.addRow('', note)

        hint(text('自动选择依次尝试 CUDA、OpenCL 和 CPU。设备计算失败时由 CPU 接手。',
                  'Automatic tries CUDA, OpenCL and CPU in order. A failed GPU step runs on the CPU.'))
        if cuda_status in ('missing', 'incompatible'):
            hint(text('将配套的 FilmFoundry-CUDA 文件夹放在 EXE 同级，重启后可选 CUDA。',
                      'Place the matching FilmFoundry-CUDA folder beside the EXE and restart to enable CUDA.'))
        self.compute_threads = QtWidgets.QSpinBox()
        self.compute_threads.setRange(0, max(1, os.cpu_count() or 1))
        self.compute_threads.setSpecialValueText(text('自动', 'Automatic'))
        self.compute_threads.setValue(self.values['compute_threads'])
        form.addRow(text('CPU 线程上限', 'CPU thread limit'), self.compute_threads)
        hint(text('自动模式在本机最多使用 {n} 个工作线程。设为 1 可串行执行材料分块和 OpenCV 运算。',
                  'Automatic allows up to {n} workers here. Set 1 to run material tiles and OpenCV serially.')
             .format(n=resolve_thread_count(0)))

        current = QtWidgets.QGroupBox(text('本次运行', 'This session'))
        layout.addWidget(current)
        self.device_label = QtWidgets.QLabel()
        self.device_label.setWordWrap(True)
        QtWidgets.QFormLayout(current).addRow(text('计算设备', 'Compute device'), self.device_label)
        layout.addStretch()

        def refresh_device():
            backend, detail = device_state()
            if backend is None:
                label = text('等待首次设备计算', 'Waiting for first GPU task')
            elif backend == 'cpu' and detail:
                label = text('已回退到 CPU', 'Using CPU fallback') + ' · ' + detail.splitlines()[0]
            else:
                name = 'OpenCL' if backend == 'opencl' else backend.upper()
                label = ' · '.join(filter(None, (name, detail)))
            if self.device_label.text() != label:
                self.device_label.setText(label)
                self.device_label.setToolTip(detail or '')

        timer = QtCore.QTimer(self.compute_page)
        timer.setInterval(1500)
        timer.timeout.connect(refresh_device)
        def tab_changed(index):
            if self.tabs.widget(index) is self.compute_page:
                refresh_device()
                timer.start()
            else:
                timer.stop()
        self.tabs.currentChanged.connect(tab_changed)

    def manage_paths(self):
        from film_foundry.app.desktop_settings import sidebar_key
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(text('管理图库路径', 'Manage library paths'))
        dialog.resize(620, 380)
        layout = QtWidgets.QVBoxLayout(dialog)
        items = QtWidgets.QListWidget()
        items.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(items)
        paths = [('folder', self.folders.item(i).text()) for i in range(self.folders.count())]
        paths += [('work', r['path']) for r in self.values['recent_work'] if r['path'] not in self.removed_works]
        if self.values.get('gallery_import_dir') and not self.forget_import_folder:
            paths.append(('import', self.values['gallery_import_dir']))
        labels = {'folder': text('图库来源', 'Source'), 'work': text('最近工作', 'Recent work'), 'import': text('上次导入', 'Last import')}
        for kind, path in paths:
            item = QtWidgets.QListWidgetItem(labels[kind] + ' · ' + path, items)
            if self.values['sidebar_items'].get(sidebar_key(kind, path), {}).get('locked'):
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsSelectable)
        select = QtWidgets.QPushButton(text('选中当前不可用的路径', 'Select unavailable paths'))
        def select_missing():
            for i, (_, path) in enumerate(paths):
                items.item(i).setSelected(not Path(path).exists())
        select.clicked.connect(select_missing)
        layout.addWidget(select)
        remove = QtWidgets.QPushButton(text('移除选中引用', 'Remove selected references'))
        remove.clicked.connect(dialog.accept)
        layout.addWidget(remove)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        for item in items.selectedItems():
            kind, path = paths[items.row(item)]
            if kind == 'work':
                self.removed_works.add(path)
            elif kind == 'import':
                self.forget_import_folder = True
            else:
                for i in reversed(range(self.folders.count())):
                    if self.folders.item(i).text() == path:
                        self.folders.takeItem(i)

    def choose_workspace(self):
        value = QtWidgets.QFileDialog.getExistingDirectory(self,text('工作区目录','Workspace folder'),self.workspace.text())
        if value:self.workspace.setText(value)

    def remove_folder(self):
        from film_foundry.app.desktop_settings import sidebar_key
        item = self.folders.currentItem()
        if item and not self.values['sidebar_items'].get(sidebar_key('folder', item.text()), {}).get('locked'):
            self.folders.takeItem(self.folders.row(item))

    def add_folder(self):
        value = QtWidgets.QFileDialog.getExistingDirectory(self,text('图库来源','Library source'))
        if value and value not in [self.folders.item(i).text() for i in range(self.folders.count())]:self.folders.addItem(value)

    def apply(self):
        try:
            if not self.workspace.text().strip():raise ValueError(text('请选择工作区目录','Choose a workspace folder'))
            path=Path(self.workspace.text()).expanduser()
            if path.exists() and not path.is_dir():raise ValueError(text('工作区必须是目录','Workspace must be a folder'))
            value=load_settings()  # Preserve work history added while this dialog was open.
            value.update(hover_help=self.hover_help.isChecked(), workspace=str(path),source_folders=[self.folders.item(i).text() for i in range(self.folders.count())],
                fast_mode=self.fast.isChecked(),quality=self.quality.currentData(),expert=self.mode.currentData()!='normal',expert_mode=self.mode.currentData() if self.mode.currentData()!='normal' else self.values['expert_mode'],
                resize=self.resize_enabled.isChecked(),long_edge=self.edge.value(),leave_policy=self.policy.currentData(),
                import_selection=self.import_selection.currentData(), material_preview_source=self.material_preview_source.currentData(),
                compute_backend=self.compute_backend.currentData(), compute_threads=self.compute_threads.value())
            from film_foundry.app.desktop_settings import sidebar_key
            removed = set(self.values['source_folders']) - set(value['source_folders'])
            forgotten = {sidebar_key('folder', p) for p in removed}
            value['hidden_folders'] = sorted(set(value['hidden_folders']) | forgotten)
            forgotten.update(sidebar_key('work', p) for p in self.removed_works)
            value['sidebar_items'] = {k: v for k, v in value['sidebar_items'].items() if k not in forgotten}
            value['recent_work'] = [r for r in value['recent_work'] if r['path'] not in self.removed_works]
            if self.forget_import_folder:
                value['gallery_import_dir'] = ''
            save_settings(value)
            self.storage.save()
            QtWidgets.QApplication.instance().setProperty("hoverHelp", value["hover_help"])
            if not value["hover_help"]:QtWidgets.QToolTip.hideText()
        except (ValueError,OSError) as exc:self.status.setText(str(exc));return
        self.accept()
