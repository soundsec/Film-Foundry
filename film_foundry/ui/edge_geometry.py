"""Independent strip-edge controls and direct manipulation in film coordinates."""
from copy import deepcopy

from film_foundry.contracts.edge_design import LIMITS
from .curve_editor import text
from .qt import QtCore, QtGui, QtWidgets as W


class EdgeDesignControls(W.QWidget):
    changed = QtCore.Signal()
    selected = QtCore.Signal()

    def __init__(self, design):
        super().__init__()
        self.edges = None
        self.side = "top"
        self.active = W.QCheckBox(text("两侧独立设计", "Independent edges"))
        self.active.setToolTip(text("修改任一侧即启用原生整片冲洗。取消勾选可暂时返回原片边设置。",
                                    "Editing either edge enables native processing. Clear to use the original settings."))
        self.active.toggled.connect(lambda _: self.changed.emit())
        form = W.QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(self.active)
        row = W.QHBoxLayout()
        self.sides = W.QButtonGroup(self)
        for i, key in enumerate(("top", "bottom")):
            button = W.QPushButton()
            button.setAutoDefault(False)
            button.setCheckable(True)
            self.sides.addButton(button, i)
            button.clicked.connect(lambda _, s=key: self.select(s))
            row.addWidget(button)
        self.sides.button(0).setChecked(True)
        self.set_vertical(False)
        form.addRow(row)
        self.fields = {}
        for name, zh, en, hint, english in [
                ("margin", "画外边距", "Outside margin",
                 "画面之外增加的片边宽度，相对于片门高度。", "Extra strip outside the image, relative to gate height."),
                ("intrusion", "侵入画面", "Into image",
                 "孔带从片边向画面内延伸的深度，相对于片门高度。", "How far the edge extends into the image, relative to gate height."),
                ("count", "每格孔数", "Holes per frame",
                 "设为 0 时保留不打孔的片边。", "Set zero for an unperforated margin."),
                ("width", "孔宽", "Hole width",
                 "相邻齿孔中心距的百分比。", "Percentage of the perforation pitch."),
                ("height", "孔高", "Hole height",
                 "相对于该侧孔带全宽。", "Percentage of this edge's full width."),
                ("offset", "孔心距外沿", "Centre from edge",
                 "从片带外沿向画面测量，相对于该侧孔带全宽。", "Centre position from the outside of the strip, as a percentage of the edge."),
                ("phase", "沿走片偏移", "Along strip",
                 "仅移动本侧齿孔，以单孔间距为单位。", "Move only this row of holes, relative to the pitch.")]:
            spin = W.QSpinBox() if name == "count" else W.QDoubleSpinBox()
            spin.setRange(*((0, 64) if name == "count" else [100*v for v in LIMITS[name]]))
            spin.setKeyboardTracking(False)
            if name == "count":
                spin.setSpecialValueText(text("无孔", "None"))
            else:
                spin.setDecimals(2)
                spin.setSuffix(" %")
            spin.setToolTip(text(hint, english))
            form.addRow(text(zh, en), spin)
            self.fields[name] = spin
            spin.valueChanged.connect(lambda value, field=name: self.edit(field, value))
        row = W.QHBoxLayout()
        for zh, en, action in [("复制到另一侧", "Copy to other", self.copy_side), ("交换两侧", "Swap", self.swap)]:
            button = W.QPushButton(text(zh, en))
            button.setAutoDefault(False)
            button.clicked.connect(action)
            row.addWidget(button)
        form.addRow(row)
        self.set_design(design)

    def set_vertical(self, vertical):
        self.sides.button(0).setText(text("右侧", "Right") if vertical else text("上侧", "Top"))
        self.sides.button(1).setText(text("左侧", "Left") if vertical else text("下侧", "Bottom"))

    def select(self, side):
        self.side = side
        self.sides.button(int(side == "bottom")).setChecked(True)
        self.sync()
        self.selected.emit()

    def set_design(self, design, *, active=True):
        self.edges = deepcopy(design)
        with QtCore.QSignalBlocker(self.active):
            self.active.setChecked(active)
        self.sync()
        self.changed.emit()

    def value(self):
        return deepcopy(self.edges) if self.active.isChecked() else None

    def sync(self):
        values = self.edges[self.side]
        for name, spin in self.fields.items():
            with QtCore.QSignalBlocker(spin):
                spin.setValue(values[name] if name == "count" else 100*values[name])
            spin.setEnabled(name in ("count", "margin", "intrusion") or bool(values["count"]))

    def edit(self, name, value):
        self.update_side({name: value if name == "count" else value/100})

    def update_side(self, changes):
        self.edges[self.side].update(changes)
        with QtCore.QSignalBlocker(self.active):
            self.active.setChecked(True)
        self.sync()
        self.changed.emit()

    def copy_side(self):
        other = "bottom" if self.side == "top" else "top"
        self.edges[other] = self.edges[self.side].copy()
        self.update_side({})

    def swap(self):
        self.edges["top"], self.edges["bottom"] = self.edges["bottom"], self.edges["top"]
        self.update_side({})


class EdgePlacementPreview(W.QLabel):
    """Handle coordinates use the unrotated strip, matching the formation layout."""
    dragged = QtCore.Signal(float)
    resized = QtCore.Signal()

    def __init__(self, controls):
        super().__init__()
        self.controls = controls
        self.drag = self.plan = None
        self.vertical = False
        self.setMouseTracking(True)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Ignored)
        self.setMinimumSize(140, 120)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.controls.selected.connect(self.update)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def strip_rect(self):
        size = self.pixmap().deviceIndependentSize()
        return QtCore.QRectF((self.width()-size.width())/2, (self.height()-size.height())/2,
                             size.width(), size.height())

    def strip_point(self, point):
        r = self.strip_rect()
        if self.vertical:
            return QtCore.QPointF(point.y()-r.top(), r.right()-point.x())
        return point-r.topLeft()

    def set_plan(self, image, vertical, layout, border):
        self.vertical = vertical
        self.plan = None
        self.setPixmap(image)
        if not layout:
            return
        _, h = layout.canvas_size
        _, top, _, gate = layout.image_rect
        rect = self.strip_rect()
        width, height = (rect.height(), rect.width()) if vertical else (rect.width(), rect.height())
        self.plan = width, height, gate*height/h
        self.handles = []
        self.holes = []
        upper, lower = layout.edge_rows
        for side, outer, inner in (("top", 0, upper*height/h), ("bottom", height, (h-lower)*height/h)):
            self.handles.append(("margin", side, QtCore.QPointF(width*.28, outer)))
            self.handles.append(("intrusion", side, QtCore.QPointF(width*.72, inner)))
        middle = (top+gate/2)/h
        for spec in layout.sprocket_holes:
            x0, y0, x1, y1 = spec.normalized_rect
            side = "top" if (y0+y1)/2 < middle else "bottom"
            for repeat in (-1, 0, 1):
                x = x0+border.loading_offset+repeat
                if x < 1 and x+(x1-x0) > 0:
                    self.holes.append((side, QtCore.QRectF(x*width, y0*height, (x1-x0)*width, (y1-y0)*height)))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.plan:
            return
        width, height, _ = self.plan
        r = self.strip_rect()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.translate(r.topRight() if self.vertical else r.topLeft())
        if self.vertical:
            p.rotate(90)
        p.setClipRect(QtCore.QRectF(-7, -7, width+14, height+14))
        for key, side, pt in self.handles:
            accent = QtGui.QColor("#ffc676") if side == self.controls.side else QtGui.QColor("#9fc5d1")
            p.setPen(QtGui.QPen(accent, 1, QtCore.Qt.PenStyle.DashLine))
            p.drawLine(QtCore.QPointF(0, pt.y()), QtCore.QPointF(width, pt.y()))
            p.setBrush(accent)
            p.setPen(QtGui.QPen(QtGui.QColor("#111719"), 1))
            if key == "margin":
                p.drawEllipse(pt, 5, 5)
            else:
                p.drawRect(QtCore.QRectF(pt.x()-5, pt.y()-5, 10, 10))
        for side, hole in self.holes:
            if side == self.controls.side and hole.width() > 9 and hole.height() > 9:
                p.fillRect(QtCore.QRectF(hole.right()-3, hole.bottom()-3, 6, 6), QtGui.QColor("#d58133"))
        p.end()

    def target(self, point):
        if self.plan:
            for key, side, pt in self.handles:
                if (point-pt).manhattanLength() < 12:
                    return key, side
            for side, r in self.holes:
                if r.width() > 9 and r.height() > 9 and (point-r.bottomRight()).manhattanLength() < 8:
                    return "size", side
                if r.contains(point):
                    return "position", side
        return "strip", None

    def mousePressEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton or not self.pixmap():
            return
        r = self.strip_rect()
        if not r.adjusted(-7, -7, 7, 7).contains(event.position()):
            return
        key, side = self.target(self.strip_point(event.position()))
        if side:
            self.controls.select(side)
        self.drag = (key, side, event.position(), self.controls.edges.get(side, {}).copy(), self.plan)
        self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if not self.pixmap():
            return
        if self.drag is None:
            key, _ = self.target(self.strip_point(event.position()))
            cursor = QtCore.Qt.CursorShape
            self.setCursor({"margin":cursor.SizeHorCursor if self.vertical else cursor.SizeVerCursor,
                            "intrusion":cursor.SizeHorCursor if self.vertical else cursor.SizeVerCursor,
                            "size":cursor.SizeBDiagCursor if self.vertical else cursor.SizeFDiagCursor,
                            "position":cursor.SizeAllCursor}.get(key, cursor.OpenHandCursor))
            return
        key, side, start, original, plan = self.drag
        delta = event.position()-start
        dx, dy = (delta.y(), -delta.x()) if self.vertical else (delta.x(), delta.y())
        if key == "strip":
            r = self.strip_rect()
            self.drag = key, side, event.position(), original, plan
            self.dragged.emit(dx/max(1., r.height() if self.vertical else r.width()))
            return
        width, _, gate = plan
        sign = 1 if side == "top" else -1
        dy /= max(1., gate)
        dx *= original["count"]/max(1., width)
        if key in ("margin", "intrusion"):
            value = original[key]+sign*dy*(-1 if key == "margin" else 1)
            changes = {key: value}
        else:
            dy /= max(.001, original["margin"]+original["intrusion"])
            if key == "size":
                changes = {"width": original["width"]+2*dx, "height": original["height"]+2*dy}
            else:
                half = original["height"]/2
                centre = min(1-half, max(half, original["offset"]))
                changes = {"phase": (original["phase"]+dx+.5)%1-.5,
                           "offset": min(1-half, max(half, centre+sign*dy))}
        for name, value in changes.items():
            field = self.controls.fields[name]
            changes[name] = round(max(field.minimum(), min(field.maximum(), 100*value)), 2)/100
        self.controls.update_side(changes)

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.unsetCursor()
