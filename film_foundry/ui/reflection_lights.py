"""Shared desktop editor for factory exposure, observation and scanning."""
from copy import deepcopy
import json
import math
from pathlib import Path

from film_foundry.contracts.light_layout import field_stop, lamp, lights, stock_lights, LIMITS, MAX_LIGHTS, STRIP_ORDERS
from film_foundry.ui.curve_editor import text
from film_foundry.ui.light_edges import EdgeControls
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets


def _size(item):
    if item["kind"] == "beam":
        return item["footprint"]["size_mm"]
    width = item.get("width_mm", 0.)*math.cos(math.radians(item.get("tilt_deg", 0.)))
    return item.get("length_mm", 0.), width


def copy_lights(items):
    QtWidgets.QApplication.clipboard().setText(json.dumps(lights(items), indent=2, allow_nan=False))


class Plan(QtWidgets.QWidget):
    """Orthographic lamp handles. Dragging keeps the original grab offset."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.extent = 32.
        self.frame = getattr(editor.parent(), "frame", None)
        self.drag = None
        self.raster = None
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)
        self.setMinimumSize(350, 300)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)

    def refresh(self):
        self.timer.stop()
        self.raster = None
        if self.editor.show_spot.isChecked() and self.editor.current()["enabled"]:
            self.timer.start(55)
        self.update()

    def preview(self):
        import numpy as np
        from film_foundry.core.light_field import lamp_preview
        try:
            field = lamp_preview(self.editor.current(), self.frame or (36., 24.),
                                 kelvin=None if self.editor.spectral else 5500.)
        except ValueError:
            # A strip may cross the film temporarily while its tilt is being edited.
            return
        pixels = np.ascontiguousarray(255.*np.sqrt(field/(1.+field)), dtype=np.uint8)
        h, w = pixels.shape[:2]
        self.raster = QtGui.QImage(pixels.data, w, h, pixels.strides[0], QtGui.QImage.Format.Format_RGB888).copy()
        self.update()

    def fit(self):
        self.extent = max(32., .6*max(self.frame or (0.,)), max(1.15*max(abs(e["x_mm"]), abs(e["y_mm"])) +
                                   .65*max(_size(e))
                                   for e in self.editor.items))
        self.update()

    def scale(self):
        return .5*min(self.width(), self.height())/self.extent

    def coordinates(self, event):
        pos = event.position() - QtCore.QPointF(self.width()/2, self.height()/2)
        return pos.x()/self.scale(), pos.y()/self.scale()

    def wheelEvent(self, event):
        self.extent = min(4000., max(4., self.extent*1.18**(-event.angleDelta().y()/120)))
        self.update()

    def mousePressEvent(self, event):
        x, y = self.coordinates(event)
        for i in self.order()[::-1]:
            item = self.editor.items[i]
            dx, dy = x-item["x_mm"], y-item["y_mm"]
            a = math.radians(item.get("angle_deg", 0.))
            along = abs(math.cos(a)*dx + math.sin(a)*dy)
            across = abs(math.cos(a)*dy - math.sin(a)*dx)
            pad = 10./self.scale()
            length, width = _size(item)
            if along <= length/2+pad and across <= width/2+pad:
                self.editor.selection.setCurrentIndex(i)
                self.drag = dx, dy
                self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
                return

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            x, y = self.coordinates(event)
            self.editor.fields["x_mm"].setValue(x-self.drag[0])
            self.editor.fields["y_mm"].setValue(y-self.drag[1])

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)

    def order(self):
        index = self.editor.selection.currentIndex()
        return [i for i in range(len(self.editor.items)) if i != index] + [index]

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colour = QtGui.QColor
        p.fillRect(self.rect(), colour("#161e28"))
        w, h, s = self.width()/2, self.height()/2, self.scale()
        p.translate(w, h)
        step = 10**math.floor(math.log10(50/s))
        if step*s < 18:
            step *= 5
        p.setPen(colour("#293747"))
        for sign in (-1, 1):
            for n in range(1, 1+int(max(w,h)/(step*s))):
                v = round(sign*n*step*s)
                p.drawLine(v, -int(h), v, int(h))
                p.drawLine(-int(w), v, int(w), v)
        p.setPen(colour("#7a93ad"))
        p.setBrush(colour("#293d50"))
        fw, fh = self.frame or (36., 24.)
        guide = QtCore.QRectF(-fw*s/2,-fh*s/2,fw*s,fh*s)
        p.drawRoundedRect(guide, 5, 5)
        if self.raster is not None:
            p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(guide, self.raster)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(guide)
        p.setPen(QtGui.QPen(colour("#61829c"), 1, QtCore.Qt.PenStyle.DashLine))
        p.drawLine(-int(w), 0, int(w), 0)
        p.drawLine(0, -int(h), 0, int(h))
        p.setPen(colour("#a2b8cb"))
        label = text("观片画幅", "Viewer frame") if self.frame else text("参考框", "Guide")
        if getattr(self.editor.parent(), "factory", False):
            label = text("卷面照射区", "Stock window")
        p.drawText(int(14-w), int(21-h), f"{label}  ·  {fw:g} × {fh:g} mm")
        item = self.editor.current()
        p.drawText(int(14-w), int(41-h), f"X {item['x_mm']:g}    Y {item['y_mm']:g} mm")
        p.drawText(int(14-w), int(h-14), text(f"每格 {step:g} mm", f"{step:g} mm grid"))
        p.drawText(int(w-100), int(h-14), "+X →    +Y ↓")
        for i in self.order():
            e = self.editor.items[i]
            p.save()
            p.translate(e["x_mm"]*s, e["y_mm"]*s)
            active = i == self.editor.selection.currentIndex()
            k = e.get("temperature_k", 0.)
            tint = "#ffb85c" if 0 < k < 4500 else "#b4dbff" if k > 6500 else "#ffe9b9"
            if e["kind"] == "beam":
                tint = colour.fromRgbF(*e["footprint"]["light_rgb"])
            p.setPen(QtGui.QPen(colour("#59ebcb" if active else "#7c91a8"), 3 if active else 1))
            fill = colour(tint if e["enabled"] else "#515a67")
            p.setBrush(fill)
            if e["kind"] != "point":
                p.save()
                p.rotate(e["angle_deg"])
                a, b = (max(4., mm*s) for mm in _size(e))
                rect = QtCore.QRectF(-a/2,-b/2,a,b)
                mask = e.get("footprint", {})
                if self.raster is not None:
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                if mask.get("kind") == "ellipse":
                    p.drawEllipse(rect)
                elif mask.get("kind") == "polygon":
                    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF((x-.5)*a, (y-.5)*b) for x,y in mask["points"]]))
                else:
                    p.drawRoundedRect(rect, 2, 2)
                p.restore()
            p.setBrush(fill)
            p.drawEllipse(QtCore.QPointF(), 10., 10.)
            p.setPen(colour("#131d2a" if e["enabled"] else "#e5ebf2"))
            p.drawText(QtCore.QRectF(-10,-10,20,20), QtCore.Qt.AlignmentFlag.AlignCenter, str(i+1))
            p.restore()
        p.end()


class LightEditor(QtWidgets.QDialog):
    advanced = ("x_mm", "y_mm", "temperature_k", "tilt_deg", "azimuth_deg")

    def __init__(self, items, parent=None):
        super().__init__(parent)
        factory = getattr(parent, "factory", False)
        self.setWindowTitle(text("卷材预曝光布光", "Stock pre-exposure") if factory else text("自由反射布光", "Reflection lights"))
        self.resize(892, 618)
        self.items = lights(items or [lamp()])
        self.spectral = getattr(parent, "spectral", False)
        layout = QtWidgets.QGridLayout(self)
        self.plan = Plan(self)
        layout.addWidget(self.plan, 1, 0)
        layout.setColumnStretch(0, 1)
        actions = QtWidgets.QHBoxLayout()
        layout.addLayout(actions, 0, 0)
        self.add_buttons = []
        for label, kind in ((text("＋ 点灯", "+ Point"), "point"), (text("＋ 条灯", "+ Strip"), "strip"),
                            (text("＋ 光束", "+ Beam"), "beam")):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(lambda _, k=kind: self.add(lamp(k)))
            actions.addWidget(button)
            self.add_buttons.append(button)
        actions.addStretch()
        self.show_spot = QtWidgets.QCheckBox(text("单灯光斑", "Spot"))
        self.show_spot.setChecked(True)
        self.show_spot.setToolTip(text("框内显示选中灯具的片面照度示意。跟随总色温的灯按 5500 K 预览。",
                                       "Selected light on a flat guide. Inherited temperature previews at 5500 K."))
        self.show_spot.toggled.connect(self.plan.refresh)
        actions.addWidget(self.show_spot)
        fit = QtWidgets.QPushButton(text("显示全部", "Fit all"))
        fit.clicked.connect(self.plan.fit)
        actions.addWidget(fit)
        self.selection = QtWidgets.QComboBox()
        self.selection.currentIndexChanged.connect(self.select)
        layout.addWidget(self.selection, 0, 1)
        side = QtWidgets.QScrollArea()
        side.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        side.setWidgetResizable(True)
        side.setMinimumWidth(302)
        panel = QtWidgets.QWidget()
        side.setWidget(panel)
        form = QtWidgets.QFormLayout(panel)
        form.setContentsMargins(3, 2, 6, 2)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addWidget(side, 1, 1)
        tools = QtWidgets.QHBoxLayout()
        self.enabled = QtWidgets.QCheckBox(text("开灯", "On"))
        self.enabled.toggled.connect(self.update_item)
        tools.addWidget(self.enabled)
        duplicate = QtWidgets.QPushButton(text("复制", "Duplicate"))
        duplicate.clicked.connect(lambda: self.add(deepcopy(self.current())))
        self.add_buttons.append(duplicate)
        self.remove = QtWidgets.QPushButton(text("删除", "Delete"))
        self.remove.clicked.connect(self.delete)
        tools.addWidget(duplicate)
        tools.addWidget(self.remove)
        form.addRow(tools)
        self.details = QtWidgets.QCheckBox(text("更多参数", "More settings"))
        self.details.setChecked(not getattr(parent, "compact", False))
        self.details.setToolTip(text("显示精确位置、色温、倾角和面光采样。收起后仍按原值计算。",
                                    "Show coordinates, colour, tilt and sampling. Hidden settings are preserved."))
        self.details.toggled.connect(self.show_fields)
        self.fields = {}
        self.labels = {}
        for key, label in zip(LIMITS, ("X", "Y", text("高度 Z", "Height Z"), text("单灯亮度", "Power"),
                                         text("色温", "Temperature"), text("条长", "Length"),
                                         text("条宽", "Width"), text("旋转", "Rotation"),
                                         text("倾角", "Tilt"), text("入射方位", "Azimuth"))):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(*LIMITS[key])
            spin.setKeyboardTracking(False)
            if key == "temperature_k":
                spin.setDecimals(0)
                spin.setSuffix(" K")
                spin.setSingleStep(100)
            else:
                spin.setSuffix(" EV" if key == "ev" else "°" if key.endswith("_deg") else " mm")
                spin.setSingleStep(.25 if key == "ev" else 5 if key.endswith("_deg") else .5)
            spin.valueChanged.connect(self.update_item)
            self.fields[key] = spin
            self.labels[key] = QtWidgets.QLabel(label)
            if key not in self.advanced:
                form.addRow(self.labels[key], spin)
            if key == "temperature_k":
                self.inherit = QtWidgets.QCheckBox(text("跟随总色温", "Use main temperature"))
                if self.spectral:
                    self.inherit.setText(text("全部使用观察档案的光谱", "All use observer spectrum"))
                    self.inherit.setEnabled(False)
                self.inherit.toggled.connect(self.update_item)
        self.order = QtWidgets.QComboBox()
        for length, width in STRIP_ORDERS.items():
            self.order.addItem(f"{length} × {width}", length)
        self.order.setToolTip(text("贴近片面的长灯可提高采样数，改善高光连续性。", "Increase samples for long strips near the film."))
        self.order.currentIndexChanged.connect(self.update_item)
        self.order_label = QtWidgets.QLabel(text("面光采样", "Area samples"))
        self.fields["tilt_deg"].setToolTip(text("条灯绕长轴倾斜。投影光束调整入射方向，光斑仍固定在片面。",
                                                "Rotate a strip around its long axis. A projected footprint stays fixed."))
        self.stop = QtWidgets.QCheckBox()
        self.stop.setToolTip(text("按片面尺寸限制照射范围。点灯用椭圆，条灯用随灯旋转的矩形。",
                                 "Limit the field at the film. Ellipse for points, aligned rectangle for strips."))
        self.stop.toggled.connect(self.edit_edge)
        form.addRow(self.stop)
        self.dimensions = QtWidgets.QWidget()
        dimensions = QtWidgets.QHBoxLayout(self.dimensions)
        dimensions.setContentsMargins(0, 0, 0, 0)
        self.sizes = []
        for title in (text("光斑宽", "Spot width"), text("光斑高", "Spot height")):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(.01, 400000.)
            box.setSuffix(" mm")
            box.setKeyboardTracking(False)
            box.setSingleStep(.5)
            box.setAccessibleName(title)
            box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
            box.valueChanged.connect(self.edit_edge)
            dimensions.addWidget(box, 1)
            self.sizes.append(box)
        self.size_label = QtWidgets.QLabel(text("光斑宽 / 高", "W / H"))
        form.addRow(self.size_label, self.dimensions)
        self.edge = EdgeControls()
        self.edge.changed.connect(self.edit_edge)
        form.addRow(self.edge)
        form.addRow(self.details)
        for key in self.advanced:
            form.addRow(self.labels[key], self.fields[key])
            if key == "temperature_k":
                form.addRow(self.inherit)
        form.addRow(self.order_label, self.order)
        self.beam_info = QtWidgets.QLabel()
        self.beam_info.setWordWrap(True)
        form.addRow(self.beam_info)
        layout.addWidget(QtWidgets.QLabel(text("拖动灯具移动位置，滚轮缩放。角度沿画面顺时针增加。",
                                                 "Drag to move. Scroll to zoom. Rotation is clockwise.")), 2, 0)
        files = QtWidgets.QHBoxLayout()
        layout.addLayout(files, 2, 1)
        for label, save in ((text("导入…", "Import…"), False), (text("导出…", "Export…"), True)):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(lambda _, write=save: self.exchange(write))
            files.addWidget(btn)
        transfer = QtWidgets.QHBoxLayout()
        layout.addLayout(transfer, 3, 0)
        self.stock = getattr(parent, "stock", None)
        for label, action in ((text("复制灯组", "Copy lights"), "copy"), (text("粘贴替换", "Paste"), "paste"),
                              (text("粘贴追加", "Append"), "append"), (text("取用预曝光灯位", "From stock"), "stock")):
            if action == "stock" and not (self.stock and (self.stock.get("lighting") or
                    any(r.get("dose") for r in self.stock.get("shapes", ())))):
                continue
            button = QtWidgets.QPushButton(label)
            button.setToolTip(text("只复制灯具和投影光斑，沿用当前总亮度、总色温及画幅中心。",
                                   "Copy lamps and masks. Keep this stage's master EV, colour and frame centre."))
            button.clicked.connect(lambda _, mode=action: self.transfer(mode))
            transfer.addWidget(button)
        transfer.addStretch()
        flags = QtWidgets.QDialogButtonBox.StandardButton
        buttons = QtWidgets.QDialogButtonBox(flags.Ok | flags.Cancel)
        buttons.button(flags.Ok).setText(text("应用", "Apply"))
        buttons.button(flags.Cancel).setText(text("取消", "Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons, 3, 1)
        self.refresh(0)
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False)

    def accept(self):
        try:
            self.items = lights(self.items)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        super().accept()

    def transfer(self, mode):
        try:
            if mode == "copy":
                copy_lights(self.items)
                return
            incoming = (stock_lights(self.stock) if mode == "stock"
                        else lights(json.loads(QtWidgets.QApplication.clipboard().text())))
            keep = self.items if mode == "append" else []
            self.items = lights(keep + incoming)
            self.refresh(len(keep))
        except (ValueError, RecursionError) as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))

    def exchange(self, save):
        dialog = QtWidgets.QFileDialog
        choose = dialog.getSaveFileName if save else dialog.getOpenFileName
        path, _ = choose(self, self.windowTitle(), "", "JSON (*.json)")
        if not path:
            return
        try:
            if save:
                from film_foundry.core.atomic_io import atomic_output_path
                with atomic_output_path(Path(path)) as target:
                    target.write_text(json.dumps(lights(self.items), indent=2), encoding="utf8")
            else:
                from film_foundry.core.atomic_io import strict_json_load
                self.items = lights(strict_json_load(Path(path)))
                self.refresh(0)
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))

    def refresh(self, index):
        with QtCore.QSignalBlocker(self.selection):
            self.selection.clear()
            for i, entry in enumerate(self.items):
                name = {"point":text("点光源", "Point"), "strip":text("长条光源", "Strip"),
                        "beam":text("投影光束", "Projected beam")}[entry["kind"]]
                self.selection.addItem(f"{i+1:02}   {name}")
            self.selection.setCurrentIndex(index)
        self.select(index)
        self.plan.fit()
        self.remove.setEnabled(len(self.items)>1)
        for button in self.add_buttons:
            button.setEnabled(len(self.items)<MAX_LIGHTS)

    def add(self, item):
        if len(self.items) < MAX_LIGHTS:
            item["x_mm"] = min(800000. if item["kind"] == "beam" else 2000., item["x_mm"]+5.)
            self.items.append(item)
            self.refresh(len(self.items)-1)

    def delete(self):
        if len(self.items)>1:
            i = self.selection.currentIndex()
            self.items.pop(i)
            self.refresh(min(i, len(self.items)-1))

    def current(self):
        return self.items[self.selection.currentIndex()]

    def select(self, index):
        item = self.items[index]
        beam = item.get("footprint")
        self.stop.setText(text("矩形限光", "Rectangular stop") if item["kind"] == "strip"
                          else text("椭圆限光", "Elliptical stop"))
        with QtCore.QSignalBlocker(self.stop):
            self.stop.setChecked("field_stop" in item)
        mask = beam or item.get("field_stop") or field_stop(item)
        for box, value in zip(self.sizes, mask["size_mm"]):
            with QtCore.QSignalBlocker(box):
                box.setValue(value)
        self.edge.load(beam["beam"] if beam else mask)
        if beam:
            profile = text("高斯", "Gaussian") if beam["beam"]["profile"] == "gaussian" else text("轮廓", "Outline")
            self.beam_info.setText(f"{profile} · RGB {beam['light_rgb']} × {beam['dose']:g}")
        with QtCore.QSignalBlocker(self.order):
            self.order.setCurrentIndex(self.order.findData(item.get("order")))
        for spin, value in ((self.enabled, item["enabled"]), (self.inherit, not item.get("temperature_k"))):
            with QtCore.QSignalBlocker(spin):
                spin.setChecked(value)
        for key, spin in self.fields.items():
            with QtCore.QSignalBlocker(spin):
                if key in ("x_mm", "y_mm"):
                    spin.setRange(*((-800000., 800000.) if beam else LIMITS[key]))
                spin.setValue((item.get(key) or 5500.) if key == "temperature_k" else item.get(key, 0.))
        self.fields["temperature_k"].setEnabled(not self.spectral and not self.inherit.isChecked())
        self.show_fields()
        self.plan.refresh()

    def show_fields(self):
        item = self.current()
        beam = item["kind"] == "beam"
        detail = self.details.isChecked()
        for key, spin in self.fields.items():
            visible = key in item and (detail or key not in self.advanced)
            self.labels[key].setVisible(visible)
            spin.setVisible(visible)
        self.inherit.setVisible(detail and not beam)
        self.order_label.setVisible(detail and "order" in item)
        self.order.setVisible(detail and "order" in item)
        self.beam_info.setVisible(detail and beam)
        self.stop.setVisible(not beam)
        for widget in (self.edge, self.dimensions, self.size_label):
            widget.setVisible(beam or self.stop.isChecked())

    def edit_edge(self):
        item = self.current()
        beam = item.get("footprint")
        if not beam and not self.stop.isChecked():
            item.pop("field_stop", None)
        else:
            mask = beam or item.get("field_stop")
            sender = self.sender()
            if sender == self.stop:
                item["field_stop"] = mask = dict(size_mm=[box.value() for box in self.sizes])
            elif sender in self.sizes:
                mask["size_mm"][self.sizes.index(sender)] = sender.value()
            if sender in (self.edge, self.stop):
                if beam:
                    beam["beam"] = self.edge.apply(beam["beam"])
                else:
                    mask.update(edge_hardness=self.edge.fraction, spread_mm=self.edge.radius)
        if self.sender() == self.stop:
            self.show_fields()
        self.plan.refresh()

    def update_item(self):
        item = self.current()
        item["enabled"] = self.enabled.isChecked()
        self.fields["temperature_k"].setEnabled(not self.spectral and not self.inherit.isChecked())
        sender = self.sender()
        if sender == self.order:
            item["order"] = self.order.currentData()
        for key, spin in self.fields.items():
            if sender == spin or (sender == self.inherit and key == "temperature_k"):
                item[key] = 0. if key == "temperature_k" and self.inherit.isChecked() else spin.value()
        self.plan.refresh()


class RigButton(QtWidgets.QPushButton):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.load([])
        self.clicked.connect(self.edit)

    def load(self, entries):
        self.items = lights(entries) if entries else []
        n = len(self.items) or 1
        self.setText(text(f"布置灯光…  ({n})", f"Edit lamps…  ({n})"))

    def value(self):
        return deepcopy(self.items or [lamp()])

    def edit(self):
        dialog = LightEditor(self.value(), self)
        if dialog.exec():
            self.load(dialog.items)
            self.changed.emit()
        dialog.deleteLater()
