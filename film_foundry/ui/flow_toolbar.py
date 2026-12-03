"""Compact tool rows that wrap whole controls without clipping their labels."""
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.typography import ui_px


class FlowToolbar(QtWidgets.QLayout):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(ui_px(4))

    def addItem(self, item):
        self.items.append(item)

    def addWidget(self, widget):
        if isinstance(widget, QtWidgets.QAbstractButton):
            widget.setProperty('toolbarAction', True)
        super().addWidget(widget)

    def addStretch(self, *_):
        pass  # Leave the remainder of each row free rather than stretch buttons.

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QtCore.QRect(0, 0, width, 0), False)

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self.items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        x, y, row_height = rect.x(), rect.y(), 0
        for item in self.items:
            if item.isEmpty():
                continue
            size = item.sizeHint().expandedTo(item.minimumSize())
            if row_height and x + size.width() > rect.x() + rect.width():
                x = rect.x()
                y += row_height + self.spacing()
                row_height = 0
            if apply:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), size))
            x += size.width() + self.spacing()
            row_height = max(row_height, size.height())
        return y + row_height - rect.y()


class CanvasToolbar(FlowToolbar):
    """Keep fit and actual size in reach when the image sits between two panels."""
    def install_menu(self, zoom_buttons, histogram, edit_tools):
        from film_foundry.ui.curve_editor import text
        self.menu_button = QtWidgets.QToolButton()
        self.menu_button.setText(text("观看","View"))
        self.menu_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QtWidgets.QMenu(self.menu_button)
        self.menu_button.setMenu(self.menu)
        self.addWidget(self.menu_button)
        rotations = [edit_tools.buttons[key] for key in ('image.rotate_left','image.rotate_right')]
        combo = edit_tools.comparison
        self.secondary = [histogram,*rotations,combo]
        self.zoom_steps = zoom_buttons
        self.compact_state = None

        def populate():
            self.menu.clear()
            for button in [*self.zoom_steps,histogram,*rotations]:
                if not button.isHidden():
                    continue
                action = self.menu.addAction(button.accessibleName() or button.text(),button.click)
                action.setEnabled(button.isEnabled())
                if button.isCheckable():
                    action.setCheckable(True)
                    action.setChecked(button.isChecked())
            self.menu.addSeparator()
            for i in range(combo.count()):
                action = self.menu.addAction(combo.itemText(i),lambda checked=False,index=i:combo.setCurrentIndex(index))
                action.setCheckable(True)
                action.setChecked(i==combo.currentIndex())
        self.menu.aboutToShow.connect(populate)

    def setGeometry(self, rect):
        if hasattr(self,"secondary"):
            controls = [item.widget() for item in self.items if item.widget() is not self.menu_button]
            required = sum(w.sizeHint().width()+self.spacing() for w in controls)
            compact = rect.width() < required
            hide_steps = compact and rect.width() < sum(w.sizeHint().width()+self.spacing() for w in controls
                if w not in self.secondary) + self.menu_button.sizeHint().width()
            state = compact,hide_steps
            if state != self.compact_state:
                self.compact_state = state
                for widget in self.secondary:widget.setVisible(not compact)
                for widget in self.zoom_steps:widget.setVisible(not hide_steps)
                self.menu_button.setVisible(compact)
        super().setGeometry(rect)
