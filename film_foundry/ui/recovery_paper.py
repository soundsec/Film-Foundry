"""Paper proofs made from linear donor transmission and the normal paper process."""
from film_foundry.app.material_selection import material_choices
from film_foundry.app.material_operations import resolve_parameters
from film_foundry.contracts.optical_cascade import OpticalRelay
from film_foundry.core import photographic_paper
from film_foundry.core.optical_relay import relay_dose
from film_foundry.ui.curve_editor import text
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.inline_editor import present_inline_editor
from film_foundry.ui.material_chooser import choice_name
from film_foundry.ui.print_exposures import paper_estimate, projection
from film_foundry.ui.qt import QtCore, QtWidgets
from film_foundry.ui.sheet_workspace_design import sheet_view
from film_foundry.ui.work_dialog import WorkDialog


class PaperSetup(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, parent=None, previous=None):
        super().__init__(parent)
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.choices = material_choices('paper')
        self.stock = QtWidgets.QComboBox()
        for record in self.choices:
            self.stock.addItem(choice_name(record), record['key'])
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setRange(0, 86400)
        self.seconds.setKeyboardTracking(False)
        self.seconds.setSuffix(' s')
        defaults = resolve_parameters(photographic_paper, 'develop', {})
        self.seconds.setValue(defaults['seconds'])
        if previous is not None:
            self.stock.setCurrentIndex(max(0, self.stock.findData(previous['key'])))
            self.seconds.setValue(previous['seconds'])
        form.addRow(text('相纸','Paper stock'), self.stock)
        form.addRow(text('显影时间','Development time'), self.seconds)
        self.stock.currentIndexChanged.connect(lambda:self.changed.emit())
        self.seconds.valueChanged.connect(lambda:self.changed.emit())

    def parameters(self):
        material = self.choices[self.stock.currentIndex()]['material']
        return dict(material=material, seed=0, overrides={'develop':{'seconds':self.seconds.value()}},
                    view=sheet_view(), scan={})

    def apply(self, page):
        page.apply_material_definition(self.parameters()['material'])
        page.operation_controls['develop']['seconds'].setValue(self.seconds.value())


class PaperProof(WorkDialog):
    def __init__(self, parent, dose, *, setup=None, parameters=None, regions=()):
        super().__init__(parent)
        self.setWindowTitle(text('印相纸样','Contact print proof'))
        self.resize(600, 520)
        self.dose = dose
        self.setup = setup
        self.parameters = parameters
        self.regions = regions
        layout = QtWidgets.QVBoxLayout(self)
        if setup is not None:
            layout.addWidget(setup)
            setup.changed.connect(self.refresh_proof)
            self.running_changed.connect(setup.setDisabled)
        self.image = ImageView()
        layout.addWidget(self.image, 1)
        layout.addWidget(self.status)
        close = QtWidgets.QPushButton(text('返回','Back'))
        close.clicked.connect(self.reject)
        layout.addWidget(close,0,QtCore.Qt.AlignmentFlag.AlignRight)

    def refresh_proof(self):
        params = self.setup.parameters() if self.setup is not None else self.parameters
        dose, regions = self.dose, self.regions
        def work(control):
            base = dose()
            control.check_cancel()
            return paper_estimate(base, regions, **params, control=control, long_edge=480)
        def present(image):
            self.image.show_array(image)
            h, w = image.shape[:2]
            self.status.setText(text(f'纸样 · {w} × {h} px',f'Paper proof · {w} × {h} px'))
        self.submit(work, present, text('正在印制纸样…','Making paper proof…'))


def show_draft_proof(dialog):
    dialog.canvas.finish_stroke()
    # Capture linear light once. The display may currently show a wear map.
    light = dialog.canvas.transmission()
    setup = PaperSetup(previous=getattr(dialog, 'proof_stock', None))
    proof = PaperProof(dialog, lambda:relay_dose(light, OpticalRelay()), setup=setup)
    def remember():
        dialog.proof_stock = {'key':setup.stock.currentData(), 'seconds':setup.seconds.value()}
    setup.changed.connect(remember)
    remember()
    present_inline_editor(dialog, proof)
    proof.refresh_proof()
    return proof


def show_contact_proof(parent, source, panel):
    body, relay = panel.selection()
    proof = PaperProof(parent, lambda:projection(source, body, relay),
                       parameters=panel.paper_parameters(), regions=relay.local_exposures)
    present_inline_editor(parent, proof)
    proof.refresh_proof()
    return proof
