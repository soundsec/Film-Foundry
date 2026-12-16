"""Small transactional date-back typography and position editor."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
import numpy as np
from film_foundry.core.imprint_optics import DEFAULTS, LIMITS, MODEL, laser_styles, render_laser
from film_foundry.ui.qt import QtCore,QtGui,QtWidgets
from film_foundry.ui.curve_editor import text


class ImprintSample(QtWidgets.QLabel):
    def set_exposure(self,mask,lamp):
        from film_foundry.core.color import linear_to_srgb
        linear=.02+mask[...,None]*lamp*.16
        pixels=np.ascontiguousarray(np.clip(linear_to_srgb(linear)*255,0,255),dtype=np.uint8)
        self.set_sample(QtGui.QImage(pixels.data,pixels.shape[1],pixels.shape[0],pixels.strides[0],QtGui.QImage.Format.Format_RGB888))

    def set_sample(self,image):
        self.sample = QtGui.QPixmap.fromImage(image)
        self.fit_sample()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_sample()

    def fit_sample(self):
        if hasattr(self, 'sample'):
            self.setPixmap(self.sample.scaled(self.size(),QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                              QtCore.Qt.TransformationMode.SmoothTransformation))


class PositionPreview(ImprintSample):
    moved=QtCore.Signal(float,float)
    orientation = 1

    def mousePressEvent(self,event):self.move_at(event)
    def mouseMoveEvent(self,event):
        if event.buttons() & QtCore.Qt.MouseButton.LeftButton:self.move_at(event)
    def move_at(self,event):
        image = self.pixmap()
        if image is None or image.isNull():return
        w,h = image.width(),image.height()
        x = (event.position().x() - (self.width()-w)/2)/w
        y = (event.position().y() - (self.height()-h)/2)/h
        if not (0<=x<=1 and 0<=y<=1):return
        positions = ((x,y),(1-x,y),(1-x,1-y),(x,1-y),(y,x),(y,1-x),(1-y,1-x),(1-y,x))
        self.moved.emit(*positions[self.orientation-1])


class ImprintDialog(QtWidgets.QDialog):
    def __init__(self,config,parent=None,*,source_path=None):
        super().__init__(parent);self.config=deepcopy(config);self.setWindowTitle(text('片内打印 · 激光与日期','Picture imprint · laser and date'))
        available=self.screen().availableGeometry()
        self.resize(min(940,available.width()-32),min(740,available.height()-48))
        self._loading=False
        box=QtWidgets.QVBoxLayout(self)
        body=QtWidgets.QHBoxLayout()
        box.addLayout(body,1)
        scroll=QtWidgets.QScrollArea()
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        fields=QtWidgets.QWidget()
        form=QtWidgets.QFormLayout(fields)
        form.setContentsMargins(0,0,10,0)
        scroll.setWidget(fields)
        body.addWidget(scroll)
        self.method=QtWidgets.QComboBox()
        from film_foundry.ui.workflow_text import imprint_style_labels,imprint_side_labels
        from film_foundry.ui.i18n import tr
        for key, label in imprint_style_labels().items():
            self.method.addItem(label,key)
        self.method.setCurrentIndex(self.method.findData(config.imprint_style))
        form.addRow(tr('label.imprint_style'),self.method)
        self.templates=QtWidgets.QComboBox()
        self.templates.addItem(text('选用版式…','Apply a style…'), None)
        for key, zh, en in (
                ('record','右下 · 细字记录','Fine record · lower right'),
                ('matrix','左下 · 分立点列','Discrete dots · lower left'),
                ('digital','右下 · 数码日期','Digital date · lower right'),
                ('caption','上中 · 连续题注','Continuous caption · top centre')):
            self.templates.addItem(text(zh,en), key)
        self.templates.setToolTip(text('保留打印文字、时间、颜色与曝光量。','Keeps your text, date, colour and exposure.'))
        form.addRow(text('激光版式','Laser styles'),self.templates)
        self.original=QtWidgets.QPushButton(text('使用原版激光点阵','Use original laser dots'))
        self.original.clicked.connect(self.original_laser)
        form.addRow(self.original)
        self.content=QtWidgets.QLineEdit(config.imprint_text)
        self.time=QtWidgets.QLineEdit(config.imprint_time)
        self.side=QtWidgets.QComboBox()
        for key,label in imprint_side_labels().items():
            self.side.addItem(label,key)
        self.side.setCurrentIndex(self.side.findData(config.imprint_side))
        form.addRow(tr('label.imprint_text'),self.content)
        form.addRow(tr('label.imprint_time'),self.time)
        self.optics=QtWidgets.QGroupBox(text('有限光斑与走片','Finite spot and film travel'))
        self.optics.setCheckable(True)
        self.optics.setToolTip(text('关闭后沿用原版点阵。光裙分走每个光点的部分曝光量。走片量是一次发光期间胶片的位移。',
                                    'Switch off for the original dot raster. The halo receives part of each pulse. Film travel is the distance moved during one pulse.'))
        spot=QtWidgets.QFormLayout(self.optics)
        self.optics_fields={}
        for key, zh, en, decimals, step in (
                ('pitch_um','点列间距','Dot pitch',2,5),
                ('core_fwhm_um','核心半高全宽','Core FWHM',2,5),
                ('skirt_fraction','光裙曝光占比','Halo energy',2,1),
                ('skirt_ratio','光裙宽度倍率','Halo width',2,.25),
                ('feed_um','单次走片量','Travel per pulse',2,5)):
            control=QtWidgets.QDoubleSpinBox()
            factor=100 if key=='skirt_fraction' else 1
            control.setDecimals(decimals)
            control.setRange(*(n*factor for n in LIMITS[key]))
            control.setSingleStep(step)
            control.setSuffix({'skirt_fraction':' %','skirt_ratio':' ×'}.get(key,' µm'))
            control.setKeyboardTracking(False)
            self.optics_fields[key]=control
            spot.addRow(text(zh,en),control)
        self._set_optics(config.imprint_optics)
        form.addRow(self.optics)
        form.addRow(tr('label.imprint_side'),self.side)
        self.font=QtWidgets.QComboBox()
        for key,zh,en in [('seven_segment_narrow','七段数码管 · 微缝','Seven segment · narrow gap'),('seven_segment_open','七段数码管 · 宽缝','Seven segment · wide gap'),('dot_matrix','点阵显示','Dot matrix'),('legacy','原机背字形','Original date-back face')]:self.font.addItem(text(zh,en),key)
        if config.imprint_font=='seven_segment':
            self.font.addItem(text('七段数码管 · 旧字模','Seven segment · original plate'),'seven_segment')
        self.font.setCurrentIndex(max(0,self.font.findData(config.imprint_font)));form.addRow(text('字形','Typeface'),self.font)
        self.scale=QtWidgets.QDoubleSpinBox();self.scale.setRange(.25,3);self.scale.setSingleStep(.05);self.scale.setValue(config.imprint_scale);form.addRow(text('字号比例','Type size'),self.scale)
        from film_foundry.ui.exposure_color import ExposureColor
        from film_foundry.core.film_border import imprint_exposure_rgb
        lamp=deepcopy(config);lamp.imprint_light_color_rgb=None;lamp.imprint_exposure_ev=0
        if lamp.imprint_style=='none':lamp.imprint_style='optical_amber'
        color=imprint_exposure_rgb(lamp);color=color/max(float(color.max()),1e-6)
        self.light_color=ExposureColor(config.imprint_light_color_rgb,default=tuple(color),optional=True)
        form.addRow(text('打印曝光颜色','Imprint lamp colour'),self.light_color)
        self.exposure=QtWidgets.QDoubleSpinBox();self.exposure.setRange(-4,4);self.exposure.setDecimals(2);self.exposure.setSingleStep(.25);self.exposure.setSuffix(' EV');self.exposure.setValue(config.imprint_exposure_ev)
        self.exposure.setToolTip(text('每增加1 EV，打印光剂量翻倍；最终明暗取决于材料极性与冲洗。','Each +1 EV doubles imprint exposure; final tone depends on the stock polarity and processing.'))
        form.addRow(text('打印亮度（曝光）','Imprint brightness (exposure)'),self.exposure)
        self.lock_gate=QtWidgets.QCheckBox(text('日期与文字固定在片门上','Fix date and text to the film gate'))
        self.lock_gate.setChecked(config.imprint_gate_locked)
        self.lock_gate.setToolTip(text('横拍和竖拍时，打印位置和字向随相机一起转动。关闭后按显示画面定位。',
                                       'The imprint turns with the camera. Switch off to position it in the displayed image.'))
        form.addRow(self.lock_gate)
        self.free=QtWidgets.QCheckBox(text('自由位置','Free position'));self.free.setChecked(config.imprint_position_xy is not None);form.addRow(self.free)
        self.x=QtWidgets.QDoubleSpinBox();self.y=QtWidgets.QDoubleSpinBox()
        position=config.imprint_position_xy or (.045,.014 if config.imprint_side=='top' else .986)
        for control,value,zh,en in ((self.x,position[0],'水平位置','Horizontal'),(self.y,position[1],'垂直位置','Vertical')):
            control.setRange(0,100);control.setDecimals(1);control.setSuffix(' %');control.setValue(value*100);form.addRow(text(zh,en),control)
        self.preview=PositionPreview()
        self.preview.setMinimumHeight(110)
        self.preview.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Expanding)
        self.preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.preview.setToolTip(text('拖动设置位置。示意图显示打印范围，实际色调由曝光与冲洗决定。','Drag to position. The diagram shows placement; exposure and development determine the actual tone.'))
        placement=QtWidgets.QVBoxLayout()
        placement.addWidget(self.preview,1)
        self.proof_label=QtWidgets.QLabel()
        self.proof_label.setWordWrap(True)
        self.proof=ImprintSample()
        self.proof.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.proof.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
        self.proof.setFixedHeight(124)
        placement.addWidget(self.proof_label)
        placement.addWidget(self.proof)
        self.hint=QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        placement.addWidget(self.hint)
        body.addLayout(placement,1)
        self.source_orientation=1
        width,height=(3,4) if config.format_key in ('half_frame','6x4.5') else (3,2)
        if source_path:
            from film_foundry.core.io_utils import probe_image_dimensions
            from film_foundry.core.source_image import source_imprint_orientation
            try:
                width,height=probe_image_dimensions(source_path)
                self.source_orientation=source_imprint_orientation(source_path)
            except (OSError,ValueError,RuntimeError):
                pass
        ratio=560/max(width,height,1)
        self.sample_size=max(1,round(width*ratio)),max(1,round(height*ratio))
        self.preview.moved.connect(self.move)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel|QtWidgets.QDialogButtonBox.StandardButton.Reset);box.addWidget(buttons)
        for action,zh,en in (('Ok','确定','OK'),('Cancel','取消','Cancel'),('Reset','还原','Reset')):
            buttons.button(getattr(QtWidgets.QDialogButtonBox.StandardButton,action)).setText(text(zh,en))
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Reset).clicked.connect(self.reset)
        self.method.currentIndexChanged.connect(self.refresh);self.font.currentIndexChanged.connect(self.refresh);self.free.toggled.connect(self.refresh)
        self.light_color.changed.connect(self.refresh)
        self.lock_gate.toggled.connect(self.refresh)
        self.content.textChanged.connect(self.refresh)
        self.time.textChanged.connect(self.refresh)
        self.side.currentIndexChanged.connect(self.refresh)
        self.templates.currentIndexChanged.connect(self.apply_style)
        self.optics.toggled.connect(self.refresh)
        for control in (self.scale,self.x,self.y,self.exposure,*self.optics_fields.values()):control.valueChanged.connect(self.refresh)
        from film_foundry.ui.control_reset import form_reset_buttons
        form_reset_buttons(form,exclude=(self.templates,))
        form_reset_buttons(spot)
        scroll.setMinimumWidth(min(fields.sizeHint().width()+24,available.width()//2))
        self.refresh()

    def value(self, border=None):
        # The preview may use an inferred gate. Only the lamp and lettering
        # belong to this editor, never the transport or paired-frame state.
        return replace(self.config if border is None else border,
                       imprint_style=self.method.currentData(), imprint_font=self.font.currentData(),
                       imprint_text=self.content.text(), imprint_time=self.time.text(),
                       imprint_side=self.side.currentData(), imprint_scale=self.scale.value(),
                       imprint_optics=self.optics_value(),
                       imprint_position_xy=(self.x.value()/100,self.y.value()/100) if self.free.isChecked() else None,
                       imprint_light_color_rgb=self.light_color.value(), imprint_exposure_ev=self.exposure.value(),
                       imprint_gate_locked=self.lock_gate.isChecked())

    @contextmanager
    def _batch_controls(self):
        self._loading=True
        try:
            yield
        finally:
            self._loading=False
            self.refresh()

    def _set_optics(self,settings):
        self.optics.setChecked(settings is not None)
        for key,control in self.optics_fields.items():
            control.setValue((settings or DEFAULTS)[key]*(100 if key=='skirt_fraction' else 1))

    def optics_value(self):
        if not self.optics.isChecked():
            return None
        values={key:control.value() for key,control in self.optics_fields.items()}
        values['skirt_fraction']/=100
        return dict(model=MODEL,**values)

    def apply_style(self,index):
        key=self.templates.itemData(index)
        if key is None:
            return
        with self._batch_controls():
            self._set_plate(replace(self.value(),**laser_styles()[key]))
            self.templates.setCurrentIndex(0)

    def move(self,x,y):
        with self._batch_controls():
            self.free.setChecked(True);self.x.setValue(x*100);self.y.setValue(y*100)

    def original_laser(self):
        with self._batch_controls():
            self.method.setCurrentIndex(self.method.findData('laser_dot'))
            self.font.setCurrentIndex(self.font.findData('legacy'))
            self.optics.setChecked(False)
            self.light_color.set_value(None)

    def _set_plate(self,config):
        self._set_optics(config.imprint_optics)
        self.side.setCurrentIndex(self.side.findData(config.imprint_side))
        self.lock_gate.setChecked(config.imprint_gate_locked)
        self.method.setCurrentIndex(self.method.findData(config.imprint_style))
        self.font.setCurrentIndex(self.font.findData(config.imprint_font));self.scale.setValue(config.imprint_scale)
        position=config.imprint_position_xy or (.045,.014 if config.imprint_side=='top' else .986)
        self.x.setValue(position[0]*100);self.y.setValue(position[1]*100);self.free.setChecked(config.imprint_position_xy is not None)

    def reset(self):
        with self._batch_controls():
            self.content.setText(self.config.imprint_text)
            self.time.setText(self.config.imprint_time)
            self._set_plate(self.config)
            self.light_color.set_value(self.config.imprint_light_color_rgb);self.exposure.setValue(self.config.imprint_exposure_ev)

    def refresh(self,*_):
        if self._loading:return
        self.x.setEnabled(self.free.isChecked());self.y.setEnabled(self.free.isChecked())
        self.side.setEnabled(not self.free.isChecked())
        from film_foundry.core.film_border import _render_imprint_mask,imprint_exposure_rgb,imprint_orientation,edge_imprint_label
        config=self.value()
        config.imprint_source_orientation=self.source_orientation
        w,h=self.sample_size
        self.preview.orientation=imprint_orientation(config,w,h)
        laser=config.imprint_style=='laser_dot'
        self.optics.setVisible(laser)
        detail=laser and self.optics.isChecked()
        self.proof_label.setVisible(detail)
        self.proof.setVisible(detail)
        if detail:
            from film_foundry.core.film_border import _imprint_font,vertical_transport
            label=edge_imprint_label(config)
            self.proof_label.setText(text('光斑局部 · 片门字向','Pulse detail · plate orientation') if label else
                                     text('光斑示例 · 示例数字不会打印','Pulse sample · sample digits are not printed'))
            vertical=vertical_transport(config,w,h) != (self.preview.orientation>=5)
            mask=render_laser((h,w),config,label or '12-31',_imprint_font,vertical=vertical,detail=True)
            self.proof.set_exposure(mask,imprint_exposure_rgb(config))
        if config.imprint_style=='none' or not edge_imprint_label(config):
            self.hint.setText(text('请选择打印光源。','Choose an imprint lamp.') if config.imprint_style=='none'
                              else text('输入文字或时间后才会打印。','Enter text or a date to print.'))
            pixels=np.full((h,w,3),38,dtype=np.uint8)
            image=QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy()
            self.preview.set_sample(image)
            return
        self.hint.setText(text('拖动画面定位。回到片材制备查看冲扫小样。','Drag to position. See the processed preview in Film preparation.'))
        lamp=deepcopy(config);lamp.imprint_light_color_rgb=None;lamp.imprint_exposure_ev=0
        color=imprint_exposure_rgb(lamp)
        self.light_color.default=tuple(color/color.max())
        self.light_color.refresh()
        mask=_render_imprint_mask((h,w),config)
        self.preview.set_exposure(mask,imprint_exposure_rgb(config))
