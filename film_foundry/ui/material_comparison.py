"""Two selected material references with a shared source and linked viewing."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from film_foundry.app.control import CancelFlag, WorkflowControl
from film_foundry.app.material_selection import peel_preview_roles
from film_foundry.app.preview_budget import Priority, preview_budget
from film_foundry.app.selection_preview import SelectionPreviewSession
from film_foundry.core.file_cache import file_revision
from film_foundry.ui.i18n import tr
from film_foundry.ui.curve_editor import text
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.preview_worker import notify_on_completion
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.selection_preview import PEEL_VIEW_NAMES, observation_choice, selection_pool
from film_foundry.ui.comparison_scenes import ComparisonScenes, SCENES
from film_foundry.ui.trial_comparison import LinkedComparison, TrialView


@dataclass
class _DisplayedCell:
    record: dict
    observation: bool | None
    source: str | None
    revision: tuple
    presets: tuple

    def matches(self, record, neutral, source):
        observation = neutral if record['family'] == 'film' else None
        return self.source == source and self.record == record and self.observation == observation

    def files_match(self, session, revision):
        if revision != self.revision:
            return False
        try:
            return all(file_revision(session.preset_path(bank, key)) == saved
                       for bank, key, saved in self.presets)
        except OSError:
            return False


def _render_pair(records, source, previous, control, neutral, edge):
    is_photo = source is not None and source != 'rgb1024'
    target = True if is_photo else (source or 'color24')
    session = SelectionPreviewSession(source=source if is_photo else None, long_edge=edge, neutral_scan=neutral,
                                      track_preset_revisions=True)
    try:
        revision = session.check_source() if is_photo else (target,)
        cells, images = [], []
        for record, old in zip(records, previous):
            control.check_cancel()
            if old is not None and old.matches(record, neutral, source) and old.files_match(session, revision):
                cells.append(old)
                images.append(None)
                continue
            images.append(session.render(record, target, control))
            is_film = record['family'] == 'film'
            cells.append(_DisplayedCell(record, neutral if is_film else None, source, revision,
                                        session.reference_preset_revisions))
        if is_photo:
            session.check_source()
        return cells, images
    finally:
        session.clear()


class MaterialComparison(LinkedComparison):
    render_finished = QtCore.Signal(object)

    def __init__(self, parent, pinned, candidates, index, paths, *, use_photo, inverted, body, neutral=True, target='color24'):
        super().__init__(parent)
        from film_foundry.ui.material_chooser import choice_name
        self.setWindowTitle(text('材料 A/B 对比', 'Compare materials A/B'))
        self.resize(1080, 670)
        self.pinned = pinned
        self.inverted = inverted
        self.future = None
        self.cancel = None
        self.shown_source = None
        self.single_cells = (None, None)
        self.region = QtCore.QRectF(0., 0., 1., 1.)

        layout = QtWidgets.QVBoxLayout(self)
        controls = QtWidgets.QHBoxLayout()
        layout.addLayout(controls)
        self.multi = QtWidgets.QPushButton(text('三场景联看','Three-scene view'))
        self.multi.setCheckable(True)
        controls.addWidget(self.multi)
        self.observation = observation_choice()
        self.observation.setCurrentIndex(self.observation.findData(neutral))
        controls.addWidget(self.observation)
        controls.addStretch()
        self.credits = QtWidgets.QToolButton()
        self.credits.setText(text('照片来源','Photo credits'))
        controls.addWidget(self.credits)
        self.single_tools = QtWidgets.QWidget()
        sources = QtWidgets.QHBoxLayout()
        sources.setContentsMargins(0,0,0,0)
        self.single_tools.setLayout(sources)
        layout.addWidget(self.single_tools)
        sources.addWidget(QtWidgets.QLabel(text('对照图', 'Reference image')))
        self.source = QtWidgets.QComboBox()
        self.source.addItem(text('合成色卡', 'Synthetic colour chart'), None)
        self.source.addItem(tr("target.rgb1024"), "rgb1024")
        self.add_paths(paths)
        if paths and use_photo:
            self.source.setCurrentIndex(self.source.findData(str(Path(paths[0]).resolve())))
        elif target == 'rgb1024':
            self.source.setCurrentIndex(self.source.findData(target))
        sources.addWidget(self.source, 1)
        self.previous = QtWidgets.QToolButton()
        self.next = QtWidgets.QToolButton()
        for button, arrow, label, offset in (
            (self.previous, QtCore.Qt.ArrowType.LeftArrow, text('上一张', 'Previous image'), -1),
            (self.next, QtCore.Qt.ArrowType.RightArrow, text('下一张', 'Next image'), 1),
        ):
            button.setArrowType(arrow)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.clicked.connect(lambda checked=False, step=offset: self.source.setCurrentIndex(self.source.currentIndex()+step))
            sources.addWidget(button)
        add = QtWidgets.QPushButton(text('添加照片…', 'Add photos…'))
        add.clicked.connect(self.browse)
        sources.addWidget(add)
        if inverted:
            controls.addWidget(QtWidgets.QLabel(text('曝光反相已开启', 'Inverted exposure on')))
        self.crop = QtWidgets.QPushButton(text('框选局部', 'Select region'))
        self.crop.setCheckable(True)
        sources.addWidget(self.crop)
        fit = QtWidgets.QPushButton(text('显示全幅', 'Fit both'))
        fit.clicked.connect(self.fit)
        sources.addWidget(fit)

        grid = QtWidgets.QGridLayout()
        layout.addLayout(grid, 1)
        caption = 'A · ' + choice_name(pinned)
        if pinned['family'] == 'peel':
            caption += ' · ' + text(*PEEL_VIEW_NAMES[pinned.get('peel_preview_role', 'receiver')])
        label = QtWidgets.QLabel(caption)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        grid.addWidget(label, 0, 0)
        right = QtWidgets.QHBoxLayout()
        grid.addLayout(right, 0, 1)
        self.b_label = QtWidgets.QLabel('B')
        right.addWidget(self.b_label)
        self.candidate = QtWidgets.QComboBox()
        for record in candidates:
            self.candidate.addItem(choice_name(record), record)
        self.candidate.setCurrentIndex(index)
        right.addWidget(self.candidate, 1)
        self.body = QtWidgets.QComboBox()
        right.addWidget(self.body)
        self.set_roles(body)
        placeholder = QtGui.QPixmap(1, 1)
        placeholder.fill(QtCore.Qt.GlobalColor.transparent)
        for column in (0, 1):
            view = TrialView(self, placeholder)
            self.views.append(view)
            grid.addWidget(view, 1, column)
            grid.setColumnStretch(column, 1)
        grid.setRowStretch(1, 1)
        self.scenes = ComparisonScenes()
        self.scene_cells = [(None, None) for _ in self.scenes.paths]
        grid.addWidget(self.scenes,1,0,1,2)
        self.scenes.selected.connect(self.inspect_scene)
        self.scenes.changed.connect(self.refresh)
        self.credits.clicked.connect(self.scenes.credits)
        actions = QtWidgets.QHBoxLayout()
        layout.addLayout(actions)
        self.status = StatusLabel()
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        actions.addWidget(self.status, 1)
        self.use = QtWidgets.QPushButton(text('选中 B', 'Select B'))
        self.use.clicked.connect(self.accept)
        actions.addWidget(self.use)
        close = QtWidgets.QPushButton(text('返回', 'Back'))
        close.clicked.connect(self.reject)
        actions.addWidget(close)

        self.render_finished.connect(self.collect, QtCore.Qt.ConnectionType.QueuedConnection)
        self.source.currentIndexChanged.connect(self.refresh)
        self.candidate.currentIndexChanged.connect(self.change_candidate)
        self.body.currentIndexChanged.connect(self.refresh)
        self.multi.toggled.connect(self.refresh)
        self.observation.currentIndexChanged.connect(self.refresh)
        self.finished.connect(self.stop)
        self.refresh()

    def add_paths(self, paths):
        for path in paths:
            path = str(Path(path).resolve())
            if self.source.findData(path) < 0:
                self.source.addItem(f'{self.source.count() - 1} · {Path(path).name}', path)
                self.source.setItemData(self.source.count()-1, path, QtCore.Qt.ItemDataRole.ToolTipRole)

    def inspect_scene(self,path):
        with QtCore.QSignalBlocker(self.source):
            self.add_paths([path])
            self.source.setCurrentIndex(self.source.findData(path))
        self.multi.setChecked(False)

    def browse(self):
        from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
        pattern = ' '.join('*' + ext for ext in sorted(SUPPORTED_EXTENSIONS))
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, text('添加对照照片', 'Add reference photos'), '', f'Images ({pattern})')
        if paths:
            self.add_paths(paths)
            self.source.setCurrentIndex(self.source.findData(str(Path(paths[0]).resolve())))
            self.update_navigation()

    def set_roles(self, previous):
        record = self.candidate.currentData()
        roles = peel_preview_roles(record['material']) if record['family'] == 'peel' else ()
        with QtCore.QSignalBlocker(self.body):
            self.body.clear()
            for role in roles:
                self.body.addItem(text(*PEEL_VIEW_NAMES[role]), role)
            if previous in roles:
                self.body.setCurrentIndex(roles.index(previous))
            self.body.setVisible(bool(roles))

    def change_candidate(self):
        self.set_roles(self.body.currentData())
        self.refresh()

    def stop(self):
        if self.cancel is not None:
            self.cancel.cancel()
        if self.future is not None:
            self.future.cancel()
            self.future = None

    def update_navigation(self):
        self.previous.setEnabled(self.source.currentIndex() > 0)
        self.next.setEnabled(self.source.currentIndex() + 1 < self.source.count())

    def refresh(self):
        self.stop()
        self.update_navigation()
        b = dict(self.candidate.currentData())
        if self.body.currentData():
            b['peel_preview_role'] = self.body.currentData()
        self.records = [dict(deepcopy(r), invert_photo=self.inverted) for r in (self.pinned, b)]
        source = self.source.currentData()
        neutral = self.observation.currentData()
        multiple = self.multi.isChecked()
        self.observation.setVisible(any(r['family']=='film' for r in self.records))
        self.scenes.setVisible(multiple)
        self.credits.setVisible(multiple)
        self.single_tools.setVisible(not multiple)
        for index, view in enumerate(self.views):
            view.setVisible(not multiple)
            cell = self.single_cells[index]
            keep = cell is not None and cell.matches(self.records[index], neutral, source)
            view.item.setVisible(keep)
            view.setEnabled(keep)
        self.status.setText(text('正在更新对照图…', 'Updating the comparison…'))
        self.cancel = CancelFlag()
        self.control = WorkflowControl(cancel_requested=self.cancel.requested)
        if multiple:
            self.scene_errors = []
            changed, retained = [], []
            for row, path in enumerate(self.scenes.paths):
                keep = [old is not None and old.matches(record, neutral, path)
                        for old, record in zip(self.scene_cells[row], self.records)]
                if all(keep):
                    retained.append(row)
                else:
                    changed.append(row)
                    self.scenes.invalidate(row, keep)
                    # Clearing an icon also invalidates its reuse token if this job is superseded.
                    self.scene_cells[row] = [cell if valid else None
                                             for cell, valid in zip(self.scene_cells[row], keep)]
            self.scene_rows = iter(changed + retained)
            self.next_scene()
        else:
            self.submit_pair(source, self.single_cells, 640)

    def next_scene(self):
        self.scene_row = next(self.scene_rows, None)
        if self.scene_row is None:
            self.status.setText(' · '.join(self.scene_errors) or
                                text('点击一组图像查看局部', 'Select a pair to inspect details'))
            return
        row = self.scene_row
        scene = text(*SCENES[row][:2])
        if not all(self.scene_cells[row]):
            self.status.setText(text(f'正在更新{scene}', f'Rendering {scene}'))
        self.submit_pair(self.scenes.paths[row], self.scene_cells[row], 320)

    def submit_pair(self, source, previous, edge):
        self.future = selection_pool.submit(preview_budget.run, Priority.INTERACTIVE,
                                           _render_pair, self.records, source, previous, self.control,
                                           self.observation.currentData(), edge, check=self.control.check_cancel)
        notify_on_completion(self.future, self.render_finished)

    @QtCore.Slot(object)
    def collect(self, future):
        if future is not self.future:
            return
        self.future = None
        if self.multi.isChecked():
            row = self.scene_row
            try:
                cells, images = future.result()
                pixmaps = [ImageView.rgb_pixmap(value) if value is not None else None for value in images]
                self.scenes.show_pair(row, pixmaps)
                self.scene_cells[row] = cells
            except Exception as exc:
                self.scene_errors.append(text(*SCENES[row][:2])+' · '+str(exc))
                self.scene_cells[row] = (None, None)
                self.scenes.invalidate(row, (False, False))
            self.next_scene()
            return
        try:
            cells, images = future.result()
        except Exception as exc:
            for view in self.views:
                view.item.hide()
                view.setEnabled(False)
            self.status.setText(text('对照图生成失败 · ', 'Could not render comparison · ') + str(exc))
            return
        for view, value in zip(self.views, images):
            if value is not None:
                view.picture = ImageView.rgb_pixmap(value)
            view.item.show()
            view.setEnabled(True)
        source = self.source.currentData()
        if source != self.shown_source:
            self.fit()
        else:
            zoom, center = self.zoom, self.center
            self.set_region(self.region)
            self.zoom, self.center = zoom, center
            self.sync()
        self.shown_source = source
        self.single_cells = cells
        hint = text('640 px 参考图 · 滚轮缩放，拖动同步平移', '640 px reference · scroll to zoom and drag to pan both images')
        self.status.setText(hint)


class DyeChannelComparison(MaterialComparison):
    def __init__(self, parent, family, material, paths, inverted):
        from film_foundry.core.transfer_inventory import DYE_CHANNEL_LIMITS
        baseline = dict(family=family, material=dict(material), key='current', custom_name=text('打开时的材料', 'Starting material'))
        candidate = dict(baseline, custom_name=text('试调材料', 'Adjusted material'))
        super().__init__(parent, baseline, [candidate], 0, paths, use_photo=bool(paths), inverted=inverted, body='receiver')
        self.setWindowTitle(text('染料通道试调', 'Compare dye channel adjustments'))
        self.use.setText(text('采用 B 的通道参数', 'Apply B channel settings'))
        self.b_label.setText(text('B · 试调材料', 'B · Adjusted material'))
        self.candidate.hide()
        self.body.hide()
        self.channels = {}
        form = QtWidgets.QGridLayout()
        self.layout().insertLayout(2, form)
        for column, (channel, zh, en) in enumerate((('r', '红', 'Red'), ('g', '绿', 'Green'), ('b', '蓝', 'Blue')), 1):
            form.addWidget(QtWidgets.QLabel(text(zh, en)), 0, column)
            for row, (prefix, label) in enumerate((('sensitivity_ev_', text('感光度（EV）', 'Sensitivity (EV)')),
                                                   ('transfer_rate_', text('转移速率（倍）', 'Transfer rate (×)'))), 1):
                if column == 1:
                    form.addWidget(QtWidgets.QLabel(label), row, 0)
                key = prefix + channel
                spin = QtWidgets.QDoubleSpinBox()
                spin.setAccessibleName(text(zh, en) + ' ' + label)
                spin.setDecimals(3)
                spin.setRange(*DYE_CHANNEL_LIMITS[key][1:])
                spin.setSingleStep(.05)
                spin.setKeyboardTracking(False)
                spin.setValue(material[key])
                self.channels[key] = spin
                form.addWidget(spin, row, column)
        self.delay = QtCore.QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(200)
        self.delay.timeout.connect(self.refresh)
        self.finished.connect(self.delay.stop)
        for spin in self.channels.values():
            spin.valueChanged.connect(self.channel_changed)

    def channel_changed(self):
        candidate = self.candidate.currentData()
        candidate['material'].update({key: spin.value() for key, spin in self.channels.items()})
        self.candidate.setItemData(0, candidate)
        self.stop()
        self.views[1].item.hide()
        self.views[1].setEnabled(False)
        self.status.setText(text('正在更新 B…', 'Updating B…'))
        self.delay.start()
