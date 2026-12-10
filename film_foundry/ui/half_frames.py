from pathlib import Path

from film_foundry.ui.qt import QtWidgets
from film_foundry.ui.curve_editor import text


class HalfFrameDialog(QtWidgets.QDialog):
    def __init__(self, paths=(), *, formed=False, first_stock_slot=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(text('半格冲扫','Half-frame darkroom'))
        self.resize(600, 260)
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        self.mode = QtWidgets.QComboBox()
        for key, zh, en in (('native','原生双拼 · 一起冲洗','Native pair · develop together'),
                            ('post','后期双拼 · 分别冲扫','Post pair · scan separately'),
                            ('single','独立半格','Independent half-frames')):
            if not formed or key != 'native':
                self.mode.addItem(text(zh,en), key)
        form.addRow(text('处理方式','Processing'), self.mode)
        self.stock_slot = None
        if first_stock_slot is not None and not formed:
            self.stock_slot = QtWidgets.QSpinBox()
            self.stock_slot.setRange(1, 9999)
            self.stock_slot.setValue(first_stock_slot)
            form.addRow(text('卷材起始格（新曝光）', 'Starting stock frame (new exposures)'), self.stock_slot)
        self.fields = []
        for i, label in enumerate((text('第一格','First frame'), text('第二格','Second frame'))):
            row = QtWidgets.QHBoxLayout()
            field = QtWidgets.QLineEdit(str(paths[i]) if i < len(paths) else '')
            self.fields.append(field)
            row.addWidget(field)
            browse = QtWidgets.QPushButton(text('选择…','Browse…'))
            browse.clicked.connect(lambda _, f=field:self.browse(f))
            row.addWidget(browse)
            form.addRow(label, row)
        self.hint = QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(text('继续…', 'Continue…'))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(text('取消', 'Cancel'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.describe)
        self.describe()

    def describe(self):
        messages = {
            'native': ('两图等比缩入各自的 18×24 片门，共用一次曝光与药浴，保存一份底片。','Fit both photos into adjacent 18×24 gates and develop a single negative.'),
            'post': ('分别扫描两格，按过片顺序保存一张照片。可直接选已冲洗的底片。','Scan each half separately and save in film order. Developed film can be selected directly.'),
            'single': ('每格各存一张，可只选第一格。','Save a separate image for each frame. The second frame is optional.')}
        mode = self.mode.currentData()
        note = text('每格独立确定日期方向。','Each gate determines its own date orientation.') if mode == 'single' else text(
            '两张竖幅左右拼，两张横幅上下拼。双拼共用一次日期打印，已冲底片保留原有印记。','Pair two portraits side by side or two landscapes top to bottom. A pair shares one date imprint. Developed film retains its existing marks.')
        self.hint.setText(text(*messages[mode]) + ' ' + note)

    def browse(self, field):
        types = '*.jpg *.jpeg *.png *.tif *.tiff *.webp *.bmp *.dng'
        if self.mode.currentData() != 'native':
            types += ' *.darkroom_negative.npz *.darkroom_positive.npz'
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, self.windowTitle(), field.text(), f'Images ({types})')
        if path: field.setText(path)

    def accept(self):
        self.paths = [Path(f.text().strip()) for f in self.fields if f.text().strip()]
        if not self.fields[0].text().strip() or (self.mode.currentData() != 'single' and len(self.paths) != 2) or not all(p.is_file() for p in self.paths):
            self.hint.setText(text('请选择所需格位的来源文件。','Choose an existing source for each required frame.'))
            return
        if self.stock_slot is not None and self.stock_slot.value() == 9999 and len(self.paths) == 2 and self.paths[1].suffix.lower() != '.npz':
            self.hint.setText(text('第二格超过卷材格号上限。', 'The second exposure exceeds the stock frame limit.'))
            return
        if self.mode.currentData() == 'native' and any(p.suffix.lower() == '.npz' for p in self.paths):
            self.hint.setText(text('原生双拼需要曝光前的照片。已冲底片请选择后期双拼。','Native pairs need source photos. Use post pairs for developed film.'))
            return
        from film_foundry.app.half_frames import PairDirectionMismatch, check_frame_inputs
        try:
            check_frame_inputs(self.paths, self.mode.currentData())
        except PairDirectionMismatch:
            self.hint.setText(text('两格方向不同。请更换其中一格，或选择「独立半格」。',
                                   'The frames have different orientations. Replace one or choose independent half-frames.'))
            return
        except (ValueError, OSError, RuntimeError) as exc:
            self.hint.setText(str(exc))
            return
        super().accept()
