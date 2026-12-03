"""Explicit material selection before opening a fresh work document."""
from pathlib import Path
from html import escape
from film_foundry.app.preset_catalog import film_catalog_sort_key
from film_foundry.ui.workflow_text import film_group_label
from film_foundry.app.material_selection import VARIANT_NAMES, material_choices, validate_selection
from film_foundry.ui.qt import QtCore, QtWidgets, _FormLabel
from film_foundry.ui.curve_editor import text


FAMILIES = (('film', '胶片', 'Film'), ('peel', '撕拉片', 'Peel-apart'),
            ('integral', '拍立得', 'Integral instant'), ('plate', '银版', 'Daguerreotype'),
            ('paper', '相纸', 'Photographic paper'), ('wet', '湿版', 'Wet collodion'),
            ('cyanotype', '蓝晒', 'Cyanotype'), ('platinum', '铂钯', 'Platinum / palladium'))
# These describe existing processes; they do not drive operation order or defaults.
PROFILES = {
    'film': (('曝光 → 冲洗 → 扫描', 'Expose → develop → scan'),
             ('胶片介质、扫描成片；可保留潜影继续冲洗。', 'Film medium and scans; exposures can be retained for further development.'),
             ('透射观察；扫描单独调色。', 'Transmission viewing; independent scan adjustments.')),
    'peel': (('曝光 → 铺药 → 转移 → 撕开', 'Expose → spread → transfer → peel'),
             ('接收片与供体分别保留；彩色供体是残片，黑白正负双片可继续清理负片。',
              'Receiver and donor are retained separately. Colour leaves donor residue; the B&W pair supports negative clearing.'),
             ('接收片反射观看，已清理银负片透射观看。', 'Reflective receiver viewing; transmission for the cleared silver negative.')),
    'integral': (('曝光 → 出片 → 铺药 → 显影与稳定', 'Expose → eject → spread → develop / stabilize'),
                 ('一张完整即显照片。', 'One sealed instant photograph.'), ('纸面反射，可选择药囊白边。', 'Reflective print, with optional pod border.')),
    'plate': (('抛光 → 感光化 → 曝光 → 显影 → 定影', 'Polish → sensitize → expose → develop → fix'),
              ('一块银版，可继续镀金与表面处理。', 'One silver plate, with optional gilding and surface treatment.'),
              ('镜面反射；照明与观看角度影响正负观感。', 'Specular reflection; lighting and viewing angle affect image appearance.')),
    'paper': (('曝光 → 显影 → 定影或漂定 → 水洗与干燥', 'Expose → develop → fix / blix → wash / dry'),
              ('一张相纸；普通相纸通常承接底片投影。', 'One photographic print; ordinary paper typically receives a negative projection.'),
              ('纸面反射；湿干与纸基影响质感。', 'Paper reflection; moisture and paper base affect appearance.')),
    'wet': (('倒膜 → 银浴 → 湿态曝光 → 显影 → 定影', 'Coat → sensitize → expose wet → develop → fix'),
            ('玻璃负片或深色衬底上的银像正片。', 'A glass negative or a silver image on a dark backing.'),
            ('玻璃负片透射；黑底玻璃与金属正像反射。', 'Transmission for glass negatives; reflection for ambrotypes and tintypes.')),
    'cyanotype': (('接触曝光 → 水洗 → 氧化 → 干燥', 'Contact expose → wash → oxidize → dry'),
                  ('一张蓝色铁盐影像；通常用负片接触印相。', 'One blue iron-process print, typically contact-printed from a negative.'),
                  ('纸面反射，保留刷涂与纸纤维。', 'Paper reflection with coating and fibre structure.')),
    'platinum': (('接触曝光 → 显影 → 清除残铁 → 水洗与干燥', 'Contact expose → develop → clear iron → wash / dry'),
                 ('一张铂钯金属影像；通常用负片接触印相。', 'One platinum / palladium print, typically contact-printed from a negative.'),
                 ('纸面反射；金属比例与纸张影响影调。', 'Paper reflection; metal ratio and paper affect tone.')),
}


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
    def __init__(self, parent=None, *, paths=(), family='film', current_key=None, current_material=None, fixed_family=False, invert_photo=False, allow_photo_inversion=True):
        super().__init__(parent)
        self.setWindowTitle(text('选择材料', 'Choose material'));self.resize(960,620)
        self.setMinimumSize(760,480)
        self.setSizeGripEnabled(True)
        self.selection=None;self.records=[];self.remembered={family:current_key};self._family=None;self.custom={}
        self.paths = tuple(paths)
        self.pinned = None
        if current_material is not None and not any(r['material']==current_material for r in material_choices(family)):
            self.custom[family]=[{'family':family,'key':'current','material':current_material,'custom_name':text('当前自定义材料','Current custom material')}]
            self.remembered[family]='current'
        root=QtWidgets.QVBoxLayout(self)
        self.source=QtWidgets.QLabel(text('来源 · {count} 张图像', 'Source · {count} images').format(count=len(paths)) if len(paths)>1
                                   else text('来源 · ', 'Source · ')+Path(paths[0]).name if paths else text('材料定义', 'Material definition'))
        self.source.setTextFormat(QtCore.Qt.TextFormat.PlainText);self.source.setToolTip('\n'.join(map(str,paths)))
        self.source.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Preferred)
        root.addWidget(self.source)
        split=QtWidgets.QHBoxLayout();root.addLayout(split,1)
        self.families=QtWidgets.QListWidget();self.families.setFixedWidth(146);split.addWidget(self.families)
        self.families.setWordWrap(True);self.families.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for key,zh,en in FAMILIES:
            item=QtWidgets.QListWidgetItem(text(zh,en));item.setData(QtCore.Qt.ItemDataRole.UserRole,key)
            item.setToolTip(text(zh,en))
            item.setSizeHint(QtCore.QSize(130,43));self.families.addItem(item)
        self.families.setVisible(not fixed_family)
        center=QtWidgets.QVBoxLayout();split.addLayout(center,4)
        self.search=QtWidgets.QLineEdit();self.search.setPlaceholderText(text('搜索此类材料', 'Search this family'));self.search.setClearButtonEnabled(True);center.addWidget(self.search)
        filters=QtWidgets.QHBoxLayout();center.addLayout(filters);self.filters={}
        names={'polarity':('正负不限','Any polarity'), 'group':('类别不限','Any category'), 'origin':('来源不限','Any origin')}
        values={'group':(('color','彩色','Colour'),('monochrome','黑白','B&W'),('special','特殊','Special')),
                'polarity':(('negative','负片','Negative'),('positive','反转片','Reversal')),
                'origin':(('builtin','内置','Built-in'),('custom','自设','Custom'))}
        for key in names:
            combo=QtWidgets.QComboBox();combo.addItem(text(*names[key]),'')
            for value,zh,en in values[key]:combo.addItem(text(zh,en),value)
            self.filters[key]=combo;filters.addWidget(combo);combo.currentIndexChanged.connect(self.filter)
        self.variants=QtWidgets.QCheckBox(text('显示更多胶片变体','More film variants'));center.addWidget(self.variants)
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
        details=QtWidgets.QGroupBox(text('所选材料','Selected material'));details.setMinimumWidth(270);split.addWidget(details,3)
        info=QtWidgets.QVBoxLayout(details)
        self.name=_FormLabel();self.name.setWordWrap(True);self.name.setTextFormat(QtCore.Qt.TextFormat.PlainText);info.addWidget(self.name)
        self.badge=QtWidgets.QLabel(text('实验中','Experimental'));info.addWidget(self.badge)
        from film_foundry.ui.selection_preview import SelectionPreview
        self.preview=SelectionPreview(self,self.choices,lambda item:item.data(QtCore.Qt.ItemDataRole.UserRole),source=paths[0] if paths else None,
                                      invert_photo=invert_photo,allow_photo_inversion=allow_photo_inversion)
        if paths:
            from film_foundry.app.desktop_settings import load_settings
            if load_settings().get('material_preview_source', 'color24') == 'photo':
                self.preview.target.setCurrentIndex(self.preview.target.findData(True))
        info.addWidget(self.preview,3)
        self.description=QtWidgets.QTextBrowser();self.description.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.description.setMinimumHeight(40)
        self.description.setOpenLinks(False);info.addWidget(self.description,2)
        self.error=QtWidgets.QLabel();self.error.setWordWrap(True);root.addWidget(self.error);self.error.hide()
        buttons=QtWidgets.QDialogButtonBox();root.addWidget(buttons)
        self.pin = buttons.addButton(text('固定为 A', 'Pin as A'), QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.compare = buttons.addButton(text('对比 A/B…', 'Compare A/B…'), QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.pin.clicked.connect(self.pin_material)
        self.compare.clicked.connect(self.open_comparison)
        self.compare.setToolTip(text('固定 A 后，选另一款材料作为 B。', 'Pin A, then select another material for B.'))
        self.apply=buttons.addButton(text('使用此材料' if fixed_family else '以此材料创建工作', 'Use material' if fixed_family else 'Create work with this material'),QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply.setObjectName('primaryAction');buttons.addButton(text('取消','Cancel'),QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.confirm);buttons.rejected.connect(self.reject)
        self.families.currentRowChanged.connect(self.family_changed)
        self.choices.currentItemChanged.connect(self.describe);self.search.textChanged.connect(self.filter)
        self.variants.toggled.connect(self.reload)
        self.families.setCurrentRow(next(i for i,f in enumerate(FAMILIES) if f[0]==family))

    def family_changed(self,*_):
        self._family=self.families.currentItem().data(QtCore.Qt.ItemDataRole.UserRole)
        self.search.clear()
        for combo in self.filters.values():
            blocker=QtCore.QSignalBlocker(combo);combo.setCurrentIndex(0);del blocker
            combo.setVisible(self._family=='film')
        self.variants.setVisible(self._family=='film');self.badge.setVisible(self._family!='film');self.load.setVisible(self._family!='film');self.error.hide();self.reload()

    def reload(self,*_):
        blocker=QtCore.QSignalBlocker(self.choices);self.choices.clear()
        self.records=material_choices(self._family,include_variants=self.variants.isChecked())+self.custom.get(self._family,[])
        existing={r['key'] for r in self.records}
        self.records.extend(r for r in self.collection.store.material_files(self._family) if r['key'] not in existing)
        if self._family=='film' and self.remembered.get('film') and not any(r['key']==self.remembered['film'] for r in self.records):
            current=next((r for r in material_choices('film',include_variants=True) if r['key']==self.remembered['film']),None)
            if current:
                self.records.append(current)
                self.records.sort(key=film_catalog_sort_key)
        for record in self.records:
            label=choice_name(record)
            if self._family=='film':
                label += '\n' + film_group_label(record)
            item=QtWidgets.QListWidgetItem(label);item.setData(QtCore.Qt.ItemDataRole.UserRole,record)
            item.setToolTip(label);self.choices.addItem(item)
            if record['key']==self.remembered.get(self._family):self.choices.setCurrentItem(item)
        del blocker
        self.preview.reset()
        self.filter()

    def filter(self,*_):
        words=self.search.text().casefold().split();visible=[]
        for i in range(self.choices.count()):
            item=self.choices.item(i);record=item.data(QtCore.Qt.ItemDataRole.UserRole)
            match=self.collection.matches(record) and all(w in (item.text()+' '+record['key']).casefold() for w in words)
            if self._family=='film':match=match and all(not c.currentData() or record.get(k)==c.currentData() for k,c in self.filters.items())
            item.setHidden(not match)
            if match:visible.append(item)
        if self.choices.currentItem() not in visible:self.choices.setCurrentItem(visible[0] if visible else None)
        self.preview.prepare_rows()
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
        record=item.data(QtCore.Qt.ItemDataRole.UserRole);family=record['family'];self.remembered[family]=record['key']
        self.name.setText(choice_name(record))
        details={key:text(*pair) for key,pair in zip(('flow','output','view'),PROFILES[family])}
        material=record.get('material',{})
        if family=='film':
            details['output']=text('标准冲洗形成正片，再独立扫描成片。','Standard development forms a positive transparency, followed by an independent scan.') if record['polarity']=='positive' else text('标准冲洗形成负片，扫描反相得到正像。','Standard development forms a negative; scan inversion yields a positive image.')
        elif family=='peel':
            silver=material.get('transfer')=='silver_compound' and material.get('donor_mode')=='silver_negative'
            details['output']=text('揭片得正片，负片可选回收。','Peel for a positive. Negative recovery is optional.') if silver else text('接收正片与供体残片。','Receiver print and donor residue.')
            if not silver:details['view']=text('接收片反射观看，供体残片可独立查看。','Reflective receiver viewing; donor residue can be inspected separately.')
        elif family=='paper':
            if material.get('kind')=='direct_positive':details['output']=text('一张直接正像相纸，可直接从照片曝光。','One direct-positive print, suitable for exposure from a photograph.')
            details['flow']=text('曝光 → 显影 → 漂白定影 → 水洗与干燥','Expose → develop → blix → wash / dry') if material.get('kind')=='color' else text('曝光 → 显影 → 定影 → 水洗与干燥','Expose → develop → fix → wash / dry')
        elif family=='wet':
            negative=material.get('support')=='glass_negative'
            details['output']=text('一块玻璃负片，可继续透射观察或接触印相。','One glass negative, available for transmission viewing or contact printing.') if negative else text('一块深色衬底上的银像正片。','One silver-image positive on a dark backing.')
            details['view']=text('玻璃负片透射观看。','Transmission viewing through the glass negative.') if negative else text('银像与深色衬底共同形成反射正像。','Reflection from the silver image against the dark backing.')
        if family in ('cyanotype','platinum') or (family=='paper' and record['material']['kind']!='direct_positive'):
            hint=('直接输入照片时，亮部通常印得较暗。可开启曝光反相，或使用底片接触印相。',
                  'Direct exposure usually prints bright source pixels darker. Enable inverted exposure or contact-print from a negative.')
        else:hint=('照片作为曝光来源；进入后可调整材料与对应工艺。','The photograph supplies exposure. Material and process remain adjustable before formation.')
        details['input']=text(*hint)
        captions=(('flow','处理流程','Process'),('output','得到什么','Products'),('view','观看方式','Viewing'),('input','曝光来源','Exposure input'))
        self.description.setHtml(''.join('<p style="margin-top:16px;margin-bottom:5px"><b>'+escape(text(zh,en))+'</b></p><p style="margin:0">'+escape(details[key])+'</p>' for key,zh,en in captions))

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
                                    use_photo=self.preview.target.currentData() is True,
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
            from film_foundry.core.atomic_io import strict_json_load
            data=strict_json_load(path)
            if data.get('model')!='material_definition_v1' or data.get('family')!=self._family:
                raise ValueError(text('请选择当前材料族的材料定义文件','Choose a material definition for the selected family'))
            record=validate_selection(dict(data,key=str(Path(path).resolve())))
            record['custom_name']=Path(path).name
            self.custom.setdefault(self._family,[])
            self.custom[self._family]=[r for r in self.custom[self._family] if r['key']!=record['key']]+[record]
            self.remembered[self._family]=record['key'];self.search.clear();self.reload();self.error.hide()
        except (OSError,ValueError,TypeError,KeyError) as exc:self.error.setText(str(exc));self.error.show()

    def confirm(self):
        item=self.choices.currentItem()
        if item is None or item.isHidden():return
        try:self.selection=validate_selection(dict(item.data(QtCore.Qt.ItemDataRole.UserRole),invert_photo=self.preview.invert_photo.isChecked()))
        except (OSError,ValueError,TypeError,KeyError) as exc:self.error.setText(str(exc));self.error.show();return
        self.collection.used(self.selection)
        self.accept()
