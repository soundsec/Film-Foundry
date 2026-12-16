"""Lazy catalog thumbnails with a shared serial worker and bounded display cache."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from film_foundry.app.preview_budget import Priority, preview_budget
from film_foundry.app.material_selection import peel_preview_roles
from film_foundry.app.selection_preview import SelectionPreviewSession
from film_foundry.app.control import CancelFlag, WorkflowCancelled, WorkflowControl
from film_foundry.ui.i18n import tr
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.curve_editor import text
from film_foundry.ui.image_view import ImageView


selection_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='selection-preview')

PEEL_VIEW_NAMES = {
    'receiver': ('接收正片 · 反射', 'Receiver print · reflection'),
    'donor_residue': ('揭膜供体 · 清理前', 'Peeled donor · before clearing'),
    'silver_negative': ('揭膜负片 · 清理后透射', 'Cleared negative · transmission'),
}


def observation_choice():
    combo = QtWidgets.QComboBox()
    combo.setAccessibleName(text('胶卷预览方式', 'Film preview observation'))
    combo.addItem(text('中性扫描 / 灯台', 'Neutral scan / light table'), True)
    combo.addItem(text('推荐搭配', 'Recommended pairing'), False)
    return combo


def _release(state,session):
    if state.get('released'):return
    state['released']=True
    if state.get('cancel'):state['cancel'].cancel()
    future=state.get('future')
    if future is not None and not future.done():
        future.cancel();future.add_done_callback(lambda _:session.clear())
    else:session.clear()


class SelectionPreview(QtWidgets.QWidget):
    def __init__(self, dialog, choices, record_for_item, *, bank='material', base=None, source=None, invert_photo=False, allow_photo_inversion=True):
        super().__init__(dialog)
        self.choices=choices;self.record_for_item=record_for_item
        self.session=SelectionPreviewSession(bank=bank,base=base,source=source)
        self.future=None;self.control=None;self.epoch=0;self.closed=False;self.shown=False;self.reveal_pending=True
        self.suspended = False
        self._lifetime={}
        self.cache=OrderedDict();self.failed=set();self.active=None;self.pixmap=None
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.target=QtWidgets.QComboBox();self.target.addItem(text('合成色卡','Synthetic colour chart'),'color24')
        if source:self.target.addItem(text('当前照片' if bank!='material' else '来源照片（第一张）','Current photograph' if bank!='material' else 'Source photograph (first)'),True)
        self.target.addItem(tr("target.rgb1024"), "rgb1024")
        layout.addWidget(self.target)
        self.invert_photo = QtWidgets.QCheckBox(text('曝光反相', 'Invert exposure'))
        self.invert_photo.setToolTip(text('在曝光前反转照片或色卡的 RGB 通道。', 'Invert the photograph or chart RGB channels before exposure.'))
        font = self.invert_photo.font()
        font.setBold(True)
        self.invert_photo.setFont(font)
        self.invert_photo.setChecked(invert_photo and allow_photo_inversion)
        self.invert_photo.setVisible(bank == 'material' and allow_photo_inversion)
        layout.addWidget(self.invert_photo)
        self.invert_photo.toggled.connect(self.reset)
        self.observation = observation_choice()
        layout.addWidget(self.observation)
        self.observation.setVisible(bank == 'film')
        self.observation.currentIndexChanged.connect(self.reset)
        self.peel_view = QtWidgets.QComboBox()
        self.peel_view.setAccessibleName(text('预览片体', 'Preview body'))
        self.peel_view.setToolTip(text('切换右侧预览的片体。材料卡始终显示接收正片。', 'Choose the body shown in the large preview. Cards show the receiver print.'))
        self.peel_view.hide()
        layout.addWidget(self.peel_view)
        self.peel_view.currentIndexChanged.connect(self.selection_changed)
        if bank != 'material':
            note=QtWidgets.QLabel(text('参考流程示意 · 240 px','Reference process · 240 px'));layout.addWidget(note)
            note.setToolTip(text('采用固定种子和标准工序。','Fixed seed and reference process.'))
            scope=QtWidgets.QLabel(text('与当前其他参数组组合；采用后以工作预览为准。','Combined with the other current parameter banks; check the work preview after applying.'))
            scope.setWordWrap(True);layout.addWidget(scope)
            for widget in (note,scope):
                widget.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,QtWidgets.QSizePolicy.Policy.Fixed)
        self.canvas=QtWidgets.QLabel(text('选择材料或预设以预览','Select a material or preset'))
        self.canvas.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter);self.canvas.setMinimumSize(160,100)
        self.canvas.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Expanding)
        layout.addWidget(self.canvas, 1)
        self.canvas.installEventFilter(self)
        self.status = StatusLabel(lines=1 if bank == 'material' else 2)
        layout.addWidget(self.status)
        self.target.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,QtWidgets.QSizePolicy.Policy.Fixed)
        self.canvas.setMaximumHeight(self.session.long_edge)
        choices.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        choices.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        choices.setMovement(QtWidgets.QListView.Movement.Static)
        choices.setWordWrap(True)
        choices.setIconSize(QtCore.QSize(108,72));choices.setSpacing(3)
        placeholder=QtGui.QPixmap(108,72);placeholder.fill(choices.palette().alternateBase().color())
        self.placeholder=QtGui.QIcon(placeholder)
        self.prepare_rows()
        self.timer=QtCore.QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.tick)
        choices.currentItemChanged.connect(self.selection_changed)
        choices.verticalScrollBar().valueChanged.connect(self.schedule)
        choices.viewport().installEventFilter(self);dialog.installEventFilter(self)
        self.target.currentIndexChanged.connect(self.reset)
        self._dialog=dialog
        # No worker callback captures a Qt widget or the dialog.
        session,state=self.session,self._lifetime
        self.destroyed.connect(lambda *_:_release(state,session))

    def reset(self,*_):
        self.epoch+=1;self.cache.clear();self.failed.clear();self.pixmap=None
        if self.control:self.control.cancel()
        for row in range(self.choices.count()):self.choices.item(row).setIcon(self.placeholder)
        self.prepare_rows()
        self.selection_changed();self.schedule()

    def prepare_rows(self):
        # Reserving the thumbnail space prevents the list / scroll position
        # from jumping as individual images arrive.
        from film_foundry.ui.typography import ui_px
        lines = 4 if self.session.bank == 'material' else 3
        text_height = self.choices.fontMetrics().lineSpacing() * lines
        height = max(136, self.choices.iconSize().height() + text_height + ui_px(14))
        cell_width = ui_px(148)
        if self.session.bank == 'material':
            width = max(1, self.choices.viewport().width())
            # Filtering changes which slots are occupied, never their width.
            columns = max(1, width // ui_px(134))
            # IconMode wraps when a cell ends exactly at the right edge.
            cell_width = max(1, (width - 1) // columns)
        grid = QtCore.QSize(cell_width, height)
        if self.choices.gridSize() != grid:
            self.choices.setGridSize(grid)
        card = QtCore.QSize(max(1, min(ui_px(156), cell_width - 4)), height - 4)
        for row in range(self.choices.count()):
            item=self.choices.item(row)
            if item.sizeHint() != card:
                item.setSizeHint(card)
            if item.icon().isNull():item.setIcon(self.placeholder)

    def selected_row(self):
        item=self.choices.currentItem()
        return self.choices.row(item) if item is not None and not item.isHidden() else -1

    def selection_changed(self,*_):
        row=self.selected_row()
        record = self.record_for_item(self.choices.item(row)) if row >= 0 and self.session.bank == 'material' else {}
        self.observation.setVisible(self.session.bank == 'film' or record.get('family') == 'film')
        roles = peel_preview_roles(record['material']) if record.get('family') == 'peel' else ()
        if tuple(self.peel_view.itemData(i) for i in range(self.peel_view.count())) != roles:
            previous = self.peel_view.currentData()
            with QtCore.QSignalBlocker(self.peel_view):
                self.peel_view.clear()
                for role in roles:
                    self.peel_view.addItem(text(*PEEL_VIEW_NAMES[role]), role)
                if previous in roles:
                    self.peel_view.setCurrentIndex(roles.index(previous))
            self.peel_view.setVisible(bool(roles))
        key = self.display_key()
        self.pixmap=self.cache.get(key)
        if self.pixmap is None:
            if key in self.failed:
                message = text('此项暂不能预览','Preview unavailable')
            elif row >= 0:
                message = text('等待缩略预览…','Waiting for thumbnail…')
            else:
                message = text('没有匹配项','No matching item')
            self.canvas.setText(message)
        else:self.fit()
        self.schedule()

    def display_key(self):
        row = self.selected_row()
        role = self.peel_view.currentData()
        return (row, role) if row >= 0 and role in ('donor_residue', 'silver_negative') else row

    def schedule(self,*_):
        if not self.closed and not self.suspended and self.isVisible():self.timer.start()

    def set_suspended(self, suspended):
        self.suspended = suspended
        if suspended:
            self.timer.stop()
            if self.control:
                self.control.cancel()
        else:
            self.schedule()

    def visible_rows(self):
        viewport = self.choices.viewport().rect()
        selected = self.selected_row()
        rows = [selected] if selected >= 0 else []
        for row in range(self.choices.count()):
            item = self.choices.item(row)
            if row != selected and not item.isHidden() and viewport.intersects(self.choices.visualItemRect(item)):
                rows.append(row)
                if len(rows) == 24:
                    break
        return rows

    def tick(self):
        if self.closed or self.suspended:return
        if self.reveal_pending:
            self.reveal_pending=False
            item=self.choices.currentItem()
            if item is not None and not item.isHidden():self.choices.scrollToItem(item)
        if self.future is not None and not self.future.done():return
        rows = self.visible_rows()
        display = self.display_key()
        keys = ([display] + rows)[:24] if isinstance(display, tuple) else rows
        if self.future is not None:
            future=self.future;self.future=None
            epoch,key=self.active
            row = key[0] if isinstance(key, tuple) else key
            try:
                pixels=future.result()
                if epoch==self.epoch and row<self.choices.count():
                    pixmap=ImageView.rgb_pixmap(pixels)
                    self.cache[key]=pixmap;self.cache.move_to_end(key)
                    if isinstance(key, int):
                        self.choices.item(row).setIcon(QtGui.QIcon(pixmap))
                    while len(self.cache)>24:
                        old = next(k for k in self.cache if k not in keys)
                        del self.cache[old]
                        if isinstance(old, int):
                            self.choices.item(old).setIcon(self.placeholder)
                    if key==display:self.pixmap=pixmap;self.fit()
                    self.status.setToolTip('')
                    self.status.setText(text('缩略预览已更新','Thumbnail updated'))
            except WorkflowCancelled:pass
            except Exception as exc:
                if epoch==self.epoch:
                    self.failed.add(key);self.status.setText(text('预览失败（悬停查看）','Preview failed (hover for details)'));self.status.setToolTip(str(exc))
                    if key==display:self.canvas.setText(text('此项暂不能预览','Preview unavailable'))
        if not self.isVisible():self.timer.stop();return
        key=next((k for k in keys if k not in self.cache and k not in self.failed),None)
        if key is None:self.timer.stop();return
        row = key[0] if isinstance(key, tuple) else key
        record=deepcopy(self.record_for_item(self.choices.item(row)))
        if self.session.bank == 'film' or record.get('family') == 'film':
            record['neutral_scan'] = self.observation.currentData()
        if isinstance(key, tuple):
            record['peel_preview_role'] = key[1]
        if self.invert_photo.isChecked():
            record['invert_photo'] = True
        self.control=CancelFlag();self.active=(self.epoch,key)
        self.status.setText(text('后台计算缩略预览…','Rendering thumbnail…'))
        control = WorkflowControl(cancel_requested=self.control.requested)
        self.future = selection_pool.submit(preview_budget.run, Priority.THUMBNAIL, self.session.render, record, self.target.currentData(), control, check=control.check_cancel)
        self._lifetime.update(future=self.future,cancel=self.control)

    def fit(self):
        if self.pixmap is not None:self.canvas.setPixmap(self.pixmap.scaled(self.canvas.size(),QtCore.Qt.AspectRatioMode.KeepAspectRatio,QtCore.Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Wrapped descriptions need their actual narrow-column height. Without
        # this, QVBoxLayout can overlap the canvas and status in a small dialog.
        widgets=[self.layout().itemAt(i).widget() for i in range(self.layout().count()) if self.layout().itemAt(i).widget() is not None]
        widgets = [w for w in widgets if not w.isHidden()]
        height=sum(w.minimumHeight() if w is self.canvas else max(w.minimumSizeHint().height(),w.heightForWidth(self.width()) if w.hasHeightForWidth() else w.sizeHint().height()) for w in widgets)
        height+=self.layout().spacing()*(len(widgets)-1)
        if height!=self.minimumHeight():self.setMinimumHeight(height)
        self.fit()

    def stop(self):
        if self.closed:return
        self.closed=True;self.timer.stop()
        _release(self._lifetime,self.session)
        self.cache.clear();self.pixmap=None;self.canvas.clear()
        for row in range(self.choices.count()):self.choices.item(row).setIcon(self.placeholder)

    def eventFilter(self,obj,event):
        if event.type()==QtCore.QEvent.Type.Resize:
            if obj is self.canvas:
                self.fit()
            elif obj is self.choices.viewport() and self.session.bank == 'material':
                self.prepare_rows()
        if obj is not self.canvas and event.type() in (QtCore.QEvent.Type.Show,QtCore.QEvent.Type.Resize):self.reveal_pending=True
        if obj is self._dialog and event.type()==QtCore.QEvent.Type.Show:self.shown=True
        if obj is self._dialog and self.shown and event.type() in (QtCore.QEvent.Type.Hide,QtCore.QEvent.Type.Close):self.stop()
        elif event.type() in (QtCore.QEvent.Type.Show,QtCore.QEvent.Type.Resize):self.schedule()
        return super().eventFilter(obj,event)
