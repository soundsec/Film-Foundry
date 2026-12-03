"""Measure axis labels in the same logical coordinates as their plots."""

from film_foundry.ui.qt import QtCore, QtGui
from film_foundry.ui.typography import ui_font, ui_px


class PlotLabels:
    def __init__(self, widget):
        self.widget = widget
        self.font = ui_font("caption", widget.font())
        self.metrics = QtGui.QFontMetrics(self.font, widget)
        self.gap = ui_px(6)

    def frame(self, labels, *, last_tick="", rows=1, footer_space=0):
        left = max(self.metrics.horizontalAdvance(label) for label in labels) + 2 * self.gap
        right = self.metrics.horizontalAdvance(last_tick) / 2 + self.gap
        top = self.metrics.height() / 2 + self.gap
        bottom = rows * self.metrics.lineSpacing() + 2 * self.gap + footer_space
        return QtCore.QRectF(left, top, max(1, self.widget.width() - left - right),
                             max(1, self.widget.height() - top - bottom))

    def beside(self, painter, frame, y, label):
        height = self.metrics.height()
        box = QtCore.QRectF(self.gap, y - height / 2, frame.left() - 2 * self.gap, height)
        painter.drawText(box, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, label)

    def below(self, painter, frame, fraction, label, *, anchor=0.5, row=0, offset=0):
        width = self.metrics.horizontalAdvance(label) + 2
        x = frame.left() + fraction * frame.width() - anchor * width
        y = frame.bottom() + self.gap + offset + row * self.metrics.lineSpacing()
        painter.drawText(QtCore.QRectF(x, y, width, self.metrics.height()),
                         QtCore.Qt.AlignmentFlag.AlignCenter, label)
