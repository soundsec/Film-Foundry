"""Compact controls for the native strip light paths and film advance."""
from film_foundry.contracts.edge_optics import DEFAULTS, LIMITS
from .curve_editor import text
from .qt import QtWidgets


class EdgeOpticsControls(QtWidgets.QGroupBox):
    def __init__(self, value, refresh):
        super().__init__(text("独立过片与散射 · 原生片带", "Transport & scatter · native strip"))
        self.setCheckable(True)
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(10, 10, 10, 10)
        self.fields = {}
        self._setting = False
        self._refresh = refresh
        for key, title, hint in (
            ("passes", ("过片次数", "Passes"),
             ("按过片方向在受力孔壁逐次磨去乳剂。", "Each pass wears the loaded lip in the advance direction.")),
            ("hole_leak", ("孔缘漏光", "Perforation leak"),
             ("光从齿孔进入，在周围乳剂上曝光。", "Light entering the perforations exposes nearby emulsion.")),
            ("mark_halo", ("边字光晕", "Mark halation"),
             ("把部分印字灯光分散到周围，随灯色和曝光量变化。", "Spread a fraction of the printing light, following lamp colour and dose.")),
            ("radius_mm", ("光晕半径", "Halo radius"),
             ("按片门毫米换算的散射标准差。", "Scatter standard deviation in gate millimetres.")),
        ):
            spin = QtWidgets.QSpinBox() if key == "passes" else QtWidgets.QDoubleSpinBox()
            scale = 100 if key in ("hole_leak", "mark_halo") else 1
            spin.setRange(*(n * scale for n in LIMITS[key]))
            if scale == 100:
                spin.setSuffix(" %")
                spin.setSingleStep(2)
            elif key == "radius_mm":
                spin.setDecimals(3)
                spin.setSingleStep(.01)
                spin.setSuffix(" mm")
            spin.setToolTip(text(*hint))
            form.addRow(text(*title), spin)
            spin.valueChanged.connect(self._changed)
            self.fields[key] = (spin, scale)
            setattr(self, key, spin)
        self.toggled.connect(self._changed)
        self.set_value(value)

    def set_context(self, has_holes, has_lamp):
        self.passes.setEnabled(has_holes)
        self.hole_leak.setEnabled(has_holes)
        self.mark_halo.setEnabled(has_lamp)
        self.radius_mm.setEnabled(has_lamp and self.mark_halo.value() > 0)

    def _changed(self, *_):
        if not self._setting:
            self._refresh()

    def set_value(self, value):
        self._setting = True
        try:
            self.setChecked(value is not None)
            self._base = dict(value or DEFAULTS)
            for key, (spin, scale) in self.fields.items():
                spin.setValue(self._base[key] * scale)
            self._initial = {key: spin.value() for key, (spin, _) in self.fields.items()}
        finally:
            self._setting = False

    def value(self):
        if not self.isChecked():
            return None
        result = self._base.copy()
        for key, (spin, scale) in self.fields.items():
            if spin.value() != self._initial[key]:
                result[key] = spin.value() if scale == 1 else spin.value() / scale
        return result
