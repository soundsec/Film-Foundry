"""Display endpoints and interpretation choices for captured files."""
from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtCore, QtWidgets


class DisplayLevels(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.mode = QtWidgets.QComboBox()
        self.mode.addItem(text("逐帧自动", "Auto per frame"))
        self.mode.addItem(text("固定黑白位", "Fixed endpoints"))
        self.mode.setAccessibleName(text("黑白位来源", "Endpoint source"))
        self.freeze = QtWidgets.QPushButton(text("锁定本帧", "Lock this frame"))
        self.freeze.setToolTip(text("沿用当前预览测得的黑白位，可用于整卷。更改参数后请先更新预览。",
                                    "Reuse the preview's endpoints across the roll. Refresh after edits."))
        grid.addWidget(self.mode, 0, 0, 1, 2)
        grid.addWidget(self.freeze, 0, 2, 1, 2)
        self.fields = []
        self.labels = []
        for i, title in enumerate((text("黑位", "Black"), text("白位", "White"))):
            label = QtWidgets.QLabel(title)
            box = QtWidgets.QDoubleSpinBox()
            box.setAccessibleName(title)
            box.setDecimals(5)
            box.setSuffix(" %")
            box.setSingleStep(.1)
            box.setRange(0., 100.)
            box.setValue(i * 100.)
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self._edited)
            self.labels.append(label)
            self.fields.append(box)
            grid.addWidget(label, 1, 2*i)
            grid.addWidget(box, 1, 2*i+1)
            grid.setColumnStretch(2*i+1, 1)
        self.rgb_note = QtWidgets.QLabel(text("已锁定本帧的 RGB 分通道黑白位", "RGB endpoints locked from this frame"))
        grid.addWidget(self.rgb_note, 1, 0, 1, 4)
        self._pair = (0., 1.)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.freeze.clicked.connect(self._freeze)
        self.preview(None)
        self._sync()

    def preview(self, levels):
        self._measured = None
        if levels and levels.get("source") == "per_frame":
            pair = (tuple(levels["black"]), tuple(levels["white"]))
            if all(0 <= a < b <= 1 and b-a > 1e-6 for a,b in zip(*pair)):
                self._measured = pair if levels["mode"] == "rgb" else (pair[0][0], pair[1][0])
        self.freeze.setEnabled(self._measured is not None)

    def _freeze(self):
        if self._measured is not None:
            self.load(self._measured)
            self.changed.emit()

    def _edited(self):
        self._pair = tuple(box.value()/100. for box in self.fields)
        self._sync()
        self.changed.emit()

    def _mode_changed(self):
        self._sync()
        self.changed.emit()

    def _sync(self):
        fixed = bool(self.mode.currentIndex())
        rgb = isinstance(self._pair[0], (list, tuple))
        self.freeze.setVisible(not fixed)
        self.rgb_note.setVisible(fixed and rgb)
        if rgb:
            self.rgb_note.setToolTip("RGB　" + " / ".join(f"{a:.5f} – {b:.5f}" for a,b in zip(*self._pair)))
        for widget in self.fields + self.labels:
            widget.setVisible(fixed and not rgb)
        if not rgb:
            black, white = self.fields
            with QtCore.QSignalBlocker(black), QtCore.QSignalBlocker(white):
                black.setMaximum(100.)
                white.setMinimum(0.)
                black.setValue(100. * self._pair[0])
                white.setValue(100. * self._pair[1])
                black.setMaximum(white.value() - .00011)
                white.setMinimum(black.value() + .00011)

    def read(self):
        return self._pair if self.mode.currentIndex() else None

    def load(self, value):
        self._pair = (0., 1.) if value is None else value
        with QtCore.QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(int(value is not None))
        self._sync()


class RawInterpretation(QtWidgets.QComboBox):
    """A captured reflection alone carries no information about image polarity."""
    def __init__(self):
        super().__init__()
        self.addItem(text("直接看采集值", "View captured values"), "direct")
        self.addItem(text("负片转正", "Invert negative"), "negative")
        self.addItem(text("按正片显示", "View positive"), "positive")
        self.addItem(text("自定片底与极性", "Manual base and polarity"), "manual")
        self.setAccessibleName(text("RAW 解释", "RAW interpretation"))
        self.setToolTip(text("直接查看跳过片底校正、转正和成片调整。缺少极性记录的反射文件从此处开始。",
                             "View captured values without base correction, inversion or output adjustments. This is the default for reflections of unknown polarity."))
        self.source = None
        self.hide()

    def load(self, mode):
        if self.source and mode == "auto":
            polarity = self.source[1]
            mode = "direct" if polarity == "undetermined" else polarity
        with QtCore.QSignalBlocker(self):
            self.setCurrentIndex(self.findData(mode))

    def set_source(self, source):
        self.source = source
        self.setVisible(bool(source))
        if source:
            self.load("auto")

    def description(self):
        kind, polarity = self.source
        name = (text("反射 RAW", "Reflection RAW") if kind == "reflection_raw_tiff"
                else text("透射 RAW", "Transmission RAW"))
        return name + " · " + {"negative": text("负片", "Negative"), "positive": text("正片", "Positive"),
                               "undetermined": text("极性未知", "Unknown polarity")}[polarity]
