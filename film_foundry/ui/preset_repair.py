"""Review all numeric changes before accepting an external preset."""
import json

from film_foundry.app.preset_repair import MISSING, PresetRepairs
from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtWidgets


def confirm_repairs(parent, repairs):
    if not repairs.changes:
        return True
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(text('检查预设修正', 'Review preset corrections'))
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel(text('请核对以下修正。确认后将使用修正值继续导入，原文件保留。',
                                          'Review these changes before continuing. The original file is preserved.')))
    table = QtWidgets.QTableWidget(len(repairs.changes), 3)
    table.setHorizontalHeaderLabels([text('字段', 'Field'), text('原值', 'Original'), text('修正值', 'Proposed')])
    table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    for i, change in enumerate(repairs.changes):
        old = text('缺失', 'Missing') if change.before is MISSING else json.dumps(change.before, ensure_ascii=False)
        for j, value in enumerate((change.path, old, json.dumps(change.after, ensure_ascii=False))):
            cell = QtWidgets.QTableWidgetItem(value)
            cell.setToolTip(value)
            table.setItem(i, j, cell)
    table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
    layout.addWidget(table)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    use = buttons.addButton(text('采用修正并继续', 'Use corrections and continue'), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
    use.setAutoDefault(False)
    buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(680, 320)
    return dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted


def reviewed(parent, load):
    repairs = PresetRepairs()
    result = load(repairs)
    return result if confirm_repairs(parent, repairs) else None
