"""Explicit material selection before opening a fresh work document."""
from film_foundry.app.user_locations import profile_root
from pathlib import Path
from film_foundry.ui.material_structure import structure_html
from film_foundry.ui.workflow_text import film_group_label
from film_foundry.app.material_selection import VARIANT_NAMES, variant_tag, material_choices, validate_selection
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.flow_toolbar import FlowToolbar
from film_foundry.ui.status_label import StatusLabel
from film_foundry.ui.typography import ui_px
from film_foundry.ui.curve_editor import text


FAMILIES = (('film', '胶片', 'Film'), ('peel', '撕拉片', 'Peel-apart'),
            ('integral', '拍立得', 'Integral instant'), ('plate', '银版', 'Daguerreotype'),
            ('paper', '相纸', 'Photographic paper'), ('wet', '湿版', 'Wet collodion'),
            ('cyanotype', '蓝晒', 'Cyanotype'), ('platinum', '铂钯', 'Platinum / palladium'))


def choice_name(record):
    if record.get('custom_name'):return record['custom_name']
    if record['family'] == 'film':
        from film_foundry.app.seasonal_collection import localized_name
        from film_foundry.ui.i18n import current_language,tr
        if record.get('origin')=='custom':return record.get('name',record['key'])
        translation='preset.film.'+record['key'];name=tr(translation)
        return localized_name('film', record['key'], current_language()) or (name if name!=translation else record.get('name',record['key']))
    return text(*VARIANT_NAMES[record['family']].get(record['key'], ('自定义材料', 'Custom material')))


class _MaterialGrid(QtWidgets.QListWidget):
    favoriteClicked = QtCore.Signal(object)

    @staticmethod
    def star_rect(rect):
        return QtCore.QRect(rect.left()+3, rect.top()+3, 26, 26)

    def star_at(self, pos):
        item = self.itemAt(pos)
        if item and self.star_rect(self.visualItemRect(item)).contains(pos):
            return item
        return None

    def mousePressEvent(self, event):
        self.pressed_star = self.star_at(event.position().toPoint()) if event.button()==QtCore.Qt.MouseButton.LeftButton else None
        if self.pressed_star is not None:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed = getattr(self, 'pressed_star', None)
        self.pressed_star = None
        if pressed is not None:
            if self.star_at(event.position().toPoint()) is pressed:
                self.favoriteClicked.emit(pressed)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key()==QtCore.Qt.Key.Key_Space and self.currentItem():
            self.favoriteClicked.emit(self.currentItem())
            return
        super().keyPressEvent(event)


class _FavoriteDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, grid, collection):
        super().__init__(grid)
        self.collection = collection

    def paint(self, painter, option, index):
        super().paint(painter,option,index)
        record=index.data(QtCore.Qt.ItemDataRole.UserRole)
        key=self.collection.identity(record)
        if not key:return
        button=QtWidgets.QStyleOptionButton()
        button.initFrom(self.parent())
        button.rect=_MaterialGrid.star_rect(option.rect)
        button.text='★' if key in self.collection.values.get('favorites',()) else '☆'
        self.parent().style().drawControl(QtWidgets.QStyle.ControlElement.CE_PushButton,button,painter,self.parent())


class MaterialChooser(QtWidgets.QDialog):
    def __init__(self, parent=None, *, paths=(), family='film', current_key=None, current_material=None, fixed_family=False, invert_photo=False, allow_photo_inversion=True, choose_room=None):
        super().__init__(parent)
        self.setWindowTitle(text('选择材料', 'Choose material'));self.resize(960,620)
        self.setMinimumSize(760,480)
        self.selection=None;self.records=[];self.remembered={family:current_key};self._family=None;self.custom={}
        self.paths = tuple(paths)
        self.fixed_family = fixed_family
        self.pinned = None
        if current_material is not None and not any(r['material']==current_material for r in material_choices(family)):
            self.custom[family]=[{'family':family,'key':'current','material':current_material,'custom_name':text('当前自定义材料','Current custom material')}]
            self.remembered[family]='current'
        root=QtWidgets.QVBoxLayout(self)
        self.source=StatusLabel(text('来源 · {count} 张图像', 'Source · {count} images').format(count=len(paths)) if len(paths)>1
                                   else text('来源 · ', 'Source · ')+Path(paths[0]).name if paths else text('材料定义', 'Material definition'), lines=1)
        self.source.setToolTip('\n'.join(map(str, paths)))
        header = QtWidgets.QHBoxLayout()
        root.addLayout(header)
        self.messages = QtWidgets.QStackedWidget()
        self.error = StatusLabel(lines=1)
        self.messages.addWidget(self.source)
        self.messages.addWidget(self.error)
        header.addWidget(self.messages, 1)
        self.badge = QtWidgets.QLabel(text('实验中', 'Experimental'))
        header.addWidget(self.badge)
        split=QtWidgets.QHBoxLayout();root.addLayout(split,1)
        sidebar = QtWidgets.QVBoxLayout()
        split.addLayout(sidebar)
        self.families=QtWidgets.QListWidget();sidebar.addWidget(self.families, 1)
        if choose_room is not None:
            self.room_button = QtWidgets.QPushButton(text('暗房预设…', 'Darkroom presets…'))
            self.room_button.setAutoDefault(False)
            sidebar.addWidget(self.room_button)
            self.room_button.clicked.connect(lambda: choose_room(self))
        self.families.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        metrics = self.families.fontMetrics()
        width = max(metrics.horizontalAdvance(text(zh, en)) for _, zh, en in FAMILIES) + ui_px(32)
        gutter = self.families.verticalScrollBar().sizeHint().width() + 2 * self.families.frameWidth()
        self.families.setFixedWidth(max(ui_px(140), width + gutter))
        for key, zh, en in FAMILIES:
            item = QtWidgets.QListWidgetItem(text(zh, en))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, key)
            item.setToolTip(item.text())
            item.setSizeHint(QtCore.QSize(width, max(ui_px(36), metrics.height() + ui_px(16))))
            self.families.addItem(item)
        self.families.setVisible(not fixed_family)
        center=QtWidgets.QVBoxLayout();split.addLayout(center,4)
        self.search=QtWidgets.QLineEdit();self.search.setPlaceholderText(text('搜索此类材料', 'Search this family'));self.search.setClearButtonEnabled(True);center.addWidget(self.search)
        filters = QtWidgets.QHBoxLayout()
        header.addLayout(filters)
        self.filters = {}
        names={'polarity':('正负不限','Any polarity'), 'group':('类别不限','Any category'), 'origin':('来源不限','Any origin')}
        values={'group':(('color','彩色','Colour'),('monochrome','黑白','B&W'),('special','特殊','Special')),
                'polarity':(('negative','负片','Negative'),('positive','反转片','Reversal')),
                'origin':(('builtin','内置','Built-in'),('custom','自设','Custom'))}
        for key in names:
            combo=QtWidgets.QComboBox();combo.addItem(text(*names[key]),'')
            for value,zh,en in values[key]:combo.addItem(text(zh,en),value)
            self.filters[key]=combo;filters.addWidget(combo);combo.currentIndexChanged.connect(self.filter)
        self.messages.setMinimumHeight(filters.sizeHint().height())
        variant_row = FlowToolbar()
        center.addLayout(variant_row)
        self.variants = QtWidgets.QCheckBox(text('显示更多胶片变体', 'More film variants'))
        variant_row.addWidget(self.variants)
        self.series = QtWidgets.QComboBox()
        self.series.setAccessibleName(text('变体系列', 'Variant family'))
        variant_row.addWidget(self.series)
        variant_row.addStretch()
        self.choices=_MaterialGrid();self.choices.setWordWrap(True);center.addWidget(self.choices,1)
        # A stable scrollbar gutter lets IconMode use the full measured viewport for each row.
        self.choices.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        from film_foundry.ui.preset_collection import CollectionControls
        self.collection=CollectionControls(lambda:self.choices.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.choices.currentItem() is not None and not self.choices.currentItem().isHidden() else None)
        self.collection.star.hide()
        self.choices.setItemDelegate(_FavoriteDelegate(self.choices,self.collection))
        self.choices.favoriteClicked.connect(lambda item:self.collection.toggle_record(item.data(QtCore.Qt.ItemDataRole.UserRole)))
        self.collection.changed.connect(self.choices.viewport().update)
        center.insertWidget(1,self.collection);self.collection.changed.connect(self.filter)
        self.empty=QtWidgets.QLabel(text('没有匹配的材料','No matching material'));center.addWidget(self.empty)
        self.load=QtWidgets.QPushButton(text('载入材料文件…','Load material file…'));center.addWidget(self.load);self.load.clicked.connect(self.load_file)
        self.load.setToolTip(text('读取此材料族已保存的 material_definition_v1 JSON；不会改动原文件。','Read a saved material_definition_v1 JSON for this family. The file is unchanged.'))
        # Keep the film / peel options and the description reachable at minimum size.
        detail_scroll = QtWidgets.QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        detail_scroll.setMinimumWidth(270)
        split.addWidget(detail_scroll, 3)
        details = QtWidgets.QWidget()
        details.setAccessibleName(text('所选材料', 'Selected material'))
        info = QtWidgets.QVBoxLayout(details)
        info.setContentsMargins(4, 0, 4, 0)
        info.setSpacing(4)
        detail_scroll.setWidget(details)
        self.name = StatusLabel()
        info.addWidget(self.name)
        from film_foundry.ui.selection_preview import SelectionPreview
        self.preview=SelectionPreview(self,self.choices,lambda item:item.data(QtCore.Qt.ItemDataRole.UserRole),source=paths[0] if paths else None,
                                      invert_photo=invert_photo,allow_photo_inversion=allow_photo_inversion)
        from film_foundry.app.desktop_settings import load_settings
        preferred = load_settings().get('material_preview_source', 'color24')
        source_index = self.preview.target.findData(True if preferred == 'photo' else preferred)
        if source_index >= 0:
            self.preview.target.setCurrentIndex(source_index)
        info.addWidget(self.preview,3)
        self.description=QtWidgets.QTextBrowser();self.description.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.description.setMinimumHeight(40)
        self.description.setOpenLinks(False);info.addWidget(self.description,2)
        footer = QtWidgets.QHBoxLayout()
        root.addLayout(footer)
        buttons = QtWidgets.QDialogButtonBox()
        self.pin = QtWidgets.QPushButton(text('重新固定 A', 'Replace A'))
        self.pin.setAutoDefault(False)
        self.pin.setMinimumWidth(self.pin.sizeHint().width())
        self.pin.setText(text('固定为 A', 'Pin as A'))
        self.compare = QtWidgets.QPushButton(text('对比 A/B…', 'Compare A/B…'))
        for action in (self.pin, self.compare):
            action.setAutoDefault(False)
            footer.addWidget(action)
        footer.addStretch()
        footer.addWidget(buttons)
        self.pin.clicked.connect(self.pin_material)
        self.compare.clicked.connect(self.open_comparison)
        self.compare.setToolTip(text('固定 A 后，选另一款材料作为 B。', 'Pin A, then select another material for B.'))
        self.apply=buttons.addButton(text('使用此材料' if fixed_family else '以此材料创建工作', 'Use material' if fixed_family else 'Create work with this material'),QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply.setObjectName('primaryAction');buttons.addButton(text('取消','Cancel'),QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.confirm);buttons.rejected.connect(self.reject)
        self.families.currentRowChanged.connect(self.family_changed)
        self.choices.currentItemChanged.connect(self.describe);self.search.textChanged.connect(self.filter)
        self.series.currentIndexChanged.connect(self.filter)
        self.variants.toggled.connect(self.filter)
        self.families.setCurrentRow(next(i for i,f in enumerate(FAMILIES) if f[0]==family))

    def family_changed(self,*_):
        self._family=self.families.currentItem().data(QtCore.Qt.ItemDataRole.UserRole)
        with QtCore.QSignalBlocker(self.search):
            self.search.clear()
        with QtCore.QSignalBlocker(self.series):
            self.series.clear()
            self.series.addItem(text('全部变体系列', 'All variant families'), '')
            self.family_records = material_choices(self._family, include_variants=True)
            if self._family == 'paper' and not self.fixed_family:
                # The reflective stock uses the ordered-coating workbench.
                # The dedicated paper editor can only adopt its own material schema.
                from film_foundry.app.workflow import film_preset_record
                paper = film_preset_record('ilfochrome_classic')
                if paper:
                    self.family_records.append(dict(paper, family='film', origin='builtin'))
            if self._family == 'film':
                from film_foundry.app.workflow import film_preset_names
                self.daily_keys = set(film_preset_names(include_variants=False))
            for tag in sorted({variant_tag(r) for r in self.family_records} - {''}):
                self.series.addItem(tag, tag)
            self.series.setVisible(self.series.count() > 1)
        for combo in self.filters.values():
            blocker=QtCore.QSignalBlocker(combo);combo.setCurrentIndex(0);del blocker
            combo.setVisible(self._family=='film')
        self.variants.setVisible(self._family=='film');self.badge.setVisible(self._family!='film');self.load.setVisible(self._family!='film');self.messages.setCurrentWidget(self.source);self.reload()

    def reload(self,*_):
        blocker=QtCore.QSignalBlocker(self.choices);self.choices.clear()
        self.records = list(self.family_records)
        self.extra_film_keys = ({r['key'] for r in self.records} - self.daily_keys
                                if self._family == 'film' else set())
        self.records.extend(self.custom.get(self._family, ()))
        existing={r['key'] for r in self.records}
        self.records.extend(r for r in self.collection.store.material_files(self._family) if r['key'] not in existing)
        for record in self.records:
            label=choice_name(record)
            if self._family=='film':
                label += '\n' + film_group_label(record)
            tag = variant_tag(record)
            if tag:
                label += '\n' + tag
            item=QtWidgets.QListWidgetItem(label);item.setData(QtCore.Qt.ItemDataRole.UserRole,record)
            item.setToolTip(label);self.choices.addItem(item)
            if record['key']==self.remembered.get(self._family):self.choices.setCurrentItem(item)
        del blocker
        self.preview.reset()
        self.filter()

    def filter(self,*_):
        words=self.search.text().casefold().split();visible=[]
        show_variants = words or self.variants.isChecked() or self.series.currentData() or self.collection.scope.currentData()
        for i in range(self.choices.count()):
            item=self.choices.item(i);record=item.data(QtCore.Qt.ItemDataRole.UserRole)
            match=self.collection.matches(record) and all(w in (item.text()+' '+record['key']).casefold() for w in words)
            if not show_variants and record['key'] in self.extra_film_keys:
                match = match and record['key'] == self.remembered.get('film')
            if self.series.currentData():
                match = match and self.series.currentData() == variant_tag(record)
            if self._family=='film':match=match and all(not c.currentData() or record.get(k)==c.currentData() for k,c in self.filters.items())
            item.setHidden(not match)
            if match:visible.append(item)
        if self.choices.currentItem() not in visible:
            with QtCore.QSignalBlocker(self.choices):
                self.choices.setCurrentItem(visible[0] if visible else None)
        self.preview.prepare_rows()
        self.choices.doItemsLayout()
        self.empty.setVisible(not visible);self.describe()
        self.preview.selection_changed()

    def describe(self,*_):
        self.collection.sync()
        item=self.choices.currentItem();valid=item is not None and not item.isHidden()
        self.apply.setEnabled(valid)
        self.pin.setEnabled(valid)
        self.compare.setEnabled(valid and self.pinned is not None)
        if not valid:
            self.name.clear();self.description.clear()
            return
        record=item.data(QtCore.Qt.ItemDataRole.UserRole);self.remembered[self._family]=record['key']
        self.name.setText(choice_name(record))
        role = QtCore.Qt.ItemDataRole.UserRole + 1
        html = item.data(role)
        if html is None:
            try:
                html = structure_html(record)
            except (OSError, ValueError, KeyError, TypeError):
                html = text('材料结构暂不可用', 'Material structure unavailable')
            item.setData(role, html)
        self.description.setHtml(html)

    def pin_material(self):
        self.pinned = dict(self.choices.currentItem().data(QtCore.Qt.ItemDataRole.UserRole))
        role = self.preview.peel_view.currentData()
        if role:
            self.pinned['peel_preview_role'] = role
        name = choice_name(self.pinned)
        self.pin.setText(text('重新固定 A', 'Replace A'))
        self.pin.setToolTip('A · ' + name)
        self.compare.setToolTip(text('与固定材料对比 · ', 'Compare with pinned material · ') + name)
        self.compare.setEnabled(True)

    def open_comparison(self):
        from film_foundry.ui.material_comparison import MaterialComparison
        items = [self.choices.item(i) for i in range(self.choices.count()) if not self.choices.item(i).isHidden()]
        records = [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in items]
        index = items.index(self.choices.currentItem())
        if len(items) > 1 and records[index]['key'] == self.pinned['key'] and records[index]['family'] == self.pinned['family']:
            index = (index + 1) % len(items)
        dialog = MaterialComparison(self, self.pinned, records, index, self.paths,
                                    use_photo=self.preview.target.currentData() is True, target=self.preview.target.currentData(),
                                    inverted=self.preview.invert_photo.isChecked(),
                                    body=self.preview.peel_view.currentData(), neutral=self.preview.observation.currentData())
        def adopt():
            self.preview.observation.setCurrentIndex(dialog.observation.currentIndex())
            self.choices.setCurrentItem(items[dialog.candidate.currentIndex()])
            role_index = self.preview.peel_view.findData(dialog.body.currentData())
            if role_index >= 0:
                self.preview.peel_view.setCurrentIndex(role_index)
        dialog.accepted.connect(adopt)
        self.preview.set_suspended(True)
        dialog.finished.connect(lambda: self.preview.set_suspended(False))
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def load_file(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,text('载入材料定义','Load material definition'),'','JSON (*.json)')
        if not path:return
        try:
            from film_foundry.app.preset_validation import material_file
            from film_foundry.app.preset_repair import PresetRepairs
            from film_foundry.ui.preset_repair import confirm_repairs
            repairs = PresetRepairs()
            data = material_file(path, self._family, repairs=repairs)
            if not confirm_repairs(self, repairs):
                return
            # Keep the accepted definition with the user's material library.
            from film_foundry.core.atomic_io import atomic_write_json
            from uuid import uuid4
            library = profile_root() / 'material_definitions'
            if repairs.changes or not Path(path).resolve().is_relative_to(library.resolve()):
                path = str(library / uuid4().hex / Path(path).name)
                atomic_write_json(path, data)
            record=validate_selection(dict(data,key=str(Path(path).resolve())))
            record['custom_name']=Path(path).name
            self.custom.setdefault(self._family,[])
            self.custom[self._family]=[r for r in self.custom[self._family] if r['key']!=record['key']]+[record]
            self.remembered[self._family]=record['key']
            with QtCore.QSignalBlocker(self.series), QtCore.QSignalBlocker(self.search):
                self.series.setCurrentIndex(0)
                self.search.clear()
            self.reload();self.messages.setCurrentWidget(self.source)
        except (OSError,ValueError,TypeError,KeyError) as exc:self.error.setText(str(exc));self.messages.setCurrentWidget(self.error)

    def confirm(self):
        item=self.choices.currentItem()
        if item is None or item.isHidden():return
        try:self.selection=validate_selection(dict(item.data(QtCore.Qt.ItemDataRole.UserRole),invert_photo=self.preview.invert_photo.isChecked()))
        except (OSError,ValueError,TypeError,KeyError) as exc:self.error.setText(str(exc));self.messages.setCurrentWidget(self.error);return
        self.collection.used(self.selection)
        self.accept()
