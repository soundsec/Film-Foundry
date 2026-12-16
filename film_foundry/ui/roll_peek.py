"""Modal, disposable previews of a full roll frame or one reaction boundary."""
import numpy as np
from film_foundry.app.bath_preview import BathPreview, BathState
from concurrent.futures import ThreadPoolExecutor
from film_foundry.ui.qt import QtCore,QtWidgets
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.curve_editor import text
from film_foundry.ui.comparison_view import ComparisonView
from film_foundry.app.control import CancelFlag,WorkflowCancelled


class _Signals(QtCore.QObject):
    done=QtCore.Signal(object,str)


class RollPeekDialog(QtWidgets.QDialog):
    def __init__(self,request,parent=None,*,nodes=()):
        super().__init__(parent)
        self.setWindowTitle(text('整格成片预览','Whole-frame preview'))
        self.resize(900,650);self.setMinimumSize(520,380);self.busy=True;self.closing=False
        self.setProperty('disposablePreview',True)
        self.cancel=CancelFlag();self.signals=_Signals();self.signals.done.connect(self.completed)
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='roll-peek')
        layout=QtWidgets.QVBoxLayout(self)
        if isinstance(request, BathPreview):
            self.setWindowTitle(text('节点预览 · 反应状态','Node preview · reaction state'))
            source = (text(f'第 {request.roll.frame_index} 格', f'Frame {request.roll.frame_index}') if request.roll
                      else request.source.name if request.source else text('内置色卡', 'Built-in chart'))
            self.note = StatusLabel(f'{source}   /   {request.long_edge} px', lines=1)
            bar = QtWidgets.QHBoxLayout()
            self.node = QtWidgets.QComboBox()
            self.node.setAccessibleName(text('预览节点','Preview node'))
            self.node.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.node.addItem(text('00 · 初始潜影', '00 · Original latent'), 0)
            for index, label in nodes or [(request.bath, request.label)]:
                self.node.addItem(f'{index:02d} · {label}', index)
            self.node.setCurrentIndex(self.node.findData(request.bath))
            self.node.setToolTip(text('选择药浴，查看该浴最后一段反应完成时的状态。', 'Choose a bath to inspect its last reaction boundary.'))
            bar.addWidget(self.node, 2)
            self.pool_choice = QtWidgets.QComboBox()
            self.pool_choice.setEnabled(False)
            self.pool_choice.setAccessibleName(text('反应状态图','Reaction state map'))
            self.preferred_pool = 'density'
            self.pool_choice.currentIndexChanged.connect(self._select_pool)
            bar.addWidget(self.pool_choice, 1)
            self.node.currentIndexChanged.connect(self._request_render)
            layout.addLayout(bar)
        else:
            self.note=QtWidgets.QLabel(text(f'第 {request.frame_index} 格 · 当前未提交药浴草稿 · 640px 试算\n查看期间不能调参；关闭即丢弃预览。正式冲洗仍处理整卷，细节与随机结果可能不同。',
                f'Frame {request.frame_index} · current uncommitted bath draft · 640px forecast\nEditing is blocked while viewing. Closing discards this preview. Formal processing covers the whole roll; detail and random results may differ.'))
            self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.viewer=ComparisonView();layout.addWidget(self.viewer,1)
        self.viewer.set_rotation(request.config.output.rotation_quarters)
        self.status=StatusLabel(text('正在试算…','Rendering…'));layout.addWidget(self.status)
        close=QtWidgets.QPushButton(text('关闭预览，返回调参','Close preview and return to editing'));close.clicked.connect(self.reject);layout.addWidget(close)
        self.request = request
        self._request_render()

    def _request_render(self):
        request = self.request
        self.busy = True
        bath = None
        if isinstance(request, BathPreview):
            self.node.setEnabled(False)
            self.pool_choice.setEnabled(False)
            self.viewer.clear_image()
            self.status.setText(text('正在试算…','Rendering…'))
            bath = self.node.currentData()
        signals=self.signals;cancel=self.cancel
        def work():
            try:
                result = request.render(cancel) if bath is None else request.render(cancel, bath=bath)
                error = ''
            except WorkflowCancelled:result=None;error=text('已取消','Cancelled')
            except Exception as exc:result=None;error=str(exc)
            signals.done.emit(result,error)
        self.pool.submit(work)

    def completed(self,image,error):
        self.busy=False
        if self.closing:self.reject();return
        if isinstance(self.request, BathPreview):
            self.node.setEnabled(True)
        if isinstance(image, BathState):
            self.state = image
            names = {'silver': ('金属银','Metallic silver'), 'dye': ('染料','Dye'),
                     'halide': ('剩余卤化银','Remaining halide'), 'bleached': ('再卤化银','Rehalogenated silver'),
                     'developability': ('可显影性','Developability')}
            previous = self.preferred_pool
            with QtCore.QSignalBlocker(self.pool_choice):
                self.pool_choice.clear()
                self.pool_choice.addItem(text('综合密度图','RGB density view'), 'density')
                for key in image.pools:
                    self.pool_choice.addItem(text(*names[key]), key)
                choice = previous if previous in image.pools else 'density'
                if self.node.currentData() == 0:
                    choice = 'developability'
                self.pool_choice.setCurrentIndex(self.pool_choice.findData(choice))
            self.pool_choice.setEnabled(True)
            self.show_pool()
            return
        if image is not None:self.viewer.show_array(image)
        self.status.setText(error or text('只读试算 · 未推进胶卷、未保存结果','Read-only forecast · roll unchanged, no result saved'))

    def _select_pool(self):
        self.preferred_pool = self.pool_choice.currentData()
        self.show_pool()

    def show_pool(self):
        key = self.pool_choice.currentData()
        if key == 'density':
            self.viewer.show_array(self.state.density_view())
            n = self.state.reactions
            self.status.setText(text(f'已执行 {n} 段反应 · 固定白光下的 RGB 密度示意 · 未扫描或保存',
                                     f'{n} reactions · RGB density under fixed white light · No scan or save'))
            self.pool_choice.setToolTip(text('按当前银、卤化银、染料和片基合成密度。', 'Density from current silver, halide, dye and support.'))
            return
        amount = self.state.pools[key]
        positive = np.maximum(amount, 0.)
        display = positive / (1. + positive)
        self.viewer.show_array(np.repeat(display[..., None], 3, axis=-1))
        metric = text('逐层均值','Layer mean') if key == 'developability' else text('逐层合计','Layer sum')
        n = self.state.reactions
        value = float(amount.mean())
        self.status.setText(text(
            f'已执行 {n} 段反应 · {metric}，全图平均 {value:.5g} · 越亮表示量越多，未扫描或保存',
            f'{n} reactions · {metric}, image mean {value:.5g} · Brighter means more, no scan or save'))
        self.pool_choice.setToolTip(text('显示亮度 = 数值 / (1 + 数值)，均值使用原始数值。',
                                         'Brightness = amount / (1 + amount). Mean uses raw values.'))

    def done(self,result):
        if self.busy:
            self.closing=True;self.cancel.cancel();self.status.setText(text('等待当前计算结束后关闭…','Closing when the current calculation finishes…'));return
        self.viewer.clear_image();self.pool.shutdown(wait=False,cancel_futures=True);super().done(result)

    def closeEvent(self,event):
        if self.busy:self.reject();event.ignore();return
        super().closeEvent(event)
