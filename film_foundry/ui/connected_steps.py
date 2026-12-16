"""Pan and zoom over the host's step model. Canvas coordinates never enter a recipe."""
from math import cos, radians, sin

from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.theme import colors
from film_foundry.ui.typography import ui_px

Qt = QtCore.Qt
Point = QtCore.QPointF
Rect = QtCore.QRectF
DATA = Qt.ItemDataRole.UserRole


def layout_switch(parent, change):
    button = QtWidgets.QToolButton(parent)
    button.setCheckable(True)
    button.setObjectName('editorTab')
    button.setText(text('工作台', 'Workbench'))
    button.toggled.connect(change)
    return button


class PreviewProbe(QtWidgets.QToolButton):
    """One movable preview button, with a screen-space stem on the active wire."""
    def __init__(self, parent, preview):
        super().__init__(parent)
        self.setFixedSize(ui_px(32), ui_px(32))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text('预览此处反应状态', 'Preview reaction here'))
        self.setToolTip(self.accessibleName())
        self.clicked.connect(preview)
        self.hide()

    def paintEvent(self, event):
        t = colors()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        p.scale(self.width()/32, self.height()/32)
        p.setPen(QtGui.QPen(QtGui.QColor(t.accent), 1.6))
        p.setBrush(QtGui.QColor(t.hover if self.underMouse() else t.input))
        p.drawEllipse(Point(), 14., 14.)
        p.setPen(QtGui.QPen(QtGui.QColor(t.text), 1.5))
        path = QtGui.QPainterPath(Point(-9, 0))
        path.cubicTo(-4, -8, 4, -8, 9, 0)
        path.cubicTo(4, 8, -4, 8, -9, 0)
        p.drawPath(path)
        p.setBrush(QtGui.QColor(t.text))
        p.drawEllipse(Point(), 2.6, 2.6)
        p.end()

    def place(self, point):
        target = point.toPoint()-QtCore.QPoint(self.width()//2, self.height()//2)
        if target != self.pos():
            self.move(target)
        if self.isHidden():
            self.show()


class StepCanvas(QtWidgets.QWidget):
    def __init__(self, source, *, preview=None, move_step=None, select_node=None):
        super().__init__()
        self.source = source
        self.select_node = select_node
        self.move_step = move_step
        self.setAccessibleName(text('工序工作台', 'Process workbench'))
        self.setMinimumSize(ui_px(280), ui_px(174))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.zoom = 1.
        self.pan = Point()
        self.positions = {}
        self.gesture = self.hover = self.drop = None
        self.probe = PreviewProbe(self, preview) if preview else None
        self.probe_at = None
        self.fork_button = None
        self.probe_line = self.fork_line = None
        self.fork_enabled = False
        self.initial = True
        self.line = self.fontMetrics().height()+ui_px(3)
        self.w = ui_px(184 if preview else 158)
        self.h = self.line * (3 if preview else 2) + ui_px(22)
        self.pitch = self.w + ui_px(66)

        self.tools = QtWidgets.QWidget(self)
        self.bar = QtWidgets.QHBoxLayout(self.tools)
        self.bar.setContentsMargins(0, 0, 0, 0)
        self.bar.setSpacing(ui_px(3))
        self.tool('−', text('缩小','Zoom out'), lambda: self.zoom_at(self.zoom/1.2))
        self.percent = self.tool('100%', text('原始大小','Actual size'), lambda: self.zoom_at(1.))
        self.percent.setMinimumWidth(ui_px(60))
        self.tool('+', text('放大','Zoom in'), lambda: self.zoom_at(self.zoom*1.2))
        self.tool(text('全览','Fit'), text('显示完整流程','Fit the entire process'), self.fit)
        self.tool(text('整理','Arrange'), text('恢复水平排列，保留工艺顺序','Restore horizontal layout and keep the process order'), self.arrange)
        self.tools.move(ui_px(8), ui_px(7))
        self.tools.adjustSize()
        self.tools.raise_()
        self.hint = text('拖动空白处平移，滚轮缩放，拖动节点调整位置。', 'Drag empty space to pan, scroll to zoom, drag a node to position it.')
        if preview:
            self.hint += text(' 点击连线放置预览探针。', ' Click a wire to place the preview probe.')
        self.setToolTip(self.hint)
        model = source.model()
        model.dataChanged.connect(self.update_canvas)
        model.modelReset.connect(self.reset_model)
        model.rowsInserted.connect(self.reset_layout)
        model.rowsRemoved.connect(self.reset_layout)
        source.selectionModel().currentChanged.connect(self.selection_changed)

    def tool(self, label, tip, slot):
        button = QtWidgets.QToolButton()
        button.setText(label)
        button.setAccessibleName(tip)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        self.bar.addWidget(button)
        return button

    def count(self):
        return self.source.model().rowCount()

    def current(self):
        return self.source.currentIndex().row()

    def update_canvas(self):
        if self.probe_at is not None:
            self._sync_probe()
        if self.fork_button:
            self._sync_fork()
        self.update()

    def remap_baths(self, order):
        """Move each custom offset with its bath using the editor’s one-based permutation."""
        old = self.positions
        self.positions = {row: old[number-1] + Point((row-number+1)*self.pitch, 0)
                          for row, number in enumerate(order) if number and number-1 in old}
        self.clear_probe()
        self.source.clear_probe()
        self.gesture = self.drop = self.hover = None
        self.update()

    def reset_model(self):
        # A reset can also arrive during teardown, after the source widget is gone.
        self.initial = True
        self.positions.clear()
        self.clear_probe()
        self.gesture = self.drop = self.hover = None
        self.fork_line = None
        if self.fork_button:
            self.fork_button.hide()

    def reset_layout(self):
        self.clear_probe()
        self.gesture = self.drop = self.hover = None
        self.positions = {i: pos for i, pos in self.positions.items() if i < self.count()}
        if self.initial and self.isVisible() and self.count() == 1:
            QtCore.QTimer.singleShot(0, self, self._initial_fit)

    def selection_changed(self):
        if self.probe_at is not None and self.probe_at[0] != self.current():
            self.clear_probe()
        self.update_canvas()

    def add_fork(self, label, action):
        self.fork_button = QtWidgets.QPushButton(label, self)
        self.fork_button.setAutoDefault(False)
        self.fork_button.adjustSize()
        self.fork_button.hide()
        self.fork_button.clicked.connect(action)

    def enable_fork(self, enabled):
        self.fork_enabled = enabled
        self.update_canvas()

    def area(self):
        top = self.tools.geometry().bottom()+ui_px(8)
        return Rect(self.rect()).adjusted(ui_px(12), top, -ui_px(12), -ui_px(8))

    def box(self, row):
        pos = self.positions.get(row, Point(row*self.pitch, 0))
        return Rect(pos.x(), pos.y(), self.w, self.h)

    def grip(self, row):
        box = self.box(row)
        return Rect(box.right()-ui_px(30), box.top(), ui_px(30), ui_px(34))

    def to_screen(self, point):
        return point*self.zoom + self.pan

    def world(self, point):
        return (point-self.pan)/self.zoom

    def zoom_at(self, value, anchor=None):
        follow = anchor is None and self.current() >= 0
        if anchor is None:
            anchor = self.area().center()
            if follow:
                anchor = self.to_screen(self.box(self.current()).center())
        target = self.world(anchor)
        self.zoom = max(.05, min(3., value))
        self.pan = anchor-target*self.zoom
        self.percent.setText(f'{self.zoom:.0%}')
        self.initial = False
        if follow:
            self.reveal()
        else:
            self.update_canvas()

    def fit(self, *, initial=False):
        if not self.count():
            return
        bounds = self.box(0)
        for i in range(self.count()):
            bounds = bounds.united(self.box(i))
            if i+1 < self.count() or self.probe:
                bounds = bounds.united(self.wire(i).boundingRect().adjusted(-5, -5, 5, 5))
        area = self.area()
        if self.fork_button:
            area.adjust(0, 0, 0, -ui_px(48))
        scale = min(area.width()/bounds.width(), area.height()/bounds.height(), 1.)
        self.zoom_at(max(.72, scale) if initial else scale, area.center())
        self.pan = area.center()-bounds.center()*self.zoom
        if initial and scale < .72:
            self.pan.setX(area.left()-bounds.left()*self.zoom)
            self.reveal()
        self.update_canvas()

    def arrange(self):
        self.positions.clear()
        self.fit()

    def reveal(self):
        row = self.current()
        if row < 0:
            return
        area = self.area()
        if self.fork_button:
            area.adjust(0, 0, 0, -ui_px(48))
        box = self.box(row)
        visible = Rect(self.to_screen(box.topLeft()), self.to_screen(box.bottomRight()))
        if self.probe and row == self.count()-1:
            visible.adjust(0, 0, ui_px(42)*self.zoom, 0)
        for low, high, start, end, offset in (
                (area.left(), area.right(), visible.left(), visible.right(), Point(1, 0)),
                (area.top(), area.bottom(), visible.top(), visible.bottom(), Point(0, 1))):
            if end-start > high-low:
                self.pan += offset * ((low+high-start-end)/2)
            elif start < low:
                self.pan += offset * (low-start)
            elif end > high:
                self.pan += offset * (high-end)
        self.update_canvas()

    def showEvent(self, event):
        super().showEvent(event)
        self.tools.adjustSize()
        self.setMinimumWidth(self.tools.width()+ui_px(16))
        self.update_canvas()
        if self.initial:
            QtCore.QTimer.singleShot(0, self, self._initial_fit)

    def _initial_fit(self):
        if self.initial and self.isVisible():
            self.fit(initial=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().isValid() and not self.initial:
            self.pan += Point((event.size().width()-event.oldSize().width())/2,
                              (event.size().height()-event.oldSize().height())/2)
        if hasattr(self, "tools"):
            self.update_canvas()

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.zoom_at(self.zoom*1.2**max(-5., min(5., delta/120)), event.position())
        else:
            self.pan.setX(self.pan.x()+(event.pixelDelta().x() or event.angleDelta().x()))
            self.update_canvas()
        event.accept()

    def wire(self, row):
        a = self.box(row)
        start = Point(a.right(), a.center().y())
        path = QtGui.QPainterPath(start)
        if row+1 == self.count():
            path.lineTo(start+Point(ui_px(36), 0))
            return path
        b = self.box(row+1)
        end = Point(b.left(), b.center().y())
        reach = max(ui_px(32), (end.x()-start.x())*.48)
        if end.x() <= start.x() and abs(end.y()-start.y()) < self.h*1.3:
            # Return below the two cards when their horizontal order is reversed.
            y = max(a.bottom(), b.bottom())+ui_px(38)
            path.cubicTo(start+Point(reach, 0), Point(start.x()+reach, y), Point(start.x(), y))
            path.lineTo(end.x(), y)
            path.cubicTo(Point(end.x()-reach, y), end-Point(reach, 0), end)
        else:
            path.cubicTo(start+Point(reach, 0), end-Point(reach, 0), end)
        return path

    def hit(self, point):
        p = self.world(point)
        cur = self.current()
        if cur >= 0 and self.box(cur).contains(p):
            return 'node', cur
        for i in range(self.count()-1, -1, -1):
            if self.box(i).contains(p):
                return 'node', i
        if self.probe:
            stroke = QtGui.QPainterPathStroker()
            stroke.setWidth(ui_px(16)/self.zoom)
            for i in range(self.count()):
                path = self.wire(i)
                if stroke.createStroke(path).contains(p):
                    return 'wire', i
        return None

    def clear_probe(self):
        self.probe_at = None
        self.probe_line = None
        if self.probe:
            self.probe.hide()
        self.update()

    def place_probe(self, row, point):
        path = self.wire(row)
        p = self.world(point)
        # Refine the closest position so that a long wire stays under the click.
        t = min(range(41), key=lambda i: (path.pointAtPercent(i/40)-p).manhattanLength())/40
        low, high = max(0., t-.025), min(1., t+.025)
        for _ in range(10):
            a, b = (2*low+high)/3, (low+2*high)/3
            if QtCore.QLineF(path.pointAtPercent(a), p).length() < QtCore.QLineF(path.pointAtPercent(b), p).length():
                high = b
            else:
                low = a
        t = (low+high)/2
        self.probe_at = row, t
        self.update_canvas()

    def mousePressEvent(self, event):
        if event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            return super().mousePressEvent(event)
        point = event.position()
        hit = self.hit(point) if event.button() == Qt.MouseButton.LeftButton else None
        self.drop = None
        if hit is None:
            self.gesture = 'pan', point, self.pan, -1
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        kind, row = hit
        if self.current() != row:
            self.source.setCurrentIndex(self.source.model().index(row, 0))
        elif self.select_node:
            self.select_node(row)
        if kind == 'wire':
            self.place_probe(row, point)
            return
        self.clear_probe()
        reorder = self.move_step and self.source.movable() and self.grip(row).contains(self.world(point))
        self.gesture = 'sort' if reorder else 'place', point, self.box(row).topLeft(), row
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        point = event.position()
        if self.gesture is not None:
            action, start, original, row = self.gesture
            delta = point-start
            if action == 'pan':
                self.pan = original+delta
            elif delta.manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                if action == 'place':
                    self.positions[row] = original+delta/self.zoom
                else:
                    hit = self.hit(point)
                    self.drop = hit[1] if hit and hit[0] == 'node' else None
            self.update_canvas()
            return
        hit = self.hit(point)
        if self.hover != hit:
            self.hover = hit
            self.update()
        if hit is None:
            cursor, tip = Qt.CursorShape.OpenHandCursor, self.hint
        elif hit[0] == 'wire':
            cursor = Qt.CursorShape.PointingHandCursor
            tip = text('点击连线放置探针，再点眼睛预览', 'Click the wire for a probe, then the eye to preview')
        elif self.move_step and self.source.movable() and self.grip(hit[1]).contains(self.world(point)):
            cursor = Qt.CursorShape.SizeAllCursor
            tip = text('拖到目标节点改序', 'Drag onto another node to reorder')
        else:
            cursor = Qt.CursorShape.OpenHandCursor
            idx = self.source.model().index(hit[1], 0)
            tip = self.source.model().data(idx, Qt.ItemDataRole.ToolTipRole) or self.hint
            if self.probe:
                tip = '\n'.join(idx.data(DATA)) + '\n' + text('拖动只调整位置，右上角拖柄改序。','Drag to place. Use the top-right grip to reorder.')
        self.setCursor(cursor)
        if tip != self.toolTip():
            self.setToolTip(tip)

    def mouseReleaseEvent(self, event):
        if self.gesture is None:
            return
        action, start, _, row = self.gesture
        target = self.drop
        self.gesture = self.drop = None
        self.unsetCursor()
        if action == 'pan' and (event.position()-start).manhattanLength() < 3:
            self.clear_probe()
        if action == 'sort' and target is not None and target != row and self.rect().contains(event.pos()):
            self.move_step(target-row)
            self.reveal()
        self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape and (self.probe_at or self.gesture):
            self.clear_probe()
            self.gesture = self.drop = None
            self.unsetCursor()
        elif key == Qt.Key.Key_Space and self.probe:
            self.probe.click()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.zoom_at(self.zoom * (1/1.2 if key == Qt.Key.Key_Minus else 1.2))
        elif key == Qt.Key.Key_0:
            self.fit()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.clear_probe()
            delta = -1 if key == Qt.Key.Key_Left else 1
            if self.move_step and event.modifiers() & Qt.KeyboardModifier.AltModifier:
                if self.source.movable():
                    self.move_step(delta)
            elif 0 <= self.current()+delta < self.count():
                self.source.setCurrentIndex(self.source.model().index(self.current()+delta, 0))
            self.reveal()
        else:
            super().keyPressEvent(event)

    def _card(self, p, row, t):
        data = self.source.model().index(row, 0).data(DATA)
        if not data:
            return
        title, detail, note = data
        if self.probe:
            title = f'{row+1:02d}   {title}'
            detail = detail.replace('   ·   ', ' · ')
        active = row == self.current() or self.drop == row
        card = self.box(row)
        p.setBrush(QtGui.QColor(t.hover if self.hover == ('node', row) else t.surface))
        p.setPen(QtGui.QPen(QtGui.QColor(t.accent if active else t.border), 2 if active else 1))
        p.drawRoundedRect(card, ui_px(10), ui_px(10))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(t.accent if active else t.muted))
        for x in (card.left(), card.right()):
            p.drawEllipse(Point(x, card.center().y()), 3., 3.)
        grip = self.move_step and self.source.movable()
        if grip:
            anchor = self.grip(row).center()
            for dx in (-3, 3):
                for dy in (-5, 0, 5):
                    p.drawEllipse(anchor+Point(dx, dy), 1.3, 1.3)
        top = card.center().y() - (1.5 if note else 1)*self.line
        for i, value in enumerate((title, detail, note)):
            if not value:
                continue
            box = Rect(card.left()+ui_px(12), top+i*self.line, self.w-ui_px(24), self.line)
            if i == 0 and grip:
                box.adjust(0, 0, -ui_px(20), 0)
            font = self.font()
            font.setBold(i == 0)
            p.setFont(font)
            p.setPen(QtGui.QColor(t.muted if i == 1 else t.text))
            label = p.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, int(box.width()))
            p.drawText(box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

    def _sync_probe(self):
        self.probe_line = None
        row, fraction = self.probe_at
        wire = self.wire(row)
        root = self.to_screen(wire.pointAtPercent(fraction))
        if not self.rect().contains(root.toPoint()):
            self.probe.hide()
            return
        radius = self.probe.width()/2 + ui_px(3)
        limit = Rect(self.rect()).adjusted(radius, radius, -radius, -radius)
        distance = ui_px(48)
        end = root+Point(0, distance if root.y() <= limit.center().y() else -distance)
        end.setX(min(limit.right(), max(limit.left(), end.x())))
        angle = radians(wire.angleAtPercent(fraction))
        normal = Point(sin(angle), cos(angle))
        for direction in (normal, -normal, Point(0, 1), Point(0, -1), Point(1, 0), Point(-1, 0)):
            candidate = root + direction*distance
            if not limit.contains(candidate):
                continue
            region = Rect(candidate-Point(radius, radius), candidate+Point(radius, radius))
            if region.intersects(Rect(self.tools.geometry())):
                continue
            zone = Rect(self.world(region.topLeft()), self.world(region.bottomRight()))
            if not any(self.box(i).intersects(zone) for i in range(self.count())):
                end = candidate
                break
        self.probe_line = root, end
        self.probe.place(end)

    def _sync_fork(self):
        self.fork_line = None
        if not self.fork_enabled or self.current() < 0:
            self.fork_button.hide()
            return
        box = self.box(self.current())
        root = self.to_screen(Point(box.left()+ui_px(16), box.bottom()))
        if not self.rect().contains(root.toPoint()):
            self.fork_button.hide()
            return
        width, height = self.fork_button.width(), self.fork_button.height()
        x = min(root.x()+ui_px(16), self.width()-width-ui_px(4))
        y = root.y()+ui_px(26)
        if y + height/2 > self.height():
            root.setY(self.to_screen(box.topLeft()).y())
            y = root.y()-ui_px(26)
        self.fork_line = root, Point(root.x(), y), Point(x, y)
        target = QtCore.QPoint(round(x), round(y-height/2))
        if target != self.fork_button.pos():
            self.fork_button.move(target)
        if self.fork_button.isHidden():
            self.fork_button.show()

    def paintEvent(self, event):
        t = colors()
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(t.input))
        spacing = ui_px(22)*self.zoom
        while spacing < 14:
            spacing *= 2
        while spacing > 32:
            spacing /= 2
        size = round(spacing)
        if getattr(self, '_grid_key', None) != (size, t.border):
            self._grid_key = size, t.border
            self._grid = QtGui.QPixmap(size, size)
            self._grid.fill(Qt.GlobalColor.transparent)
            dot = QtGui.QPainter(self._grid)
            dot.setPen(QtGui.QColor(t.border))
            dot.drawPoint(0, 0)
            dot.end()
        origin = QtCore.QPoint(round(-self.pan.x()) % size, round(-self.pan.y()) % size)
        p.drawTiledPixmap(self.rect(), self._grid, origin)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.save()
        p.translate(self.pan)
        p.scale(self.zoom, self.zoom)
        count = self.count()
        visible = Rect(self.world(Point()), self.world(Point(self.width(), self.height()))).adjusted(-8,-8,8,8)
        for i in range(count if self.probe else count-1):
            wire = self.wire(i)
            if not visible.intersects(wire.controlPointRect().adjusted(-3,-3,3,3)):
                continue
            selected = self.hover == ('wire', i) or self.probe_at and self.probe_at[0] == i
            colour = QtGui.QColor(t.accent if selected else t.muted)
            p.setPen(QtGui.QPen(colour, 2.8 if selected else 1.6))
            p.drawPath(wire)
            end = wire.currentPosition()
            if i == count-1:
                p.setBrush(QtGui.QColor(t.input))
                p.drawEllipse(end, 4., 4.)
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                for offset in (-4, 4):
                    p.drawLine(end-Point(4, 0), end-Point(11, offset))
        current = self.current()
        for i in range(count):
            if i != current and visible.intersects(self.box(i)):
                self._card(p, i, t)
        if 0 <= current < count:
            self._card(p, current, t)
        p.restore()
        if self.probe_line or self.fork_line:
            p.setPen(QtGui.QPen(QtGui.QColor(t.accent), 2))
        if self.probe_line:
            root, end = self.probe_line
            p.setBrush(QtGui.QColor(t.input))
            p.drawLine(root, end)
            p.drawEllipse(root, 4., 4.)
        if self.fork_line:
            root, corner, end = self.fork_line
            p.drawLine(root, corner)
            p.drawLine(corner, end)
        p.end()
