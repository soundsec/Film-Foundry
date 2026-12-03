"""Transmission light table for an optional, reversible donor cleaning draft."""
import numpy as np
from film_foundry.core.color import linear_to_srgb
from film_foundry.core.peel_brush import BrushStroke, RecoverySurface, silver_and_gel
from film_foundry.core.preview import resize_to_long_edge
from film_foundry.ui.curve_editor import text
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.typography import ui_px


class DonorCanvas(QtWidgets.QWidget):
    changed = QtCore.Signal()
    wheel_steps = QtCore.Signal(int)

    def __init__(self, state):
        super().__init__()
        fields = {}
        for key in ('developed_donor', 'received', 'remaining', 'donor_native', 'receiver_on_donor', 'donor_gel', 'donor_residue'):
            original = state.fields[key]
            small = resize_to_long_edge(original, 720)
            fields[key] = small[..., None] if small.ndim < original.ndim else small
        self.silver, self.gel_density = silver_and_gel(fields, state.material.maximum_density)
        self.stain = fields['donor_residue']
        self.initial_gel = fields['donor_gel']
        self.native_silver = fields['donor_native']
        self.surface = RecoverySurface(self.initial_gel)
        self.actions = []
        self.active = self.stroke = self.pointer = None
        self.inspecting = False
        self.sample_point = [.5, .5]
        self.radius, self.strength, self.hardness = .06, .55, .35
        self.setMouseTracking(True)
        self.setMinimumSize(200, 200)
        self.setAccessibleName(text('透射刷洗画板','Transmission cleaning canvas'))
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(24)
        self.timer.timeout.connect(self.refresh)
        self.refresh()

    def transmission(self):
        gel = self.surface.gel_left[..., None]
        density = (self.silver + self.gel_density*gel)*self.surface.image_left[..., None] + self.stain*gel
        return .92 * np.power(10., -density)

    def refresh(self):
        self.image = ImageView.pixmap(linear_to_srgb(self.transmission()))
        self.update()

    def image_rect(self):
        size = self.image.size()
        size.scale(self.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        return QtCore.QRectF((self.width()-size.width())/2, (self.height()-size.height())/2,
                             size.width(), size.height())

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor('#272828'))
        rect = self.image_rect()
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(rect, self.image, QtCore.QRectF(self.image.rect()))
        if self.pointer is not None and rect.contains(self.pointer):
            r = self.radius * min(rect.width(), rect.height())
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for color, width in (('#262626',3), ('#ffffff',1)):
                painter.setPen(QtGui.QPen(QtGui.QColor(color),width))
                painter.drawEllipse(self.pointer, r, r)
        if self.inspecting:
            self.paint_inspection(painter, rect)

    def inspection_layers(self, roi):
        return ((text('残胶','Gel'), self.initial_gel[roi]*self.surface.gel_left[roi]),
                (text('银层缺失','Layer loss'), 1-self.native_silver[roi]*self.surface.image_left[roi]))

    def paint_inspection(self, painter, rect):
        """Show two matched crops of the draft's material fields at the probe."""
        h, w = self.initial_gel.shape
        x = min(w-1, int(self.sample_point[0]*w))
        y = min(h-1, int(self.sample_point[1]*h))
        size = min(h, w, max(12, round(min(h,w)*.16)))
        left = min(max(0, x-size//2), w-size)
        top = min(max(0, y-size//2), h-size)
        roi = np.s_[top:top+size, left:left+size]
        pad = ui_px(5)
        tile = min(ui_px(110), (self.width()-4*pad)//2)
        label_height = painter.fontMetrics().height()+pad
        box = QtCore.QRect(pad, pad, 2*tile+3*pad, tile+label_height+2*pad)
        probe = QtCore.QPointF(rect.left()+self.sample_point[0]*rect.width(),
                               rect.top()+self.sample_point[1]*rect.height())
        if box.contains(probe.toPoint()):box.moveBottom(self.height()-pad)
        painter.fillRect(box, QtGui.QColor('#242424'))
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform,False)
        for i, (name, values) in enumerate(self.inspection_layers(roi)):
            px = box.left()+pad+i*(tile+pad)
            py = box.top()+pad
            data = np.ascontiguousarray(np.clip(values*255, 0, 255), dtype=np.uint8)
            image = QtGui.QImage(data.data, size, size, data.strides[0], QtGui.QImage.Format.Format_Grayscale8)
            dest = QtCore.QRect(px, py, tile, tile)
            painter.drawImage(dest,image)
            center = QtCore.QPointF(px+(x-left+.5)*tile/size, py+(y-top+.5)*tile/size)
            for color, width in (('#252525',3),('#ffffff',1)):
                painter.setPen(QtGui.QPen(QtGui.QColor(color),width))
                painter.drawEllipse(center,3,3)
            percent = float(values[y-top,x-left])*100
            painter.drawText(QtCore.QRect(px,py+tile,tile,label_height),QtCore.Qt.AlignmentFlag.AlignCenter,
                             f'{name} {percent:.1f}%')

    def inspect(self, enabled):
        if enabled != self.inspecting:
            self.pause_stroke()
            self.inspecting = enabled
            self.update()

    def point(self, position):
        rect = self.image_rect()
        if rect.contains(position):
            return [round((position.x()-rect.left())/rect.width(),6),
                    round((position.y()-rect.top())/rect.height(),6)]

    def edge_point(self, inside, outside):
        rect = self.image_rect()
        dx, dy = outside.x()-inside.x(), outside.y()-inside.y()
        distances = []
        if dx:distances.append(((rect.right() if dx>0 else rect.left())-inside.x())/dx)
        if dy:distances.append(((rect.bottom() if dy>0 else rect.top())-inside.y())/dy)
        t = min(distances)
        x = (inside.x()+t*dx-rect.left())/rect.width()
        y = (inside.y()+t*dy-rect.top())/rect.height()
        return [round(max(0.,min(1.,v)),6) for v in (x,y)]

    def extend(self, point):
        if not self.inspecting and point is not None and (not self.active['points'] or point != self.active['points'][-1]):
            self.active['points'].append(point)
            self.stroke.extend(point)
            if not self.timer.isActive():self.timer.start()

    def pause_stroke(self):
        if self.stroke is not None and self.stroke.last is not None:
            self.active['points'].append(None)
            self.stroke.lift()

    def set_radius(self, radius):
        if self.stroke is not None and radius != self.radius:
            self.active['points'].append({'radius':radius})
            self.stroke.resize(radius)
        self.radius = radius
        self.update()

    def mousePressEvent(self, event):
        point = self.point(event.position())
        if point is not None:self.sample_point = point
        if event.button() == QtCore.Qt.MouseButton.LeftButton and point is not None and self.strength and not self.inspecting:
            self.active = dict(tool='brush', radius=self.radius, strength=self.strength, hardness=self.hardness, points=[])
            self.stroke = BrushStroke(self.surface, self.radius, self.strength, self.hardness)
            self.pointer = event.position()
            self.extend(point)

    def move_pointer(self, position):
        previous = self.pointer
        self.pointer = position
        point = self.point(position)
        if point is not None:self.sample_point = point
        if self.active is not None and not self.inspecting:
            if point is None:
                if self.stroke.last is not None and previous is not None and self.point(previous) is not None:
                    self.extend(self.edge_point(previous,position))
                self.pause_stroke()
            else:
                if previous is not None and self.point(previous) is None:
                    self.extend(self.edge_point(position,previous))
                self.extend(point)
        self.update()

    def mouseMoveEvent(self, event):
        self.move_pointer(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.active is not None:
            self.move_pointer(event.position())
            self.finish_stroke()

    def finish_stroke(self):
        if self.active is not None:
            self.actions.append(self.active)
            self.active = self.stroke = None
            self.changed.emit()

    def leaveEvent(self, event):
        self.pause_stroke()
        self.pointer = None
        self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:self.wheel_steps.emit(1 if delta > 0 else -1)
        event.accept()

    def auto_clean(self):
        self.finish_stroke()
        action = {'tool':'auto'}
        self.surface.apply(action)
        self.actions.append(action)
        self.refresh()
        self.changed.emit()

    def undo(self):
        self.finish_stroke()
        if not self.actions:return
        self.actions.pop()
        self.surface = RecoverySurface(self.initial_gel)
        for action in self.actions:self.surface.apply(action)
        self.refresh()
        self.changed.emit()


class RecoveryDialog(QtWidgets.QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setWindowTitle(text('回收撕拉负片','Recover peel-apart negative'))
        self.resize(900,570)
        layout = QtWidgets.QVBoxLayout(self)
        main = QtWidgets.QHBoxLayout()
        layout.addLayout(main,1)
        self.canvas = DonorCanvas(state)
        main.addWidget(self.canvas,1)
        tools = QtWidgets.QWidget()
        tools.setFixedWidth(ui_px(196))
        main.addWidget(tools)
        side = QtWidgets.QVBoxLayout(tools)
        side.setContentsMargins(ui_px(6),0,0,0)
        title = QtWidgets.QLabel(text('供体 · 透射灯台','Donor · transmission light table'))
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        side.addWidget(title)
        tip = QtWidgets.QLabel(text('在底片上拖动刷洗，滚轮可调半径。硬刷反复经过同一处会磨损银像。',
                                   'Drag to brush. Scroll to resize. Repeated hard strokes wear away the silver image.'))
        tip.setWordWrap(True)
        tip.setMaximumWidth(220)
        side.addWidget(tip)
        for key, label, low, high, scale, suffix in (
                ('radius',text('刷洗半径','Brush radius'),1,50,200,text('% 短边','% of short edge')),
                ('strength',text('力度（透明度）','Pressure (opacity)'),0,100,100,'%'),
                ('hardness',text('刷头硬度','Bristle stiffness'),0,100,100,'%')):
            row = QtWidgets.QHBoxLayout()
            side.addLayout(row)
            row.addWidget(QtWidgets.QLabel(label))
            row.addStretch()
            reading = QtWidgets.QLabel()
            row.addWidget(reading)
            slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
            slider.setRange(low, high)
            slider.setValue(round(getattr(self.canvas,key)*scale))
            slider.setAccessibleName(label)
            side.addWidget(slider)
            def adjust(value, key=key, scale=scale, reading=reading, suffix=suffix):
                if key=='radius':self.canvas.set_radius(value/scale)
                else:setattr(self.canvas, key, value/scale)
                reading.setText(f'{100*value/scale:g}{suffix}')
                self.canvas.update()
            adjust(slider.value())
            slider.valueChanged.connect(adjust)
            if key == 'radius':
                self.canvas.wheel_steps.connect(lambda steps, s=slider:s.setValue(s.value()+steps))
        self.auto_button = QtWidgets.QPushButton(text('自动快速清除','Quick clean'))
        self.auto_button.setToolTip(text('温和清除剩余残留，保留已经形成的擦痕。','Gently clear remaining residue, preserving existing wear.'))
        self.auto_button.clicked.connect(self.canvas.auto_clean)
        side.addWidget(self.auto_button)
        self.undo_button = QtWidgets.QPushButton(text('撤销上一步','Undo last action'))
        self.undo_button.setShortcut(QtGui.QKeySequence.StandardKey.Undo)
        self.undo_button.clicked.connect(self.canvas.undo)
        side.addWidget(self.undo_button)
        self.inspect_button = QtWidgets.QPushButton(text('按住检查 · Shift','Hold to inspect · Shift'))
        self.inspect_button.setToolTip(text('按住 Shift，移动笔尖查看局部。银层缺失包括揭片剥离和历次刷洗磨损。数值越高，显示越亮。',
                                          'Hold Shift and move the pointer to inspect. Silver layer loss includes peeling and accumulated wear. Brighter means more.'))
        self.inspect_button.pressed.connect(lambda:self.canvas.inspect(True))
        self.inspect_button.released.connect(lambda:self.canvas.inspect(False))
        side.addWidget(self.inspect_button)
        self.proof_button = QtWidgets.QPushButton(text('看纸样…','Paper proof…'))
        self.proof_button.clicked.connect(self.show_paper_proof)
        side.addWidget(self.proof_button)
        side.addStretch()
        self.status = QtWidgets.QLabel()
        side.addWidget(self.status)
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton(text('取消','Cancel'),QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        self.keep = buttons.addButton(text('收下回收负片','Keep recovered negative'),QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.keep.setObjectName('primaryAction')
        self.state = state
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.canvas.changed.connect(self.sync)
        self.sync()

    def show_paper_proof(self):
        from film_foundry.ui.recovery_paper import show_draft_proof
        show_draft_proof(self)

    def keyPressEvent(self, event):
        if event.key()==QtCore.Qt.Key.Key_Shift:
            if not event.isAutoRepeat():self.canvas.inspect(True)
            event.accept()
        else:super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key()==QtCore.Qt.Key.Key_Shift:
            if not event.isAutoRepeat():self.canvas.inspect(False)
            event.accept()
        else:super().keyReleaseEvent(event)

    def changeEvent(self, event):
        if event.type()==QtCore.QEvent.Type.ActivationChange and not self.isActiveWindow() and hasattr(self,'canvas'):
            self.canvas.inspect(False)
        super().changeEvent(event)

    def sync(self):
        actions = self.canvas.actions
        self.undo_button.setEnabled(bool(actions))
        self.auto_button.setEnabled(bool(np.any(self.canvas.surface.gel_left*self.canvas.initial_gel) or
                                        np.any(self.canvas.stain*self.canvas.surface.gel_left[...,None])))
        self.keep.setEnabled(bool(actions))
        strokes = sum(action['tool']=='brush' for action in actions)
        quick = len(actions) - strokes
        self.status.setText(text(f'手刷 {strokes} 笔 · 快速清除 {quick} 次', f'{strokes} strokes · {quick} quick cleans'))

    def accept(self):
        import json
        from film_foundry.contracts.material_recipe import KEY, validate_recipe
        self.canvas.finish_stroke()
        if not self.canvas.actions:return
        recipe = json.loads(self.state.process_json).get(KEY)
        if recipe:
            recipe['steps'].append({'operation':'recover_negative','parameters':{'actions':self.canvas.actions}})
            try:validate_recipe(recipe)
            except ValueError as exc:
                self.status.setWordWrap(True)
                self.status.setMaximumWidth(220)
                self.status.setText(text('这份配方已满，可撤销笔触后重试。','Recipe capacity reached. Undo strokes and try again.'))
                self.status.setToolTip(str(exc))
                return
        super().accept()
