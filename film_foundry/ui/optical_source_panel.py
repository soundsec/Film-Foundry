"""In-page optical exposure controls shared by all material workspaces."""
from pathlib import Path
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.curve_editor import text
from film_foundry.contracts.optical_cascade import OpticalRelay

BODY_LABELS={'film':('胶片','Film'),'wet_negative':('湿版玻璃负片','Wet glass negative'),
    'wet_positive':('湿版正像','Wet plate positive'),'paper_print':('相纸','Photographic paper'),
    'cyanotype_print':('蓝晒','Cyanotype'),'noble_print':('铂钯印相','Platinum / palladium'),
    'receiver':('接收片','Receiver'),'donor_residue':('供体残片','Donor residue'),
    'silver_negative':('撕拉片回收负片','Recovered peel-apart negative'),'integral_print':('即显照片','Instant print'),
    'silver_plate':('银版','Silver plate')}


class OpticalSourcePanel(QtWidgets.QGroupBox):
    applied=QtCore.Signal()
    cancelled=QtCore.Signal()
    def __init__(self,path,choices,parent=None,*,source=None,paper_settings=None):
        super().__init__(text('光学来源 · ','Optical source · ')+Path(path).name,parent)
        if not choices:raise ValueError('No final material bodies')
        self.source_path=str(path);self.choices=choices;default=OpticalRelay()
        self.source_medium=source
        self.local_exposures=()
        self.receiver=parent
        self.paper_settings=paper_settings
        layout=QtWidgets.QVBoxLayout(self);row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        left=QtWidgets.QFormLayout();right=QtWidgets.QFormLayout();row.addLayout(left,1);row.addLayout(right,1)
        self.body=QtWidgets.QComboBox()
        for index,item in enumerate(choices):self.body.addItem(text(*BODY_LABELS.get(item['role'],(f'片体 {index+1}',f'Body {index+1}'))),item['body_id'])
        left.addRow(text('来源片体','Source body'),self.body)
        self.mode=QtWidgets.QComboBox();self.mode.addItem(text('透射','Transmission'),'transmission');self.mode.addItem(text('反射','Reflection'),'reflection')
        left.addRow(text('光学路径','Optical path'),self.mode)
        def number(form,label,value,low,high):
            spin=QtWidgets.QDoubleSpinBox();spin.setDecimals(4);spin.setRange(low,high);spin.setValue(value);spin.setKeyboardTracking(False);form.addRow(label,spin);return spin
        self.ev=number(left,text('接收曝光 EV','Receiver exposure EV'),default.exposure_ev,-20,20)
        self.seconds=number(left,text('相对曝光时间 s','Relative exposure time s'),default.exposure_seconds,0,86400)
        self.projection = number(left, text('投影倍率','Projection scale'), default.projection_scale, 1., 16.)
        self.projection.setSuffix(' ×')
        self.projection.setSingleStep(.25)
        self.projection.setDecimals(2)
        self.projection.setToolTip(text('1× 覆盖全幅，2× 取中心一半宽高。接收面大小不变，曝光由 EV 和时间控制。可在遮挡 / 加光中预览。',
                                        '1× fits the frame. 2× projects half the width and height. Receiver size stays fixed. Set dose with EV and time. Preview in Dodge / burn.'))
        self.filters=[number(right,text('滤色密度 '+channel,channel+' filter density'),default.filter_density_rgb[i],0,10) for i,channel in enumerate(('R','G','B'))]
        self.grade=QtWidgets.QComboBox();self.grade.addItem(text('手动 RGB','Manual RGB'),None)
        for label in ('00','0','0.5','1','1.5','2','2.5','3','3.5','4','4.5','5'):self.grade.addItem(label,-.5 if label=='00' else float(label))
        right.addRow(text('可变反差号数（近似）','VC grade (approx.)'),self.grade)
        def set_grade():
            grade=self.grade.currentData()
            if grade is None:return
            for control,value in zip(self.filters,(0,max(0,grade-2)*.15,max(0,2-grade)*.15)):
                blocker=QtCore.QSignalBlocker(control);control.setValue(value);del blocker
        self.grade.currentIndexChanged.connect(set_grade)
        for control in self.filters:control.valueChanged.connect(lambda:self.grade.setCurrentIndex(0))
        self.blank_button = QtWidgets.QPushButton(text('按名义空白片基配滤色', 'Set filters from nominal blank'))
        self.blank_button.setToolTip(text('以白光下空白处透出的 RGB 等量为目标，替换三项滤色密度。曝光时间另调。',
            'Replace the three filter densities to equalize blank transmission under white light. Set print time separately.'))
        right.addRow(self.blank_button)
        self.blank_button.clicked.connect(self.apply_blank_filters)
        self.mode.currentIndexChanged.connect(self.update_blank_button)
        self.filters[1].setToolTip(text('阻挡绿光，提高可变反差纸反差；并非成片色调调整。','Filters green light, raising VC paper contrast. This is exposure filtration.'))
        self.filters[2].setToolTip(text('阻挡蓝光，降低可变反差纸反差。','Filters blue light, lowering VC paper contrast.'))
        self.setToolTip(text('直接观察最终介质后形成下一材料的曝光；不调用扫描反相、调色或归一化，不改来源。相对RGB剂量不是实测光谱或lux·s。',
            'Expose the next material by observing the final medium directly. No scan inversion, color grading or normalization; the source is unchanged. Relative RGB dose, not a measured spectrum or lux·s.'))
        self.body.currentIndexChanged.connect(self.body_changed);self.body_changed()
        self.actions=actions=QtWidgets.QHBoxLayout();actions.addStretch();layout.addLayout(actions)
        self.local_button=QtWidgets.QPushButton()
        self.local_button.clicked.connect(self.edit_local)
        actions.addWidget(self.local_button);self.update_local()
        cancel=QtWidgets.QPushButton(text('取消','Cancel'));cancel.clicked.connect(self.cancelled);actions.addWidget(cancel)
        apply=QtWidgets.QPushButton(text('载入曝光来源','Load exposure source'));apply.setObjectName('primaryAction');apply.clicked.connect(self.applied);actions.addWidget(apply)

    def update_local(self):
        self.local_button.setText(text('遮挡 / 加光…','Dodge / burn…')+' ('+str(len(self.local_exposures))+')')

    def edit_local(self):
        from film_foundry.ui.print_exposures import PrintExposures
        body,relay=self.selection()
        dialog=PrintExposures(self,self.source_path if self.source_medium is None else self.source_medium,body,relay)
        try:
            if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted:
                self.local_exposures=tuple(dialog.regions);self.update_local()
        finally:
            dialog.deleteLater()

    def paper_parameters(self):
        if self.paper_settings is not None:return self.paper_settings()
        owner=self.receiver
        if getattr(owner,'kind',None)=='paper':
            from copy import deepcopy
            return dict(material=owner.material_values(),seed=int(owner.seed.value()),
                        overrides={op:owner._values(fields) for op,fields in owner.operation_controls.items()},
                        view=owner.conditions(),scan=deepcopy(owner.session.scan_adjustments))

    def body_changed(self):
        entry=self.choices[self.body.currentIndex()]
        self.mode.setCurrentIndex(self.mode.findData(entry['mode']));self.mode.setEnabled(entry['body_id'] is None)
        self.update_blank_button()

    def update_blank_button(self):
        entry = self.choices[self.body.currentIndex()]
        self.blank_button.setVisible(self.mode.currentData() == 'transmission' and 'nominal_blank_filters_rgb' in entry)

    def apply_blank_filters(self):
        filters = self.choices[self.body.currentIndex()].get('nominal_blank_filters_rgb')
        if filters is not None and self.mode.currentData() == 'transmission':
            self.grade.setCurrentIndex(0)
            for control, value in zip(self.filters, filters):
                control.setValue(value)

    def selection(self):
        return self.body.currentData(),OpticalRelay(mode=self.mode.currentData(),exposure_ev=self.ev.value(),
            projection_scale=self.projection.value(), local_exposures=self.local_exposures,exposure_seconds=self.seconds.value(),filter_density_rgb=tuple(control.value() for control in self.filters))
