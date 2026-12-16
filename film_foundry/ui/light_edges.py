"""Shared optical edge controls. The stock and the observer own their own settings."""
import math

from film_foundry.contracts.roll_coating import SPREAD_MM, edge_hardness, with_edge
from .curve_editor import text
from .qt import QtCore, QtWidgets


class EdgeControls(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.hardness = QtWidgets.QDoubleSpinBox()
        self.hardness.setRange(0., 100.)
        self.hardness.setDecimals(1)
        self.hardness.setSingleStep(5.)
        self.hardness.setSuffix(" %")
        self.spread = QtWidgets.QDoubleSpinBox()
        self.spread.setDecimals(3)
        self.spread.setRange(*SPREAD_MM)
        self.spread.setSingleStep(.25)
        self.spread.setSuffix(" mm")
        self.sliders = []
        for i, (box, label, tip) in enumerate((
            (self.hardness, text("边缘硬度", "Hardness"),
             text("保留清晰轮廓的光量比例。0% 全扩散，100% 保留原光型。",
                  "Share of the original profile. 0% fully diffused, 100% unchanged.")),
            (self.spread, text("扩散度", "Spread"),
             text("片面上的扩散半径。硬度为 100% 时不扩散。",
                  "Diffusion radius on the film. Inactive at full hardness.")))):
            slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
            slider.setRange(0, 100 if i == 0 else 500)
            slider.setMinimumWidth(60)
            slider.valueChanged.connect(lambda v, b=box, n=i: b.setValue(v if not n else 10.**(v/100.-2.)))
            self.sliders.append(slider)
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self._edited)
            title = QtWidgets.QLabel(label)
            title.setBuddy(box)
            for j, widget in enumerate((title, slider, box)):
                widget.setAccessibleName(label)
                widget.setToolTip(tip)
                grid.addWidget(widget, i, j)
        grid.setColumnStretch(1, 1)

    def load(self, settings):
        self.fraction = edge_hardness(settings)
        self.radius = settings["spread_mm"]
        with QtCore.QSignalBlocker(self.hardness), QtCore.QSignalBlocker(self.spread):
            self.hardness.setValue(100.*self.fraction)
            self.spread.setValue(self.radius)
        self._sync()

    def _sync(self):
        for slider, value in zip(self.sliders, (self.hardness.value(), 100.*(math.log10(self.spread.value())+2.))):
            with QtCore.QSignalBlocker(slider):
                slider.setValue(round(value))
        for widget in (self.spread, self.sliders[1]):
            widget.setEnabled(self.hardness.value() < 100.)

    def _edited(self):
        # Editing one control must not round the other imported value.
        if self.sender() == self.hardness:
            self.fraction = self.hardness.value()/100.
        else:
            self.radius = self.spread.value()
        self._sync()
        self.changed.emit()

    def apply(self, beam):
        return with_edge(beam, self.fraction, self.radius)
