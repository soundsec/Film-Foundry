"""Design film edges and printed plates in a private exposure draft."""
from copy import deepcopy

from film_foundry.contracts.edge_design import from_border, reference_designs
from film_foundry.contracts.edge_styles import apply_edge_style
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets, literal_caption
from film_foundry.ui.curve_editor import text
from film_foundry.ui.edge_geometry import EdgeDesignControls, EdgePlacementPreview


_STYLE_LABELS = {
    "classic": ("双排齿孔", "Twin rows"),
    "plain": ("无孔留边", "Plain margins"),
    "single": ("单边齿孔", "One row"),
    "invasive": ("单边侵入 · 对侧无孔", "One row in image"),
    "panorama": ("双边侵入", "Both rows in image"),
    "asymmetric": ("非对称片边", "Asymmetric"),
}


_STRIP_LABELS = {
    "135_archive": ("135 · 双排归档码", "135 · Archive"),
    "135_track": ("135 · 满排夹号 · 双轨", "135 · Twin tracks with centred number"),
    "135_motion": ("135 · 侵入齿孔与双码", "135 · Twin frame codes"),
    "135_camera": ("135 · 单排拍摄记录", "135 · Camera log"),
    "120_catalog": ("120 · 归档码与尺寸", "120 · Catalog"),
    "120_track": ("120 · 满排夹号 · 密纹", "120 · Full bars with centred number"),
    "120_index": ("120 · 片序与批号", "120 · Batch index"),
    "120_camera": ("120 · 纯文字拍摄记录", "120 · Camera log"),
}


class FilmBorderDialog(QtWidgets.QDialog):
    def __init__(self, config, parent=None, *, source_size=None, source_preview=None, source_path=None,
                 frame_settings=None):
        super().__init__(parent)
        self.frame_settings = frame_settings
        self.source_size=source_size
        self.source_path=source_path
        self._updating=True
        self._photo_key = self._original_mode = None
        self._plain_edge_plate = None
        self.config = deepcopy(config)
        self.setWindowTitle(text('自由片边 · 齿孔与边字', 'Free edge design · perforations and lettering'))
        screen=self.screen().availableGeometry()
        self.resize(min(1050,screen.width()-30),min(740,screen.height()-60))
        box = QtWidgets.QVBoxLayout(self)
        self.enabled = QtWidgets.QCheckBox(text('形成片边', 'Form edges'))
        self.enabled.setChecked(config.enabled)
        header=QtWidgets.QHBoxLayout()
        box.addLayout(header);header.addWidget(self.enabled)
        self.style_combo = QtWidgets.QComboBox()
        self.style_combo.addItem(text("整套片边样式…", "Edge presets…"))
        for key, title in _STRIP_LABELS.items():
            self.style_combo.addItem(text(*title), key)
        self.style_combo.setToolTip(text("同时套用规格、边距齿孔、边字排版、印字光源和过片参数。保留片名、批号、底片尺寸和片内打印。",
                                         "Apply format, geometry, plate, lamp and transport together. Keep stock name, batch, dimensions and picture imprint."))
        self.style_combo.currentIndexChanged.connect(lambda _: self.apply_edge_style(self.style_combo.currentData()))
        header.addWidget(self.style_combo)
        header.addStretch()
        self.styles = QtWidgets.QComboBox()
        self.styles.addItem(text("仅套用齿孔与边距…", "Perforations…"))
        for key in reference_designs():
            self.styles.addItem(text(*_STYLE_LABELS[key]), key)
        self.styles.setToolTip(text("可分别编辑两侧的边距、孔数和位置。边字模板在「排版」中。", "Adjust either edge after applying a style. Lettering templates are in Plate."))
        self.styles.currentIndexChanged.connect(lambda _: self.apply_style(self.styles.currentData()))
        self.enabled.setToolTip(text("片边随新曝光冻结。", "Edges are frozen with new exposures."))
        splitter=QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        box.addWidget(splitter,1)
        self.controls = QtWidgets.QTabWidget()
        self.controls.setDocumentMode(True)
        splitter.addWidget(self.controls)
        def add_tab(page,title):
            scroll=QtWidgets.QScrollArea()
            scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            return self.controls.addTab(scroll,title)

        geometry = QtWidgets.QWidget()
        self.geometry_tab = add_tab(geometry, text("齿孔", "Edges"))
        self.design = EdgeDesignControls(from_border(config))
        self.design.active.setChecked(config.edge_design is not None)
        fields = QtWidgets.QVBoxLayout(geometry)
        fields.addWidget(self.design)
        box_size = QtWidgets.QGroupBox(text("边字 · 底片尺寸", "Film dimensions on plate"))
        fields.addWidget(box_size)
        dimensions = QtWidgets.QFormLayout(box_size)
        self.size_active = QtWidgets.QCheckBox(text("自定尺寸", "Custom dimensions"))
        self.size_active.setChecked(config.film_size_mm is not None)
        self.size_active.setToolTip(text("在排版中添加「底片尺寸」组件即可打印。此处只控制边字内容。", "Add a film dimensions field in Plate. These values affect the label only."))
        dimensions.addRow(self.size_active)
        self.film_width, self.film_height = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for spin, value, zh, en in zip((self.film_width, self.film_height), config.film_size_mm or (36.,24.),
                                       ("宽", "高"), ("Width", "Height")):
            spin.setDecimals(3)
            spin.setRange(.001, 10000)
            spin.setValue(value)
            spin.setSuffix(" mm")
            spin.setKeyboardTracking(False)
            dimensions.addRow(text(zh, en), spin)
            spin.valueChanged.connect(self.refresh)
        self.size_active.toggled.connect(self.refresh)
        fields.addStretch()

        legacy = QtWidgets.QWidget()
        geometry_form = form = QtWidgets.QFormLayout(legacy)
        self.mode = QtWidgets.QComboBox()
        for key, zh, en in [("attached","后加片边（默认）","Attach after development"),
                            ("native","原生整片冲洗","Process the whole strip"),
                            ("sprocket_panorama","135 装入 120 · 曝光至片边","35 mm in 120 · expose to the edge")]:
            self.mode.addItem(text(zh,en),key)
        self.mode.setCurrentIndex(self.mode.findData(config.formation_mode))
        self.mode.setToolTip(text("后加模式在冲洗后形成片边；原生模式让事故跨越片门；135 装入 120 时画面延伸到两排齿孔之间。",
                                  "Attached edges form after the baths. A native strip shares defects across the gate. In 35 mm-in-120 mode the image extends between the perforations."))
        form.addRow(text("片边形成方式","Rebate formation"),self.mode)
        self.scaled_type = QtWidgets.QCheckBox(text("按画幅定标边字","Scale lettering to the film format"))
        self.scaled_type.setChecked(config.lettering_size=="format_mm")
        form.addRow(self.scaled_type)
        self.format = QtWidgets.QComboBox()
        for label,key in [('135 / 35 mm','135'),(text('135 半格','135 half frame'),'half_frame'),('120','120'),('120 · 6×4.5','6x4.5'),('120 · 6×6','6x6'),('120 · 6×7','6x7'),('120 · 6×9','6x9'),('110','110')]:
            self.format.addItem(label,key)
        self.format.setCurrentIndex(max(0,self.format.findData(config.format_key)))
        header.addWidget(QtWidgets.QLabel(text("片边规格", "Format")))
        header.addWidget(self.format)
        header.addWidget(self.styles)
        self.other_half=QtWidgets.QCheckBox(text('预览相邻半格','Preview adjacent half frame'))
        header.insertWidget(2,self.other_half)
        self.other_half.toggled.connect(self.refresh)
        self.rows=QtWidgets.QComboBox()
        for key,zh,en in [('both','上下两侧','Both'),('top','仅上侧','Top'),('bottom','仅下侧','Bottom'),('none','不打孔','None')]:
            self.rows.addItem(text(zh,en),key)
        self.rows.setCurrentIndex(max(0,self.rows.findData(config.sprocket_rows)));form.addRow(text('齿孔位置','Perforations'),self.rows)
        if config.sprocket_count == 0:
            self.rows.setCurrentIndex(self.rows.findData('none'))
        self.count=QtWidgets.QSpinBox();self.count.setRange(0,64);self.count.setSpecialValueText(text('随规格','From format'));self.count.setValue(config.sprocket_count or 0)
        form.addRow(text('每侧孔数','Holes per side'),self.count)
        self.legacy_width=QtWidgets.QDoubleSpinBox();self.legacy_width.setRange(2,80);self.legacy_width.setSuffix(' %');self.legacy_width.setDecimals(1);self.legacy_width.setValue(config.rebate_height_ratio*100)
        self.legacy_width.setToolTip(text('单侧片边相对于横跨片带的片门尺寸之比，不裁切或缩放原画面。','Height of each rebate relative to the image gate; the image is not cropped or resized.'))
        form.addRow(text('单侧片边宽度','Rebate width'),self.legacy_width)
        transport = QtWidgets.QWidget()
        transport_form = QtWidgets.QFormLayout(transport)
        self.glow = QtWidgets.QDoubleSpinBox()
        self.glow.setRange(0,100);self.glow.setSuffix(" %");self.glow.setSingleStep(5)
        self.glow.setValue(config.rebate_glow*100)
        self.glow.setToolTip(text('从片带外缘漏入的曝光量。旧模型同时关联齿孔和边字周围的暖光。','Stray exposure at the outer edge. The legacy model links this to spill around holes and lettering.'))
        transport_form.addRow(text('外缘漏光','Edge leak'), self.glow)
        self.glow.valueChanged.connect(self.refresh)
        self.wear=QtWidgets.QDoubleSpinBox()
        self.wear.setRange(0,100);self.wear.setDecimals(0);self.wear.setSuffix(' %');self.wear.setSingleStep(5)
        self.wear.setValue(config.sprocket_wear*100)
        self.wear.setToolTip(text('过片时齿孔受力一侧的乳剂磨损，露出片基。','Transport teeth abrade one side of each perforation, revealing the support.'))
        transport_form.addRow(text('单次过片磨损','Wear per pass'),self.wear)
        self.wear.valueChanged.connect(self.refresh)
        lettering=QtWidgets.QWidget();form=QtWidgets.QFormLayout(lettering)
        self.marks=QtWidgets.QCheckBox(literal_caption(text('厂标与识别条纹','Factory lettering & bars')));self.marks.setChecked(config.factory_marks);form.addRow(self.marks)
        self.label=QtWidgets.QLineEdit(config.stock_label);self.label.setMaxLength(32 if config.factory_composition else max(14,len(config.stock_label)));self.label.setPlaceholderText(text('英文字母与空格；留空使用材料名','English letters and spaces; blank uses the stock name'))
        self.label.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression('[A-Za-z ]*'),self.label))
        form.addRow(text('片边文字','Stock label'),self.label)
        self.template=QtWidgets.QComboBox()
        for key,zh,en in [('legacy','原布局','Legacy'),('text_code','135 · 上字下码','135 · Text above / bars below'),('code_text','135 · 上码下字','135 · Bars above / text below'),('combined','上下字码同出','Text and bars on both edges'),('cinema','电影式 · 编号与条码','Cinema-style · Number & code'),('compact','半格 · 连续厂印','Half-frame · Continuous plate'),('roll_markings','120 · 文字与批号','120 · Lettering & batch'),('text_only','黑白片 · 纯文字','Monochrome · Lettering')]:self.template.addItem(text(zh,en),key)
        from film_foundry.ui.edge_composition import TEMPLATES
        for i,title in enumerate(TEMPLATES):
            self.template.addItem(text(*title),f"free_{i}")
        self.template.setCurrentIndex(max(0,self.template.findData(config.factory_layout)));geometry_form.addRow(text('布局模板','Layout template'),self.template)
        self.batch=QtWidgets.QSpinBox();self.batch.setRange(0,4095);self.batch.setValue(config.factory_batch);form.addRow(text('批次标识','Batch identifier'),self.batch)
        self.number=QtWidgets.QSpinBox();self.number.setRange(-1,9999);self.number.setSpecialValueText(text('不打印','Off'));self.number.setValue(config.frame_number if config.frame_number is not None else -1)
        self.number.setToolTip(text('普通图片的片序标签；有胶卷身份时采用实际格号。关闭可见片号后，整批条码仍会逐格编号。','Label for ordinary images. Roll exposures use their actual frame index. Batch barcodes still advance when the visible number is off.'))
        form.addRow(text('片序号','Frame number'),self.number)
        self.direction=QtWidgets.QComboBox();self.direction.addItem('→','right');self.direction.addItem('←','left');self.direction.setCurrentIndex(max(0,self.direction.findData(config.advance_direction)))
        self.barcode=QtWidgets.QComboBox()
        for key,zh,en in [('blocks','装饰条纹 · 双轨','Decorative · Twin tracks'),('staggered_blocks','装饰条纹 · 两档粗细','Decorative · Two widths'),('paired_blocks','装饰条纹 · 密集宽窄','Decorative · Dense bars'),('code128c','Code 128 C','Code 128 C'),('legacy','旧装饰条纹','Legacy decorative bars'),('none','不打印条码','No barcode')]:self.barcode.addItem(text(zh,en),key)
        self.barcode.setCurrentIndex(self.barcode.findData(config.factory_barcode));geometry_form.addRow(text('条码编码','Barcode'),self.barcode)
        self.barcode.setToolTip(text('135式参考真实边码的同步轨与数据轨排列，只是外观模拟；等高条码只改变条宽与间隔。Code 128编码本软件的批号与片序。均不冒用注册DX或KEYKODE身份，自定义图案优先。','135-style uses the clock/data-track arrangement as a visual reference only. Equal-height styles vary widths and spacing. Code 128 encodes our batch and frame identifier. No registered DX or KEYKODE identity is claimed; custom stencils take precedence.'))
        self.seed=QtWidgets.QSpinBox();self.seed.setRange(0,2147483647);self.seed.setValue(config.factory_barcode_seed)
        form.addRow(text('图案组合号','Pattern sequence'),self.seed)
        self.shuffle=QtWidgets.QPushButton(text('换一组条码','New bar sequence'));self.shuffle.clicked.connect(self.shuffle_blocks);form.addRow(self.shuffle)
        self.seed.setToolTip(text('固定条组按组合号、批号和片序排列；同一配置保持不变。装饰条码不是标准机器码。自定义点阵优先。','Fixed bar groups are sequenced by this number, batch and frame. The result is stable. Decorative bars are not standard machine codes. Custom stencils take precedence.'))
        from film_foundry.ui.exposure_color import ExposureColor
        self.light_color=ExposureColor(config.factory_light_color_rgb);form.addRow(text('边字曝光颜色','Lettering lamp colour'),self.light_color)
        self.exposure=QtWidgets.QDoubleSpinBox();self.exposure.setRange(-4,4);self.exposure.setDecimals(2);self.exposure.setSingleStep(.25);self.exposure.setSuffix(' EV');self.exposure.setValue(config.factory_exposure_ev);form.addRow(text('边字亮度（曝光）','Lettering brightness (exposure)'),self.exposure)
        self.variation=QtWidgets.QDoubleSpinBox();self.variation.setRange(0,100);self.variation.setSuffix(' %');self.variation.setValue(config.factory_exposure_variation*100);form.addRow(text('曝光不均','Exposure variation'),self.variation)
        self.mark_type=QtWidgets.QComboBox()
        self.mark_type.addItem(text('光学掩模板印字','Optical mask printing'),'hard')
        self.mark_type.addItem(text('激光曝光 · 可调光斑','Laser exposure · adjustable spot'),'laser')
        self.mark_type.addItem(text('激光刻蚀 · 去除乳剂','Laser etching · remove emulsion'),'laser_etched')
        self.mark_type.addItem(text('油墨印刷','Ink printing'),'ink')
        self.mark_type.setCurrentIndex(self.mark_type.findData(config.factory_mark_type))
        form.addRow(text('边字成像方式','Factory marking method'),self.mark_type)
        self.ink_color=ExposureColor(config.factory_ink_transmission_rgb,ink=True)
        form.addRow(text('油墨透射色','Ink transmission colour'),self.ink_color)
        self.ink_form=form
        self.ink_color.changed.connect(self.refresh)
        self.spread=QtWidgets.QDoubleSpinBox();self.spread.setRange(0,3);self.spread.setSingleStep(.1);self.spread.setValue(config.factory_mark_spread);form.addRow(text('曝光柔边','Exposure diffusion'),self.spread)
        self.exposure.setToolTip(text('在同一材料、药浴的曝光响应前改变剂量，影响实际形成密度；不是输出透明度。曝光不均模拟厂标曝光灯的不匀，不代表局部冲洗事故。','Changes exposure before the stock/bath response, affecting formed density, not output opacity. Variation describes the factory lamp, not spatial processing accidents.'))
        self.stencil=QtWidgets.QPushButton(text('编辑厂标图案…','Edit lettering stencil…'));self.stencil.clicked.connect(self.edit_stencil);geometry_form.addRow(self.stencil)
        self.marker=QtWidgets.QComboBox()
        for key,label in [('legacy',text('原点阵箭头','Legacy dotted arrow')),('arrow','→'),('double_arrow','⇉'),('chevron','❯❯'),('triangle','▶'),('outline_triangle','▷'),('outline_pentagon',text('镂空五边形','Outline pentagon')),('none',text('仅片序，不显示方向','Frame number only'))]:self.marker.addItem(label,key)
        self.marker.setCurrentIndex(self.marker.findData(config.advance_marker_style));geometry_form.addRow(text('方向标记','Advance symbol'),self.marker)
        transport_form.addRow(text('过片方向','Film advance'),self.direction)
        from .edge_optics import EdgeOpticsControls
        self.edge_optics = EdgeOpticsControls(config.edge_optics, self.refresh)
        transport_form.addRow(self.edge_optics)
        from film_foundry.ui.control_reset import reset_button
        def position_spin(value,limit=100):
            control=QtWidgets.QDoubleSpinBox();control.setRange(-limit,limit);control.setDecimals(1);control.setSingleStep(.5);control.setSuffix(' %');control.setValue(value*100)
            reset=reset_button();reset.setToolTip(text('恢复打开时的位置','Restore original position'));reset.clicked.connect(lambda:control.setValue(value*100))
            return control,reset
        self.loading,reset=position_spin(config.loading_offset,50)
        loading_row=QtWidgets.QWidget();line=QtWidgets.QHBoxLayout(loading_row);line.setContentsMargins(0,0,0,0)
        line.addWidget(QtWidgets.QLabel(text("整体上卷偏移","Loading offset")))
        line.addWidget(self.loading)
        line.addWidget(reset)
        loading_row.setToolTip(text('沿片带移动字码、片序和齿孔；跨边界处显示相邻格标记，画面不移动。以一格宽度为100%。','Shift lettering, frame marks and perforations along the strip. Adjacent frame marks enter at the boundary; the image stays fixed. 100% is one frame width.'))
        self.align=QtWidgets.QPushButton(text('对准片格','Align to frame'))
        self.align.clicked.connect(lambda:self.loading.setValue(0))
        line.addWidget(self.align)
        self.register=QtWidgets.QPushButton(text('将旧布局转为固定厂印排版','Use registered layout for these legacy marks'))
        self.register.clicked.connect(self.register_layout);geometry_form.addRow(self.register)
        from film_foundry.ui.edge_composition import EdgeCompositionEditor
        self.composition=EdgeCompositionEditor(config.factory_composition,config)
        self.composition.canvas.photo=source_preview
        self.composition.source_size=source_size
        self.composition.active.toggled.connect(lambda on:self.marks.setChecked(True) if on else None)
        self.composition.numbersRequested.connect(lambda:self.number.setValue(1) if self.number.value()<0 else None)
        self.plate_tab = add_tab(self.composition, text("排版", "Plate"))
        add_tab(lettering, text("成像", "Printing"))
        self.transport_tab = add_tab(transport, text("过片", "Transport"))
        add_tab(legacy, text("旧布局", "Legacy"))
        self.scene = QtWidgets.QWidget()
        diagram = QtWidgets.QVBoxLayout(self.scene)
        diagram.setContentsMargins(10, 0, 0, 0)
        self.help = QtWidgets.QLabel(text("圆点调边距，方块调侵入。拖齿孔移动整排，拖孔角缩放。", "Drag circles for margins, squares for intrusion. Drag a perforation to move its row, or its corner to resize."))
        self.help.setWordWrap(True)
        diagram.addWidget(self.help)
        self.preview = EdgePlacementPreview(self.design)
        diagram.addWidget(self.preview,1)
        self.detail = QtWidgets.QCheckBox(text("放大片边细节", "Enlarge edges"))
        diagram.addWidget(self.detail)
        splitter.addWidget(self.scene)
        splitter.setStretchFactor(1,1)
        splitter.setSizes([min(345, self.width()//2), self.width()-min(345, self.width()//2)])
        self.preview_timer=QtCore.QTimer(self)
        self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(35)
        self.preview_timer.timeout.connect(self.render_preview)
        self.preview.resized.connect(self.preview_timer.start)
        self.preview.dragged.connect(self.drag_selected)
        self.preview.setToolTip(text("在画面内拖动整条片带，改变上卷偏移。", "Drag inside the image to shift the entire strip."))
        self.controls.currentChanged.connect(self.refresh)
        self.design.changed.connect(self.refresh)
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        box.addWidget(self.error)
        footer = QtWidgets.QHBoxLayout()
        box.addLayout(footer)
        footer.addWidget(loading_row)
        footer.addStretch()
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok=buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(text('确定','OK'))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(text('取消','Cancel'))
        self.composition.changed.connect(self.refresh);self.mark_type.currentIndexChanged.connect(self.refresh)
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);footer.addWidget(buttons)
        self.scaled_type.toggled.connect(self.refresh)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.enabled.toggled.connect(self.refresh);self.format.currentIndexChanged.connect(self.refresh);self.rows.currentIndexChanged.connect(self.refresh)
        self.detail.toggled.connect(self.refresh)
        self.count.valueChanged.connect(self.refresh);self.legacy_width.valueChanged.connect(self.refresh);self.marks.toggled.connect(self.refresh);self.label.textChanged.connect(self.refresh)
        self.template.currentIndexChanged.connect(self.change_template);self.batch.valueChanged.connect(self.refresh);self.number.valueChanged.connect(self.refresh);self.direction.currentIndexChanged.connect(self.refresh)
        self.barcode.currentIndexChanged.connect(self.refresh)
        self.light_color.changed.connect(self.refresh)
        self.seed.valueChanged.connect(self.refresh);self.marker.currentIndexChanged.connect(self.refresh);self.loading.valueChanged.connect(self.refresh)
        for control in (self.exposure,self.variation,self.spread):control.valueChanged.connect(self.refresh)
        from film_foundry.ui.control_reset import form_reset_buttons
        form_reset_buttons(geometry_form);form_reset_buttons(form);form_reset_buttons(transport_form)
        # Opening and accepting a preset must not create overrides from display rounding.
        self._numeric_fields = {
            name: (widget, widget.value()) for name, widget in (
                ("rebate_height_ratio", self.legacy_width), ("loading_offset", self.loading),
                ("factory_exposure_ev", self.exposure), ("factory_exposure_variation", self.variation),
                ("factory_mark_spread", self.spread), ("rebate_glow", self.glow), ("sprocket_wear", self.wear),
            )
        }
        self._initial_size = self.film_width.value(), self.film_height.value()
        self._updating = False
        self.refresh()
        self.render_preview()

    def value(self):
        if self.label.text()!=self.config.stock_label and not self.label.hasAcceptableInput():
            raise ValueError("Custom edge text requires English letters and spaces")
        result=deepcopy(self.config)
        result.enabled=self.enabled.isChecked();result.format_key=self.format.currentData();result.sprocket_rows=self.rows.currentData()
        result.formation_mode=self.mode.currentData()
        if result.format_key != self.config.format_key:
            result.transport_axis="format"
            result.factory_repeat="stock_frame"
        result.lettering_size="format_mm" if self.scaled_type.isChecked() else "legacy"
        result.sprocket_count=self.count.value() or None;result.rebate_height_ratio=self.legacy_width.value()/100
        if self.config.sprocket_count == 0 and result.sprocket_count is None and result.sprocket_rows == "none":
            result.sprocket_count = 0
            result.sprocket_rows = self.config.sprocket_rows
        result.factory_marks=self.marks.isChecked()
        if self.label.text() != self.config.stock_label:
            result.stock_label=self.label.text().strip().upper()
        template=self.template.currentData()
        result.factory_layout="text_code" if template.startswith("free_") else template
        result.factory_batch=self.batch.value()
        result.frame_number=None if self.number.value()<0 else self.number.value();result.advance_direction=self.direction.currentData()
        result.factory_barcode=self.barcode.currentData();result.factory_exposure_ev=self.exposure.value();result.factory_exposure_variation=self.variation.value()/100
        result.factory_light_color_rgb=self.light_color.value()
        result.factory_ink_transmission_rgb=self.ink_color.value()
        result.factory_barcode_seed=self.seed.value();result.loading_offset=self.loading.value()/100;result.advance_marker_style=self.marker.currentData()
        result.factory_composition=self.composition.value()
        if result.factory_composition is not None:result.strip_layout='registered_strip_v2'
        result.factory_mark_type=self.mark_type.currentData();result.factory_mark_spread=self.spread.value()
        result.rebate_glow = self.glow.value()/100
        result.sprocket_wear = self.wear.value()/100
        result.edge_optics = self.edge_optics.value()
        result.edge_design = self.design.value()
        if result.edge_design is not None:
            result.formation_mode = "native"
            result.strip_layout = "registered_strip_v2"
        result.film_size_mm = (self.film_width.value(), self.film_height.value()) if self.size_active.isChecked() else None
        if self.config.film_size_mm is not None and result.film_size_mm == self._initial_size:
            result.film_size_mm = self.config.film_size_mm
        for name, (widget, initial) in self._numeric_fields.items():
            if widget.value() == initial:
                setattr(result, name, getattr(self.config, name))
        return result

    def apply_edge_style(self, key):
        """Populate editable controls from one complete strip design."""
        if key is None:
            return
        style = apply_edge_style(self.value(), key)
        self._updating = True
        try:
            self.style_combo.setCurrentIndex(0)
            self._plain_edge_plate = self._original_mode = None
            self.config = style
            self.composition.config = style
            self.enabled.setChecked(True)
            self.other_half.setChecked(False)
            self.detail.setChecked(False)
            self.format.setCurrentIndex(self.format.findData(style.format_key))
            self.mode.setCurrentIndex(self.mode.findData(style.formation_mode))
            self.rows.setCurrentIndex(self.rows.findData(style.sprocket_rows))
            self.count.setValue(style.sprocket_count or 0)
            self.legacy_width.setValue(100*style.rebate_height_ratio)
            self.design.set_design(style.edge_design)
            self.design.select("top")
            self.loading.setValue(100*style.loading_offset)
            self.wear.setValue(100*style.sprocket_wear)
            self.glow.setValue(100*style.rebate_glow)
            self.edge_optics.set_value(style.edge_optics)
            self.marks.setChecked(True)
            with QtCore.QSignalBlocker(self.template):
                self.template.setCurrentIndex(self.template.findData(style.factory_layout))
            self.barcode.setCurrentIndex(self.barcode.findData(style.factory_barcode))
            self.number.setValue(style.frame_number)
            self.mark_type.setCurrentIndex(self.mark_type.findData(style.factory_mark_type))
            self.light_color.set_value(style.factory_light_color_rgb)
            self.exposure.setValue(style.factory_exposure_ev)
            self.variation.setValue(100*style.factory_exposure_variation)
            self.spread.setValue(style.factory_mark_spread)
            self.composition.replace_plate(style.factory_composition)
            self._numeric_fields = {k: (w, w.value()) for k, (w, _) in self._numeric_fields.items()}
            self._initial_size = self.film_width.value(), self.film_height.value()
            if self.controls.currentIndex() != self.plate_tab:
                self.controls.setCurrentIndex(self.geometry_tab)
        finally:
            self._updating = False
        self.refresh()

    def apply_style(self, key):
        if key is None:
            return
        self._updating = True
        try:
            self.styles.setCurrentIndex(0)
            self.enabled.setChecked(True)
            self.design.set_design(reference_designs()[key])
            self.design.select("top")
            self.controls.setCurrentIndex(self.geometry_tab)
            self.detail.setChecked(False)
            if self._plain_edge_plate is not None and self.composition.value() == self._plain_edge_plate:
                self.composition.active.setChecked(False)
            self._plain_edge_plate = None
            if (key == "invasive" and self.marks.isChecked() and not self.composition.active.isChecked()
                    and not self.config.factory_pattern_top and not self.config.factory_pattern_bottom):
                # Leave a clean lower margin without adding frame numbers or replacing a custom plate.
                self._plain_edge_plate = {"version": 2, "font": "print_sans", "bottom": [],
                                          "top": [["text", 60, 45, 265, 245, ""]]}
                self.composition.replace_plate(self._plain_edge_plate)
        finally:
            self._updating = False
        self.refresh()

    def shuffle_blocks(self):
        import secrets
        self.seed.setValue((self.seed.value()+1+secrets.randbelow(2147483646))%2147483648)

    def drag_selected(self, distance):
        if self.enabled.isChecked():
            self.loading.setValue(self.loading.value()+distance*100)

    def register_layout(self):
        self.config.strip_layout='registered_strip_v2'
        self.config.factory_offset_top=self.config.factory_offset_bottom=self.config.advance_marker_offset=(0.,0.)
        self.refresh()

    def change_template(self,*_):
        self.composition.active.setChecked(False)
        self.register_layout()
        self.config.factory_pattern_top='';self.config.factory_pattern_bottom=''
        self.config.factory_pattern_linked=False
        key=self.template.currentData()
        if key!='legacy':
            self.barcode.setCurrentIndex(self.barcode.findData('none' if key in ('text_only','roll_markings') else 'code128c' if key=='cinema' else 'blocks'))
            self.format.setCurrentIndex(self.format.findData('120' if key=='roll_markings' else 'half_frame' if key=='compact' else '135'))
            self.legacy_width.setValue(8 if key=='roll_markings' else 23)
            self.mark_type.setCurrentIndex(self.mark_type.findData("laser"))
            self.spread.setValue(.65);self.variation.setValue(18)
        if self.number.value()<0:self.number.setValue(1)
        if key.startswith("free_"):
            self.marks.setChecked(True)
            self.composition.use_template(int(key[5:])+1)
            self.controls.setCurrentIndex(self.plate_tab)
        self.refresh()

    def refresh(self,*_):
        if self._updating:
            return
        enabled = self.enabled.isChecked()
        free = self.design.active.isChecked()
        self.controls.setEnabled(enabled)
        self.scene.setEnabled(enabled)
        self.loading.parentWidget().setEnabled(enabled)
        self.scene.setVisible(self.controls.currentIndex() != self.plate_tab)
        if free and self._original_mode is None:
            self._original_mode = self.mode.currentIndex()
            with QtCore.QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.mode.findData("native"))
        elif not free and self._original_mode is not None:
            with QtCore.QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self._original_mode)
            self._original_mode = None
        self.mode.setEnabled(not free)
        self.legacy_width.setEnabled(not free)
        self.film_width.setEnabled(self.size_active.isChecked())
        self.film_height.setEnabled(self.size_active.isChecked())
        self.help.setVisible(not self.detail.isChecked())
        self.register.setVisible(self.config.strip_layout=='frame_layout_v1')
        format_key = self.format.currentData()
        compatible = format_key == "135"
        item = self.mode.model().item(self.mode.findData("sprocket_panorama"))
        item.setEnabled(compatible)
        if not compatible and self.mode.currentData()=="sprocket_panorama":
            with QtCore.QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.mode.findData("attached"))
        transport = self.edge_optics.value() is not None
        self.mode.model().item(self.mode.findData("attached")).setEnabled(not transport)
        if transport and self.mode.currentData() == "attached":
            with QtCore.QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.mode.findData("native"))
        holes=not free and format_key not in ("120","6x4.5","6x6","6x7","6x9")
        self.rows.setEnabled(holes);self.count.setEnabled(holes and self.rows.currentData()!='none')
        has_holes = (any(s["count"] and (s["margin"] or s["intrusion"]) for s in self.design.edges.values())
                     if free else holes and self.rows.currentData() != "none")
        self.wear.setEnabled(has_holes)
        self.edge_optics.set_context(has_holes, self.marks.isChecked() and self.mark_type.currentData() in ("hard", "laser"))
        self.label.setEnabled(self.marks.isChecked());self.stencil.setEnabled(self.marks.isChecked())
        blocks=self.barcode.currentData() in ('blocks','staggered_blocks','paired_blocks')
        self.seed.setEnabled(blocks);self.shuffle.setEnabled(blocks)
        from film_foundry.core.film_border import validate_film_border_config
        for lamp_control in (self.light_color,self.exposure,self.variation):
            lamp_control.setEnabled(self.mark_type.currentData() in ('hard','laser'))
        self.ink_form.setRowVisible(self.ink_color,self.mark_type.currentData()=='ink')
        self.label.setMaxLength(32 if self.composition.active.isChecked() else max(14,len(self.label.text())))
        self.spread.setEnabled(self.mark_type.currentData()=='laser')
        try:
            config = self.value()
            validate_film_border_config(self._preview_number(config))
        except ValueError as exc:
            self.preview_timer.stop()
            self.error.setText(str(exc))
            self.error.show()
            self.ok.setEnabled(False)
            return
        self.error.hide()
        self.ok.setEnabled(True)
        if not free and self.sender() in (self.format, self.count, self.legacy_width, self.rows, self.mode):
            with QtCore.QSignalBlocker(self.design):
                self.design.set_design(from_border(config), active=False)
        self.other_half.setVisible(format_key=="half_frame")
        if self.sender() is self.controls or self.sender() is self.enabled:
            self.render_preview()
        elif not self.preview_timer.isActive():
            self.preview_timer.start()

    def _preview_number(self, config):
        """The focused photo's number never replaces the starting number in the draft."""
        from film_foundry.app.frame_batch import numbered_border
        if self.frame_settings is not None:
            index, _, actual = self.frame_settings
            return numbered_border(config, index if actual is None else actual, actual_slot=actual is not None)
        if config.frame_number is None and config.strip_frame_index is None:
            return numbered_border(config, 1)
        return config

    def render_preview(self):
        self.preview_timer.stop()
        if not self.ok.isEnabled():
            return
        from film_foundry.core.film_border import resolve_film_border_layout, vertical_transport
        from film_foundry.core.formed_film_border import _strip_fields, REBATE_STRAY_RGB
        from film_foundry.core.source_image import bind_border_fields
        import numpy as np
        config = self._preview_number(bind_border_fields(self.value(), self.source_path))
        format_key = config.format_key
        panorama = config.formation_mode == "sprocket_panorama"
        if config.rebate_pattern_seed is None:
            # The diagram uses a stable sample. The actual exposure binds the frame identity.
            config.rebate_pattern_seed=0
        if format_key=="half_frame" and self.other_half.isChecked():
            from dataclasses import replace
            index=config.frame_number if config.frame_number is not None else config.strip_frame_index
            if index is None:
                index=1
            neighbor=min(9999,index+1) if index%2 else max(0,index-1)
            config=replace(config,frame_number=neighbor if config.frame_number is not None else None,
                           strip_frame_index=neighbor,frame_data=None)
        if self.controls.currentIndex() == self.plate_tab:
            self.composition.canvas.set_context(config)
            return
        dims={"half_frame":(240,320),"120":(240,240),"6x6":(240,240),"6x4.5":(249,336),"6x7":(240,294),"6x9":(240,354),"110":(208,272)}
        h,w=dims.get(format_key,(224,360) if panorama else (240,360))
        if self.source_size:
            sw,sh=self.source_size
            h,w=sh,sw
        ratio=self.preview.devicePixelRatioF()
        target=(self.preview.size()-QtCore.QSize(16,16)).expandedTo(QtCore.QSize(4,4))*ratio
        if self.detail.isChecked() and config.enabled:
            scale=min(1600/max(w,h),max(target.width(),target.height())/max(w,h))
        else:
            scale=min(1600/max(w,h),target.width()/w,target.height()/h)
        h,w=max(3,round(h*scale)),max(3,round(w*scale))
        self.vertical=vertical_transport(config,w,h)
        self.design.set_vertical(self.vertical)
        sides = ([text('左右两侧','Both sides'),text('仅右侧','Right only'),text('仅左侧','Left only')] if self.vertical
                 else [text('上下两侧','Both sides'),text('仅上侧','Top only'),text('仅下侧','Bottom only')])
        for index,label in enumerate(sides):
            self.rows.setItemText(index,label)
        self.direction.setItemText(0,'↓' if self.vertical else '→')
        self.direction.setItemText(1,'↑' if self.vertical else '←')
        layout=resolve_film_border_layout(config,(h,w),strip_coordinates=True)
        if not layout:
            self.preview.plan = None
            self.preview.setText(text("勾选「形成片边」或选一个官方样式开始设计。",
                                      "Enable edges or choose a preset to start designing."))
            return
        width,height = layout.canvas_size
        top,bottom = layout.edge_rows
        pixels = np.full((height, width, 3), (.50,.29,.13), np.float32)
        _, y, _, length = layout.image_rect
        gate = pixels if panorama else pixels[y:y+length]
        gate[:] = .28
        photo = self.composition.canvas.photo
        if photo is not None and not photo.isNull():
            th, tw = gate.shape[:2]
            key = (photo.cacheKey(), th, tw, self.vertical)
            if self._photo_key != key:
                self._photo = photo.toImage().scaled(th if self.vertical else tw, tw if self.vertical else th,
                        QtCore.Qt.AspectRatioMode.IgnoreAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation
                ).convertToFormat(QtGui.QImage.Format.Format_RGB888)
                self._photo_key = key
            image = self._photo
            raw = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(),image.bytesPerLine())
            rgb = raw[:, :image.width()*3].reshape(image.height(), image.width(), 3)
            np.multiply(np.rot90(rgb) if self.vertical else rgb, np.float32(1/255), out=gate)
        if top+bottom:
            label = config.stock_label[:32 if config.factory_composition else 14] or 'FILM FOUNDRY'
            if config.edge_optics is not None:
                from film_foundry.core.edge_optics import transport_fields
                from film_foundry.core.native_film_strip import bands
                marks, holes, light, rows = transport_fields(config, layout, label)
                for destination, belt in bands(height, rows):
                    pixels[destination] *= np.exp((-1.6/1.8)*light[belt])
                glow = None
            else:
                marks, holes, glow = _strip_fields(config, layout, label, with_glow=True)
            strip = np.concatenate((pixels[:top], pixels[height-bottom:]))
            if config.factory_mark_type=='laser_etched':
                strip += marks[...,None]*(np.array([.90,.87,.80],np.float32)-strip)
            elif config.factory_mark_type=='ink':
                strip *= 1-marks[...,None]*(1-np.asarray(config.factory_ink_transmission_rgb, np.float32))
            elif config.edge_optics is None:
                exposure=marks*2.**config.factory_exposure_ev
                strip *= np.exp(-1.6*exposure[...,None]*np.asarray(config.factory_light_color_rgb,np.float32))
            if glow is not None:
                strip *= np.exp(-glow[...,None]*config.rebate_glow*REBATE_STRAY_RGB)
            from film_foundry.core.formed_film_border import sprocket_wear_field
            wear=sprocket_wear_field(config,holes,edge_rows=layout.edge_rows,layout=layout)
            if wear is not None:
                strip += wear[...,None]*(np.array([.90,.87,.80],np.float32)-strip)
            strip=strip*(1-holes[...,None])+holes[...,None]*.96
            pixels[:top] = strip[:top]
            pixels[height-bottom:] = strip[top:]
            if self.detail.isChecked():
                # Invasive perforations already include part of the gate in the upper edge.
                centre = pixels[top:height-bottom]
                pixels=np.concatenate((strip[:top], centre[:max(2,(top+bottom)//16)], strip[top:]))
        if self.vertical:
            pixels=np.rot90(pixels,-1)
        pixels=np.ascontiguousarray(np.clip(pixels*255,0,255),dtype=np.uint8)
        image=QtGui.QImage(pixels.data,pixels.shape[1],pixels.shape[0],pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy()
        pixmap=QtGui.QPixmap.fromImage(image).scaled(target,QtCore.Qt.AspectRatioMode.KeepAspectRatio,QtCore.Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        self.preview.set_plan(pixmap, self.vertical, None if self.detail.isChecked() else layout, config)

    def edit_stencil(self):
        from film_foundry.ui.edge_mark_editor import EdgeMarkEditor
        self.child=EdgeMarkEditor(self.value(),self)
        self.child.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        def apply():
            self.child.apply_to(self.config)
            self.mark_type.setCurrentIndex(self.mark_type.findData(self.config.factory_mark_type))
            self.spread.setValue(self.config.factory_mark_spread)
            self.refresh()
        self.child.accepted.connect(apply);self.child.open()
