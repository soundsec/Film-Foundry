"""Body selection and angle controls for the regular desktop scanner."""
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.curve_editor import text
from film_foundry.ui.optical_source_panel import BODY_LABELS


class CaptureGeometry(QtWidgets.QComboBox):
    """The requested path survives a temporary switch to an opaque support."""

    def __init__(self):
        super().__init__()
        self.addItem(text("随介质", "Match medium"), "auto")
        self.addItem(text("透射扫描", "Transmission"), "transmission")
        self.addItem(text("反射扫描", "Reflection"), "reflection")
        self.setAccessibleName(text("采集光路", "Capture geometry"))
        self._requested = None
        self.lock_reflection(False)

    def load(self, value):
        with QtCore.QSignalBlocker(self):
            self._requested = None
            self.setCurrentIndex(self.findData(value))

    def lock_reflection(self, opaque):
        self.opaque = opaque
        with QtCore.QSignalBlocker(self):
            if opaque:
                if self._requested is None:
                    self._requested = self.currentData()
                self.setCurrentIndex(self.findData("reflection"))
            elif self._requested is not None:
                self.setCurrentIndex(self.findData(self._requested))
                self._requested = None
            self.setEnabled(not opaque)
            self.model().item(self.findData("transmission")).setEnabled(not opaque)
            self.setItemText(self.findData("reflection"),
                             text("反射扫描 · 不透光", "Reflection · opaque") if opaque
                             else text("反射扫描", "Reflection"))
        self.setToolTip(text("此材料不透光，已锁定反射扫描。", "Opaque material. Reflection only.") if opaque else
                        text("透明片可透射扫描，或用白背板反射扫描。光路不改变正负片解释。",
                             "Use transmission or reflection over a white backing. Polarity is independent."))


class FilmOpticsControls(QtWidgets.QWidget):
    """One film model for both optical paths. Stored values survive temporary locks."""
    changed = QtCore.Signal()

    def __init__(self, group, resets):
        super().__init__(group.qt)
        from film_foundry.core.scan_slab import FAST_MODEL, MODEL
        from film_foundry.model.config import ScannerConfig
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.model = QtWidgets.QComboBox()
        self.model.addItem(text("有效光程", "Effective path"), "effective")
        self.model.addItem(text("平行片 · 多次反射", "Slab · multiple reflections"), MODEL)
        self.model.addItem(text("平行片 · 快速反射", "Slab · fast reflection"), FAST_MODEL)
        self.model.setItemData(self.model.count()-1, text(
            "背板回光和无影入射按光密度查表。浮雕、灯位及透射仍逐点计算。",
            "Tabulate diffuse backing return and dome illumination. Relief, lamp positions and transmission remain per pixel."
        ), QtCore.Qt.ItemDataRole.ToolTipRole)
        title = text("胶片光学", "Film optics")
        self.model.setAccessibleName(title)
        self.model.setToolTip(text("平行片将母版密度视为片内单程衰减，另算两侧空气界面的反射。反射档采集漫反射背板回光，排除镜面直反光。",
                                   "Slab mode interprets the master as internal single-pass density. Both air interfaces are explicit. Reflection collects diffuse backing return and excludes specular glare."))
        grid.addWidget(QtWidgets.QLabel(title), 0, 0)
        grid.addWidget(self.model, 0, 1, 1, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.model.currentIndexChanged.connect(lambda _: self.changed.emit())
        resets.add(group.qt, "scanner.film_optics", self.model.currentIndex, self.model.setCurrentIndex)
        self.fields = {}
        for key, label, row, col, low, high, step, suffix in (
            ("slab_refractive_index", text("相对折射率", "Index ratio"), 1, 0, 1., 3., .01, ""),
            ("slab_quadrature_order", text("积分阶数", "Order"), 1, 2, 4, 64, 4, ""),
            ("transmission_cone_deg", text("透射锥半角", "Cone half-angle"), 2, 0, 0., 90., 1., "°"),
            ("slab_backing_reflectance", text("背板反射率", "Card reflectance"), 2, 0, 0., 100., 1., " %"),
        ):
            spin = QtWidgets.QSpinBox() if key == "slab_quadrature_order" else QtWidgets.QDoubleSpinBox()
            if isinstance(spin, QtWidgets.QDoubleSpinBox):
                spin.setDecimals(5 if key == "slab_refractive_index" else 3)
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(label)
            spin.valueChanged.connect(lambda _: self.changed.emit())
            caption = QtWidgets.QLabel(label)
            grid.addWidget(caption, row, col)
            grid.addWidget(spin, row, col+1, 1, 3 if row == 2 else 1)
            self.fields[key] = (spin, caption)
            resets.add(group.qt, "scanner."+key, spin.value, spin.setValue)
        self.fields["transmission_cone_deg"][0].setToolTip(text(
            "0° 为垂直透射。增大半角可观察均匀背光经不同角度透过胶片的平均值。",
            "0° gives normal incidence. Larger cones average uniform backlight over accepted directions."))
        self.fields["slab_quadrature_order"][0].setToolTip(text(
            "角度积分的取样数。提高阶数可检查结果是否收敛。", "Angular quadrature nodes. Increase to check convergence."))
        from film_foundry.ui.relief_controls import ReliefControls
        self.front = QtWidgets.QCheckBox(text("乳剂面反光与浮雕", "Emulsion reflection and relief"))
        self.front.setToolTip(text("起伏按母版染料量或净光密度估计。背板反射率设为零可单看乳剂反光。",
                                   "Estimate relief from dye load or net density. Set the card to 0% for the front surface alone."))
        self.front.toggled.connect(lambda _: self.changed.emit())
        self.relief = ReliefControls(compact=True)
        self.relief.changed.connect(self.changed.emit)
        grid.addWidget(self.front, 3, 0, 1, 4)
        grid.addWidget(self.relief, 4, 0, 1, 4)
        resets.add(group.qt, "scanner.emulsion_relief", self.front.isChecked, self.front.setChecked)
        for key, spin in self.relief.fields.items():
            resets.add(group.qt, "scanner."+key, spin.value, spin.setValue)
        self.load(ScannerConfig())

    def sync(self, available, reflected, *, film=True):
        self.setVisible(available)
        active = self.model.currentData() != "effective"
        self.front.setVisible(available and active and reflected and film)
        self.relief.setVisible(not self.front.isHidden() and self.front.isChecked())
        for key, widgets in self.fields.items():
            visible = active
            if key == "transmission_cone_deg":
                visible &= not reflected
            elif key == "slab_backing_reflectance":
                visible &= reflected
            for widget in widgets:
                widget.setVisible(visible)
        self.fields["slab_quadrature_order"][0].setEnabled(
            reflected or self.fields["transmission_cone_deg"][0].value() > 0)

    def load(self, scanner):
        with QtCore.QSignalBlocker(self.model):
            self.model.setCurrentIndex(self.model.findData(scanner.film_optics))
        with QtCore.QSignalBlocker(self.front):
            self.front.setChecked(scanner.emulsion_relief)
        self.relief.load(scanner)
        for key, (spin, _) in self.fields.items():
            value = getattr(scanner, key)
            with QtCore.QSignalBlocker(spin):
                spin.setValue(value * 100. if key == "slab_backing_reflectance" else value)

    def write(self, scanner):
        scanner.film_optics = "effective" if self.isHidden() else self.model.currentData()
        scanner.emulsion_relief = not self.front.isHidden() and self.front.isChecked()
        for key, value in self.relief.values().items():
            setattr(scanner, key, value)
        for key, (spin, _) in self.fields.items():
            value = spin.value()
            setattr(scanner, key, value / 100. if key == "slab_backing_reflectance" else value)


class SensorControls(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields = {}
        for key, label, maximum, scale in (
            ("stray_light_fraction", text("杂散光比例", "Stray light"), 100, 100),
            ("stray_light_radius_px", text("散射半径", "Radius"), 512, 1),
            ("dark_signal", text("暗信号", "Dark offset"), 100, 100),
            ("readout_bits", text("读出位深", "Readout depth"), 24, 1),
        ):
            box = QtWidgets.QDoubleSpinBox() if scale == 100 else QtWidgets.QSpinBox()
            if scale == 100:
                box.setDecimals(6)
                box.setSingleStep(.01)
                box.setSuffix(" %")
            elif key == "readout_bits":
                box.setSpecialValueText(text("连续", "Continuous"))
                box.setSuffix(" bit")
            else:
                box.setMinimum(1)
                box.setSuffix(" px")
            box.setMaximum(maximum)
            box.setKeyboardTracking(False)
            box.setAccessibleName(label)
            box.valueChanged.connect(self._change)
            self.fields[key] = (box, scale)
            form.addRow(label, box)
        self.setToolTip(text("杂散光按扫描像素半径混合周围的光。暗信号按满量程计。两项为零并使用连续读出时为理想采集。",
                             "Redistribute light across nearby scan pixels. Dark offset is a percentage of full scale. Zero offsets and continuous readout give ideal capture."))
        from film_foundry.model.config import ScannerConfig
        self.load(ScannerConfig())

    def _change(self):
        self._sync_radius()
        self.changed.emit()

    def _sync_radius(self):
        self.fields["stray_light_radius_px"][0].setEnabled(self.fields["stray_light_fraction"][0].value() > 0)

    def load(self, scanner):
        for name, (box, scale) in self.fields.items():
            with QtCore.QSignalBlocker(box):
                box.setValue(getattr(scanner, name) * scale)
        self._sync_radius()

    def write(self, scanner):
        for name, (box, scale) in self.fields.items():
            setattr(scanner, name, box.value() / scale if scale == 100 else box.value())


class SurfaceControls(QtWidgets.QWidget):
    body_changed = QtCore.Signal(bool)
    angles_changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.body = QtWidgets.QComboBox()
        self.body.setAccessibleName(text("扫描片体", "Scan body"))
        self.body.currentIndexChanged.connect(self._body_changed)
        grid.addWidget(self.body, 0, 0, 1, 4)
        self.single_body = QtWidgets.QLabel()
        grid.addWidget(self.single_body, 0, 0, 1, 4)
        self._bodies = ()
        self._view_available = True
        self.silver_surface = False
        self.hide()

    def build_lighting(self, group, resets):
        """The optical controls live alongside the lamp, independently of body selection."""
        self.angles = QtWidgets.QWidget(group.qt)
        grid = QtWidgets.QGridLayout(self.angles)
        grid.setContentsMargins(0, 0, 0, 0)
        self.lighting = QtWidgets.QComboBox()
        self.lighting.addItem(text("定向照明", "Directional"), "directional")
        self.lighting.addItem(text("无影均匀照明", "Uniform diffuse"), "diffuse")
        self.lighting.addItem(text("自由布光 · 扩展", "Free placement · advanced"), "free")
        from .reflection_lights import RigButton
        self.rig = RigButton()
        self.rig.compact = True
        self.rig.changed.connect(self.angles_changed.emit)
        resets.add(group.qt, "scanner.reflection_lights", lambda: self.rig.items, self.rig.load)
        self.lighting.setAccessibleName(text("反射布光", "Front lighting"))
        self.lighting.setToolTip(text("自由布光可混用点灯、条灯和投影光束。各灯可单独调节边缘硬度和扩散度。",
                                      "Place points, strips and projected beams. Adjust hardness and spread per lamp."))
        self.lighting.currentIndexChanged.connect(lambda _: self.show_lighting(not self.angles.isHidden()))
        self.lighting.currentIndexChanged.connect(lambda _: self.angles_changed.emit())
        grid.addWidget(QtWidgets.QLabel(text("反射布光", "Lighting")), 0, 0)
        grid.addWidget(self.lighting, 0, 1)
        grid.setColumnStretch(1, 1)
        resets.add(group.qt, "scanner.reflection_lighting", self.lighting.currentIndex, self.lighting.setCurrentIndex)
        self.light, self.view = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        grid.addWidget(self.rig, 1, 0, 1, 2)
        self.light_label = QtWidgets.QLabel(text("入射角", "Incident"))
        self.view_label = QtWidgets.QLabel(text("接收角", "Sensor"))
        self.angle_sliders = {}
        for label, spin, name in ((self.light_label, self.light, "reflection_light_angle"),
                                  (self.view_label, self.view, "reflection_view_angle")):
            spin.setRange(-80., 80.)
            spin.setSuffix("°")
            spin.setAccessibleName(label.text())
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda _: self.angles_changed.emit())
            slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
            slider.setAccessibleName(label.text())
            slider.setRange(-800, 800)
            slider.setSingleStep(10)
            slider.setPageStep(50)
            slider.setTracking(False)
            def reflect(value, handle=slider):
                with QtCore.QSignalBlocker(handle):
                    handle.setValue(round(value*10))
            slider.valueChanged.connect(lambda value, target=spin: target.setValue(value/10.))
            spin.valueChanged.connect(reflect)
            self.angle_sliders[spin] = slider
            row = 1 if spin == self.light else 2
            grid.addWidget(label, row, 0)
            line = QtWidgets.QHBoxLayout()
            line.addWidget(slider, 1)
            line.addWidget(spin)
            grid.addLayout(line, row, 1)
            resets.add(group.qt, "scanner."+name, spin.value, spin.setValue)
        self.angles.setToolTip(text("角度相对表面法线。两角大小相等、方向相反时接近镜面反射。",
                                    "Angles from the normal. Opposite signed angles align the mirror reflection."))
        return self.angles

    def show_lighting(self, reflected):
        self.angles.setVisible(reflected)
        self.rig.setVisible(self.lighting.currentData() == "free")
        for widget in (self.light_label, self.light, self.angle_sliders[self.light]):
            widget.setVisible(self.lighting.currentData() == "directional")
        for widget in (self.view_label, self.view, self.angle_sliders[self.view]):
            widget.setVisible(self._view_available)

    def _body_changed(self, index):
        if index >= 0:
            self.body_changed.emit(self.negative_selected())

    def negative_selected(self):
        index = self.body.currentIndex()
        return index >= 0 and bool(self._bodies[index]["usable_negative"])

    def sync(self, metadata, geometry):
        from film_foundry.core.film_surface_optics import MODEL
        process = metadata.get("film_process_model") or {}
        self.rig.stock = metadata.get("artwork") or process.get("halide_pattern")
        self.rig.frame = metadata.get("artwork_frame_mm")
        self.silver_surface = (process.get("process_surface") or {}).get("observation") == MODEL
        bodies = tuple(metadata.get("bodies", ()))
        if bodies != self._bodies:
            self._bodies = bodies
            with QtCore.QSignalBlocker(self.body):
                self.body.clear()
                for body in bodies:
                    role = body["role"]
                    self.body.addItem(text(*BODY_LABELS.get(role, (role, role))), role)
        selected = bodies[self.body.currentIndex()] if self.body.currentIndex() >= 0 else {}
        from film_foundry.core.media import reflection_only
        opaque = (not selected["usable_negative"] if selected else
                  reflection_only(metadata.get("view_mode"), metadata.get("base_type")))
        from film_foundry.core.scan_lighting import directional_surface
        self._view_available = (not opaque or directional_surface(selected.get("role"), selected.get("schema_version", 0))
                                or "support_reflectance_rgb" in (metadata.get("film_process_model") or {}))
        geometry.lock_reflection(opaque)
        self.body.setVisible(len(bodies) > 1)
        self.single_body.setVisible(len(bodies) == 1)
        if len(bodies) == 1:
            self.single_body.setText(self.body.currentText())
        self.setVisible(bool(bodies))
        return opaque

    def load(self, scanner):
        with QtCore.QSignalBlocker(self.lighting):
            self.lighting.setCurrentIndex(self.lighting.findData(scanner.reflection_lighting))
        self.rig.load(scanner.reflection_lights)
        self.show_lighting(not self.angles.isHidden())
        for spin, degrees in ((self.light, scanner.reflection_light_angle), (self.view, scanner.reflection_view_angle)):
            with QtCore.QSignalBlocker(spin):
                spin.setValue(degrees)
            with QtCore.QSignalBlocker(self.angle_sliders[spin]):
                self.angle_sliders[spin].setValue(round(degrees*10))
        if scanner.material_role and self.body.findData(scanner.material_role) >= 0:
            with QtCore.QSignalBlocker(self.body):
                self.body.setCurrentIndex(self.body.findData(scanner.material_role))

    def write(self, scanner):
        scanner.material_role = self.body.currentData() if self._bodies else None
        scanner.reflection_lighting = self.lighting.currentData()
        scanner.reflection_lights = self.rig.value() if scanner.reflection_lighting == "free" or self.rig.items else []
        scanner.reflection_light_angle = self.light.value()
        scanner.reflection_view_angle = self.view.value()
