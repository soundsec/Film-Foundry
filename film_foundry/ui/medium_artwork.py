"""Shared stock-design controls for sheet and film workspaces."""
from film_foundry.contracts.roll_coating import sheet_artwork
from .curve_editor import text
from .qt import QtCore, QtWidgets


class ArtworkButton(QtWidgets.QPushButton):
    valueChanged = QtCore.Signal()

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self._pattern = None
        self.setText(text("特种制备…", "Special preparation…"))
        self.setToolTip(text("设置基底花纹、涂布留底、涂层印花与预曝光。", "Set support pattern, uncoated areas, front ink and pre-exposure."))
        self.clicked.connect(self.edit)

    def value(self):
        return sheet_artwork(self._pattern)

    def setValue(self, value):
        value = sheet_artwork(value)
        if value != self._pattern:
            self._pattern = value
            self.setText(text("特种制备 · 已设置…", "Edit preparation…") if value else
                         text("特种制备…", "Special preparation…"))
            self.valueChanged.emit()

    def edit(self):
        from .roll_artwork import RollArtworkEditor
        from film_foundry.core.material_preparation import sheet_extent
        material = self.owner.session.material_type(**self.owner.material_values())
        image = self.owner.session.image
        extent = sheet_extent(image.shape if image is not None else (1, 1), material.material_long_edge_mm)
        dialog = RollArtworkEditor(material, self.owner, sheet=True, frame_mm=extent)
        if dialog.exec():
            self.setValue(dialog.value)
        dialog.deleteLater()


class LayerStockPanel(QtWidgets.QWidget):
    """Edit one emulsion at a time, keeping each contour's other layers untouched."""
    def __init__(self, editor, film):
        super().__init__()
        from .roll_artwork import spin
        self.editor = editor
        self.row = None
        composition = (film.reaction_profile or {}).get("composition", {})
        colour = film.effective_record_count > 1 and composition.get("incorporated_couplers") != "absent"
        self.coupler_ids = set()
        self.layer = QtWidgets.QComboBox()
        self.layer.setMinimumWidth(120)
        self.layer.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        for layer in film.coating_stack["layers"]:
            if layer["kind"] == "emulsion":
                self.layer.addItem(layer["id"], layer["id"])
                if colour and layer.get("coupler_fraction", 1.):
                    self.coupler_ids.add(layer["id"])
        self.enabled = QtWidgets.QCheckBox(text("在此轮廓中指定这一层", "Set this layer in the selected shape"))
        self.silver = spin(0, 100, 100, " %")
        self.coupler = spin(0, 100, 100, " %")
        self.form = QtWidgets.QFormLayout(self)
        self.form.addRow(text("乳剂层", "Emulsion"), self.layer)
        self.form.addRow(self.enabled)
        self.form.addRow(text("银盐保留", "Silver retained"), self.silver)
        self.form.addRow(text("成色剂保留", "Coupler retained"), self.coupler)
        note = QtWidgets.QLabel(text(
            "保留率乘在全层银盐和对应色道的成色剂倍率上。同层重叠时，列表靠下的轮廓优先。取消勾选可清除此层。"
            "如需露出片基，请用“涂布留底”。",
            "Retention multiplies the overall silver and channel coupler settings. The last shape wins per layer. "
            "Uncheck to clear this layer. Use Uncoated area to uncover the support."))
        note.setWordWrap(True)
        self.form.addRow(note)
        self.layer.currentIndexChanged.connect(self.choose)
        self.enabled.toggled.connect(self.change)
        self.silver.valueChanged.connect(self.change)
        self.coupler.valueChanged.connect(self.change)

    def load(self, row, *, keep_layer=False):
        self.row = row
        stock = (row or {}).get("layer_stock", {})
        with QtCore.QSignalBlocker(self.layer):
            for i in range(self.layer.count()):
                key = self.layer.itemData(i)
                self.layer.setItemText(i, ("✓ " if key in stock else "") + key)
            if stock and not keep_layer and self.layer.currentData() not in stock:
                index = self.layer.findData(next(iter(stock)))
                if index >= 0:
                    self.layer.setCurrentIndex(index)
        self.choose()

    def choose(self):
        key = self.layer.currentData()
        values = (self.row or {}).get("layer_stock", {}).get(key)
        self.layer.setToolTip(key)
        with QtCore.QSignalBlocker(self.enabled):
            self.enabled.setChecked(values is not None)
        for name, box in (("silver", self.silver), ("coupler", self.coupler)):
            with QtCore.QSignalBlocker(box):
                box.setValue(values[name]*100 if values else 100)
            box.setEnabled(values is not None)
        self.form.setRowVisible(self.coupler, key in self.coupler_ids)
        if self.editor.panel.currentWidget() is self:
            self.preview(key in self.coupler_ids and self.editor.view_mode.currentData() == "layer_coupler")

    def preview(self, coupler=False):
        mode = self.editor.view_mode
        mode.setCurrentIndex(mode.findData("layer_coupler" if coupler else "layer_silver"))
        self.editor.view.update()

    def change(self, *_):
        if self.editor.loading or self.row is None:
            return
        key = self.layer.currentData()
        source = self.sender()
        if source is self.enabled:
            stock = self.row.setdefault("layer_stock", {})
            if self.enabled.isChecked():
                stock[key] = dict(silver=1., coupler=1.)
            else:
                stock.pop(key, None)
                if not stock:
                    del self.row["layer_stock"]
            self.load(self.row, keep_layer=True)
        else:
            name = "coupler" if source is self.coupler else "silver"
            self.row["layer_stock"][key][name] = source.value()/100
        i = self.editor.items.currentRow()
        self.editor.items.item(i).setText(self.editor.row_label(i+1, self.row))
        self.editor.view.raster_key = None
        self.preview(source is self.coupler)


class ImprintPanel(QtWidgets.QWidget):
    """One embedded full-colour tile, separate from editable vector contours."""
    def __init__(self, editor):
        super().__init__()
        from .roll_artwork import spin
        self.editor = editor
        form = QtWidgets.QFormLayout(self)
        line = QtWidgets.QHBoxLayout()
        choose = QtWidgets.QPushButton(text("导入印花…", "Import image…"))
        choose.clicked.connect(self.pick)
        self.remove = QtWidgets.QPushButton(text("移除", "Remove"))
        self.remove.clicked.connect(lambda: self.load(None))
        line.addWidget(choose)
        line.addWidget(self.remove)
        form.addRow(line)
        self.layer = QtWidgets.QComboBox()
        for key, cn, en in (("base", "基底印花", "Printed support"), ("dye", "前涂层印花", "Front ink"),
                            ("flash", "投影预曝光", "Pre-exposure"), ("reserve", "涂布留底", "Leave support bare")):
            self.layer.addItem(text(cn, en), key)
        form.addRow(text("位置", "Stage"), self.layer)
        self.fields = {}
        for key, title, lo, hi, count in (
            ("center_mm", text("中心 X / Y", "Centre X / Y"), -400000, 400000, 2),
            ("size_mm", text("宽 / 高", "Size"), .01, 400000, 2),
            ("pitch_mm", text("平铺 X / Y", "Pitch X / Y"), 0, 400000, 2),
            ("angle_deg", text("旋转", "Rotate"), -360, 360, 1),
            ("strength", text("强度", "Strength"), 0, 16, 1)):
            line = QtWidgets.QHBoxLayout()
            self.fields[key] = []
            for _ in range(count):
                box = spin(lo, hi, 0, " mm" if count == 2 else "°" if key == "angle_deg" else "")
                if key == "pitch_mm":
                    box.setSpecialValueText(text("单次", "Once"))
                if key == "strength":
                    box.setSingleStep(.1)
                line.addWidget(box)
                self.fields[key].append(box)
                box.valueChanged.connect(self.change)
            form.addRow(title, line)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        form.addRow(self.note)
        self.layer.currentIndexChanged.connect(self.change)
        self.load(editor.pattern.get("imprint"))

    def pick(self):
        from film_foundry.app.material_artwork import import_imprint
        name, _ = QtWidgets.QFileDialog.getOpenFileName(self, text("选择印花", "Choose artwork"), "",
                                                         "Image (*.png *.jpg *.jpeg *.webp *.tif *.tiff)")
        if not name:
            return
        try:
            self.load(import_imprint(name, self.layer.currentData()))
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, self.window().windowTitle(), str(exc))

    def load(self, stamp):
        if stamp:
            self.editor.pattern["imprint"] = stamp
            with QtCore.QSignalBlocker(self.layer):
                self.layer.setCurrentIndex(self.layer.findData(stamp["layer"]))
        else:
            self.editor.pattern.pop("imprint", None)
        self.update_stage()
        self.remove.setEnabled(bool(stamp))
        for key, boxes in self.fields.items():
            for i, box in enumerate(boxes):
                box.setEnabled(bool(stamp))
                if stamp:
                    with QtCore.QSignalBlocker(box):
                        box.setValue(stamp[key][i] if len(boxes)==2 else stamp[key])
        self.show_layer()

    def update_stage(self):
        from film_foundry.contracts.roll_coating import STAMP_EDGE
        stamp = self.editor.pattern.get("imprint")
        reserve = self.layer.currentData() == "reserve"
        strength = self.fields["strength"][0]
        with QtCore.QSignalBlocker(strength):
            strength.setMaximum(1. if reserve else 16.)
        if stamp:
            w, h = stamp["pixels"]
            message = text(f"已嵌入 {w} × {h} px。", f"Embedded {w} × {h} px. ")
        else:
            message = text(f"支持透明背景，最长边 {STAMP_EDGE} px。", f"Alpha supported, up to {STAMP_EDGE} px. ")
        message += text("间距为零时不平铺。", "Zero pitch disables tiling. ")
        self.note.setText(message + (text("黑色遮住涂布，白色或透明处正常涂布。强度 1 时纯黑处露出原基底。预览中白色表示露底。",
                                          "Black blocks coating at strength 1. White or transparent areas stay coated. Preview shows bare areas in white.")
                                     if reserve else text("白色不着墨，投影时亮处给光。",
                                                          "White deposits no ink and projects full light.")))

    def change(self, *_):
        stamp = self.editor.pattern.get("imprint")
        if self.sender() is self.layer:
            self.update_stage()
            if stamp and self.layer.currentData() == "reserve":
                stamp["strength"] = min(1., stamp["strength"])
        if stamp:
            stamp["layer"] = self.layer.currentData()
            for key, boxes in self.fields.items():
                if self.sender() in boxes:
                    if len(boxes)==2:
                        stamp[key][boxes.index(self.sender())] = self.sender().value()
                    else:
                        stamp[key] = boxes[0].value()
        self.show_layer()

    def show_layer(self):
        editor = self.editor
        editor.view.raster_key = None
        editor.view_mode.setCurrentIndex(editor.view_mode.findData(self.layer.currentData()))
        editor.view.update()
