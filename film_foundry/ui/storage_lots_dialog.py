"""Workspace-owned material and solution lots; changes publish together on OK."""
from copy import deepcopy
from datetime import date, timedelta
from math import exp

from film_foundry.app import storage_book as storage
from .curve_editor import text
from .qt import QtWidgets as W


def _buttons(dialog, layout):
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok | W.QDialogButtonBox.StandardButton.Cancel)
    layout.addWidget(buttons)
    buttons.rejected.connect(dialog.reject)
    return buttons


def _label(key):
    labels = {"relative_sensitivity": ("感度", "Sensitivity"), "active_nucleator_dose": ("成核剂", "Nucleator"),
              "effective_reserve": ("剩余有效比例", "Effective reserve"), "hardener": ("坚膜剂", "Hardener"),
              "developer_capacity": ("药包显影剂", "Pod developer"), "alkali_capacity": ("药包碱", "Pod alkali"),
              "active_fraction": ("工作液有效比例", "Active working fraction"),
              "neutralizer_capacity": ("中和剂", "Neutralizer"), "sensitizer_remaining": ("感光剂", "Sensitizer"),
              "sensitivity_remaining": ("乳剂感度", "Emulsion sensitivity")}
    return text(*labels[key]) if key in labels else key


class StorageLotsDialog(W.QDialog):
    def __init__(self, parent, data, targets, book, validate):
        super().__init__(parent)
        self.data, self.targets, self.validate = data, targets, validate
        self.book = deepcopy(book) if book else storage.empty_book()
        self.setWindowTitle(text("保存批次与有效期", "Storage lots and expiry"))
        self.resize(670, 470)
        layout = W.QVBoxLayout(self)
        form = W.QFormLayout()
        layout.addLayout(form)
        self.target = W.QComboBox()
        self.target.addItems(list(targets))
        form.addRow(text("材料／药液", "Material / solution"), self.target)
        self.lot = W.QComboBox()
        form.addRow(text("使用批次", "Active lot"), self.lot)
        row = W.QHBoxLayout()
        layout.addLayout(row)
        self.actions = []
        for caption, callback in [(("新建批次", "New lot"), self.create),
                                  (("分装／分片", "Split lot"), self.split),
                                  (("曲线与有效期", "Curves and expiry"), self.profile),
                                  (("记录保存时段", "Record interval"), self.record),
                                  (("撤回末段", "Undo last interval"), self.undo)]:
            button = W.QPushButton(text(*caption))
            row.addWidget(button)
            button.clicked.connect(lambda checked=False, fn=callback: self.guard(fn))
            self.actions.append(button)
        self.summary = W.QPlainTextEdit()
        self.summary.setReadOnly(True)
        layout.addWidget(self.summary)
        _buttons(self, layout).accepted.connect(lambda: self.guard(self.finish))
        self.target.currentIndexChanged.connect(self.refresh)
        self.lot.currentIndexChanged.connect(self.select)
        self.refresh()

    def guard(self, callback):
        try:
            callback()
        except (ValueError, KeyError, OverflowError) as error:
            W.QMessageBox.warning(self, self.windowTitle(), str(error))

    def refresh(self):
        target = self.target.currentText()
        self.lot.blockSignals(True)
        self.lot.clear()
        self.lot.addItem(text("使用配方原值", "Use recipe baseline"), None)
        for name, lot in self.book["lots"].items():
            if lot["target"] == target:
                self.lot.addItem(name, name)
        self.lot.setCurrentIndex(max(0, self.lot.findData(self.book["selected"].get(target))))
        self.lot.blockSignals(False)
        self.select()

    def select(self):
        name = self.lot.currentData()
        target = self.target.currentText()
        for button in self.actions[1:]:
            button.setEnabled(name is not None)
        if name is None:
            self.book["selected"].pop(target, None)
            self.summary.setPlainText(text("新建批次以登记保存条件与组分曲线。",
                                           "Create a lot to record storage conditions and component curves."))
            return
        self.book["selected"][target] = name
        self.actions[-1].setEnabled(storage.can_undo_interval(self.book, name))
        lot = self.book["lots"][name]
        self.actions[3].setEnabled(bool(lot["rates"]))
        self.actions[3].setToolTip("" if lot["rates"] else text("先在「曲线与有效期」填写组分半衰期。",
                                                               "Enter a component half-life under Curves and expiry first."))
        end = storage.last_date(lot)
        expired = lot["expires"] and storage.storage_time(end).date() > date.fromisoformat(lot["expires"])
        lines = [text("批次起点", "Lot start") + "  " + lot["start"],
                 text("已记录至", "Recorded through") + "  " + end,
                 text("标示有效期", "Label expiry") + "  " + (lot["expires"] or "—")
                 + (text("（已超过）", " (past expiry)") if expired else "")]
        if lot["parent"]:
            lines.append(text("分装自", "Split from") + "  " + lot["parent"])
        history = storage.recorded_history(self.book, name)
        for key, loss in storage.cumulative_loss(self.book, name).items():
            curve = lot["rates"].get(key)
            label = (f'{curve["half_life_days"]:g} d · β {curve["shape"]:g}' if curve
                     else text("未设后续曲线", "No curve for next interval"))
            modeled = sum(key in event["rates"] for event in history)
            fraction = f"{exp(-loss):.2%}"
            if history and not modeled:
                fraction = text("留存量未知", "Retention unknown")
            elif modeled != len(history):
                fraction += text(f"（已建模 {modeled}/{len(history)} 段）", f" ({modeled}/{len(history)} intervals modeled)")
            lines.append(f"{_label(key)}   {fraction}   {label}")
        for event in history:
            c = event["condition"]
            lines.append(f'{event["start"]} → {event["end"]}   {c["environment"]} · {c["temperature_c"]:g} °C')
        self.summary.setPlainText("\n".join(lines))

    def create(self, parent=None):
        target = self.target.currentText()
        name, ok = W.QInputDialog.getText(self, self.windowTitle(), text("新批次名称", "New lot ID"))
        if not ok:
            return
        start = None
        if parent is None:
            start, ok = W.QInputDialog.getText(self, self.windowTitle(), text("基准时间 YYYY-MM-DD [HH:MM]", "Reference time YYYY-MM-DD [HH:MM]"),
                                               text=date.today().isoformat())
            if not ok:
                return
        base = {key: field.baseline(self.data) for key, field in self.targets[target].items()}
        self.book = storage.new_lot(self.book, name.strip(), target, base, start, parent=parent)
        self.refresh()

    def split(self):
        self.create(self.lot.currentData())

    def profile(self):
        lot = self.book["lots"][self.lot.currentData()]
        dialog = W.QDialog(self)
        dialog.setWindowTitle(text("后续保存条件与曲线", "Conditions and curves for subsequent storage"))
        layout = W.QVBoxLayout(dialog)
        form = W.QFormLayout()
        layout.addLayout(form)
        def field(label, value):
            edit = W.QLineEdit(str(value))
            form.addRow(text(*label), edit)
            return edit
        condition = lot["condition"]
        env = field(("包装／环境", "Enclosure / environment"), condition["environment"])
        temp = field(("温度 °C", "Temperature °C"), condition["temperature_c"])
        rh = field(("相对湿度 0–1（可空）", "Relative humidity 0–1 (optional)"),
                   "" if condition["relative_humidity"] is None else condition["relative_humidity"])
        expiry = field(("标示有效期 YYYY-MM-DD（可空）", "Label expiry YYYY-MM-DD (optional)"), lot["expires"] or "")
        layout.addWidget(W.QLabel(text("填写此条件下的半衰期（天）；留空的组分在该段不参与计算。",
                                       "Enter a half-life in days at these conditions. Blank components are omitted.")))
        table = W.QTableWidget(len(lot["baseline"]), 5)
        dialog.resize(760, 480)
        table.setHorizontalHeaderLabels([text("组分", "Component"), text("半衰期（天）", "Half-life (days)"),
                                        text("曲线 β", "Curve β"), text("依据", "Basis"), text("来源", "Source")])
        layout.addWidget(table)
        fields = {}
        for i, key in enumerate(lot["baseline"]):
            table.setCellWidget(i, 0, W.QLabel(_label(key)))
            curve = lot["rates"].get(key)
            days = W.QLineEdit("" if not curve else str(curve["half_life_days"]))
            shape = W.QComboBox()
            shape.setEditable(True)
            for name, value in [(("早期较快", "Fast onset"), .5), (("指数", "Exponential"), 1.), (("后期加速", "Accelerating"), 2.)]:
                shape.addItem(f"{value:g} · {text(*name)}")
            shape.setCurrentIndex(1)
            if curve:
                shape.setEditText(str(curve["shape"]))
            table.setCellWidget(i, 1, days)
            table.setCellWidget(i, 2, shape)
            basis = W.QComboBox()
            for caption, value in [(("设计", "Design"), "design"), (("类比", "Analogy"), "analogy"), (("实测", "Measured"), "measured")]:
                basis.addItem(text(*caption), value)
            basis.setCurrentIndex(basis.findData((curve or {}).get("basis", "design")))
            source = W.QLineEdit((curve or {}).get("source", ""))
            table.setCellWidget(i, 3, basis)
            table.setCellWidget(i, 4, source)
            fields[key] = (days, shape, basis, source)
        table.horizontalHeader().setStretchLastSection(True)
        def apply():
            trial = deepcopy(self.book)
            item = trial["lots"][self.lot.currentData()]
            item["rates"] = {
                key: dict(half_life_days=float(d.text()), shape=float(s.currentText().split("·")[0]),
                          basis=b.currentData(), source=src.text().strip() or ("user design" if b.currentData()=="design" else ""))
                for key, (d, s, b, src) in fields.items() if d.text().strip()}
            item["condition"] = dict(environment=env.text().strip(), temperature_c=float(temp.text()),
                                     relative_humidity=float(rh.text()) if rh.text().strip() else None)
            item["expires"] = expiry.text().strip() or None
            self.book = storage.validate_book(trial)
            dialog.accept()
        _buttons(dialog, layout).accepted.connect(lambda: self.guard(apply))
        dialog.exec()
        self.select()

    def record(self):
        name = self.lot.currentData()
        start = storage.last_date(self.book["lots"][name])
        end, ok = W.QInputDialog.getText(self, self.windowTitle(), text("保存至 YYYY-MM-DD [HH:MM]", "Store through YYYY-MM-DD [HH:MM]"),
                                         text=(storage.storage_time(start) + timedelta(days=1)).isoformat(timespec="minutes"))
        if ok:
            self.book = storage.record_interval(self.book, name, start, end.strip())
            self.select()

    def finish(self):
        self.validate(storage.validate_book(self.book))
        self.accept()

    def undo(self):
        self.book = storage.undo_interval(self.book, self.lot.currentData())
        self.select()


def edit_lots(parent, data, targets, book, validate):
    dialog = StorageLotsDialog(parent, data, targets, book, validate)
    return dialog.book if dialog.exec() else None
