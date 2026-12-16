"""Embeddable diagnostic preview; worker owns the session, never GUI state."""
import copy
from time import perf_counter
import numpy as np

from film_foundry.ui.i18n import tr
from film_foundry.ui.preview_worker import PreviewWorker
from film_foundry.app.preview_session import PreviewSession
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.curve_editor import text


class MaterialPreview(QtWidgets.QWidget):
    def __init__(self, config_provider, parent=None, *, renderer=None, photo=None, photo_seed_offset=None, adjustable_size=False):
        super().__init__(parent)
        self.config_provider = config_provider
        self.photo = photo
        self.photo_seed_offset = photo_seed_offset
        self.session = renderer if renderer is not None else PreviewSession()
        self.worker=PreviewWorker(self,'material-preview',self._ready)
        self.generation = 0
        self.busy = False
        self.pending = None
        self.frames = None
        self.pixmap = None
        layout = QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        row = QtWidgets.QHBoxLayout()
        self.target = QtWidgets.QComboBox()
        for key,zh,en in [('color24','24 色测试卡','24 colour swatches'),('grayscale','灰阶 / 黑白位','Grayscale / endpoints'),('edges','边缘 / 分辨率','Edges / resolution')]:
            self.target.addItem(text(zh,en),key)
        self.target.addItem(tr("target.rgb1024"), "rgb1024")
        if photo is not None:
            self.target.insertItem(1,text('来源照片（第一张）','Source photograph (first)'), 'photo')
        self.target.setToolTip(text('合成 sRGB 标靶，用于比较材料与扫描效果；不是实测校色卡。', 'Synthetic sRGB targets for material and scan comparisons, not a measured calibration chart.'))
        row.addWidget(self.target,1)
        self.edge = QtWidgets.QComboBox() if adjustable_size else None
        if self.edge is not None:
            for size in (240,480):
                self.edge.addItem(f"{size} px",size)
            self.edge.setAccessibleName(text("小样长边","Preview long edge"))
            self.edge.setToolTip(text("小样长边；沿用本次形成设置。","Preview long edge, using the current formation settings."))
            row.addWidget(self.edge)
        self.refresh = QtWidgets.QPushButton(text('预览','Preview'));row.addWidget(self.refresh)
        layout.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.display = QtWidgets.QComboBox()
        for zh,en in [('处理结果','Result'),('原图','Original'),('并排对比','Side by side')]:self.display.addItem(text(zh,en))
        row.addWidget(self.display,1)
        self.automatic = QtWidgets.QCheckBox(text('自动更新','Auto update'));self.automatic.setChecked(True);row.addWidget(self.automatic)
        layout.addLayout(row)
        self.canvas = QtWidgets.QLabel();self.canvas.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.canvas.setMinimumSize(160,150);self.canvas.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Expanding)
        self.canvas.installEventFilter(self);layout.addWidget(self.canvas,1)
        self.status = StatusLabel();layout.addWidget(self.status)
        self.setToolTip(text('按小样长边，固定比较种子，沿当前配方完成曝光、冲洗与扫描。只缩小标靶，不启用额外减配；小图不代表原尺寸颗粒与耗时。改扫描设置会复用已形成介质。',
                            'Preview dimensions, fixed comparison seed, current exposure, development and scan recipe. Only the target is resized; no extra reduction. Grain and timing are not full-size predictions. Scan-only edits reuse the formed medium.'))
        self.timer = QtCore.QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(350)
        self.timer.timeout.connect(self.request)
        if self.edge is not None:self.edge.currentIndexChanged.connect(self.invalidate)
        self.target.currentIndexChanged.connect(self.invalidate)
        self.automatic.toggled.connect(self.invalidate)
        self.display.currentIndexChanged.connect(self._display)
        self.refresh.clicked.connect(self.request)

    def invalidate(self, *_):
        self.generation += 1
        # An old queued request is obsolete even when auto update is disabled.
        self.pending = None
        self.timer.stop()
        self.worker.cancel()
        if self.frames is not None:self.status.setText(text('参数已更改','Settings changed'))
        details = {
            'photo': (str(self.photo), str(self.photo)),
            'color24': ('24 个合成 sRGB 色块，包含肤色、自然色、饱和色及六级中性灰；不是实测校色卡。', '24 synthetic sRGB swatches: skin, natural and saturated colours plus six neutrals; not a measured calibration card.'),
            'rgb1024': ('左上红、右上绿、左下蓝、右下黑，四角向中央白色渐变。32 × 32 个色块紧密排列。', 'Red and green at the top, blue and black at the bottom. All four corners blend into white at the centre of a 32 × 32 grid.'),
            'grayscale': ('连续渐变、21 级灰阶、0–12% 暗部与 88–100% 高光。用于观察黑白位、色偏、断层与宽容度。', 'Continuous ramp, 21 steps, 0–12% shadows and 88–100% highlights. Compare endpoints, casts, banding and latitude.'),
            'edges': ('斜边、同心环与变频线对，用于比较扩散、光晕、边缘变形与解析力。不是相机分辨率认证标靶。', 'Slanted edge, concentric rings and variable-frequency lines for spread, halation, deformation and detail comparisons; not a camera certification target.'),
        }
        self.target.setToolTip(text(*details[self.target.currentData()]))
        if self.isVisible() and self.automatic.isChecked():self.timer.start()

    def showEvent(self,event):
        super().showEvent(event)
        if self.automatic.isChecked():self.timer.start()

    def hideEvent(self,event):
        super().hideEvent(event)
        self.timer.stop()
        if self.automatic.isChecked():
            self.generation+=1
            self.pending=None
            self.worker.cancel()

    def request(self,*_):
        self.timer.stop()
        try:config=copy.deepcopy(self.config_provider())
        except (ValueError,TypeError) as exc:self.status.setText(str(exc));return
        self.generation += 1
        self.worker.cancel()
        self.pending = (self.generation, self.target.currentData(), config, self.edge.currentData() if self.edge else 480)
        self._start()

    def _start(self):
        if self.busy or self.pending is None:return
        generation, kind, config, edge = self.pending;self.pending=None;self.busy=True
        self.status.setText(text('预览计算中…','Rendering preview…'))
        self._active_generation=generation
        session=self.session
        photo=self.photo
        offset=self.photo_seed_offset
        def render(control):
            start=perf_counter()
            if kind == 'photo':
                if config.seed_strategy == 'random':
                    config.seed_strategy = 'path'
                source,result,hit=session.render(photo,config,long_edge=edge,path_seed_offset=offset)
            elif edge == 480:
                source,result,hit=session.render_target(kind,config)
            else:
                source,result,hit=session.render_target(kind,config,long_edge=edge)
            return (source,result),hit,perf_counter()-start
        self.worker.submit(render)

    @QtCore.Slot(object)
    def _ready(self,future):
        self.busy=False
        if self._active_generation==self.generation:
            try:
                self.frames,hit,elapsed=future.result()
            except Exception as exc:self.status.setText(str(exc))
            else:
                status=text('复用','Reused') if hit else text('完成','Rendered')
                self.status.setText(status+f' · {elapsed:.2f} s')
                self._display()
        self._start()

    def _display(self,*_):
        if self.frames is None:return
        source,result=self.frames
        if self.display.currentIndex()==2:
            height=max(source.shape[0],result.shape[0])
            width=source.shape[1]
            pixels=np.full((height,width+result.shape[1],3),.12,dtype=np.result_type(source,result))
            pixels[:source.shape[0],:width]=source
            pixels[:result.shape[0],width:]=result
        else:pixels=source if self.display.currentIndex()==1 else result
        pixels=np.ascontiguousarray(np.clip(pixels*255+.5,0,255).astype(np.uint8))
        from film_foundry.ui.image_view import ImageView
        self.pixmap=ImageView.rgb_pixmap(pixels)
        self._fit()

    def _fit(self):
        if self.pixmap is None:return
        ratio = self.canvas.devicePixelRatioF()
        scaled = self.pixmap.scaled(self.canvas.size()*ratio, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                    QtCore.Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio)
        self.canvas.setPixmap(scaled)

    def eventFilter(self,obj,event):
        if obj is self.canvas and event.type() in (QtCore.QEvent.Type.Resize,QtCore.QEvent.Type.DevicePixelRatioChange):self._fit()
        return super().eventFilter(obj,event)
