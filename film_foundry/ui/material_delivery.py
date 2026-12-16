"""Shared material definition, diagnostic and print actions for family pages."""
from dataclasses import asdict
from pathlib import Path
from film_foundry.ui.qt import QtCore, QtWidgets, literal_caption
from film_foundry.ui.curve_editor import text


class MaterialDeliveryMixin:
    def install_material_selection(self, layout):
        self.select_material_button=QtWidgets.QPushButton(text('选择材料…','Choose material…'))
        layout.addWidget(self.select_material_button)
        self.select_material_button.clicked.connect(self._open_material_header)
        self._material_frozen = False
        self._inspect_frozen_material = False

    def _open_material_header(self):
        if not self._material_frozen:
            self.choose_material()
            return
        tabs = self.config_tabs
        index = tabs.indexOf(self.material_group)
        self._inspect_frozen_material = not (tabs.isTabVisible(index) and tabs.currentIndex() == index)
        if self._inspect_frozen_material:
            tabs.setTabVisible(index, True)
            tabs.setCurrentIndex(index)
        elif tabs.indexOf(self.process_group) >= 0:
            tabs.setCurrentWidget(self.process_group)
        self._sync_material_selection()

    def _sync_material_selection(self, *_):
        if not hasattr(self,'select_material_button'):return
        from film_foundry.app.material_selection import material_choices,VARIANTS
        from film_foundry.ui.material_chooser import choice_name
        session=self.session
        editable=not self.busy and ((session.state is None and session.group is None) or getattr(self,'_planning_batch',False))
        if self.kind in ('peel','integral'):
            from film_foundry.core.transfer_inventory import DYE_CHANNEL_LIMITS
            dye = self.material_controls['transfer'].currentData() == 'dye'
            self.dye_compare.setEnabled(editable and dye)
            for key in DYE_CHANNEL_LIMITS:
                self.material_controls[key].setEnabled(editable and dye)
        values=asdict(session.material_type(**self.material_values()))
        if not getattr(self,'_planning_batch',False):
            if session.state is not None:values=asdict(session.state.material)
            elif session.group is not None:
                import json
                values=json.loads(session.group.provenance_json).get('material',{})
        record=next((r for r in material_choices(self.kind) if r['material']==values),None)
        if not values:name=text('定义未记录','Definition not recorded')
        elif record is None:
            key=next((key for key,fields in VARIANTS[self.kind] if fields and all(values.get(k)==v for k,v in fields.items())), 'custom')
            name=choice_name({'family':self.kind,'key':key})
            if key!='custom':name+=text(' · 自定义',' · Custom')
        else:name=choice_name(record)
        frozen = session.state is not None and not getattr(self, '_planning_batch', False)
        if not self.busy:
            entering = frozen and not self._material_frozen
            if entering or not frozen:
                self._inspect_frozen_material = False
            index = self.config_tabs.indexOf(self.material_group)
            if frozen:
                if entering and self.config_tabs.currentWidget() is self.material_group and self.config_tabs.indexOf(self.process_group) >= 0:
                    self.config_tabs.setCurrentWidget(self.process_group)
                self.config_tabs.setTabVisible(index, self._workspace_layout == 'compact' or self._inspect_frozen_material)
            elif self._material_frozen and session.group is None:
                self.config_tabs.setTabVisible(index, True)
                self.config_tabs.setCurrentWidget(self.material_group)
            self._material_frozen = frozen
        if frozen:
            self.select_material_button.setText(name + text(' · 已冻结', ' · Frozen'))
            self.select_material_button.setEnabled(not self.busy)
            self.select_material_button.setToolTip(text('查看已冻结的材料参数', 'Inspect frozen material parameters'))
            return
        self.select_material_button.setText(text('材料 · ','Material · ')+name)
        self.select_material_button.setEnabled(editable)
        self.select_material_button.setToolTip(text('选择此材料族的类型；开始形成后材料冻结。数值可在材料页展开调整。',
            'Choose a type within this family. Material freezes once formation starts. Edit numerical properties in the Material panel.') if editable else text('材料已冻结。另建工作可更换材料；观看与导出不会改变它。','Material is frozen. Create new work to choose another material. Viewing and exporting leave it unchanged.'))
        if self.busy:self.select_material_button.setToolTip(text('当前操作完成后再选择材料。','Wait for the current operation before choosing a material.'))

    def choose_material(self):
        if self.busy or (not getattr(self,'_planning_batch',False) and (self.session.state is not None or self.session.group is not None)):return
        from film_foundry.ui.material_chooser import MaterialChooser
        from film_foundry.app.material_selection import material_choices
        values=asdict(self.session.material_type(**self.material_values()))
        key=next((r['key'] for r in material_choices(self.kind) if r['material']==values),None)
        path=self.session.photo_source_path()
        paths=[path] if path else []
        if getattr(self,'_planning_batch',False):
            paths=self.paths
        optical = self.session.optical_source is not None or self.session.optical_reference is not None
        dialog=MaterialChooser(self,paths=paths,family=self.kind,current_key=key,current_material=values,fixed_family=True,
                               invert_photo=getattr(self, 'batch_invert_photo', self.session.invert_photo),
                               allow_photo_inversion=not optical or getattr(self, '_planning_batch', False))
        self._material_chooser=dialog
        def apply():
            try:self.apply_material_definition(dialog.selection['material'], invert_photo=dialog.selection.get('invert_photo', False))
            except (ValueError,TypeError,KeyError) as exc:self.status.setText(str(exc))
        dialog.accepted.connect(apply);dialog.finished.connect(dialog.deleteLater);dialog.open()

    def compare_dye_channels(self):
        from film_foundry.ui.material_comparison import DyeChannelComparison
        source = self.session.photo_source_path()
        paths = [source] if source else []
        inverted = self.session.invert_photo
        if getattr(self, '_planning_batch', False):
            paths = self.paths
            inverted = getattr(self, 'batch_invert_photo', inverted)
        dialog = DyeChannelComparison(self, self.kind, self.material_values(), paths, inverted)
        def apply():
            if self.dye_compare.isEnabled():
                for key, spin in dialog.channels.items():
                    self.material_controls[key].setValue(spin.value())
        dialog.accepted.connect(apply)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def apply_material_definition(self, values, *, invert_photo=None):
        if self.busy or (not getattr(self,'_planning_batch',False) and (self.session.state is not None or self.session.group is not None)):
            raise ValueError(text('当前材料已经开始形成，不能替换定义','Material formation has started; the definition is frozen'))
        definition=self.session.material_type(**values)
        # Validate before touching any controls, including categorical values.
        for key,control in self.material_controls.items():
            if key == "artwork":continue  # Validated by the material constructor.
            value=getattr(definition,key)
            if isinstance(control,QtWidgets.QComboBox):
                if control.findData(value)<0:raise ValueError('Unsupported material value: '+key)
            elif not control.minimum()<=value<=control.maximum():raise ValueError('Value outside editor range: '+key)
        blockers=[QtCore.QSignalBlocker(c) for c in self.material_controls.values()]
        for key,control in self.material_controls.items():
            value=getattr(definition,key)
            if isinstance(control,QtWidgets.QComboBox):control.setCurrentIndex(control.findData(value))
            else:
                control.setValue(value)
                if hasattr(control,'set_reset_value'):control.set_reset_value(value)
        del blockers
        if self.session.storage_book:
            for part in ('stock', 'pod'):
                self.session.storage_book['selected'].pop(f'{self.kind} / {part}', None)
        if invert_photo is not None:
            if getattr(self, '_planning_batch', False):
                self.batch_invert_photo = invert_photo
            if self.session.state is None and self.session.group is None and self.session.optical_source is None and self.session.optical_reference is None:
                self.session.set_photo_inversion(invert_photo)
        self._sync()

    def add_delivery_actions(self, menu):
        self.print_requested.connect(self._standalone_print_source)
        menu.addSeparator()
        self.load_definition_action = menu.addAction(text('载入材料定义…', 'Load material definition…'), self.load_definition)
        menu.addAction(text('保存材料定义…', 'Save material definition…'), self.save_definition)
        menu.addSeparator()
        menu.addAction(text('标靶预览', 'Diagnostic preview'), self.open_target_preview)
        menu.addAction(literal_caption(text('扫描与成片…','Scan & output…')),self.open_scan_controls)
        self.print_action = menu.addAction(literal_caption(text('送往印刷与制版', 'Send to print & plate studio')), self.send_to_print)
        self.print_action.setToolTip(text('将当前片体按当前观看条件输出到独立制版页；使用实际工作尺寸，原介质不变。', 'Send the selected body at working resolution and current viewing conditions. The medium remains unchanged.'))

    def _standalone_print_source(self,payload):
        if getattr(self,'_workspace_host',None) is not None:return
        from film_foundry.ui.printmaking_workspace import PrintmakingWorkspace
        page=PrintmakingWorkspace()
        page.set_source(**payload)
        page.setWindowTitle(text('印刷与制版','Print & plate studio'));page.resize(1080,760)
        if not hasattr(self,'_print_views'):self._print_views=[]
        self._print_views.append(page)
        page.closed.connect(lambda:self._print_views.remove(page) if page in self._print_views else None)
        page.show()

    def material_values(self, *, baseline=False):
        values = {k: c.currentData() if isinstance(c, QtWidgets.QComboBox) else c.value()
                  for k, c in self.material_controls.items()}
        return values if baseline else self.session.material_for_lot(values)

    def save_definition(self):
        from film_foundry.core.atomic_io import atomic_write_json
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, text('保存材料定义', 'Save material definition'), self.kind + '.material.json', 'JSON (*.json)')
        if not path:return
        try:
            self.session._protect_bundle_member(path)
            if self.session.source_path and Path(path).resolve() == Path(self.session.source_path).resolve():raise ValueError('Output must not replace its source')
            definition = self.session.material_type(**self.material_values())
            atomic_write_json(path, {'model': 'material_definition_v1', 'family': self.kind, 'material': asdict(definition)})
            self.status.setText(text('材料定义已保存', 'Material definition saved'))
        except Exception as exc:self.status.setText(str(exc))

    def load_definition(self):
        if self.busy or self.session.state is not None or self.session.group is not None:return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, text('载入材料定义', 'Load material definition'), '', 'JSON (*.json)')
        if not path:return
        try:
            from film_foundry.app.preset_validation import material_file
            from film_foundry.ui.preset_repair import reviewed
            data = reviewed(self, lambda plan: material_file(path, self.kind, repairs=plan))
            if data is None:
                return
            self.apply_material_definition(data['material'])
            self.status.setText(text('材料定义已载入', 'Material definition loaded'))
        except Exception as exc:self.status.setText(str(exc))

    def open_target_preview(self):
        from film_foundry.ui.material_preview import MaterialPreview
        from film_foundry.app.family_preview import FamilyPreviewSession
        from film_foundry.ui.inline_editor import present_inline_editor
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(text('材料标靶预览', 'Material diagnostic preview'))
        layout = QtWidgets.QVBoxLayout(dialog)
        preview = MaterialPreview(lambda: {'material': self.material_values(), 'view': asdict(self.conditions()),'scan_adjustments':self.session.scan_adjustments},
                                  renderer=FamilyPreviewSession(self.kind))
        preview.setMinimumSize(500, 430)
        preview.setToolTip(text('当前材料定义、固定种子、该材料族的参考流程。不会执行当前片体上的事故操作，也不改变当前工艺进度。480 像素仅用于快速比较。', 'Current material, fixed seed and family reference process. Does not execute the current body’s accidents or advance its processing. 480 pixels for comparison only.'))
        layout.addWidget(preview)
        self._target_preview = preview
        present_inline_editor(self.centralWidget(), dialog)

    def open_scan_controls(self):
        if self.busy:return
        from film_foundry.ui.material_scan_editor import MaterialScanEditor
        from film_foundry.ui.inline_editor import present_inline_editor
        dialog=MaterialScanEditor(self.session.scan_adjustments,self)
        def apply():
            self.session.scan_adjustments=dialog.result_settings
            self.request_preview()
        present_inline_editor(self.centralWidget(),dialog,apply)

    def send_to_print(self):
        if self.busy or self.session.group is None:return
        view, index = self.conditions(), max(0, self.body_choice.currentIndex())
        def prepare():
            body = self.session.group.bodies[index]
            image = self.session.preview(view, index)
            from film_foundry.app.print_sources import body_components
            components = body_components(body,view,image.shape)
            self.print_requested.emit({'image': image, 'components': components, 'provenance': {
                'name': self.session.source_name, 'path': self.session.source_path,
                'family': self.kind, 'group_id': self.session.group.group_id,
                'body_id': body.body_id, 'view': asdict(view),'scan_adjustments':dict(self.session.scan_adjustments)}})
        self._submit(prepare, text('准备制版来源…', 'Preparing print source…'), render=False)
