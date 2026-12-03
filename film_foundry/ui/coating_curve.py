"""Visible-wavelength control points for a single photosensitive or filter coating."""
from film_foundry.contracts.coating_stack import validate_curve
from film_foundry.ui.curve_editor import text
from film_foundry.ui.plot_labels import PlotLabels
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.theme import colors


class PointValue(QtWidgets.QDoubleSpinBox):
    def textFromValue(self, value):
        formatted = super().textFromValue(value)
        separator = self.locale().decimalPoint()
        whole, dot, fraction = formatted.partition(separator)
        if not dot:
            return formatted
        zero = self.locale().zeroDigit()
        return whole + dot + (fraction.rstrip(zero) or zero)


class CurvePlot(QtWidgets.QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setMinimumHeight(150)
        self.drag_row = None

    def plot_rect(self, labels=None):
        labels = labels or PlotLabels(self)
        return labels.frame(("100%", "50%", "0%"), footer_space=labels.gap)

    def position(self, nm, value, plot=None):
        if plot is None:
            plot = self.plot_rect()
        return QtCore.QPointF(plot.left() + (nm-380)*plot.width()/400, plot.bottom() - value*plot.height())

    def hit_point(self, pos):
        hits = [(self.position(nm, v)-pos).manhattanLength() for nm,v in self.editor.points()]
        return hits.index(min(hits)) if hits and min(hits) <= 15 else None

    def coordinates(self, pos):
        plot = self.plot_rect()
        nm = 380 + 400*(pos.x()-plot.left())/plot.width()
        pct = 100*(plot.bottom()-pos.y())/plot.height()
        return round(nm, 1), min(100., max(0., round(pct, 1)))

    def mousePressEvent(self, event):
        pos = event.position()
        row = self.hit_point(pos)
        if row is not None:
            if event.button() == QtCore.Qt.MouseButton.RightButton:
                if 0 < row < self.editor.table.rowCount()-1:
                    self.editor.table.removeRow(row)
                event.accept()
                return
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self.drag_row = row
                self.press_position = pos
                self.editor.table.selectRow(row)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.hit_point(event.position()) is None:
            nm,pct = self.coordinates(event.position())
            pts = self.editor.points()
            if len(pts)<81 and self.plot_rect().contains(event.position()):
                for row in range(1,len(pts)):
                    if pts[row-1][0] < nm < pts[row][0]:
                        self.editor.insert(row,nm,pct/100)
                        self.editor.table.selectRow(row)
                        self.editor.refresh()
                        break
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def move_point(self, pos):
        row = self.drag_row
        table = self.editor.table
        wavelength, response = (table.cellWidget(row,col) for col in (0,1))
        nm,pct = self.coordinates(pos)
        with QtCore.QSignalBlocker(wavelength), QtCore.QSignalBlocker(response):
            if 0 < row < table.rowCount()-1:
                if table.cellWidget(row-1,0).value() < nm < table.cellWidget(row+1,0).value():
                    wavelength.setValue(nm)
            response.setValue(pct)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_row is not None:
            self.move_point(event.position())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.drag_row is not None and event.button() == QtCore.Qt.MouseButton.LeftButton:
            if event.position() != self.press_position:
                self.move_point(event.position())
            self.drag_row = None
            self.editor.refresh()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        theme = colors()
        p.fillRect(self.rect(), QtGui.QColor(theme.canvas))
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        labels = PlotLabels(self)
        plot = self.plot_rect(labels)
        p.setFont(labels.font)
        pts = [self.position(nm,v,plot) for nm,v in self.editor.points()]
        for pct in (0,50,100):
            y = plot.bottom() - pct/100*plot.height()
            p.setPen(QtGui.QColor(theme.grid))
            p.drawLine(QtCore.QPointF(plot.left(), y), QtCore.QPointF(plot.right(), y))
            p.setPen(QtGui.QColor(theme.muted))
            labels.beside(p, plot, y, f"{pct}%")
        p.setPen(QtGui.QPen(QtGui.QColor(theme.tone), 2))
        if pts:
            p.drawPolyline(QtGui.QPolygonF(pts))
        p.setPen(QtGui.QColor(theme.muted))
        for i, point in enumerate(pts):
            p.setBrush(QtGui.QColor(theme.tone if i == self.editor.table.currentRow() else theme.canvas))
            p.drawEllipse(point, 4, 4)
        gradient = QtGui.QLinearGradient(plot.left(), 0, plot.right(), 0)
        for at, color in ((0,"#72519a"),(.2,"#526dbe"),(.32,"#45939b"),(.42,"#659e5f"),(.52,"#c3a95c"),(.67,"#b96743"),(1,"#753f45")):
            gradient.setColorAt(at, QtGui.QColor(color))
        p.fillRect(QtCore.QRectF(plot.left(), plot.bottom()+labels.gap/2, plot.width(), 3), gradient)
        labels.below(p, plot, 0, "380 nm", anchor=0, offset=labels.gap)
        labels.below(p, plot, 1, "780 nm", anchor=1, offset=labels.gap)


class CoatingCurvePanel(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, points, emulsion, parent=None):
        super().__init__(parent)
        self.setWindowTitle(text("乳剂光谱响应","Emulsion response") if emulsion else text("夹层光谱透射","Filter transmission"))
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([text("波长 / nm","Wavelength / nm"),
            text("相对响应 / %","Relative response / %") if emulsion else text("透射率 / %","Transmission / %")])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.plot = CurvePlot(self)
        layout.addWidget(self.plot,2)
        layout.addWidget(self.table,1)
        for nm,v in points:
            self.insert(self.table.rowCount(), nm, v)
        line = QtWidgets.QHBoxLayout()
        layout.addLayout(line)
        add = QtWidgets.QPushButton(text("插入采样点","Insert point"))
        remove = QtWidgets.QPushButton(text("移除采样点","Remove point"))
        line.addWidget(add)
        line.addWidget(remove)
        self.actions = add,remove
        add.clicked.connect(self.add_point)
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        self.table.currentCellChanged.connect(self.select_point)
        self.table.model().rowsRemoved.connect(self.refresh)
        self.notice = QtWidgets.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.table.selectRow(0)
        self.refresh()


    def points(self):
        return [[self.table.cellWidget(i,0).value(), self.table.cellWidget(i,1).value()/100]
                for i in range(self.table.rowCount()) if self.table.cellWidget(i,1) is not None]

    def insert(self, i, nm, v):
        self.table.insertRow(i)
        for j, low, high, value in ((0,380.,780.,nm), (1,0.,100.,100*v)):
            spin = PointValue()
            spin.setRange(low,high)
            spin.setDecimals(max(4,len(f"{value:.12f}".rstrip("0").partition(".")[2])))
            spin.setKeyboardTracking(False)
            spin.setValue(value)
            spin.setEnabled(j == 1 or nm not in (380,780))
            self.table.setCellWidget(i,j,spin)
            spin.valueChanged.connect(self.refresh)

    def add_point(self):
        pts = self.points()
        i = min(max(0,self.table.currentRow()), len(pts)-2)
        self.insert(i+1, (pts[i][0]+pts[i+1][0])/2, (pts[i][1]+pts[i+1][1])/2)
        self.table.selectRow(i+1)
        self.refresh()

    def select_point(self):
        self.plot.update()
        self.actions[0].setEnabled(self.table.rowCount()<81)
        self.actions[1].setEnabled(0 < self.table.currentRow() < self.table.rowCount()-1)

    def refresh(self):
        self.select_point()
        try:
            validate_curve(self.points())
            problem = ""
        except ValueError:
            problem = text("请按波长由小到大排列采样点。","Arrange points in increasing wavelength order.")
        self.valid = not problem
        self.notice.setText(problem or text("拖动调点，松开更新预览。双击加点，右键删除中间点。", "Drag and release to update. Double-click to add a point, right-click an interior point to remove it."))
        self.changed.emit()
