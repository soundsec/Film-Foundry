"""Three reference pairs for the material chooser."""
from pathlib import Path

from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets


ASSETS = Path(__file__).resolve().parents[1] / 'assets'
SCENES = (
    ('人像', 'Portrait', 'astronaut.png'),
    ('风光', 'Landscape', 'selection_valley.jpg'),
    ('建筑', 'Architecture', 'selection_garden.jpg'),
)


class SceneImage(QtWidgets.QPushButton):
    def __init__(self, label):
        super().__init__()
        self.setAccessibleName(label)
        self.setToolTip(text('点开这组对照图', 'Open this pair'))
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        self.setMinimumSize(64, 44)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setIconSize(self.size() - QtCore.QSize(6, 6))


class ComparisonScenes(QtWidgets.QWidget):
    selected = QtCore.Signal(str)
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        layout = QtWidgets.QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.paths = []
        self.images = []
        self.file_buttons = []
        for row, (zh, en, name) in enumerate(SCENES):
            self.paths.append(str(ASSETS / name))
            self.images.append([])
            header = QtWidgets.QHBoxLayout()
            header.addWidget(QtWidgets.QLabel(text(zh,en)))
            header.addStretch()
            replace = QtWidgets.QToolButton()
            replace.setText(text('换图…','Change image…'))
            replace.clicked.connect(lambda checked=False, index=row:self.browse(index))
            header.addWidget(replace)
            self.file_buttons.append(replace)
            layout.addLayout(header,2*row,0,1,2)
            for column, side in enumerate(('A','B')):
                image = SceneImage(f'{side} · '+text(zh,en))
                image.clicked.connect(lambda checked=False, index=row:self.selected.emit(self.paths[index]))
                self.images[row].append(image)
                layout.addWidget(image,2*row+1,column)
            layout.setRowStretch(2*row+1,1)
        for column in range(2):layout.setColumnStretch(column,1)

    def browse(self,row):
        from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
        pattern = ' '.join('*' + ext for ext in sorted(SUPPORTED_EXTENSIONS))
        path,_ = QtWidgets.QFileDialog.getOpenFileName(self, text('更换对照图','Change reference image'), '', f'Images ({pattern})')
        if path:
            self.paths[row] = str(Path(path).resolve())
            self.file_buttons[row].setToolTip(path)
            self.changed.emit()

    def invalidate(self, row, keep):
        for button, current in zip(self.images[row], keep):
            if not current:
                button.setIcon(QtGui.QIcon())
            button.setEnabled(False)

    def show_pair(self, row, pixmaps):
        for button, pixmap in zip(self.images[row], pixmaps):
            if pixmap is not None:
                icon = QtGui.QIcon(pixmap)
                icon.addPixmap(pixmap, QtGui.QIcon.Mode.Disabled)
                button.setIcon(icon)
            button.setEnabled(True)

    def credits(self):
        dialog = QtWidgets.QMessageBox(self)
        dialog.setWindowTitle(text('内置参考照片','Built-in reference photos'))
        dialog.setTextFormat(QtCore.Qt.TextFormat.RichText)
        dialog.setText(
            '<b>Eileen Collins</b> · NASA · Public domain · '
            '<a href="https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut">scikit-image</a><br>'
            '<b>Winter Morning Sunrise Tunnel View Yosemite Valley</b> · Chase Lindberg · '
            '<a href="https://commons.wikimedia.org/wiki/File:Winter_Morning_Sunrise_Tunnel_View_Yosemite_Valley_-_Yosemite_National_Park_(5763418254).jpg">Wikimedia Commons</a><br>'
            '<b>IMG_2143 (china.jpg)</b> · Daniel Büchele (danielbuechele) · '
            '<a href="https://www.flickr.com/photos/danielbuechele/6061409035/">Flickr</a><br>'
            + text('风光、建筑均为缩小的参考照片，许可为','Landscape and architecture are resized reference photographs under')
            + ' <a href="https://creativecommons.org/licenses/by/2.0/">CC BY 2.0</a>.')
        dialog.exec()
