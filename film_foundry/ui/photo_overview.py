"""Contact sheet for the current work, rendered one thumbnail at a time."""
from collections import deque
from pathlib import Path

import numpy as np

from film_foundry.app.preview_budget import Priority
from film_foundry.app.preview_session import PreviewSession
from film_foundry.core.computation_control import cancellation_scope
from film_foundry.core.io_utils import iter_images
from film_foundry.ui.curve_editor import text
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.preview_worker import PreviewWorker
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets


def _render(path, mode, config, offset, control):
    from film_foundry.app.workflow import observe_medium_file, rng_for_develop
    from film_foundry.core.engine import expose_image_to_latent, expose_linear_to_latent
    from film_foundry.core.image_orientation import rotate_output
    from film_foundry.core.preview import optical_density_visual_preview
    edge = config.output.preview_long_edge
    session = PreviewSession()
    with cancellation_scope(control.check_cancel):
        if mode == 'scan':
            scan, *_ = observe_medium_file(path, config, preview_long_edge=edge, include_preview=False, control=control)
            pixels = scan.output_srgb
        elif mode == 'expose':
            image, encoding = session.photo(path, config.input_icc_policy, edge)
            expose = expose_linear_to_latent if encoding == 'linear_rgb' else expose_image_to_latent
            latent = expose(image, config, rng=rng_for_develop(path, config, path_seed_offset=offset))
            pixels = np.repeat(latent.developability.mean(axis=-1, keepdims=True), 3, axis=-1)
        elif mode == 'develop':
            medium = session.form_photo(path, config, long_edge=edge, path_seed_offset=offset)
            pixels = optical_density_visual_preview(medium.optical_density_rgb)
        else:
            _, pixels, _ = session.render(path, config, long_edge=edge, path_seed_offset=offset)
        return rotate_output(pixels, config.output.rotation_quarters)


class PhotoOverview(QtWidgets.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.generation = 0
        self.running = False
        self.pending = deque()
        self.worker = PreviewWorker(self, 'photo-overview', self.finished)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.reload)
        layout = QtWidgets.QVBoxLayout(self)
        bar = QtWidgets.QHBoxLayout()
        layout.addLayout(bar)
        for title, action in ((text('返回大图','Large preview'), self.close_grid),
                              (text('追加照片…','Add photos…'), self.add),
                              (text('移出工作','Remove from work'), self.remove)):
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(action)
            bar.addWidget(button)
        bar.addStretch()
        self.grid = QtWidgets.QListWidget()
        self.grid.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.grid.setMovement(QtWidgets.QListView.Movement.Static)
        self.grid.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.grid.setIconSize(QtCore.QSize(148,108))
        self.grid.setGridSize(QtCore.QSize(168,148))
        self.grid.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.itemActivated.connect(self.focus_photo)
        layout.addWidget(self.grid)

    def paths(self):
        selected = self.owner._work_photo_selection()
        if selected:
            return list(selected)
        current = self.current_path()
        return [str(p) for p in iter_images(current)] if current.strip() else []

    def current_path(self):
        return self.owner._work_source_path()

    def close_grid(self):
        self.owner.preview_pages.setCurrentIndex(0)
        self.owner._sync_histogram_layout()
        if self.current_path() and self.current_path()!=self.opened_path:
            if self.owner._preview_running:self.owner._rerender_mode = True
            else:self.owner._start_preview()
        elif self.current_path():
            QtCore.QTimer.singleShot(0,self.owner._run_auto_preview)

    def focus_photo(self, item):
        if self.owner._processing:return
        if not self.owner._work_photo_selection():
            self.owner._selected_photos=self.paths()
            self.owner._sync_selected_photos()
        self.owner._focus_selected_photo(item.data(QtCore.Qt.ItemDataRole.UserRole))
        self.opened_path = None
        self.close_grid()

    def change(self, paths):
        if self.owner._processing:return
        old = self.current_path()
        if not paths and self.owner.pipeline_mode.get()=='scan':
            self.owner._select_pipeline_endpoint('full')
            self.owner.negative_path.set('')
        self.owner._selected_photos = paths
        self.owner._sync_selected_photos()
        if old not in paths:
            focus = paths[0] if paths else ''
            self.owner.input_path.set(focus)
            if self.owner.pipeline_mode.get()=='scan':self.owner.negative_path.set(focus)
            if not focus:
                for view in (self.owner.input_view,self.owner.result_view,self.owner.inspector_view):
                    view.clear_image()
                self.owner.preview_caption.clear()
                self.owner._set_preview_state('empty')
        keep = {str(Path(p).resolve()) for p in paths}
        self.owner._frame_exposure_offsets = {k:v for k,v in self.owner._frame_exposure_offsets.items() if k in keep}
        self.owner._refresh_source_summary()
        self.invalidate()

    def add(self):
        if self.owner._processing:return
        self.owner.open_library()
        library = self.owner.library_view
        if library and self.owner.workspace_host.currentWidget() is library:
            library.begin_append(self.append_photos)

    def append_photos(self, files):
        if self.owner._processing or not self.owner._is_photo_workflow():
            return
        self.owner.show_workbench()
        if files:
            paths = {}
            current = self.current_path()
            for path in (*self.paths(), *files):
                paths.setdefault(Path(path), path)
            if current and Path(current) in paths:
                paths[Path(current)] = current
            self.change(list(paths.values()))
            self.owner.preview_pages.setCurrentWidget(self)
            self.owner.dng_note.offer(files)

    def remove(self):
        removed = {i.data(QtCore.Qt.ItemDataRole.UserRole) for i in self.grid.selectedItems()}
        if removed:self.change([p for p in self.paths() if p not in removed])

    def invalidate(self):
        self.generation += 1
        self.worker.cancel()
        self.pending.clear()
        if self.isVisible():self.timer.start(250)

    def showEvent(self, event):
        super().showEvent(event)
        self.opened_path = self.current_path()
        self.invalidate()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()
        self.invalidate()

    def reload(self):
        self.grid.clear()
        for path in self.paths():
            item = QtWidgets.QListWidgetItem(Path(path).name)
            item.setToolTip(path)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
            self.grid.addItem(item)
        self.pending = deque(range(self.grid.count()))
        self.next_image()

    def next_image(self):
        if self.running or not self.pending or not self.isVisible():return
        row = self.pending.popleft()
        item = self.grid.item(row)
        path = Path(item.data(QtCore.Qt.ItemDataRole.UserRole))
        try:
            config = self.owner._fast_preview_config(source_path=path)
            config.output.preview_long_edge = config.output.render_long_edge = 176
            from film_foundry.app.source_seed import offset_for
            offset = offset_for(path, self.owner._path_seed_offsets)
        except Exception as exc:
            item.setToolTip(str(exc))
            QtCore.QTimer.singleShot(0,self.next_image)
            return
        mode = self.owner.pipeline_mode.get()
        self.active = self.generation, row
        self.running = True
        self.worker.submit(lambda control:_render(path,mode,config,offset,control),Priority.THUMBNAIL)

    def finished(self, future):
        self.running = False
        generation,row = self.active
        if generation == self.generation and self.isVisible():
            item = self.grid.item(row)
            try:item.setIcon(QtGui.QIcon(ImageView.pixmap(future.result())))
            except Exception as exc:
                item.setText(Path(item.toolTip()).name+' · '+text('暂无预览','No preview'))
                item.setToolTip(str(exc))
        self.next_image()
