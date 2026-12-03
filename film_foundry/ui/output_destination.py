from pathlib import Path
from film_foundry.ui.qt import QtWidgets
from film_foundry.ui.curve_editor import text
from film_foundry.app.output_destination import default_output_directory


class OutputDestinationDialog(QtWidgets.QDialog):
    def __init__(self, source, parent=None, *, details=(), options=None):
        super().__init__(parent)
        self.setWindowTitle(text('执行与保存','Run and save'))
        self.directory=None
        layout=QtWidgets.QVBoxLayout(self)
        form=QtWidgets.QFormLayout();layout.addLayout(form)
        label=QtWidgets.QLabel(source);label.setWordWrap(True)
        form.addRow(text('处理来源','Source'),label)
        for title,value in details:
            item=QtWidgets.QLabel(str(value));item.setWordWrap(True);form.addRow(title,item)
        if options is not None:
            form.addRow(options)
        self.path=QtWidgets.QLineEdit(str(default_output_directory()))
        form.addRow(text('输出文件夹','Output folder'),self.path)
        self.path.setToolTip(text('在此文件夹内创建独立任务目录，保留已有结果。','Create a separate run directory here, preserving existing results.'))
        row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        browse=QtWidgets.QPushButton(text('选择文件夹…','Choose folder…'));row.addWidget(browse)
        reset=QtWidgets.QPushButton(text('使用默认位置','Use default location'));row.addWidget(reset);row.addStretch()
        browse.clicked.connect(self.browse)
        reset.clicked.connect(lambda:self.path.setText(str(default_output_directory())))
        self.status=QtWidgets.QLabel();self.status.setWordWrap(True);layout.addWidget(self.status);layout.addStretch()
        buttons=QtWidgets.QDialogButtonBox();layout.addWidget(buttons)
        start=buttons.addButton(text('确认并开始处理','Confirm and start processing'),QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        start.setObjectName('primaryAction')
        start.setMinimumHeight(36)
        buttons.addButton(text('返回','Back'),QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.apply);buttons.rejected.connect(self.reject)

    def browse(self):
        path=QtWidgets.QFileDialog.getExistingDirectory(self,text('选择输出文件夹','Choose output folder'),self.path.text())
        if path:self.path.setText(path)

    def apply(self):
        value=self.path.text().strip()
        if not value:
            self.status.setText(text('请选择输出文件夹','Choose an output folder'));return
        directory=Path(value).expanduser().resolve()
        if directory.exists() and not directory.is_dir():
            self.status.setText(text('输出位置必须是文件夹','The destination must be a folder'));return
        self.directory=directory;self.accept()


class FilmOutputOptions(QtWidgets.QTabWidget):
    """A local draft. The workspace adopts it only after destination acceptance."""
    def __init__(self, owner, config):
        super().__init__()
        from film_foundry.ui.i18n import tr
        self.config = config
        self.owner = owner
        job = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(job)
        self.addTab(job, text('执行设置', 'Job settings'))

        def choice(label, choices, current):
            box = QtWidgets.QComboBox()
            for title, key in choices:
                box.addItem(title, key)
            box.setCurrentIndex(box.findData(current))
            form.addRow(label, box)
            return box

        mode = owner.pipeline_mode.get()
        modes = ('full', 'develop', 'expose', 'scan') if owner._is_photo_workflow() else (mode,)
        self.mode = choice(text('输出内容','Deliverable'), [(owner.workflow_labels[k], k) for k in modes], mode)
        self.quality = choice(text('正式质量','Job quality'),
            [(text('低','Low'),'draft'), (text('中','Medium'),'standard'), (text('高','High'),'high')], config.processing.quality_mode)
        self.algorithm = choice(text('正式算法','Job model'), [(text('完整形成','Full formation'),False),
            (text('启用当前降阶方案','Enable current reduced profile'),True)], bool(config.fast_mode))
        self.format = choice(text('输出格式','Output format'), [(k.upper(), k) for k in ('jpg','png','tiff','webp')], config.output.format)
        self.depth = choice(text('成片位深','Image bit depth'), [('8-bit',8),('16-bit',16)], config.output.bit_depth)
        self.encoding = QtWidgets.QSpinBox()
        self.encoding.setRange(1,100)
        self.encoding.setValue(config.output.quality)
        form.addRow(text('编码质量','Encoding quality'),self.encoding)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        extras = QtWidgets.QWidget()
        extras_layout = QtWidgets.QVBoxLayout(extras)
        self.addTab(extras, text('附加输出','Additional outputs'))
        self.flags = {}
        for key, label in (('save_sidecar','sidecar'), ('save_scanner_raw','save_scanner_raw'),
                           ('export_transparent_plate','export_transparent_plate'), ('export_plate_set','export_plate_set'),
                           ('export_layer_pack','export_layer_pack'), ('debug_output','debug'), ('comparison_grid','grid')):
            check = QtWidgets.QCheckBox(tr('label.' + label))
            check.setChecked(bool(getattr(owner,key).get()))
            self.flags[key] = check
            extras_layout.addWidget(check)
        extras_layout.addStretch()
        for box in (self.mode, self.quality, self.algorithm, self.format):
            box.currentIndexChanged.connect(self.refresh)
        self.flags['export_layer_pack'].toggled.connect(self.refresh)
        self.refresh()

    def refresh(self):
        from film_foundry.core.execution import processing_long_edge
        from film_foundry.ui.formation_execution import preview_omissions
        from film_foundry.ui.precision_labels import film_storage_label
        cfg = self.config
        mode = self.mode.currentData()
        forming = mode in ('full','develop','develop_latent')
        self.algorithm.setEnabled(forming)
        self.quality.setEnabled(mode != 'scan')
        scanned = mode in ('full','scan')
        self.format.setEnabled(scanned)
        lossy = self.format.currentData() in ('jpg','webp')
        if lossy:self.depth.setCurrentIndex(0)
        self.depth.setEnabled(scanned and not lossy)
        self.encoding.setEnabled(scanned and lossy)
        cfg.fast_mode = self.algorithm.currentData()
        cfg.processing.execution_mode = 'reduced_fast' if cfg.fast_mode else 'quality'
        cfg.processing.quality_mode = self.quality.currentData()
        limit = processing_long_edge(cfg, scaled_override=bool(self.owner.run_as_preview.get()))
        parts = []
        if mode != 'scan':
            parts.append(text(f'长边上限 {limit} px',f'Long edge up to {limit} px') if limit else text('原尺寸','Original size'))
            parts.append(film_storage_label(cfg.processing.quality_mode,cfg.output.material_storage_precision))
        if scanned:
            parts.append(text('成片旋转 ','Image rotation ') + f'{cfg.output.rotation_quarters*90}°')
        else:
            parts.append(text('潜影 NPZ','Latent NPZ') if mode=='expose' else text('光学介质 NPZ · PNG 观察图','Optical medium NPZ · PNG preview'))
        omitted = preview_omissions(cfg,mode)
        if forming and cfg.fast_mode:
            from film_foundry.app.film_process_capabilities import describe_formation_execution
            plan=describe_formation_execution(cfg)
            parts.append(text('降阶使用主反应与简化颗粒','Reduced formation uses primary reactions and simplified grain')
                         if plan['basic_formation_only'] else text('兼容降阶 · ','Legacy reduction · ')+plan['profile_id'])
        if omitted:
            parts.append(text('本配方略过 ','Omitted from this recipe: ') + omitted)
        self.summary.setText(' · '.join(parts))
        for key, check in self.flags.items():
            enabled = forming
            if key == 'save_sidecar': enabled = mode in ('full','scan','develop','develop_latent')
            if key in ('debug_output','comparison_grid'): enabled = mode == 'full'
            if key in ('export_transparent_plate','export_plate_set'):
                enabled = forming and not self.flags['export_layer_pack'].isChecked()
            check.setEnabled(enabled)

    def commit(self):
        owner = self.owner
        if owner._is_photo_workflow():
            owner._select_pipeline_endpoint(self.mode.currentData())
        if self.format.isEnabled():
            owner._recipe_base.output.bit_depth = self.depth.currentData()
            if self.encoding.isEnabled():owner._recipe_base.output.quality = self.encoding.value()
        for box, variable in ((self.quality,owner.quality_mode),(self.algorithm,owner.fast_mode),(self.format,owner.output_format)):
            if box.isEnabled():
                variable.set(box.currentData())
        for key, check in self.flags.items():
            if check.isEnabled():
                getattr(owner,key).set(check.isChecked())
        owner._update_export_option_state()
