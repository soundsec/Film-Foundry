"""A connected, draggable view of the same bath draft used by the table."""
from film_foundry.contracts.process_events import CONTACT_BATH_ACTIONS, CONTACT_KINDS
from film_foundry.ui.connected_steps import PreviewProbe, DATA
from film_foundry.ui.curve_editor import text
from film_foundry.ui.process_operations_editor import KINDS
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.theme import colors
from film_foundry.ui.typography import ui_px

Qt = QtCore.Qt


def _attachments(events, bath):
    for i, event in enumerate(events):
        for field, zh, en in (('before_bath', '浴前', 'Before'), ('bath', '浴中', 'During'),
                              ('after_bath', '浴后', 'After')):
            if event.get(field) == bath:
                yield i, text(zh, en) + ' · ' + text(*KINDS[event['kind']])


class _Blocks(QtWidgets.QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def paint(self, painter, option, index):
        v, t = self.view, colors()
        title, detail, events = index.data(DATA)
        selected = bool(option.state & QtWidgets.QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
        rect = option.rect
        x, y = ui_px(10), rect.top()
        card = rect.adjusted(x, ui_px(2), -x, -v.gap)
        link = v.link(rect)
        cx = link.center().x()
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        accent = QtGui.QColor(t.accent)
        border = QtGui.QColor(t.border)
        painter.setPen(QtGui.QPen(accent if selected else border, ui_px(2)))
        if index.row():
            painter.drawLine(cx, y, cx, card.top()+2)
        painter.drawLine(cx, card.bottom(), cx, rect.bottom()+1)
        painter.setBrush(QtGui.QColor(t.hover if hover else t.surface))
        painter.setPen(QtGui.QPen(accent if selected else border, 2 if selected else 1))
        painter.drawRoundedRect(card, ui_px(9), ui_px(9))
        # A raised output tab and a small socket on the next block.
        lip = QtCore.QRect(cx-ui_px(12), card.bottom()-ui_px(3), ui_px(24), ui_px(7))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent if selected else border)
        painter.drawRoundedRect(lip, 3, 3)
        if index.row():
            painter.drawRoundedRect(lip.translated(0, card.top()-card.bottom()), 3, 3)

        def line(box, label, ink, bold=False, center=False):
            font = QtGui.QFont(option.font)
            font.setBold(bold)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(ink))
            label = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, box.width())
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter if center else
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

        number = QtCore.QRect(card.left()+ui_px(6), card.top(), ui_px(36), card.height())
        line(number, f'{index.row()+1:02d}', t.text, True, True)
        bar = QtCore.QRect(number.right()+1, card.top()+ui_px(10), ui_px(3), card.height()-ui_px(20))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent if selected else border)
        painter.drawRoundedRect(bar, 1, 1)
        start = bar.right()+ui_px(12)
        box = QtCore.QRect(start, card.top()+ui_px(7), card.right()-start-ui_px(24), v.line)
        line(box, title, t.text, True)
        line(box.translated(0, v.line), detail, t.muted)
        if events:
            line(box.translated(0, 2*v.line), events, t.text)
        if v.movable():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(t.muted))
            for dx in (10, 15):
                for dy in (-5, 0, 5):
                    painter.drawEllipse(QtCore.QPoint(card.right()-ui_px(dx), card.center().y()+dy), 1, 1)
        painter.restore()


class BathBlocks(QtWidgets.QListWidget):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setObjectName('bathBlocks')
        self.setAccessibleName(text('冲洗积木', 'Process blocks'))
        self.setItemDelegate(_Blocks(self))
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.line = self.fontMetrics().height()+ui_px(2)
        self.gap = ui_px(36)
        self.probe = PreviewProbe(self.viewport(), dialog.open_node_preview)
        self.probe_row = None
        self.origin = self.slot = None
        self.probe_line = None
        self.currentRowChanged.connect(self.select_bath)

    def movable(self):
        return self.dialog.custom.isChecked() or bool(self.dialog.config.chemistry.coating_program)

    def link(self, rect):
        return QtCore.QRect(rect.center().x()-ui_px(9), rect.bottom()-self.gap+ui_px(4),
                            ui_px(18), self.gap-ui_px(4))

    def clear_probe(self):
        self.probe_line = None
        self.probe_row = None
        self.probe.hide()
        self.viewport().update()

    def select_bath(self, row):
        if row != self.probe_row and self.probe_row is not None:
            self.clear_probe()
        if row >= 0:
            self.dialog.table.setCurrentCell(row, 0)
            self.dialog.common_conditions_toggle.setChecked(False)

    def sync(self):
        d = self.dialog
        table = d.table
        with QtCore.QSignalBlocker(self):
            while self.count() > table.rowCount():
                self.takeItem(self.count()-1)
            for row in range(table.rowCount()):
                widget = table.cellWidget(row, 0)
                if widget is None or not table.item(row, 3):
                    return
                bath = d.source_bath(row)
                title = widget.currentText()
                if d.operations.stages and 0 < bath <= len(d.operations.stages) and d.operations.stages[bath-1][1] is None:
                    detail = text('分层再曝光', 'Selective re-exposure')
                else:
                    time, temp, conc = (table.item(row, col).text() for col in (1, 2, 3))
                    detail = f'{time} min   ·   {temp} °C   ·   ×{conc}'
                events = '    '.join(name for _, name in _attachments(d.operations.rows, bath))
                item = self.item(row) or QtWidgets.QListWidgetItem(self)
                data = (title, detail, events)
                if item.data(DATA) != data:
                    item.setData(DATA, data)
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, ' '.join(data))
                    height = self.line*(3 if events else 2)+ui_px(16)+self.gap
                    item.setSizeHint(QtCore.QSize(0, height))
                tip = text('拖动改序 · 空格预览', 'Drag to reorder · Space to preview') if self.movable() else text(
                    '切到自定义步骤后可拖动 · 空格预览', 'Switch to custom steps to drag · Space to preview')
                tip += text(' · 点连线放置探针', ' · Click a wire for a probe')
                item.setToolTip('\n'.join(filter(None, (*data, tip))))
            if self.currentRow() != table.currentRow():
                self.setCurrentRow(table.currentRow())
                self.clear_probe()
        self._sync_probe()

    def mousePressEvent(self, event):
        self.origin = self.slot = None
        point = event.position().toPoint()
        self.clear_probe()
        item = self.itemAt(point)
        if item and event.button() == Qt.MouseButton.LeftButton:
            if self.currentItem() == item:
                self.select_bath(self.row(item))
            link = self.link(self.visualItemRect(item))
            if link.contains(point):
                self.setCurrentItem(item)
                self.probe_row = self.row(item)
                self.probe_offset = point.y()-link.center().y()
                self._sync_probe()
                return
            if self.movable():
                self.origin = point
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        if self.origin is None or not event.buttons() & Qt.MouseButton.LeftButton:
            item = self.itemAt(point)
            over = item and self.link(self.visualItemRect(item)).contains(point)
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over else
                                      Qt.CursorShape.OpenHandCursor if item and self.movable() else Qt.CursorShape.ArrowCursor)
            return super().mouseMoveEvent(event)
        if self.slot is None and (point-self.origin).manhattanLength() < QtWidgets.QApplication.startDragDistance():
            return
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        scroll = self.verticalScrollBar()
        axis = QtCore.QPoint.y
        extent = self.viewport().height()
        if axis(point) < 16:
            scroll.setValue(scroll.value()-self.line)
        elif axis(point) >= extent-16:
            scroll.setValue(scroll.value()+self.line)
        self.slot = next((i for i in range(self.count())
                          if axis(point) < axis(self.visualItemRect(self.item(i)).center())), self.count())
        self.viewport().update()

    def _sync_probe(self):
        if getattr(self, 'probe_row', None) is None:
            return
        self.probe_line = None
        if self.probe_row == self.currentRow() and self.currentItem():
            center = self.link(self.visualItemRect(self.currentItem())).center()
            start = center+QtCore.QPoint(0, self.probe_offset)
            if self.viewport().rect().contains(start):
                end = center+QtCore.QPoint(ui_px(52), 0)
                self.probe_line = start, end
                self.probe.place(QtCore.QPointF(end))
        if not self.probe_line:
            self.probe.hide()
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_probe()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._sync_probe()

    def doItemsLayout(self):
        super().doItemsLayout()
        self._sync_probe()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.probe_line:
            start, end = self.probe_line
            painter = QtGui.QPainter(self.viewport())
            painter.setPen(QtGui.QPen(QtGui.QColor(colors().accent), 2))
            painter.drawLine(start, end)
            painter.drawEllipse(start, 3, 3)
            painter.end()
        if self.slot is not None and self.count():
            below = self.slot >= self.count()
            rect = self.visualItemRect(self.item(self.count()-1 if below else self.slot))
            painter = QtGui.QPainter(self.viewport())
            painter.setPen(QtGui.QPen(QtGui.QColor(colors().accent), ui_px(3)))
            y = rect.bottom()-1 if below else rect.top()+1
            painter.drawLine(4, y, self.viewport().width()-4, y)
            painter.end()

    def mouseReleaseEvent(self, event):
        slot, row = self.slot, self.currentRow()
        self.origin = self.slot = None
        if slot is None:
            return super().mouseReleaseEvent(event)
        self.viewport().unsetCursor()
        self.viewport().update()
        if self.viewport().rect().contains(event.position().toPoint()):
            target = slot - int(slot > row)
            if target != row:
                self.dialog.move(target-row)

    def keyPressEvent(self, event):
        key = event.key()
        directions = (Qt.Key.Key_Up, Qt.Key.Key_Down)
        if key == Qt.Key.Key_Escape and self.probe_row is not None:
            self.clear_probe()
            return
        if key == Qt.Key.Key_Escape and self.origin is not None:
            self.origin = self.slot = None
            self.viewport().update()
        elif key == Qt.Key.Key_Space:
            self.dialog.open_node_preview()
        elif event.modifiers() == Qt.KeyboardModifier.AltModifier and key in directions:
            self.dialog.move(-1 if key == directions[0] else 1)
        else:
            super().keyPressEvent(event)

    def fill_operations(self, menu):
        menu.clear()
        d = self.dialog
        row = d.table.currentRow()
        if row < 0:
            return
        bath = d.source_bath(row)
        editor = d.operations
        editor.commit()
        for index, label in _attachments(editor.rows, bath):
            menu.addAction(text('编辑 · ', 'Edit · ') + label,
                           lambda checked=False, i=index: self.edit_event(i))
        if not menu.isEmpty():
            menu.addSeparator()
        contact = d.table.cellWidget(row, 0).currentData() in CONTACT_BATH_ACTIONS
        for key, names in KINDS.items():
            action = menu.addAction(text(*names), lambda checked=False, k=key: self.attach(k))
            if key in CONTACT_KINDS:
                action.setEnabled(contact and not any(e.get('bath') == bath for e in editor.rows))

    def edit_event(self, index):
        self.dialog.operations.list.setCurrentRow(index)
        self.dialog.tabs.setCurrentWidget(self.dialog.operations)

    def attach(self, kind):
        d = self.dialog
        editor = d.operations
        editor.kind.setCurrentIndex(editor.kind.findData(kind))
        editor.add(bath=d.source_bath(d.table.currentRow()))
        d.tabs.setCurrentWidget(editor)
