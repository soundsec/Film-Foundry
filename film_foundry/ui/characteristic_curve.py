"""An on-demand plot measured independently of the displayed photograph."""
from film_foundry.app.preview_budget import Priority
from film_foundry.ui.work_dialog import WorkDialog
from film_foundry.app.characteristic_curve import measure_curve
from film_foundry.ui.curve_editor import text
from film_foundry.ui.plot_labels import PlotLabels
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets


class CurvePlot(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.data = None
        self.setMinimumSize(390, 220)

    def paintEvent(self, event):
        if self.data is None:return
        curve = self.data
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        top = max(.25, float(curve.densities.max()),float(curve.unexposed.max())) * 1.05
        density_labels = [f'{top*i/4:.2f}' for i in range(5)]
        labels = PlotLabels(self)
        frame = labels.frame(density_labels, last_tick='2', rows=2)
        painter.setFont(labels.font)
        painter.setPen(self.palette().text().color())
        painter.drawRect(frame)
        for i, label in enumerate(density_labels):
            y = frame.bottom()-i*frame.height()/4
            labels.beside(painter, frame, y, label)
        def point(x,y):
            return QtCore.QPointF(frame.left()+(x+5)*frame.width()/7,frame.bottom()-y/top*frame.height())
        for x in range(-5,3):
            labels.below(painter, frame, (x+5)/7, str(x))
        labels.below(painter, frame, .5, 'log10 H', row=1)
        if curve.thresholds:
            pen=QtGui.QPen(self.palette().mid().color());pen.setStyle(QtCore.Qt.PenStyle.DashLine);painter.setPen(pen)
            for x in curve.thresholds[:2]:painter.drawLine(point(x,0),point(x,top))
        for i,color in enumerate(('#eb685f','#46b879','#618de4')):
            pen=QtGui.QPen(QtGui.QColor(color),2)
            if i:pen.setDashPattern([4,4] if i==1 else [1,7])
            painter.setPen(pen)
            path=QtGui.QPainterPath()
            for j,x in enumerate(curve.log_h):
                xy=point(x,curve.densities[j,i])
                if j:path.lineTo(xy)
                else:path.moveTo(xy)
            painter.drawPath(path)


def show_curve(owner, parent):
    dialog = getattr(parent, '_curve_dialog', None)
    if dialog is not None:
        dialog.raise_()
        dialog.activateWindow()
        return dialog
    dialog = WorkDialog(parent)
    parent._curve_dialog = dialog
    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.finished.connect(lambda: setattr(parent, '_curve_dialog', None))
    dialog.setWindowTitle(text('特性曲线 · D–logH','Characteristic curve · D–logH'))
    layout = QtWidgets.QVBoxLayout(dialog)
    plot = CurvePlot()
    layout.addWidget(plot)
    note = dialog.status
    layout.addWidget(note)
    button = QtWidgets.QPushButton(text('刷新曲线','Refresh curve'))
    layout.addWidget(button)
    dialog.running_changed.connect(button.setDisabled)

    def publish(data):
        plot.data=data;plot.update()
        base=text('零曝光 D','Zero-exposure D') if data.positive else text('片基加灰雾 D','Base + fog D')
        label=base+' (RGB)  '+', '.join(f'{v:.3f}' for v in data.unexposed)
        if data.thresholds:
            toe,shoulder,slope=data.thresholds
            label+=text('　趾 / 肩（密度变化 10% / 90%）','   Toe / shoulder (10% / 90% response)')+f' {toe:.2f} / {shoulder:.2f}'
            label+=text('　平均反差','   Average gradient')+f' {slope:.2f}'
        note.setText(label+text('。横轴为相对输入曝光，纵轴为 RGB 光学密度。',' · Relative input exposure and RGB optical density.'))

    def refresh():
        try:
            config = owner._config()
        except ValueError as exc:
            note.setText(str(exc))
            return
        dialog.submit(lambda control: measure_curve(config), publish,
                      text('正在按当前配方冲洗灰阶…','Developing a step wedge using the current recipe…'), Priority.STRIP)

    button.clicked.connect(refresh)
    parent.finished.connect(dialog.close)
    dialog.show()
    refresh()
    return dialog
