"""Compact bath sequence and selected-step inspector over the existing draft."""
from copy import deepcopy
from film_foundry.ui.qt import QtCore, QtWidgets, literal_caption
from film_foundry.ui.curve_editor import text
from film_foundry.ui.numeric_row import NumericRow, ParameterNumber, polish_form
from film_foundry.ui.typography import ui_font, ui_px
from film_foundry.contracts.process_steps import CONDITION_RANGES


class BathSequenceView(QtCore.QObject):
    def __init__(self, dialog, layout, fields):
        super().__init__(dialog)
        self.dialog, self.fields = dialog, fields
        self.loading = False
        self.row = -1
        self.custom_draft = None
        self.custom_row = 0
        self.operation_drafts = {}
        table = dialog.table
        table.setObjectName('bathSequence')
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        table.verticalHeader().setDefaultSectionSize(max(ui_px(40), table.fontMetrics().height() + ui_px(10)))
        for column in range(3, table.columnCount()):
            table.hideColumn(column)
        table.setHorizontalHeaderLabels([text('步骤', 'Step'), text('分钟', 'Minutes'), '°C'] +
                                        [text(zh,en) for _,zh,en in fields[2:]] +
                                        [text('显影液','Developer'),text('定影液','Fixer')])
        table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for col in (1, 2):
            table.horizontalHeader().setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, ui_px(76))
        index = layout.indexOf(table)
        layout.removeWidget(table)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        from film_foundry.ui.bath_blocks import BathBlocks
        self.views = QtWidgets.QStackedWidget()
        from film_foundry.ui.connected_steps import StepCanvas
        self.bath_layout = layout
        self.blocks = BathBlocks(dialog)
        self.views.addWidget(table)
        self.views.addWidget(self.blocks)
        self.canvas = StepCanvas(self.blocks, preview=dialog.open_node_preview,
                                 move_step=dialog.move, select_node=self.blocks.select_bath)
        self.views.addWidget(self.canvas)
        self.left = self.canvas.tool(text('参数靠左', 'Panel left'),
                                     text('切换左侧或下方参数面板', 'Switch between left and bottom settings'),
                                     self._dock)
        self.left.setCheckable(True)
        split.addWidget(self.views)
        split.setChildrenCollapsible(False)
        table.setMinimumWidth(308)
        inspector = QtWidgets.QScrollArea()
        inspector.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(content)
        self.grid.setVerticalSpacing(12)
        self.grid.setHorizontalSpacing(ui_px(24))
        form = QtWidgets.QFormLayout()
        self.conditions = QtWidgets.QFormLayout()
        self.extra = QtWidgets.QFormLayout()
        for i, section in enumerate((form, self.conditions, self.extra)):
            polish_form(section)
            self.grid.addLayout(section, i, 0)
        self.grid.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        self.title = QtWidgets.QLabel()
        self.title.setObjectName('editorHeading')
        self.title.setFont(ui_font("label"))
        form.addRow(self.title)
        actions=QtWidgets.QWidget(); action_layout=QtWidgets.QHBoxLayout(actions)
        action_layout.setContentsMargins(0,0,0,0)
        for button in (dialog.native_button, dialog.row_buttons[-1]):
            button.parentWidget().layout().removeWidget(button)
            action_layout.addWidget(button)
        action_layout.addStretch()
        form.addRow(actions)
        self.action = QtWidgets.QComboBox()
        from film_foundry.ui.roll_process_dialog import ACTIONS
        for key in dialog.actions:
            self.action.addItem(text(*ACTIONS[key]), key)
        form.addRow(text('处理类型','Process type'), self.action)
        self.action.currentIndexChanged.connect(self.action_changed)
        self.depth_label = QtWidgets.QLabel(text('乳剂渗入深度','Emulsion penetration'))
        self.depth = QtWidgets.QDoubleSpinBox()
        self.depth.setRange(0., 100.)
        self.depth.setSuffix(' %')
        form.addRow(self.depth_label, self.depth)
        self.depth.valueChanged.connect(self.depth_changed)
        self.numbers = {}
        advanced=QtWidgets.QWidget();advanced_form=QtWidgets.QFormLayout(advanced);polish_form(advanced_form)
        self.advanced_toggle=QtWidgets.QToolButton();self.advanced_toggle.setText(literal_caption(text('搅拌时长、疲劳与入浴条件','Agitation duration, exhaustion & transfer')))
        self.advanced_toggle.setCheckable(True);self.advanced_toggle.setArrowType(QtCore.Qt.ArrowType.RightArrow)
        self.advanced_toggle.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.toggled.connect(advanced.setVisible)
        self.advanced_toggle.toggled.connect(lambda checked:self.advanced_toggle.setArrowType(QtCore.Qt.ArrowType.DownArrow if checked else QtCore.Qt.ArrowType.RightArrow))
        for column, (key, zh, en) in enumerate(fields, 1):
            number = ParameterNumber()
            number.setRange(*CONDITION_RANGES[key]); number.setDecimals(6)
            number.setSingleStep(.1 if key in ('time_min','temperature_c') else .01)
            self.numbers[key] = number
            target=self.conditions if key in ('time_min','temperature_c','concentration','agitation') else advanced_form
            target.addRow(text(zh,en), NumericRow(number))
            number.valueChanged.connect(lambda value, col=column: self.number_changed(col,value))
        self.extra.addRow(self.advanced_toggle);self.extra.addRow(advanced);advanced.hide()
        self.chemistry = {}
        for key, col, zh, en in (('developer_type',len(fields)+1,'显影液','Developer'),
                                 ('fixer_type',len(fields)+2,'定影液','Fixer')):
            combo = QtWidgets.QComboBox(); combo.setEditable(True)
            source = dialog.chemistry[key]
            combo.addItems([source.itemText(i) for i in range(source.count())])
            advanced_form.addRow(text(zh,en), combo); self.chemistry[key] = combo
            combo.currentTextChanged.connect(lambda value,col=col:self.chemistry_changed(col,value))
        self.read_only = QtWidgets.QLabel(text('标准流程','Standard process'))
        self.read_only.setToolTip(text('保留标准顺序；通过“单浴条件”覆盖所选浴，或切换“自定义步骤”自由编排。',
            'Keep the standard order. Use Individual bath to override conditions, or Custom steps to edit the sequence.'))
        form.addRow(self.read_only)
        inspector.setWidget(content)
        panels=QtWidgets.QStackedWidget();panels.setMinimumWidth(392);panels.addWidget(inspector)
        common=dialog.common_conditions
        layout.removeWidget(common)
        dialog.common_conditions_toggle.toggled.disconnect(common.setVisible)
        heading=QtWidgets.QLabel(text('共用药液与条件','Shared chemistry and conditions'));heading.setObjectName('editorHeading')
        common.layout().insertRow(0,heading)
        self.panels = panels
        self.inspector = inspector
        self.shared = QtWidgets.QWidget()
        shared_layout = QtWidgets.QVBoxLayout(self.shared)
        shared_layout.setContentsMargins(0, 0, 0, 0)
        shared_layout.addWidget(common)
        common.show()
        common_scroll = QtWidgets.QScrollArea()
        common_scroll.setWidgetResizable(True)
        common_scroll.setWidget(self.shared)
        panels.addWidget(common_scroll)
        dialog.common_conditions_toggle.toggled.connect(lambda enabled:panels.setCurrentIndex(int(enabled)))
        split.addWidget(panels);split.setSizes([360,560]);split.setStretchFactor(1,1)
        layout.insertWidget(index, split, 1)
        self.splitter = split
        table.currentCellChanged.connect(self.refresh)
        table.cellChanged.connect(self.cell_changed)
        dialog.custom.toggled.connect(self.mode_changed)
        self.mode_buttons = []
        bar = QtWidgets.QWidget(); buttons = QtWidgets.QHBoxLayout(bar)
        buttons.setContentsMargins(0,0,0,0); buttons.setSpacing(6)
        group = QtWidgets.QButtonGroup(bar); group.setExclusive(True)
        for custom, zh, en in ((False,'标准流程','Standard process'),(True,'自定义步骤','Custom steps')):
            button = QtWidgets.QToolButton(); button.setText(text(zh,en))
            button.setObjectName('editorTab'); button.setCheckable(True)
            button.setToolTip(text('标准流程作为起点；自定义步骤按逐浴条件重新计算，可增删和排序。原生程序的整体完成度等设置不保证逐项等价。',
                'Start from a standard sequence; custom steps recalculate per-bath conditions and allow reordering. Native aggregate completion controls are not guaranteed to map one-to-one.'))
            button.setChecked(dialog.custom.isChecked()==custom)
            button.clicked.connect(lambda checked,custom=custom:dialog.custom.setChecked(custom))
            group.addButton(button); buttons.addWidget(button); self.mode_buttons.append(button)
        buttons.addStretch()
        preview = QtWidgets.QPushButton(text('节点预览', 'Preview node'))
        preview.setToolTip(text('试算到所选药浴的最后一段反应，可查看银、卤化银和染料。',
                                'Inspect the pools at the end of the selected bath reaction.'))
        preview.clicked.connect(dialog.open_node_preview)
        buttons.addWidget(preview)
        display = QtWidgets.QButtonGroup(bar)
        self.view_buttons = []
        for i, label in enumerate((text('列表','List'), text('纵向积木','Vertical blocks'), text('工作台','Workbench'))):
            button = QtWidgets.QToolButton()
            button.setObjectName('editorTab')
            button.setText(label)
            button.setCheckable(True)
            display.addButton(button)
            buttons.addWidget(button)
            button.clicked.connect(lambda checked, i=i: self.show_view(i))
            self.view_buttons.append(button)
        dialog.tabs.currentChanged.connect(self.tab_changed)
        self.sizes = {'side': [360,560]}
        self.dock = 'side'
        self.show_view(2 if dialog.peek is not None else 0)
        index = layout.indexOf(dialog.custom); dialog.custom.hide()
        layout.insertWidget(index,bar)
        self.refresh()

    def show_view(self, index):
        self.view_buttons[index].setChecked(True)
        workbench = index == 2
        if workbench != (self.views.currentIndex() == 2):
            self._workbench(workbench)
        self.views.setCurrentIndex(index)
        self.blocks.clear_probe()
        self.canvas.clear_probe()
        add = self.dialog.row_buttons[0]
        add.setMenu(self.dialog.insert_menu if index else None)
        add.setToolTip(self.dialog.insert_menu.toolTip() if index else text('在末尾添加药浴','Append a bath'))
        if index:
            self.blocks.sync()
            if workbench:
                if not self.canvas.initial:
                    self.canvas.reveal()
            elif self.blocks.currentItem():
                self.blocks.scrollToItem(self.blocks.currentItem())
        elif self.dialog.table.currentRow() >= 0:
            self.dialog.table.scrollToItem(self.dialog.table.item(self.dialog.table.currentRow(), 1))

    def _workbench(self, enabled):
        dialog = self.dialog
        if enabled:
            self.shared.layout().insertWidget(0, dialog.recipe_header)
            dialog.common_conditions_toggle.setText(text('流程与共用条件', 'Process and shared conditions'))
        else:
            self.bath_layout.insertWidget(0, dialog.recipe_header)
            dialog.common_conditions_toggle.setText(text('共用药液与条件', 'Shared chemistry and conditions'))
        dialog.recipe_header.show()
        self._dock(self.left.isChecked(), workbench=enabled)
        for button, name in zip(dialog.row_buttons[2:4], (
                (text('左移', 'Left'), text('右移', 'Right')) if enabled else
                (text('上移', 'Move up'), text('下移', 'Move down')))):
            button.setText(name)

    def _dock(self, left=False, *, workbench=True):
        split = self.splitter
        if split.isVisible():
            self.sizes[self.dock] = split.sizes()
        self.dock = ('left' if left else 'bottom') if workbench else 'side'
        below = self.dock == 'bottom'
        split.setOrientation(QtCore.Qt.Orientation.Vertical if below else QtCore.Qt.Orientation.Horizontal)
        split.insertWidget(0, self.panels if self.dock == 'left' else self.views)
        split.setStretchFactor(0, int(self.dock != 'side'))
        split.setStretchFactor(1, int(self.dock == 'side'))
        split.setSizes(self.sizes.get(self.dock, [420,640] if left else [320,180]))
        for section in (self.conditions, self.extra):
            self.grid.removeItem(section)
        if below:
            self.grid.addLayout(self.conditions, 0, 1)
            self.grid.addLayout(self.extra, 1, 0, 1, 2)
        else:
            self.grid.addLayout(self.conditions, 1, 0)
            self.grid.addLayout(self.extra, 2, 0)
        self.inspector.verticalScrollBar().setValue(0)
        if workbench and self.canvas.isVisible():
            QtCore.QTimer.singleShot(0, self.canvas, self.canvas.reveal)

    def tab_changed(self, index):
        if index == 0:
            self.dialog.operations.commit()
            self.refresh()

    def refresh(self, *_):
        if self.loading:return
        self.loading=True
        try:
            dialog=self.dialog; table=dialog.table
            if self.row!=table.currentRow():
                dialog.common_conditions_toggle.setChecked(False)
                self.inspector.verticalScrollBar().setValue(0)
            self.row=table.currentRow()
            valid=self.row>=0 and table.cellWidget(self.row,0) is not None
            depth_visible = valid and table.cellWidget(self.row,0).currentData() == 'rehalogenate_and_bleach_dye'
            self.depth_label.setVisible(depth_visible)
            self.depth.setVisible(depth_visible)
            if valid:
                action=table.cellWidget(self.row,0)
                self.title.setText(f'{self.row+1:02d} · {action.currentText()}')
                self.action.setCurrentIndex(self.action.findData(action.currentData()))
                self.action.setToolTip(action.toolTip())
                if depth_visible:
                    self.depth.setValue(100. * (action.property('original_row') or {}).get('front_depth', 1.))
                for column,(key,_,_) in enumerate(self.fields,1):
                    item=table.item(self.row,column)
                    if item is not None:
                        try:self.numbers[key].setValue(float(item.text()))
                        except ValueError:pass
                for key,col in (('developer_type',len(self.fields)+1),('fixer_type',len(self.fields)+2)):
                    source=table.cellWidget(self.row,col)
                    if source is not None:self.chemistry[key].setCurrentText(source.currentText())
            else:self.title.setText(text('选择一个步骤','Select a step'))
            editable=valid and dialog.custom.isChecked()
            for widget in (self.action,*self.numbers.values(),*self.chemistry.values()):widget.setEnabled(editable)
            self.depth.setEnabled(depth_visible and (editable or bool(dialog.config.chemistry.coating_program)))
            self.read_only.hide()
            self.title.setToolTip(self.read_only.toolTip() if not editable else self.action.toolTip())
            for i,button in enumerate(self.mode_buttons if hasattr(self,'mode_buttons') else ()):
                button.setChecked(dialog.custom.isChecked()==bool(i))
            if self.views.currentIndex():
                self.blocks.sync()
        finally:self.loading=False

    def depth_changed(self,value):
        if self.loading or self.row < 0:return
        action = self.dialog.table.cellWidget(self.row,0)
        if not self.dialog.custom.isChecked():
            program = self.dialog.config.chemistry.coating_program
            source = action.property('source_bath') - 1
            bath = program['sequence'][source]['bath']
            program['objects']['working_baths'][bath]['front_depth'] = value / 100.
            self.dialog.native_rows()
            return
        row = dict(action.property('original_row') or {})
        row['front_depth'] = value / 100.
        action.setProperty('original_row',row)

    def number_changed(self,column,value):
        if self.loading or self.row<0:return
        self.dialog.table.item(self.row,column).setText(str(value))

    def action_changed(self):
        if self.loading or self.row<0:return
        action=self.dialog.table.cellWidget(self.row,0)
        action.setCurrentIndex(action.findData(self.action.currentData()));self.refresh()

    def chemistry_changed(self,column,value):
        if not self.loading and self.row>=0:self.dialog.table.cellWidget(self.row,column).setCurrentText(value)

    def cell_changed(self,row,column):
        table=self.dialog.table
        action=table.cellWidget(row,0)
        agitation_column=next(i for i,(key,_,_) in enumerate(self.fields,1) if key=='agitation_time_s')
        if action is not None and column==1 and action.property('automatic_agitation'):
            item=table.item(row,agitation_column)
            if item is not None:
                try:seconds=float(table.item(row,1).text())*60
                except ValueError:pass
                else:
                    with QtCore.QSignalBlocker(table):item.setText(str(seconds))
        elif action is not None and column==agitation_column:
            action.setProperty('automatic_agitation',False)
        if row==self.row:self.refresh()

    def mode_changed(self,custom):
        if self.loading:return
        editor = self.dialog.operations
        editor.commit()
        self.operation_drafts[not custom] = (deepcopy(editor.rows), editor.original_model, editor.current)
        try:
            if not custom:
                self.custom_draft=deepcopy(self.dialog.rows())
                self.custom_row=self.dialog.table.currentRow()
                self.dialog.native_rows()
            elif self.custom_draft is not None:
                self.dialog.replace_rows(self.custom_draft, self.custom_row)
            else:
                self.dialog.custom_contains_native_damage=any(
                    (self.dialog.table.cellWidget(i,0).property('original_row') or {}).get('label')=='explicit_process_dye_damage'
                    for i in range(self.dialog.table.rowCount()))
            if custom in self.operation_drafts:
                editor.rows, editor.original_model, index = self.operation_drafts[custom]
            elif custom:
                from film_foundry.app.darkroom_process import remap_bath_events
                table = self.dialog.table
                sources = [table.cellWidget(i, 0).property('source_bath') for i in range(table.rowCount())]
                editor.rows = remap_bath_events(editor.rows, sources)
                index = editor.current
            else:
                # An editor opened on an existing custom recipe has no separate
                # native draft yet. Preserve its original numbered event targets.
                index = editor.current
            editor.refresh(index)
            self.refresh()
        except (ValueError,TypeError) as exc:
            self.dialog.status.setText(str(exc))
            with QtCore.QSignalBlocker(self.dialog.custom):
                self.dialog.custom.setChecked(not custom)
            self.dialog.program.setEnabled(custom)
            self.dialog.native_button.setEnabled(custom)
            for button in self.dialog.row_buttons:
                button.setEnabled(not custom)
            self.dialog.set_row_editability(not custom)
            self.refresh()
