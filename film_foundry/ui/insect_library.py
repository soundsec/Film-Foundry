"""Draw, import and choose reusable silhouettes for the film gate."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from film_foundry.app.insect_library import InsectLibrary, import_mask, make_silhouette
from film_foundry.contracts.insect_silhouette import SIDE, silhouette_pixels
from film_foundry.ui.curve_editor import text
from film_foundry.ui.inline_editor import present_inline_editor
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.image_view import ImageView


def mask_pixmap(mask):
    data = ImageOps.invert(mask).tobytes()
    image = QtGui.QImage(data, mask.width, mask.height, mask.width, QtGui.QImage.Format.Format_Grayscale8)
    return QtGui.QPixmap.fromImage(image)


class DrawingPad(QtWidgets.QWidget):
    def __init__(self, mask=None):
        super().__init__()
        self.mask = Image.new('L', (256, 256)) if mask is None else mask.resize((256, 256), Image.Resampling.BILINEAR)
        self.width_px = 10
        self.erase = False
        self.last = None
        self.setMinimumSize(220, 220)
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        self.setAccessibleName(text('虫影画布', 'Insect drawing canvas'))

    def area(self):
        side = min(self.width(), self.height())
        return QtCore.QRect((self.width()-side)//2, (self.height()-side)//2, side, side)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.drawPixmap(self.area(), mask_pixmap(self.mask))
        painter.end()

    def stroke(self, pos):
        area = self.area()
        point = ((pos.x()-area.x()) * self.mask.width / area.width(),
                 (pos.y()-area.y()) * self.mask.height / area.height())
        brush = ImageDraw.Draw(self.mask)
        ink = 0 if self.erase else 255
        brush.line((self.last or point, point), fill=ink, width=self.width_px)
        x, y = point
        r = self.width_px / 2
        brush.ellipse((x-r, y-r, x+r, y+r), fill=ink)
        self.last = point
        self.update()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.area().contains(event.position().toPoint()):
            self.last = None
            self.stroke(event.position())

    def mouseMoveEvent(self, event):
        if self.last is not None and event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.stroke(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.last is not None:
            self.stroke(event.position())
            self.last = None


class SilhouetteEditor(QtWidgets.QDialog):
    def __init__(self, library, parent, mask=None, name=''):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle(text('绘制飞虫剪影', 'Draw insect silhouette'))
        self.resize(380, 430)
        layout = QtWidgets.QVBoxLayout(self)
        self.name = QtWidgets.QLineEdit(name)
        self.name.setMaxLength(80)
        self.name.setPlaceholderText(text('为这只飞虫起个名字', 'Name this insect'))
        layout.addWidget(self.name)
        self.canvas = DrawingPad(mask)
        layout.addWidget(self.canvas, 1)
        tools = QtWidgets.QHBoxLayout()
        layout.addLayout(tools)
        tools.addWidget(QtWidgets.QLabel(text('笔宽', 'Brush width')))
        width = QtWidgets.QSpinBox()
        width.setRange(1, 64)
        width.setValue(self.canvas.width_px)
        width.valueChanged.connect(lambda n: setattr(self.canvas, 'width_px', n))
        tools.addWidget(width)
        eraser = QtWidgets.QCheckBox(text('橡皮擦', 'Eraser'))
        eraser.toggled.connect(lambda erase: setattr(self.canvas, 'erase', erase))
        tools.addWidget(eraser)
        tools.addStretch()
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton(text('存入飞虫库', 'Save to library'), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(text('取消', 'Cancel'), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def save(self):
        if not self.name.text().strip():
            self.error.setText(text('请填写名称。', 'Enter a name.'))
            return
        try:
            self.value = make_silhouette(self.name.text(), self.canvas.mask)
            self.library.save(self.value)
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class _PreviewImage(QtWidgets.QLabel):
    def __init__(self):
        super().__init__()
        self.picture = None
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        self.setMinimumSize(80, 80)

    def display(self, picture):
        self.picture = picture
        if picture is None:
            self.clear()
        else:
            self.setPixmap(picture.scaled(self.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                          QtCore.Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display(self.picture)


INSECT_SIZE_NAMES = {'small': ('小飞蚊', 'Small gnat'), 'normal': ('普通', 'Normal'), 'large': ('大飞蛾', 'Large moth')}


class InsectLibraryDialog(QtWidgets.QDialog):
    def __init__(self, current, parent=None, *, library=None, config=None, source_path=None):
        super().__init__(parent)
        from film_foundry.model.config import DarkroomConfig
        self.config = config or DarkroomConfig()
        self.library = library or InsectLibrary()
        self.setWindowTitle(text('飞虫库', 'Insect library'))
        self.resize(920, 520)
        layout = QtWidgets.QVBoxLayout(self)
        columns = QtWidgets.QHBoxLayout()
        layout.addLayout(columns, 1)
        self.list = QtWidgets.QListWidget()
        self.list.setIconSize(QtCore.QSize(58, 58))
        columns.addWidget(self.list, 2)
        preview = QtWidgets.QGridLayout()
        columns.addLayout(preview, 6)
        self.source_label = QtWidgets.QLabel()
        self.source_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.source_label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        preview.addWidget(self.source_label, 0, 0)
        photo_button = QtWidgets.QPushButton(text('换对照照片…', 'Change photo…'))
        photo_button.clicked.connect(self.choose_photo)
        preview.addWidget(photo_button, 0, 1)
        preview.addWidget(QtWidgets.QLabel(text('全图落点', 'Position on frame')), 1, 0)
        preview.addWidget(QtWidgets.QLabel(text('框内局部放大', 'Magnified region')), 1, 1)
        self.whole, self.detail = _PreviewImage(), _PreviewImage()
        preview.addWidget(self.whole, 2, 0)
        preview.addWidget(self.detail, 2, 1)
        preview.setColumnStretch(0, 3)
        preview.setColumnStretch(1, 2)
        preview.setRowStretch(2, 1)
        self.size_choice = QtWidgets.QComboBox()
        for key, names in INSECT_SIZE_NAMES.items():
            self.size_choice.addItem(text(*names), key)
        self.size_choice.setCurrentIndex(self.size_choice.findData(self.config.chemistry.exposure_occlusion_insect_size))
        self.size_choice.setAccessibleName(text('飞虫尺寸', 'Insect size'))
        preview.addWidget(QtWidgets.QLabel(text('飞虫尺寸', 'Insect size')), 3, 0)
        preview.addWidget(self.size_choice, 3, 1)
        self.preview_note = QtWidgets.QLabel()
        self.preview_note.setWordWrap(True)
        self.preview_note.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        preview.addWidget(self.preview_note, 4, 0, 1, 2)
        self.scene = None
        self.loading = None
        self.poll = QtCore.QTimer(self)
        self.poll.setInterval(40)
        self.poll.timeout.connect(self.photo_ready)
        self.finished.connect(self.stop_loading)
        row = QtWidgets.QHBoxLayout()
        layout.addLayout(row)
        for label, action in ((text('手绘…', 'Draw…'), self.draw), (text('导入剪影…', 'Import silhouette…'), self.import_image)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        self.remove_button = QtWidgets.QPushButton(text('从库中移除', 'Remove from library'))
        self.remove_button.clicked.connect(self.remove)
        row.addWidget(self.remove_button)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton(text('使用所选虫形', 'Use selected shape'), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(text('取消', 'Cancel'), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.currentRowChanged.connect(lambda i: self.remove_button.setEnabled(i >= 0 and self.records[i][0] is not None))
        self.list.currentRowChanged.connect(self.show_insect)
        self.size_choice.currentIndexChanged.connect(self.show_insect)
        self.refresh(current)
        self.load_photo(source_path)

    def choose_photo(self):
        from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
        pattern = ' '.join('*' + ext for ext in sorted(SUPPORTED_EXTENSIONS))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, text('选择对照照片', 'Choose comparison photo'), '', f'Images ({pattern})')
        if path:
            self.load_photo(path)

    def stop_loading(self):
        self.poll.stop()
        if self.loading is not None:
            self.loading.cancel()
            self.loading = None

    def load_photo(self, path):
        from film_foundry.app.insect_preview import InsectPreview
        from film_foundry.ui.selection_preview import selection_pool
        self.stop_loading()
        self.scene = None
        self.whole.display(None)
        self.detail.display(None)
        self.source_label.setText(Path(path).name if path else text('内置示例照片', 'Sample photograph'))
        self.source_label.setToolTip(str(path or ''))
        self.preview_note.setText(text('正在读取照片…', 'Loading photograph…'))
        self.loading = selection_pool.submit(InsectPreview, path, self.config)
        self.poll.start()

    def photo_ready(self):
        if self.loading is None or not self.loading.done():
            return
        self.poll.stop()
        try:
            self.scene = self.loading.result()
        except Exception as exc:
            self.preview_note.setText(text('照片预览失败 · ', 'Photo preview failed · ') + str(exc))
            return
        finally:
            self.loading = None
        self.preview_note.setText(text('飞虫当前关闭，按启用后的效果试看。', 'Insects are off. Preview shows the enabled effect.')
                                  if self.config.chemistry.exposure_occlusion_insect <= 1e-6 else '')
        self.show_insect()

    def show_insect(self):
        if self.scene is None or self.list.currentRow() < 0:
            return
        pixels, rect = self.scene.render(self.value, self.size_choice.currentData())
        whole = ImageView.rgb_pixmap(pixels)
        area = QtCore.QRect(*rect)
        self.detail.display(whole.copy(area))
        painter = QtGui.QPainter(whole)
        for color, thickness in ((QtCore.Qt.GlobalColor.black, 4), (QtCore.Qt.GlobalColor.white, 2)):
            painter.setPen(QtGui.QPen(color, thickness))
            painter.drawRect(area)
        painter.end()
        self.whole.display(whole)

    @property
    def value(self):
        return self.records[self.list.currentRow()][1]

    def refresh(self, current):
        self.list.clear()
        records, errors = self.library.entries()
        if current and not any(value == current for _, value in records):
            records.insert(0, (None, current))
        self.records = [(None, None), *records]
        self.list.addItem(text('内置虫形', 'Built-in insect'))
        for path, value in records:
            mask = Image.frombytes('L', (SIDE, SIDE), silhouette_pixels(value))
            label = value['name'] if path else value['name'] + text('（来自配方）', ' (from recipe)')
            self.list.addItem(QtWidgets.QListWidgetItem(QtGui.QIcon(mask_pixmap(mask)), label))
        self.list.setCurrentRow(next(i for i, (_, value) in enumerate(self.records) if value == current))
        self.status.setText('\n'.join(errors))

    def draw(self, checked=False, *, mask=None, name=''):
        editor = SilhouetteEditor(self.library, self, mask, name)
        present_inline_editor(self, editor, lambda: self.refresh(editor.value))

    def import_image(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, text('导入飞虫剪影', 'Import insect silhouette'), '',
                                                       'Images (*.png *.webp *.jpg *.jpeg *.bmp)')
        if path:
            try:
                mask = import_mask(path)
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                self.status.setText(str(exc))
                return
            self.draw(mask=mask, name=Path(path).stem)

    def remove(self):
        path, value = self.records[self.list.currentRow()]
        if path is None:
            return
        answer = QtWidgets.QMessageBox.question(self, text('移除剪影', 'Remove silhouette'),
                    text('从库中移除「{}」？已保存的工作保留它的副本。', 'Remove “{}” from the library? Saved work retains its copy.').format(value['name']))
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                self.status.setText(str(exc))
                return
            self.refresh(None)
