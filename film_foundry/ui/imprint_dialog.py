"""Small transactional date-back typography and position editor."""
from copy import deepcopy
import numpy as np
from film_foundry.ui.qt import QtCore,QtGui,QtWidgets
from film_foundry.ui.curve_editor import text


class PositionPreview(QtWidgets.QLabel):
    moved=QtCore.Signal(float,float)
    orientation = 1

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
        super().__init__(parent);self.config=deepcopy(config);self.setWindowTitle(text('画面打印设置','Picture imprint settings'))
        available=self.screen().availableGeometry()
        self.resize(min(620,available.width()),min(660,available.height()-48))
        box=QtWidgets.QVBoxLayout(self);form=QtWidgets.QFormLayout();box.addLayout(form)
        self.method=QtWidgets.QComboBox()
        from film_foundry.ui.workflow_text import imprint_style_labels
        from film_foundry.ui.i18n import tr
        for key, label in imprint_style_labels().items():
            self.method.addItem(label,key)
        self.method.setCurrentIndex(self.method.findData(config.imprint_style))
        form.addRow(tr('label.imprint_style'),self.method)
        self.original=QtWidgets.QPushButton(text('使用原版激光点阵','Use original laser dots'))
        self.original.clicked.connect(self.original_laser)
        form.addRow(self.original)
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
        box.addWidget(self.preview,1)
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
        for control in (self.scale,self.x,self.y,self.exposure):control.valueChanged.connect(self.refresh)
        from film_foundry.ui.control_reset import form_reset_buttons
        form_reset_buttons(form)
        self.refresh()

    def value(self):
        result=deepcopy(self.config);result.imprint_style=self.method.currentData();result.imprint_font=self.font.currentData();result.imprint_scale=self.scale.value()
        result.imprint_position_xy=(self.x.value()/100,self.y.value()/100) if self.free.isChecked() else None
        result.imprint_light_color_rgb=self.light_color.value();result.imprint_exposure_ev=self.exposure.value()
        result.imprint_gate_locked=self.lock_gate.isChecked()
        return result

    def move(self,x,y):
        self.free.setChecked(True);self.x.setValue(x*100);self.y.setValue(y*100)

    def original_laser(self):
        self.method.setCurrentIndex(self.method.findData('laser_dot'))
        self.font.setCurrentIndex(self.font.findData('legacy'))
        self.light_color.set_value(None)

    def reset(self):
        self.lock_gate.setChecked(self.config.imprint_gate_locked)
        self.method.setCurrentIndex(self.method.findData(self.config.imprint_style))
        self.font.setCurrentIndex(self.font.findData(self.config.imprint_font));self.scale.setValue(self.config.imprint_scale)
        position=self.config.imprint_position_xy or (.045,.014 if self.config.imprint_side=='top' else .986)
        self.x.setValue(position[0]*100);self.y.setValue(position[1]*100);self.free.setChecked(self.config.imprint_position_xy is not None)
        self.light_color.set_value(self.config.imprint_light_color_rgb);self.exposure.setValue(self.config.imprint_exposure_ev)

    def refresh(self,*_):
        self.x.setEnabled(self.free.isChecked());self.y.setEnabled(self.free.isChecked())
        from film_foundry.core.film_border import _render_imprint_mask,imprint_exposure_rgb,imprint_orientation
        from film_foundry.core.color import linear_to_srgb
        config=self.value()
        config.imprint_source_orientation=self.source_orientation
        w,h=self.sample_size
        self.preview.orientation=imprint_orientation(config,w,h)
        if not (config.imprint_text or config.imprint_time):config.imprint_text='2026.11.10'
        if config.imprint_style=='none':
            pixels=np.full((h,w,3),38,dtype=np.uint8)
            image=QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy()
            self.preview.set_sample(image)
            return
        lamp=deepcopy(config);lamp.imprint_light_color_rgb=None;lamp.imprint_exposure_ev=0
        color=imprint_exposure_rgb(lamp)
        self.light_color.default=tuple(color/color.max())
        self.light_color.refresh()
        mask=_render_imprint_mask((h,w),config)
        pixels=np.ascontiguousarray(np.clip(linear_to_srgb(.02+mask[...,None]*imprint_exposure_rgb(config)*.16)*255,0,255),dtype=np.uint8)
        image=QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy();self.preview.set_sample(image)
