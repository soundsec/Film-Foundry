"""Location and backup controls for global desktop settings."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from film_foundry.app.profile_backup import export_backup, restore_backup
from film_foundry.app.user_locations import configured_locations, home, profile_root, save_locations
from film_foundry.ui.qt import QtWidgets
from film_foundry.ui.curve_editor import text


class StorageSettings(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        self.fields = []
        for label, folder in zip((text("设置与预设目录", "Settings and presets folder"),
                                  text("缩略图缓存目录", "Thumbnail cache folder")), configured_locations()):
            field = QtWidgets.QLineEdit(str(folder))
            self.fields.append(field)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(field)
            choose = QtWidgets.QPushButton(text("选择…", "Choose…"))
            choose.clicked.connect(lambda _, f=field, title=label: self.choose(f, title))
            row.addWidget(choose)
            form.addRow(label, row)
        note = QtWidgets.QLabel(text("选择已有资料目录可继续使用其中的设置。升级旧版时也可直接选择旧版的 user_presets。保存后重启生效。",
            "Select an existing folder to use its settings. For older releases, select their user_presets folder. Save and restart to switch."))
        note.setWordWrap(True)
        layout.addWidget(note)
        reset = QtWidgets.QPushButton(text("使用默认目录", "Use default folders"))
        reset.clicked.connect(self.defaults)
        layout.addWidget(reset)
        copy = QtWidgets.QPushButton(text("复制当前资料并切换位置…", "Copy current profile to another location…"))
        copy.clicked.connect(self.copy_current)
        layout.addWidget(copy)
        backup = QtWidgets.QPushButton(text("导出当前设置与预设资源…", "Back up current settings and presets…"))
        backup.clicked.connect(self.export)
        layout.addWidget(backup)
        restore = QtWidgets.QPushButton(text("从备份恢复到新目录…", "Restore backup into a new folder…"))
        restore.clicked.connect(self.restore)
        layout.addWidget(restore)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

    def choose(self, field, title):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, title, field.text())
        if path:
            field.setText(path)

    def defaults(self):
        for field, name in zip(self.fields, ("user_presets", "cache")):
            field.setText(str(home() / name))

    def export(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, text("导出当前个人资料", "Export current profile"),
            "FilmFoundry-profile.ffbackup", "Film Foundry (*.ffbackup)")
        if path:
            try:
                count, missing = export_backup(profile_root(), path)
                message = text(f"已备份 {count} 个文件。", f"Backed up {count} files.")
                if missing:
                    message += text(" 以下引用未找到，可在恢复后重新指定：", " Missing references to locate after restore: ") + ", ".join(missing)
                self.status.setText(message)
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                self.status.setText(str(exc))

    def copy_current(self):
        parent = QtWidgets.QFileDialog.getExistingDirectory(self, text("选择新资料目录的上级文件夹", "Choose parent folder for the new profile"))
        if not parent:
            return
        target = Path(parent) / ("FilmFoundry-profile-" + uuid4().hex[:10])
        try:
            with TemporaryDirectory() as tmp:
                archive = Path(tmp) / "profile.ffbackup"
                _, missing = export_backup(profile_root(), archive)
                count = restore_backup(archive, target)
            self.fields[0].setText(str(target))
            message = text(f"已复制 {count} 个文件。保存并重启后使用。", f"Copied {count} files. Save and restart to use them.")
            if missing:
                message += text(" 未找到的引用：", " Missing references: ") + ", ".join(missing)
            self.status.setText(message)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.status.setText(str(exc))

    def restore(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, text("选择资料备份", "Select profile backup"), "", "Film Foundry (*.ffbackup)")
        if not path:
            return
        parent = QtWidgets.QFileDialog.getExistingDirectory(self, text("选择恢复目录的上级文件夹", "Choose parent folder for restored profile"))
        if parent:
            target = Path(parent) / ("FilmFoundry-profile-" + uuid4().hex[:10])
            try:
                count = restore_backup(path, target)
                self.fields[0].setText(str(target))
                self.status.setText(text(f"已恢复 {count} 个文件。保存并重启后使用。", f"Restored {count} files. Save and restart to use them."))
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                self.status.setText(str(exc))

    def save(self):
        values = [f.text().strip() for f in self.fields]
        if not all(values):
            raise ValueError(text("请选择两个目录。", "Choose both folders."))
        if tuple(Path(v) for v in values) != configured_locations():
            save_locations(*values)
