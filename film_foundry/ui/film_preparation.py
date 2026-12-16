"""One draft for stock artwork, in-camera imprint and physical rebates."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from film_foundry.app.preparation_preset import (
    apply_preparation, load_preparation, overridden_parts, save_preparation,
)
from film_foundry.contracts.roll_coating import ARTWORK, has_layer_stock
from film_foundry.core.film_border import (
    ROLL_120_FORMATS, edge_imprint_is_active, edge_imprint_label,
    picture_imprint_border, validate_film_border_config,
)
from film_foundry.core.media import stock_reflection_only
from film_foundry.core.roll_coating import EXTRA_GATES, design_gate, has_field
from .curve_editor import text
from .control_reset import reset_button
from .inline_editor import present_inline_editor
from .material_preview import MaterialPreview
from .qt import QtCore, QtWidgets, literal_caption
from .status_label import StatusLabel, reserve_when_hidden
from .typography import ui_px
from .workflow_text import imprint_style_label


def preparation_summary(pattern, border):
    active = []
    if pattern:
        active.append(text("特种制备", "Artwork"))
    if edge_imprint_is_active(border):
        active.append(text("片内打印", "Imprint"))
    if border.enabled:
        active.append(text("边字齿孔", "Rebates"))
    return " · ".join(active) or text("未启用", "Off")


def artwork_summary(pattern):
    if not pattern:
        return text("沿用原片的涂层", "Original coating")
    if pattern["model"] != ARTWORK:
        return text("条带涂布", "Striped coating")
    parts = []
    if pattern["shapes"]:
        parts.append(text(f'{len(pattern["shapes"])} 个轮廓', f'{len(pattern["shapes"])} shapes'))
    if has_layer_stock(pattern):
        parts.append(text("逐层遮版", "Layer masks"))
    if pattern.get("stripe"):
        parts.append(text("条带", "Stripes"))
    if "imprint" in pattern:
        parts.append(text("印花", "Print"))
    if has_field(pattern, "flash"):
        parts.append(text("预曝光", "Pre-exposure"))
    return " · ".join(parts)


class FilmPreparationDialog(QtWidgets.QDialog):
    def __init__(self, config, parent=None, *, preset=None, photo=None, photo_seed_offset=None, photo_recipe=None,
                 source_preview=None, frame_settings=None):
        super().__init__(parent)
        self.frame_settings = frame_settings
        self.initial = config
        self.initial_preset = self.preset = deepcopy(preset)
        self.draft = deepcopy(config)
        self.photo = photo
        self.photo_recipe = photo_recipe
        self.source_preview = source_preview
        self.setWindowTitle(text("片材制备", "Film preparation"))
        area = self.screen().availableGeometry()
        self.resize(min(940, area.width()-32), min(600, area.height()-60))
        outer = QtWidgets.QVBoxLayout(self)
        header = QtWidgets.QHBoxLayout()
        outer.addLayout(header)
        self.preset_name = QtWidgets.QLabel()
        self.preset_name.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.preset_name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        header.addWidget(self.preset_name, 1)
        for caption, callback in ((text("载入预设…", "Load preset…"), self.choose_preset),
                                  (text("另存预设…", "Save preset as…"), self.choose_destination)):
            button = QtWidgets.QPushButton(caption)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            header.addWidget(button)
        self.restore_all = QtWidgets.QPushButton(text("恢复预设", "Restore preset"))
        self.restore_all.setAutoDefault(False)
        self.restore_all.clicked.connect(lambda: self.restore_preset())
        header.addWidget(self.restore_all)
        body = QtWidgets.QHBoxLayout()
        outer.addLayout(body, 1)
        options = QtWidgets.QVBoxLayout()
        options.setSpacing(10)
        left = QtWidgets.QWidget()
        left.setLayout(options)
        scroll = QtWidgets.QScrollArea()
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(left)
        body.addWidget(scroll)
        button_width = 0
        self.stock = QtWidgets.QLabel()
        self.stock.setWordWrap(True)
        self.stock.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        options.addWidget(self.stock)
        self.labels = []
        self.part_resets = {}
        for key, caption, callback in (
            ("artwork", text("特种制备 · 涂布、印花与预曝光…", "Coating, print & pre-exposure…"), self.edit_artwork),
            ("imprint", text("片内打印 · 激光与日期…", "Picture imprint & date…"), self.edit_imprint),
            ("border", text("片边 · 边字与齿孔…", "Edge lettering & perforations…"), self.edit_border),
        ):
            button = QtWidgets.QPushButton(literal_caption(caption))
            button.setMinimumHeight(34)
            button.setAutoDefault(False)
            button_width = max(button_width, button.sizeHint().width())
            button.clicked.connect(callback)
            options.addWidget(button)
            label = QtWidgets.QLabel()
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            line = QtWidgets.QHBoxLayout()
            options.addLayout(line)
            line.addWidget(label, 1)
            undo = reset_button(self)
            undo.setToolTip(text("仅将此项恢复为制备预设的值", "Restore only this part from the preset"))
            undo.setAccessibleName(caption + " · " + undo.toolTip())
            undo.clicked.connect(lambda checked=False, part=key: self.restore_preset(part))
            self.part_resets[key] = undo
            line.addWidget(undo)
            self.labels.append(label)
            options.addSpacing(6)
        options.addStretch()
        note = QtWidgets.QLabel(text("应用后只更新当前工作区。另存预设会将三项设置一起写入文件。",
                                     "Apply changes to this workspace. Save preset as writes all three settings to a file."))
        note.setWordWrap(True)
        options.addWidget(note)
        margins = options.contentsMargins()
        gutter = scroll.verticalScrollBar().sizeHint().width()
        scroll.setFixedWidth(max(ui_px(244), button_width + margins.left() + margins.right() + gutter))
        result = QtWidgets.QGroupBox(text("冲扫小样", "Processed preview"))
        self.preview = MaterialPreview(self.preview_config, photo=photo, photo_seed_offset=photo_seed_offset,
                                       adjustable_size=True)
        preview_layout = QtWidgets.QVBoxLayout(result)
        preview_layout.addWidget(self.preview)
        self.direct = QtWidgets.QCheckBox(text("透射直读 · 仅用于小样", "Direct transmission · preview only"))
        self.direct.setVisible(not stock_reflection_only(config.film))
        self.direct.setToolTip(text("保留片基颜色和底片极性，便于区分露底与齿孔。", "Keep base colour and film polarity to distinguish bare support from holes."))
        self.direct.toggled.connect(self.preview.invalidate)
        preview_layout.addWidget(self.direct)
        if photo:
            self.preview.target.setCurrentIndex(self.preview.target.findData("photo"))
        body.addWidget(result, 1)
        self.error = StatusLabel(lines=1)
        reserve_when_hidden(self.error)
        outer.addWidget(self.error)
        actions = QtWidgets.QDialogButtonBox
        key = actions.StandardButton
        buttons = actions(key.Ok | key.Cancel | key.Reset)
        buttons.button(key.Ok).setText(text("应用制备", "Apply"))
        buttons.button(key.Cancel).setText(text("取消", "Cancel"))
        buttons.button(key.Reset).setText(text("还原到打开时", "Reset to opening settings"))
        buttons.button(key.Reset).clicked.connect(self.reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.refresh()

    def choose_preset(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, text("载入片材制备预设", "Load preparation preset"),
                                                       "", "Film Foundry (*.json)")
        if path:
            self.open_preset(path)

    def choose_destination(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, text("另存片材制备预设", "Save preparation preset as"),
                                                       "preparation.json", "Film Foundry (*.json)")
        if path:
            self.save_preset(path if Path(path).suffix.lower() == ".json" else path + ".json")

    def open_preset(self, path):
        try:
            preset = load_preparation(path)
            draft = apply_preparation(self.draft, preset)
        except (ValueError, OSError) as exc:
            self.show_error(exc)
            return
        self.draft, self.preset = draft, preset
        self.refresh()

    def save_preset(self, path):
        try:
            self.preset = save_preparation(path, self.draft)
        except (ValueError, OSError) as exc:
            self.show_error(exc)
            return
        self.refresh(update_preview=False)

    def restore_preset(self, part=None):
        if self.preset is None:
            return
        try:
            self.draft = apply_preparation(self.draft, self.preset, part=part)
        except ValueError as exc:
            self.show_error(exc)
            return
        self.refresh()

    def show_error(self, exc):
        self.error.setText(str(exc))
        self.error.show()

    def preview_config(self):
        config = self.draft
        if self.photo_recipe and self.preview.target.currentData() == "photo":
            config = self.photo_recipe(deepcopy(config))
        if self.direct.isChecked() and not stock_reflection_only(config.film):
            from film_foundry.core.scan_runtime import configure_scan_interpretation
            config = replace(config, scanner=replace(config.scanner, capture_geometry="transmission",
                                                     scan_normalize=False, scan_fixed_range=None))
            configure_scan_interpretation(config, "direct")
        return config

    def gate(self):
        return design_gate(self.draft.film_border, self.draft.chemistry.frame_size)

    def refresh(self, *, update_preview=True):
        self.error.hide()
        changed = overridden_parts(self.draft, self.preset)
        title = text("当前工作区", "Workspace settings")
        if self.preset:
            title = text("制备预设 · ", "Preset · ") + self.preset["name"]
        self.preset_name.setText(title)
        self.preset_name.setToolTip(title)
        self.restore_all.setEnabled(bool(changed))
        for key, button in self.part_resets.items():
            button.setVisible(key in changed)
        border = self.draft.film_border
        gate = self.gate()
        name = text("135 半格", "135 half frame") if gate == "half_frame" else gate
        self.stock.setText(f"{self.draft.film.name}  /  {name}")
        self.labels[0].setText(artwork_summary(self.draft.film.halide_pattern))
        imprint = text("关闭", "Off")
        if edge_imprint_is_active(border):
            content = edge_imprint_label(border)
            imprint = imprint_style_label(border.imprint_style) + " · " + (content[:28]+"…" if len(content)>28 else content)
        elif border.imprint_style != "none":
            imprint = text("内容为空，未打印", "No text to print")
        self.labels[1].setText(imprint)
        if border.enabled:
            mode = {"attached": text("后加片边", "Attached"), "native": text("原生片边", "Native"),
                    "sprocket_panorama": text("齿孔宽幅", "Panorama")}[border.formation_mode]
            parts = [mode]
            if border.factory_marks:
                parts.append(border.stock_label or text("厂标", "Edge marks"))
            if border.edge_design:
                for side, caption in (("top", text("上", "Top ")), ("bottom", text("下", "Bottom "))):
                    edge = border.edge_design[side]
                    holes = edge["count"]
                    value = text(f"{holes} 孔", f"{holes} holes") if holes else text("无孔", "unperforated")
                    if edge["intrusion"]:
                        value += text("侵入", " inset")
                    parts.append(caption + value)
            elif gate not in ROLL_120_FORMATS and border.sprocket_rows != "none" and border.sprocket_count != 0:
                parts.append(text("打孔", "Perforated"))
            self.labels[2].setText(" · ".join(parts))
        else:
            self.labels[2].setText(text("关闭", "Off"))
        for part, label in zip(self.part_resets, self.labels):
            if part in changed:
                label.setText(text("已覆盖 · ", "Override · ") + label.text())
        if update_preview:
            self.preview.invalidate()

    def edit_artwork(self):
        from .roll_artwork import RollArtworkEditor
        gate = self.gate()
        frame = EXTRA_GATES[gate][:2] if gate in EXTRA_GATES else None
        editor = RollArtworkEditor(deepcopy(self.draft.film), self, frame_mm=frame)
        def apply():
            self.draft.film.halide_pattern = editor.value
            self.refresh()
        return present_inline_editor(self, editor, apply)

    def edit_imprint(self):
        from .imprint_dialog import ImprintDialog
        editor = ImprintDialog(picture_imprint_border(self.draft), self, source_path=self.photo)
        def apply():
            self.draft.film_border = editor.value(self.draft.film_border)
            self.refresh()
        return present_inline_editor(self, editor, apply)

    def edit_border(self):
        from .film_border_dialog import FilmBorderDialog
        from film_foundry.core.io_utils import probe_image_dimensions
        size = None
        if self.photo:
            try:
                size = probe_image_dimensions(self.photo)
            except (OSError, ValueError, RuntimeError):
                pass
        border = self.draft.film_border
        suggested = picture_imprint_border(self.draft)
        editor = FilmBorderDialog(suggested, self, source_size=size, source_path=self.photo,
                                  frame_settings=self.frame_settings,
                                  source_preview=self.source_preview if size else None)
        def apply():
            value = editor.value()
            if (not value.enabled and value.edge_design is None and value.edge_optics is None
                    and suggested.format_key != border.format_key and value.format_key == suggested.format_key):
                value = replace(value, format_key=border.format_key, formation_mode=border.formation_mode)
            self.draft.film_border = value
            self.refresh()
        return present_inline_editor(self, editor, apply)

    def reset(self):
        self.draft = deepcopy(self.initial)
        self.preset = self.initial_preset
        self.refresh()

    def accept(self):
        try:
            validate_film_border_config(self.draft.film_border)
            self.draft.film = replace(self.draft.film)
        except ValueError as exc:
            self.show_error(exc)
            return
        super().accept()
