"""Bound transient messages to a font-relative area without changing the surrounding preview."""

from PySide6 import QtCore, QtGui, QtWidgets


def reserve_when_hidden(widget):
    policy = widget.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    widget.setSizePolicy(policy)


class StatusLabel(QtWidgets.QLabel):
    """Show the full text on demand. Size hints never depend on the current message."""

    def __init__(self, message="", parent=None, *, lines=2):
        super().__init__(parent)
        self._lines = lines
        self._message = ""
        self._hint = ""
        self._clipped = False
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setText(message)

    def sizeHint(self):
        metrics = self.fontMetrics()
        margins = self.contentsMargins()
        height = metrics.height() + (self._lines - 1) * metrics.lineSpacing()
        return QtCore.QSize(0, height + margins.top() + margins.bottom() + 4)

    def minimumSizeHint(self):
        return self.sizeHint()

    def text(self):
        return self._message

    def clear(self):
        self.setText("")

    def setText(self, value):
        self._message = str(value)
        self.setAccessibleName(self._message)
        self._update_display()

    def setToolTip(self, value):
        self._hint = value
        self._update_hint()

    def _update_hint(self):
        detail = self._message if self._clipped else ""
        if self._hint and self._hint != detail:
            detail = (detail + "\n" + self._hint).strip()
        super().setToolTip(detail)

    def _update_display(self):
        width = max(1, self.contentsRect().width() - 2)
        metrics = self.fontMetrics()
        remaining = self._message
        rows = []
        # Keep explicit line breaks. Split unbroken file names at the available width.
        for _ in range(self._lines - 1):
            if not remaining:
                break
            first, _, rest = remaining.partition("\n")
            if metrics.horizontalAdvance(first) <= width:
                rows.append(first)
                remaining = rest
                continue
            low, high = 0, len(first)
            while high - low > 1:
                mid = (low + high) // 2
                if metrics.horizontalAdvance(first[:mid]) <= width:
                    low = mid
                else:
                    high = mid
            split = first.rfind(" ", 0, low + 1)
            cut = split if split > low // 2 else low
            rows.append(first[:cut])
            remaining = remaining[cut:].lstrip()
        last = remaining.replace("\n", "  ")
        tail = metrics.elidedText(last, QtCore.Qt.TextElideMode.ElideRight, width)
        self._clipped = tail != last
        if tail:
            rows.append(tail)
        display = "\n".join(rows)
        if super().text() != display:
            super().setText(display)
        self._update_hint()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._update_display()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_lines") and event.type() in (QtCore.QEvent.Type.FontChange, QtCore.QEvent.Type.StyleChange):
            self._update_display()
            self.updateGeometry()

    def mouseReleaseEvent(self, event):
        if self._clipped and event.button() == QtCore.Qt.MouseButton.LeftButton:
            dialog = QtWidgets.QDialog(self)
            dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.setWindowTitle(self.window().windowTitle())
            view = QtWidgets.QPlainTextEdit(dialog)
            view.setReadOnly(True)
            view.setPlainText(self.toolTip())
            QtWidgets.QVBoxLayout(dialog).addWidget(view)
            dialog.resize(540, 230)
            dialog.open()
            return
        super().mouseReleaseEvent(event)
