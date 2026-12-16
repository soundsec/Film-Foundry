"""Small desktop action symbols, drawn in logical pixels with the active palette."""

from math import cos, pi, sin

from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.theme import colors, text_on
from film_foundry.ui.typography import ui_px


class IconButton(QtWidgets.QToolButton):
    """Keep a stable footprint, including when an action becomes active."""

    def __init__(self, symbol, name, detail="", parent=None):
        super().__init__(parent)
        self.symbol = symbol
        self.marked = False
        self.setProperty("toolbarAction", True)
        self.setFixedSize(ui_px(32), self.fontMetrics().height() + 10)
        self.describe(name, detail)

    def describe(self, name, detail=""):
        self.setAccessibleName(name)
        self.setAccessibleDescription(detail)
        self.setToolTip(name + ("\n" + detail if detail else ""))

    def set_marked(self, marked):
        if marked != self.marked:
            self.marked = marked
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        t = colors()
        background = t.selected if self.isDown() or self.isChecked() else t.hover if self.underMouse() else t.button
        ink = QtGui.QColor(text_on(background) if self.isEnabled() else t.disabled)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        scale = min(ui_px(21), self.height() - 4) / 24
        painter.scale(scale, scale)
        painter.translate(-12, -12)
        painter.setPen(QtGui.QPen(ink, 1.8, QtCore.Qt.PenStyle.SolidLine,
                                  QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin))
        self._draw(painter)
        if self.marked:
            painter.setPen(QtGui.QPen(QtGui.QColor(background), 1.5))
            painter.setBrush(QtGui.QColor(t.accent))
            painter.drawEllipse(QtCore.QPointF(20, 5), 3.8, 3.8)
        painter.end()

    def _draw(self, p):
        def line(*points):
            p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in points]))

        symbol = self.symbol
        if symbol in ("redo", "rotate_right"):
            p.translate(24, 0)
            p.scale(-1, 1)
        if symbol == "back":
            line((10, 5), (3, 12), (10, 19))
            p.drawLine(3, 12, 21, 12)
        elif symbol in ("undo", "redo"):
            line((9, 4), (3, 9), (9, 14))
            path = QtGui.QPainterPath(QtCore.QPointF(3, 9))
            path.lineTo(12, 9)
            path.quadTo(21, 9, 21, 19)
            p.drawPath(path)
        elif symbol in ("rotate_left", "rotate_right"):
            p.drawArc(QtCore.QRectF(4, 4, 16, 16), 150 * 16, -285 * 16)
            line((4, 3), (4, 9), (10, 9))
        elif symbol == "save":
            line((3, 3), (16, 3), (21, 8), (21, 21), (3, 21), (3, 3))
            line((7, 3), (7, 9), (15, 9), (15, 3))
            line((7, 21), (7, 14), (17, 14), (17, 21))
        elif symbol == "settings":
            teeth = QtGui.QPolygonF()
            for i in range(8):
                for offset, radius in ((-0.3, 7.5), (-0.16, 10), (0.16, 10), (0.3, 7.5)):
                    angle = i * pi / 4 + offset
                    teeth.append(QtCore.QPointF(12 + radius * cos(angle), 12 + radius * sin(angle)))
            p.drawPolygon(teeth)
            p.drawEllipse(9, 9, 6, 6)
        elif symbol == "help":
            p.drawEllipse(2, 2, 20, 20)
            path = QtGui.QPainterPath(QtCore.QPointF(9, 9))
            path.cubicTo(9, 5, 15.5, 5, 15.5, 9)
            path.cubicTo(15.5, 12, 12, 11.5, 12, 14)
            p.drawPath(path)
            p.drawPoint(12, 17)
        elif symbol == "photos":
            for x in (3, 14):
                for y in (3, 14):
                    p.drawRoundedRect(QtCore.QRectF(x, y, 7, 7), 1, 1)
        elif symbol == "add_photo":
            line((12, 4), (3, 4), (3, 20), (21, 20), (21, 12))
            line((3, 17), (9, 11), (13, 15), (16, 12), (21, 17))
            p.drawLine(18, 2, 18, 9)
            p.drawLine(14, 5, 22, 5)
        elif symbol == "fit":
            for _ in range(4):
                line((3, 9), (3, 3), (9, 3))
                p.translate(24, 0)
                p.rotate(90)
            p.drawRect(7, 9, 10, 6)
        elif symbol == "history":
            p.drawArc(QtCore.QRectF(3, 3, 18, 18), 155 * 16, -310 * 16)
            line((2, 3), (3, 9), (9, 8))
            line((12, 7), (12, 12), (16, 14))
        elif symbol == "histogram":
            p.drawLine(2, 20, 22, 20)
            for x, y in ((4, 14), (8, 8), (12, 4), (16, 10), (20, 13)):
                p.drawLine(x, 17, x, y)
        elif symbol == "filter":
            line((2, 4), (22, 4), (14, 13), (14, 19), (10, 21), (10, 13), (2, 4))
