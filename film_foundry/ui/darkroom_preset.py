"""Save a photo workflow and audition it on a new selection before creating work."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from film_foundry.app import darkroom_preset as preset, workflow
from film_foundry.app.control import WorkflowCancelled
from film_foundry.app.film_workspace import FilmWorkspace
from film_foundry.core.atomic_io import atomic_write_json
from film_foundry.ui.curve_editor import text
from film_foundry.app.preset_repair import PresetRepairs
from film_foundry.ui.preset_repair import confirm_repairs
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.photo_overview import _render
from film_foundry.ui.preview_worker import PreviewWorker
from film_foundry.ui.qt import QtCore, QtWidgets


FILE_FILTER = 'Film Foundry (*.ffroom)'


def save_current(panel):
    try:
        folder = preset.library_directory()
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(panel.root.qt, text('保存暗房预设', 'Save darkroom preset'),
                                                       str(folder / 'Darkroom.ffroom'), FILE_FILTER)
        if not path:
            return
        if not path.lower().endswith('.ffroom'):
            path += '.ffroom'
        options = dict(link_scanner=panel.link_scanner.get(), auto_develop=panel.auto_develop.get(),
                       run_as_preview=panel.run_as_preview.get(), interpretation=panel.scan_interpretation.get())
        refs = panel._preset_references()
        for kind, previous in panel._film_workspace_files.unrecorded_presets.items():
            if getattr(panel, kind + '_preset').get() == previous:
                refs.pop(kind, None)
        config = panel._recipe_export_config()
        data = preset.from_work(config, panel.pipeline_mode.get(), refs, options)
        if data['mask'] and Path(path).resolve().parent == folder.resolve():
            preset.keep_mask(path, config.chemistry.light_leak_mask_path)
        atomic_write_json(path, data)
        panel.status.set(text('可直接分享此预设文件：', 'Share this preset file: ') + path)
        if panel.library_view:
            panel.library_view.sidebar.refresh()
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        QtWidgets.QMessageBox.warning(panel.root.qt, text('保存暗房预设', 'Save darkroom preset'), str(exc))


class DarkroomPresetDialog(QtWidgets.QDialog):
    def __init__(self, panel, paths, initial=None, *, parent=None):
        super().__init__(parent if parent is not None else panel.root.qt)
        self.panel = panel
        self.paths = tuple(Path(path).absolute() for path in paths)
        self.chosen = None
        self.generation = 0
        self.setWindowTitle(text('从暗房预设开始', 'Start from a darkroom preset'))
        self.resize(650, 480)
        layout = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        layout.addLayout(row)
        self.presets = QtWidgets.QComboBox()
        row.addWidget(self.presets, 1)
        browse = QtWidgets.QPushButton(text('导入预设…', 'Import preset…'))
        row.addWidget(browse)
        self.photo = ImageView()
        layout.addWidget(self.photo, 1)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.start = buttons.addButton(text('以此预设创建工作', 'Create work with this preset'),
                                       QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.start.setEnabled(False)
        layout.addWidget(buttons)
        self.worker = PreviewWorker(self, 'darkroom-preset', self.preview_ready)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.finished.connect(self._finish_preview)
        browse.clicked.connect(self.import_file)
        for path in sorted(preset.library_directory().glob('*.ffroom')):
            self.presets.addItem(path.stem, str(path))
        if initial:
            self.presets.setCurrentIndex(self.presets.findData(str(initial)))
        self.presets.currentIndexChanged.connect(self.select)
        self.select()

    def _finish_preview(self, *_):
        self.generation += 1
        self.worker.cancel()

    def import_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, self.windowTitle(), '', FILE_FILTER)
        if not path:
            return
        with QtCore.QSignalBlocker(self.presets):
            self.presets.setCurrentIndex(-1)
        self.select(import_path=path)

    def _install(self, path, data):
        folder = preset.library_directory()
        folder.mkdir(parents=True, exist_ok=True)
        src = Path(path)
        target = folder / (src.stem + '.ffroom')
        index = 1
        while target.exists():
            try:
                if preset.load(target)[0] == data:
                    if not data['mask']:
                        break
                    from filecmp import cmp
                    attachment = preset.mask_attachment(target, data['mask'])
                    if attachment.is_file() and cmp(attachment, self.chosen[1].chemistry.light_leak_mask_path, shallow=False):
                        break
            except (ValueError, KeyError, TypeError):
                pass
            index += 1
            target = folder / f'{src.stem} ({index}).ffroom'
        if data['mask']:
            preset.keep_mask(target, self.chosen[1].chemistry.light_leak_mask_path)
        if not target.exists():
            atomic_write_json(target, data)
        with QtCore.QSignalBlocker(self.presets):
            pos = self.presets.findData(str(target))
            if pos < 0:
                self.presets.addItem(target.stem, str(target))
                pos = self.presets.count() - 1
            self.presets.setCurrentIndex(pos)
        if self.panel.library_view is not None:
            self.panel.library_view.sidebar.refresh()

    def select(self, *_, import_path=None):
        self.import_path = import_path
        self.worker.cancel()
        self.generation += 1
        generation = self.generation
        self.chosen = None
        self.start.setEnabled(False)
        self.photo.clear_image()
        path = import_path or self.presets.currentData()
        if not path:
            self.note.setText(text('导入收到的 .ffroom 暗房预设即可试片。', 'Import a shared .ffroom preset to preview it.'))
            return
        try:
            repairs = PresetRepairs() if import_path else None
            data, config = preset.load(path, repairs=repairs)
            for kind, name in data['presets'].items():
                if name and not getattr(workflow, kind + '_preset_path')(name).is_file():
                    raise ValueError(text('本机缺少基础预设：', 'Missing local base preset: ') + name)
            if data['mask']:
                local = preset.mask_attachment(path, data['mask'])
                if Path(path).resolve().parent == preset.library_directory().resolve() and local.is_file():
                    mask = str(local)
                else:
                    mask, _ = QtWidgets.QFileDialog.getOpenFileName(self, text('选择本机漏光蒙版：', 'Locate local leak mask: ') + data['mask'])
                if not mask or Path(mask).name != data['mask']:
                    raise ValueError(text('需要同名的漏光蒙版：', 'Required leak mask: ') + data['mask'])
                config.chemistry.light_leak_mask_path = mask
            from film_foundry.app.preset_validation import check_effective
            check_effective(config, data['endpoint'])
            if repairs is not None and not confirm_repairs(self, repairs):
                self.note.setText(text('已取消导入。', 'Import cancelled.'))
                return
            self.chosen = data, config
            self.note.setText(text('正在用所选照片试片…', 'Previewing the selected photo…'))
            draft = deepcopy(config)
            draft.output.preview_long_edge = draft.output.render_long_edge = 400
            def render(control):
                try:
                    return generation, _render(self.paths[0], data['endpoint'], draft, None, control), ''
                except Exception as exc:
                    return generation, None, str(exc)
            self.worker.submit(render)
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            self.note.setText(str(exc))

    def preview_ready(self, future):
        if future.cancelled():
            return
        try:
            generation, pixels, error = future.result()
        except WorkflowCancelled:
            return
        except Exception as exc:
            self.note.setText(str(exc))
            return
        if generation != self.generation:
            return
        if error:
            self.note.setText(error)
            return
        if self.import_path:
            try:
                self._install(self.import_path, self.chosen[0])
            except (OSError, TypeError, ValueError) as exc:
                self.note.setText(str(exc))
                return
        self.photo.show_array(pixels)
        self.note.setText(self.paths[0].name)
        self.start.setEnabled(True)

    def create(self):
        data, config = self.chosen
        panel = self.panel
        title = self.windowTitle()
        def apply():
            try:
                if any(not path.is_file() for path in self.paths):
                    raise ValueError(text('源文件已移动或不存在','Source file moved or missing'))
                first = str(self.paths[0])
                refs = {kind: {'name': name} for kind, name in data['presets'].items() if name}
                options = dict(data['options'], scan_output_near_source=panel.scan_output_near_source.get())
                session = dict(config=asdict(config), pipeline_mode=data['endpoint'], presets=refs, ui_options=options,
                               paths=dict(input=first, negative=first if data['endpoint']=='scan' else '',
                                          output=panel.output_path.get()))
                work = FilmWorkspace(session, self.paths, 0, panel._workspace_layout, tuple(p.name for p in self.paths))
                panel._film_workspace_files._publish(work)
                panel._film_workspace_files.path = None
                panel.scan_interpretation.set(options['interpretation'])
                panel._set_scan_interpretation_display()
            except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
                QtWidgets.QMessageBox.warning(panel.root.qt, title, str(exc))
        if not panel._processing and not panel._workspace_io_busy:
            panel.work_sessions.protect(apply, pages=[panel.film_workspace])
