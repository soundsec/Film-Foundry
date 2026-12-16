"""Shared emulsion-face controls for the light table and the scanner."""
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.curve_editor import text


class ReliefResponseDialog(QtWidgets.QDialog):
    """Edit the response of a stock independently from the viewing gain."""
    def __init__(self, film, parent=None):
        super().__init__(parent)
        from dataclasses import replace
        from film_foundry.contracts.relief_response import material_response
        self.setWindowTitle(text("乳剂起伏与干燥", "Emulsion relief and drying"))
        form = QtWidgets.QFormLayout(self)
        auto = material_response(replace(film, relief_response=None))
        self.custom = QtWidgets.QCheckBox(text("使用自定义材料参数", "Use custom stock parameters"))
        self.custom.setChecked(film.relief_response is not None)
        form.addRow(self.custom)
        self.controls = {}
        self.original = material_response(film)
        for key, label, lo, hi, step, multiplier, unit in (
            ("retention", text("起伏保留率", "Relief retention"), 0., 100., 1., 100., " %"),
            ("layer_um", text("每层名义胶厚", "Gelatin per layer"), .05, 50., .1, 1., " µm"),
            ("roughness", text("基础粗糙度", "Base roughness"), .025, 1., .01, 1., ""),
            ("drying_tau_s", text("干燥时间常数", "Drying time constant"), 1., 86400., 5., 1., " s"),
        ):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setDecimals(4)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setSuffix(unit)
            spin.setValue(self.original[key] * multiplier)
            self.controls[key] = spin, multiplier, spin.value()
            form.addRow(label, spin)
        note = QtWidgets.QLabel(text(
            "按当前片种自动设置时，起伏保留率为 {:.0%}。\n保存干层几何后可观察胶厚、粗糙度和干燥的共同作用。",
            "Automatic retention for this stock is {:.0%}.\nArchive dry geometry to include layer thickness, roughness and drying."
        ).format(auto["retention"]))
        form.addRow(note)
        self._draft = {k: spin.value() for k, (spin, _, _) in self.controls.items()}
        def update(active):
            for key, (spin, multiplier, _) in self.controls.items():
                if not active:
                    self._draft[key] = spin.value()
                spin.setEnabled(active)
                spin.setValue(self._draft[key] if active else auto[key]*multiplier)
        self.custom.toggled.connect(update)
        update(self.custom.isChecked())
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton(text("应用", "Apply"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(text("取消", "Cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def response(self):
        if not self.custom.isChecked():
            return None
        from film_foundry.contracts.relief_response import validate_response
        draft = self.original.copy()
        for key, (spin, multiplier, original) in self.controls.items():
            if spin.value() != original:
                draft[key] = spin.value() / multiplier
        return validate_response(draft)


class ReliefControls(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, *, compact=False):
        super().__init__()
        from film_foundry.core.film_relief import Relief
        defaults = Relief()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.fields = {}
        for i, (key, caption, low, high, step, suffix, initial, hint) in enumerate((
            ("relief_height_um", text("起伏标尺", "Height scale"), -20., 20., .25, " µm", defaults.height_um,
             text("已有干层几何时 3 µm 为原比例。旧片按三份染料等效量估算。零为平面，负值翻转凹凸。",
                  "3 µm preserves archived thickness. Legacy masters use three dye equivalents. Zero flattens slopes.")),
            ("relief_roughness", text("粗糙度", "Roughness"), .025, 1., .005, "", defaults.roughness,
             text("GGX 粗糙度，0.1 保留归档值。越小反光越集中。", "0.1 preserves archived GGX alpha. Smaller values narrow the highlight.")),
            ("relief_azimuth_deg", text("方位角", "Azimuth"), -180., 180., 15., "°", defaults.azimuth_deg,
             text("0° 向右，90° 向下。自由布光时只旋转观察方向。",
                  "0° points right, 90° down. With placed lights only the eye direction rotates.")),
        )):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setDecimals(3 if key == "relief_roughness" else 2)
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setSuffix(suffix)
            spin.setValue(initial)
            spin.setAccessibleName(caption)
            spin.setToolTip(hint)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda _: self.changed.emit())
            row, column = (i, 0) if compact else (0, 2*i)
            grid.addWidget(QtWidgets.QLabel(caption), row, column)
            grid.addWidget(spin, row, column+1)
            grid.setColumnStretch(column+1, 1)
            self.fields[key] = spin

    def values(self):
        return {key: spin.value() for key, spin in self.fields.items()}

    def load(self, settings):
        for key, spin in self.fields.items():
            with QtCore.QSignalBlocker(spin):
                spin.setValue(getattr(settings, key))
