"""Material combinations; delegates all parameter ownership to the shared app."""
from film_foundry.ui.qt import QtGui, QtWidgets
from film_foundry.ui.curve_editor import text
from film_foundry.app.material_designs import DESIGNS,TRAITS,compose_material

class MaterialDesignDialog(QtWidgets.QDialog):
    def __init__(self,config,parent=None):
        super().__init__(parent);self.config=config;self.setWindowTitle(text('构建材料','Compose material'));self.resize(540,380)
        layout=QtWidgets.QVBoxLayout(self);form=QtWidgets.QFormLayout();layout.addLayout(form);self.choices={}
        labels={'design':('设计材料类别','Designed film class'),'emulsion':('乳剂','Emulsion'),
            'grain':('颗粒','Grain'),'support':('片基','Support'),'backing':('防光晕层','Antihalation'),'age':('材料状态','Material age')}
        for axis,options in {'design':DESIGNS,**TRAITS}.items():
            combo=QtWidgets.QComboBox()
            for key,names in options.items():combo.addItem(text(*names),key)
            self.choices[axis]=combo;form.addRow(text(*labels[axis]),combo)
            if axis == 'support':
                self.support_row = QtWidgets.QWidget()
                row = QtWidgets.QHBoxLayout(self.support_row)
                row.setContentsMargins(0, 0, 0, 0)
                self.densities = []
                for channel, value in zip('RGB', config.film.clear_support_density_rgb):
                    field = QtWidgets.QDoubleSpinBox()
                    field.setRange(0., 32.)
                    field.setDecimals(6)
                    field.setSingleStep(.05)
                    field.setPrefix(channel + ' ')
                    field.setValue(value)
                    row.addWidget(field)
                    self.densities.append(field)
                self.pick = QtWidgets.QPushButton(text('取色…','Colour…'))
                self.pick.clicked.connect(self.pick_support)
                row.addWidget(self.pick)
                form.addRow(text('片基光学密度','Support optical density'), self.support_row)
                self.support_row.setToolTip(text('显示片基在白光下的透射色。','Shows the support in transmitted white light.'))
                for field in self.densities:
                    field.valueChanged.connect(self.update_swatch)
                self.update_swatch()
                form.setRowVisible(self.support_row, False)
                combo.currentIndexChanged.connect(lambda _, box=combo: form.setRowVisible(self.support_row, box.currentData() == 'custom'))
        self.custom_coatings = QtWidgets.QCheckBox(text('从自定义涂层模板开始', 'Start with a custom coating template'))
        self.custom_coatings.setToolTip(text('在感光涂层中增减乳剂、夹层或修改光谱。使用时在胶片工作台开启逐层响应。',
                                             'Edit emulsions, filters and spectra in Film coatings. Enable layered response at the film workbench to use them.'))
        form.addRow(self.custom_coatings)
        self.setToolTip(text('替换当前材料草稿，保留药水和扫描设置。可在材料工艺响应中调整碳背层，在冲洗程序中安排预浴和清洗。',
            'Replace the material draft and keep chemistry and scan settings. Adjust carbon backing in the material response editor and schedule its prebath and wash in the process editor.'))
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        layout.addStretch();layout.addWidget(buttons);buttons.accepted.connect(self.apply);buttons.rejected.connect(self.reject)

    def update_swatch(self):
        from film_foundry.core.color import linear_to_srgb
        rgb = linear_to_srgb([10.**-v.value() for v in self.densities])
        self.support_colour = QtGui.QColor.fromRgbF(*map(float, rgb))
        swatch = QtGui.QPixmap(20, 16)
        swatch.fill(self.support_colour)
        self.pick.setIcon(QtGui.QIcon(swatch))

    def pick_support(self):
        from math import log10
        from film_foundry.core.color import srgb_to_linear
        colour = QtWidgets.QColorDialog.getColor(self.support_colour, self, text('片基透射颜色','Support transmission colour'))
        if colour.isValid() and colour != self.support_colour:
            for field, transmission in zip(self.densities, srgb_to_linear(colour.getRgbF()[:3])):
                field.setValue(-log10(max(1e-32, float(transmission))))

    def apply(self):
        values={axis:combo.currentData() for axis,combo in self.choices.items()}
        if values['support'] == 'custom':
            values['support_density_rgb'] = tuple(v.value() for v in self.densities)
        self.config=compose_material(self.config, custom_coatings=self.custom_coatings.isChecked(), **values);self.accept()
