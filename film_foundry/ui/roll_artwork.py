"""Edit physical artwork in a shared roll or sheet coordinate system."""
from copy import deepcopy

import numpy as np

from film_foundry.contracts.roll_coating import (ARTWORK, artwork_shape, edge_hardness, sheet_artwork,
                                                 validate_halide_pattern, validate_layer_stock)
from film_foundry.contracts.light_layout import factory_lighting, lamp, projected_lamp
from film_foundry.core.roll_coating import layer_stock_regions, sample_field, shape_mask
from .curve_editor import text
from .light_edges import EdgeControls
from .medium_artwork import ImprintPanel, LayerStockPanel
from .qt import QtCore, QtGui, QtWidgets


def spin(low, high, val, suffix=""):
    box = QtWidgets.QDoubleSpinBox()
    box.setRange(low, high)
    box.setDecimals(3)
    box.setKeyboardTracking(False)
    box.setValue(val)
    box.setSuffix(suffix)
    box.setMinimumWidth(64)
    box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,QtWidgets.QSizePolicy.Policy.Fixed)
    return box


class PolygonPad(QtWidgets.QWidget):
    def __init__(self, points):
        super().__init__()
        self.points = list(points)
        self.setMinimumSize(300, 240)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and len(self.points) < 256:
            p = event.position()
            self.points.append([float(np.clip(p.x()/self.width(), 0, 1)),
                                float(np.clip(p.y()/self.height(), 0, 1))])
            self.update()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("#303337"))
        vertices = [QtCore.QPointF(x*self.width(), y*self.height()) for x,y in self.points]
        p.setPen(QtGui.QColor("#f5deaa"))
        p.setBrush(QtGui.QColor("#897951"))
        if len(vertices) >= 3:
            p.drawPolygon(QtGui.QPolygonF(vertices))
        for point in vertices:
            p.drawEllipse(point, 3, 3)
        p.end()


class StockView(QtWidgets.QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.drag = None
        self.raster_key = None
        self.raster = None
        self.setMinimumSize(300, 190)
        self.setAccessibleName(text("卷材图案预览，可拖动图形", "Stock preview, drag to position shapes"))

    def area(self):
        w,h = self.editor.extent
        scale = min(self.width()/w, self.height()/h)
        return QtCore.QRectF((self.width()-w*scale)/2, (self.height()-h*scale)/2, w*scale, h*scale)

    def position(self, p):
        a = self.area()
        w,h = self.editor.extent
        return (self.editor.origin.value() + (p.x()-a.left())*w/a.width(),
                12.-h/2+(p.y()-a.top())*h/a.height())

    def paintEvent(self, event):
        e = self.editor
        field = e.view_mode.currentData()
        a = self.area()
        w = max(1, min(640, int(a.width())))
        width, height = e.extent
        h = max(1, round(w*height/width))
        layer = e.layer_stock.layer.currentData() if field in ("layer_silver", "layer_coupler") else None
        selected = e.items.currentRow() if e.layer_stock is not None else -1
        key = (w,h,e.origin.value(),field,layer,selected)
        if self.raster_key != key:
            u = e.origin.value() + (np.arange(w)[None,:]+.5)*width/w
            v = 12.-height/2+(np.arange(h)[:,None]+.5)*height/h
            if layer is not None:
                values = np.ones((h, w), np.float32)
                for _, mask, stock in layer_stock_regions(u, v, e.pattern, {layer}):
                    values[mask] = stock[field.removeprefix("layer_")]
            else:
                values = sample_field(u, v, e.pattern, field, sheet=not e.strip)
            if field == "silver":
                rgb = np.repeat((values/(1+values))[...,None], 3, axis=-1)
            elif field == "reserve" or layer is not None:
                rgb = np.broadcast_to(values[...,None], (*values.shape, 3))
            elif field == "base":
                rgb = 10.**(-values)
            elif field == "dye":
                rgb = 10.**(-np.maximum(0., values @ e.matrix.T))
            else:
                rgb = values/(1+values)
            pixels = np.ascontiguousarray(np.clip(rgb,0,1)*255, dtype=np.uint8)
            # A newly drawn outline can be neutral until a layer is chosen.
            if selected >= 0:
                inside = shape_mask(u, v, e.pattern["shapes"][selected], e.pattern["repeat_mm"])
                edge = np.zeros_like(inside)
                edge[:, 1:] = inside[:, 1:] != inside[:, :-1]
                edge[1:, :] |= inside[1:, :] != inside[:-1, :]
                pixels[edge] = (232, 137, 66)
            self.raster = QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy()
            self.raster_key = key
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), self.palette().window())
        p.drawImage(a, self.raster)
        if not e.strip:
            p.end()
            return
        p.setPen(QtGui.QPen(QtGui.QColor("#df9861"), 1, QtCore.Qt.PenStyle.DashLine))
        for mm in range(int(np.floor(e.origin.value()/19))*19, int(e.origin.value()+38)+1, 19):
            x = a.left() + (mm-e.origin.value())*a.width()/38
            if a.left() <= x <= a.right():
                p.drawLine(QtCore.QPointF(x,a.top()),QtCore.QPointF(x,a.bottom()))
        p.end()

    def mousePressEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton or not self.area().contains(event.position()):
            return
        e = self.editor
        u,v = self.position(event.position())
        repeat = e.pattern["repeat_mm"]
        for i in reversed(range(len(e.pattern["shapes"]))):
            row = e.pattern["shapes"][i]
            if shape_mask(np.array(u), np.array(v), row, repeat):
                e.items.setCurrentRow(i)
                self.drag = (u,v,*row["center_mm"])
                break

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            u,v = self.position(event.position())
            start_u,start_v,x,y = self.drag
            self.editor.center[0].setValue(x+u-start_u)
            self.editor.center[1].setValue(y+v-start_v)

    def mouseReleaseEvent(self, event):
        self.drag = None


class RollArtworkEditor(QtWidgets.QDialog):
    def __init__(self, film, parent=None, *, sheet=False, frame_mm=None):
        super().__init__(parent)
        self.sheet = sheet
        self.film = None if sheet else film
        self.strip = not sheet and frame_mm is None
        self.extent = frame_mm or (38.,24.)
        self.setWindowTitle(text("特种制备 · 基底、涂层与预曝光", "Special preparation · support, coatings and exposure"))
        self.value = film.artwork if sheet else film.halide_pattern
        existing = validate_halide_pattern(self.value)
        self.pattern = (existing if existing and existing["model"] == ARTWORK else
                        dict(model=ARTWORK, stripe=existing, repeat_mm=38. if self.strip else 0., shapes=[]))
        self.matrix = np.eye(3, dtype=np.float32) if sheet else np.asarray(film.dye_absorption_matrix, np.float32)
        self.loading = True
        layout = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        layout.addLayout(top)
        self.repeat = spin(0,400000,self.pattern["repeat_mm"]," mm")
        self.repeat.setSpecialValueText(text("单次", "Once"))
        self.origin = spin(-400000,400000,19.-self.extent[0]/2," mm")
        self.origin.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.origin.setMinimumWidth(128)
        self.view_mode = QtWidgets.QComboBox()
        for label,key in [(text("感光倍率","Sensitivity") if sheet else text("银盐库存","Silver halide"),"silver"),
                          (text("涂布留底 · 白色露底","Bare support in white"),"reserve"),
                          (text("基底印花","Printed support"),"base"),(text("前涂层透射","Coating transmission"),"dye"),
                          (text("成色剂库存","Dye coupler inventory"),"coupler"),
                          (text("预曝光光量","Pre-exposure dose"),"flash")]:
            if key!="coupler" or not sheet:
                self.view_mode.addItem(label,key)
        for label,control in ((text("图案周期","Pattern repeat"),self.repeat),(text("显示","Show"),self.view_mode)):
            top.addWidget(QtWidgets.QLabel(label))
            top.addWidget(control)
        for title, save in ((text("载入设计…", "Load design…"),False),(text("保存设计…", "Save design…"),True)):
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(lambda _, write=save: self.exchange(write))
            top.addWidget(button)
        middle = QtWidgets.QHBoxLayout()
        layout.addLayout(middle)
        left = QtWidgets.QVBoxLayout()
        middle.addLayout(left, 3)
        self.view = StockView(self)
        left.addWidget(self.view, 1)
        fw, fh = self.extent
        caption = text("38 × 24 mm · 虚线为半格节距", "38 × 24 mm · dashed lines mark half-frame pitch") if self.strip else (
            f"{fw:.5g} × {fh:.5g} mm  ·  " + text("设计中心 (19, 12) mm", "Design centre (19, 12) mm"))
        scale = QtWidgets.QHBoxLayout()
        left.addLayout(scale)
        scale.addWidget(QtWidgets.QLabel(caption))
        if self.strip:
            scale.addStretch()
            scale.addWidget(QtWidgets.QLabel(text("预览起点","View starts at")))
            scale.addWidget(self.origin)
        else:
            self.origin.hide()
        self.items = QtWidgets.QListWidget()
        self.items.setMaximumHeight(106)
        left.addWidget(self.items)
        bar = QtWidgets.QHBoxLayout()
        left.addLayout(bar)
        for key, cn, en in (("rectangle","矩形","Rectangle"),("ellipse","椭圆","Ellipse"),("polygon","自绘多边形","Polygon")):
            button = QtWidgets.QPushButton(text(cn,en))
            button.clicked.connect(lambda _, k=key:self.add(k))
            bar.addWidget(button)
        bare = QtWidgets.QPushButton(text("留底","Bare area"))
        bare.setToolTip(text("添加不涂感光层的矩形，可调整留底比例。","Add a rectangle without sensitized coating."))
        bare.clicked.connect(lambda:self.add("rectangle",as_reserve=True))
        bar.addWidget(bare)
        beam = QtWidgets.QPushButton(text("添加光束","Add beam"))
        beam.clicked.connect(lambda:self.add("ellipse",as_light=True))
        bar.addWidget(beam)
        bar = QtWidgets.QHBoxLayout()
        left.addLayout(bar)
        for cn,en,fn in (("复制","Duplicate",self.duplicate),("删除","Delete",self.remove),
                         ("上移","Up",lambda:self.move(-1)),("下移","Down",lambda:self.move(1))):
            button = QtWidgets.QPushButton(text(cn,en))
            button.clicked.connect(fn)
            bar.addWidget(button)
        self.panel = QtWidgets.QTabWidget()
        middle.addWidget(self.panel,2)
        self.layer_stock = None
        if not sheet and film.medium_family in ("", "film") and film.supports_ordered_coatings:
            self.layer_stock = LayerStockPanel(self, film)
            self.view_mode.addItem(text("所选层 · 银盐保留率", "Layer · silver retained"), "layer_silver")
            if self.layer_stock.coupler_ids:
                self.view_mode.addItem(text("所选层 · 成色剂保留率", "Layer · coupler retained"), "layer_coupler")
            selective = QtWidgets.QPushButton(text("逐层库存", "Layer stock"))
            selective.setToolTip(text("仅将所选乳剂层的银盐减半，可调整保留率。",
                                       "Add a rectangle with 50% silver in the selected emulsion only."))
            selective.clicked.connect(lambda: self.add("rectangle", as_layer=True))
            bar.addWidget(selective)

        def section(label):
            page = QtWidgets.QWidget()
            self.panel.addTab(page,label)
            return QtWidgets.QFormLayout(page)

        def inputs(label, low, high, values, suffix=""):
            line = QtWidgets.QHBoxLayout()
            controls = [spin(low,high,value,suffix) for value in values]
            for c in controls:
                c.valueChanged.connect(self.changed)
                line.addWidget(c)
            form.addRow(label,line)
            return controls

        form = section(text("轮廓","Shape"))
        self.center = inputs(text("中心 X / Y","Centre X / Y"),-400000,400000,[19,12]," mm")
        self.size_mm = inputs(text("宽 / 高","Width / height"),.01,400000,[10,8]," mm")
        self.angle, = inputs(text("旋转","Rotation"),-360,360,[0],"°")
        self.draw = QtWidgets.QPushButton(text("编辑轮廓…","Edit outline…"))
        self.draw.clicked.connect(self.draw_points)
        form.addRow(self.draw)
        form = section(text("基底与涂层","Layers"))
        self.reserve, = inputs(text("涂布留底","Uncoated area"),0,100,[0]," %")
        self.reserve.setSingleStep(10.)
        self.reserve.setToolTip(text("100% 不涂感光层。透明基底可透光，纸和金属保留自身反射。基底印花与独立前墨仍保留。",
                                     "100% leaves bare support. Glass and film transmit, paper and metal reflect. Separate prints remain."))
        self.base = inputs(text("基底 C / M / Y","Base C / M / Y"),0,4,[0,0,0])
        self.paint_silver = QtWidgets.QCheckBox(text("局部感光倍率","Local sensitivity") if sheet else text("设置局部银盐","Set local silver halide"))
        self.silver = spin(0,400,100," %")
        form.addRow(self.paint_silver,self.silver)
        self.dye = inputs(text("预置染料 C / M / Y","Fixed dye C / M / Y"),0,4,[0,0,0])
        self.paint_coupler = QtWidgets.QCheckBox(text("设置成色剂库存","Set dye coupler inventory"))
        form.addRow(self.paint_coupler)
        self.coupler = inputs(text("成色剂 C / M / Y","Coupler C / M / Y"),0,400,[100]*3," %")
        if sheet:
            form.setRowVisible(self.paint_coupler, False)
            form.setRowVisible(form.rowCount()-1, False)
        form = section(text("光束","Light"))
        self.profile = QtWidgets.QComboBox()
        for key,cn,en in (("outline","轮廓光束","Outline"),
                          ("gaussian","高斯光束","Gaussian beam")):
            self.profile.addItem(text(cn,en),key)
        form.addRow(text("光型","Beam profile"),self.profile)
        self.edge = EdgeControls()
        self.edge.changed.connect(self.changed)
        form.addRow(self.edge)
        self.aperture = QtWidgets.QCheckBox(text("用图形作高斯光阑","Mask Gaussian with outline"))
        self.profile.setToolTip(text("高斯光束的宽、高取半峰全宽。","Gaussian width and height are full widths at half maximum."))
        form.addRow(self.aperture)
        self.dose, = inputs(text("预曝光剂量","Pre-exposure dose"),0,16,[0])
        self.light = inputs(text("光色 R / G / B","Light R / G / B"),0,1,[1,1,1])
        self.copy_beam = QtWidgets.QPushButton(text("复制为投影光束", "Copy as projected lamp"))
        self.copy_beam.setToolTip(text("到任一布光窗口粘贴，保留轮廓、光型和剂量。原光束保持不变。",
                                       "Paste into any lamp layout. The original beam stays on the stock."))
        self.copy_beam.clicked.connect(self.copy_projection)
        form.addRow(self.copy_beam)
        self.profile.currentIndexChanged.connect(self.changed)
        self.aperture.toggled.connect(self.changed)
        self.imprint = ImprintPanel(self)
        self.panel.addTab(self.imprint, text("印花","Imprint"))
        if self.layer_stock is not None:
            self.panel.addTab(self.layer_stock, text("逐层库存", "Layer stock"))
        self.panel.currentChanged.connect(self.select_tab)
        from .reflection_lights import RigButton
        rig = self.pattern.get("lighting") or factory_lighting([lamp()], enabled=False)
        group = QtWidgets.QGroupBox(text("出厂预曝光 · 共用灯位", "Factory pre-exposure · shared lights"))
        layout.addWidget(group)
        lamps = QtWidgets.QHBoxLayout(group)
        self.lamp_switch = QtWidgets.QCheckBox(text("启用", "Enable"))
        self.lamp_switch.setChecked(rig["enabled"])
        self.rig = RigButton()
        self.rig.factory = True
        self.rig.frame = (self.pattern["repeat_mm"] or 38., 24.) if self.strip else self.extent
        self.rig.load(rig["lights"])
        self.rig.changed.connect(self.lamps_edited)
        lamps.addWidget(self.lamp_switch)
        lamps.addWidget(self.rig)
        self.lamp_centre = spin(-400000, 400000, rig["centre_mm"], " mm")
        self.lamp_ev = spin(-20, 20, rig["ev"], " EV")
        self.lamp_ev.setSingleStep(.25)
        self.lamp_temperature = spin(2000, 12000, rig["temperature_k"], " K")
        self.lamp_temperature.setDecimals(0)
        self.lamp_temperature.setSingleStep(100)
        for label, field in ((text("灯组中心 X", "Centre X"), self.lamp_centre),
                             (text("总曝光", "Exposure"), self.lamp_ev),
                             (text("总色温", "Temperature"), self.lamp_temperature)):
            lamps.addWidget(QtWidgets.QLabel(label))
            lamps.addWidget(field, 1)
            field.valueChanged.connect(self.update_lights)
        self.lamp_switch.toggled.connect(self.update_lights)
        group.setToolTip(text("每个周期照一次，单次照亮 38 mm。灯位相对卷面中心，纵向中心为 12 mm。灯组和图形光束相加。",
                              "One flash per repeat or one 38 mm cell. Coordinates relative to the selected centre and 12 mm across."))
        if not self.strip:
            group.setToolTip(text("在整个片面上按毫米布光。光量先与图案预曝光合并，再穿过前涂层。",
                                  "Place lights in sheet millimetres. The combined exposure passes through the front coat."))
        stripebar = QtWidgets.QHBoxLayout()
        layout.addLayout(stripebar)
        self.stripe = QtWidgets.QCheckBox(text("感光斜纹","Sensitivity stripes") if sheet else text("连续银盐斜纹","Continuous silver stripes"))
        stripebar.addWidget(self.stripe)
        stripe = self.pattern["stripe"] or dict(period_mm=13.,slope=.75,minimum_fraction=.45)
        self.period = spin(.1,1000,stripe["period_mm"]," mm")
        self.slope = spin(-16,16,stripe["slope"])
        self.floor = spin(0,100,100*stripe["minimum_fraction"]," %")
        for label,c in ((text("周期","Period"),self.period),(text("斜率","Slope"),self.slope),
                        (text("最低倍率","Minimum response") if sheet else text("最低银盐","Minimum silver"),self.floor)):
            stripebar.addWidget(QtWidgets.QLabel(label))
            stripebar.addWidget(c)
            c.valueChanged.connect(self.changed)
        self.stripe.setChecked(self.pattern["stripe"] is not None)
        self.stripe.toggled.connect(self.changed)
        self.paint_silver.toggled.connect(self.changed)
        self.paint_coupler.toggled.connect(self.changed)
        self.silver.valueChanged.connect(self.changed)
        self.repeat.valueChanged.connect(self.changed)
        self.origin.valueChanged.connect(lambda _:self.view.update())
        self.view_mode.currentIndexChanged.connect(lambda _:self.view.update())
        self.items.currentRowChanged.connect(self.select)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText(text("应用", "Apply"))
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setText(text("取消", "Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.loading = False
        self.refresh(0)
        self.focus_design()
        self.resize(980,665)

    def select_tab(self, index):
        if self.layer_stock is not None and self.panel.currentWidget() is self.layer_stock:
            self.layer_stock.preview()
        elif index == 3:
            self.imprint.show_layer()
        elif index == 2:
            self.view_mode.setCurrentIndex(self.view_mode.findData("flash"))

    def focus_design(self):
        from film_foundry.core.roll_coating import has_field
        if self.pattern.get("imprint"):
            self.panel.setCurrentWidget(self.imprint)
            self.imprint.show_layer()
        elif self.layer_stock is not None and any(r.get("layer_stock") for r in self.pattern["shapes"]):
            self.items.setCurrentRow(next(i for i,r in enumerate(self.pattern["shapes"]) if r.get("layer_stock")))
            self.panel.setCurrentWidget(self.layer_stock)
            self.layer_stock.preview()
        else:
            key = next((k for k in ("reserve","flash","base","dye") if has_field(self.pattern,k)), "silver")
            self.view_mode.setCurrentIndex(self.view_mode.findData(key))
            if key == "reserve":
                self.panel.setCurrentIndex(1)

    def exchange(self, save):
        from film_foundry.app.material_artwork import load_artwork, save_artwork
        choose = QtWidgets.QFileDialog.getSaveFileName if save else QtWidgets.QFileDialog.getOpenFileName
        path, _ = choose(self, self.windowTitle(), "", "JSON (*.json)")
        if not path:
            return
        try:
            if save:
                validate_layer_stock(self.pattern, self.film)
                save_artwork(path, self.pattern)
                return
            pattern = load_artwork(path, sheet=self.sheet)
            validate_layer_stock(pattern, self.film)
            if pattern and pattern["model"] == ARTWORK:
                self.pattern = pattern
            else:
                self.pattern = dict(model=ARTWORK, stripe=pattern, repeat_mm=0., shapes=[])
            self.loading = True
            self.repeat.setValue(self.pattern["repeat_mm"])
            stripe = self.pattern["stripe"]
            self.stripe.setChecked(bool(stripe))
            if stripe:
                self.period.setValue(stripe["period_mm"])
                self.slope.setValue(stripe["slope"])
                self.floor.setValue(stripe["minimum_fraction"]*100)
            rig = self.pattern.get("lighting") or factory_lighting([lamp()], enabled=False)
            self.rig.load(rig["lights"])
            if self.strip:
                self.rig.frame = (self.repeat.value() or 38., 24.)
            self.lamp_switch.setChecked(rig["enabled"])
            self.lamp_centre.setValue(rig["centre_mm"])
            self.lamp_ev.setValue(rig["ev"])
            self.lamp_temperature.setValue(rig["temperature_k"])
            self.imprint.load(self.pattern.get("imprint"))
            self.refresh(0)
            self.focus_design()
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
        finally:
            self.loading = False

    def copy_projection(self):
        from .reflection_lights import copy_lights
        row = self.pattern["shapes"][self.items.currentRow()]
        copy_lights([projected_lamp(row, self.pattern["repeat_mm"], centre_u=self.lamp_centre.value())])

    def lamps_edited(self):
        with QtCore.QSignalBlocker(self.lamp_switch):
            self.lamp_switch.setChecked(True)
        self.update_lights()

    def update_lights(self, *_):
        if self.loading:
            return
        self.pattern["lighting"] = factory_lighting(self.rig.value(), enabled=self.lamp_switch.isChecked(),
            centre_mm=self.lamp_centre.value(), ev=self.lamp_ev.value(), temperature_k=self.lamp_temperature.value())
        self.view_mode.setCurrentIndex(self.view_mode.findData("flash"))
        self.view.raster_key = None
        self.view.update()

    def refresh(self, index):
        self.view.raster_key = None
        with QtCore.QSignalBlocker(self.items):
            self.items.clear()
            for i,row in enumerate(self.pattern["shapes"],1):
                self.items.addItem(self.row_label(i,row))
            self.items.setCurrentRow(min(index,self.items.count()-1))
        self.select(self.items.currentRow())

    def row_label(self, number, row):
        kinds = {"ellipse":text("椭圆","Ellipse"),"rectangle":text("矩形","Rectangle"),"polygon":text("多边形","Polygon")}
        label = f'{number} · {kinds[row["kind"]]}'
        if row.get("reserve"):
            label += " · " + text("留底", "Bare") + f' {row["reserve"]*100:g}%'
        if row.get("layer_stock"):
            label += " · " + text("逐层", "Layers") + " " + ", ".join(row["layer_stock"])
        if row["dose"]:
            beam = row["beam"]
            label += " · " + (text("高斯光束", "Gaussian") if beam["profile"] == "gaussian" else text("轮廓光束", "Outline"))
            label += f' · {edge_hardness(beam)*100:g}%'
        return label

    def select(self,index):
        self.loading = True
        for tab in range(3):
            self.panel.setTabEnabled(tab, index >= 0)
        if self.layer_stock is not None:
            self.panel.setTabEnabled(self.panel.indexOf(self.layer_stock), index >= 0)
            self.layer_stock.load(self.pattern["shapes"][index] if index >= 0 else None)
        if index >= 0:
            r = self.pattern["shapes"][index]
            self.reserve.setValue(100*r.get("reserve", 0.))
            for c,v in zip(self.base, r.get("base_cmy", (0.,0.,0.))):
                c.setValue(v)
            for controls,values in ((self.center,r["center_mm"]),(self.size_mm,r["size_mm"]),
                                    (self.dye,r["dye_cmy"]),(self.light,r["light_rgb"])):
                for c,v in zip(controls,values):
                    c.setValue(v)
            self.angle.setValue(r["angle_deg"])
            beam = r["beam"]
            self.profile.setCurrentIndex(self.profile.findData("gaussian" if beam["profile"] == "gaussian" else "outline"))
            self.edge.load(beam)
            self.aperture.setChecked(beam["aperture"])
            self.dose.setValue(r["dose"])
            self.paint_silver.setChecked(r["silver"] is not None)
            self.silver.setValue(100 if r["silver"] is None else r["silver"]*100)
            self.paint_coupler.setChecked(r["coupler_cmy"] is not None)
            for c,v in zip(self.coupler,r["coupler_cmy"] or [1.]*3):
                c.setValue(v*100)
            self.draw.setEnabled(r["kind"] == "polygon")
        self.loading = False
        self.enable_controls()
        self.view.update()

    def enable_controls(self):
        self.copy_beam.setEnabled(self.items.currentRow() >= 0 and self.dose.value() > 0.)
        self.silver.setEnabled(self.paint_silver.isChecked())
        self.aperture.setVisible(self.profile.currentData() == "gaussian")
        for c in self.coupler:
            c.setEnabled(self.paint_coupler.isChecked())
        for c in (self.period,self.slope,self.floor):
            c.setEnabled(self.stripe.isChecked())

    def changed(self,*_):
        if self.loading:
            return
        self.view.raster_key = None
        self.enable_controls()
        source = self.sender()
        if source is self.repeat:
            self.pattern["repeat_mm"] = self.repeat.value()
            if self.strip:
                self.rig.frame = (self.repeat.value() or 38., 24.)
        if source in (self.stripe,self.period,self.slope,self.floor):
            self.view_mode.setCurrentIndex(self.view_mode.findData("silver"))
            self.pattern["stripe"] = (dict(model="diagonal_halide_v1",period_mm=self.period.value(),
                 slope=self.slope.value(),minimum_fraction=self.floor.value()/100) if self.stripe.isChecked() else None)
        i = self.items.currentRow()
        if i >= 0:
            row = self.pattern["shapes"][i]
            if source is self.reserve:
                if source.value():
                    row["reserve"] = source.value()/100
                else:
                    row.pop("reserve", None)
                self.view_mode.setCurrentIndex(self.view_mode.findData("reserve"))
            elif source in self.base:
                row.setdefault("base_cmy", [0.,0.,0.])[self.base.index(source)] = source.value()
                self.view_mode.setCurrentIndex(self.view_mode.findData("base"))
            elif source in self.dye:
                self.view_mode.setCurrentIndex(self.view_mode.findData("dye"))
            elif source in (self.silver, self.paint_silver):
                self.view_mode.setCurrentIndex(self.view_mode.findData("silver"))
            elif source in (*self.coupler, self.paint_coupler):
                self.view_mode.setCurrentIndex(self.view_mode.findData("coupler"))
            for key,controls in (("center_mm",self.center),("size_mm",self.size_mm),
                                 ("dye_cmy",self.dye),("light_rgb",self.light)):
                if source in controls:
                    row[key][controls.index(source)] = source.value()
            if source is self.angle:
                row["angle_deg"] = source.value()
            if source in (self.silver,self.paint_silver):
                row["silver"] = self.silver.value()/100 if self.paint_silver.isChecked() else None
            if source is self.paint_coupler:
                row["coupler_cmy"] = [c.value()/100 for c in self.coupler] if source.isChecked() else None
            elif source in self.coupler:
                row["coupler_cmy"][self.coupler.index(source)] = source.value()/100
            if source in (self.profile, self.edge):
                profile = "gaussian" if self.profile.currentData() == "gaussian" else "hard"
                row["beam"] = self.edge.apply(dict(row["beam"], profile=profile))
                self.view_mode.setCurrentIndex(self.view_mode.findData("flash"))
            if source is self.aperture:
                row["beam"]["aperture"] = source.isChecked()
            if source is self.dose:
                row["dose"] = source.value()
            if source in (self.dose,self.profile,self.edge,self.reserve):
                self.items.item(i).setText(self.row_label(i+1,row))
        self.view.update()

    def add(self,kind,*,as_light=False,as_reserve=False,as_layer=False):
        if len(self.pattern["shapes"]) >= 64:
            return
        row = artwork_shape(kind)
        row["center_mm"][0] = self.origin.value() + self.extent[0]/2
        if self.pattern["repeat_mm"]:
            row["center_mm"][0] %= self.pattern["repeat_mm"]
        row["center_mm"][0] = min(400000.,row["center_mm"][0])
        if as_reserve:
            row["reserve"] = 1.
        elif as_light:
            row["dose"] = .25
            row["beam"]["profile"] = "gaussian"
        elif as_layer and self.layer_stock is not None:
            row["layer_stock"] = {self.layer_stock.layer.currentData(): dict(silver=.5, coupler=1.)}
        elif self.layer_stock is None:
            row["silver"] = .5
        self.pattern["shapes"].append(row)
        self.refresh(len(self.pattern["shapes"])-1)
        self.panel.setCurrentIndex(0)
        self.view_mode.setCurrentIndex(self.view_mode.findData("silver"))
        if as_reserve:
            self.panel.setCurrentIndex(1)
            self.view_mode.setCurrentIndex(self.view_mode.findData("reserve"))
        elif as_light:
            self.panel.setCurrentIndex(2)
            self.view_mode.setCurrentIndex(self.view_mode.findData("flash"))
        elif as_layer and self.layer_stock is not None:
            self.panel.setCurrentWidget(self.layer_stock)
        if kind == "polygon" and not self.draw_points(new=True):
            self.remove()

    def duplicate(self):
        i = self.items.currentRow()
        if i >= 0 and self.items.count() < 64:
            self.pattern["shapes"].insert(i+1,deepcopy(self.pattern["shapes"][i]))
            self.refresh(i+1)

    def remove(self):
        i = self.items.currentRow()
        if i >= 0:
            self.pattern["shapes"].pop(i)
            self.refresh(i)

    def move(self,step):
        i = self.items.currentRow()
        if i >= 0 and 0 <= i+step < self.items.count():
            shapes = self.pattern["shapes"]
            shapes.insert(i+step,shapes.pop(i))
            self.refresh(i+step)

    def draw_points(self, checked=False, *, new=False):
        row = self.pattern["shapes"][self.items.currentRow()]
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(text("点击添加轮廓顶点","Click to add outline vertices"))
        layout = QtWidgets.QVBoxLayout(dlg)
        pad = PolygonPad([] if new else row["points"])
        layout.addWidget(pad)
        bar = QtWidgets.QHBoxLayout()
        layout.addLayout(bar)
        for label,fn in ((text("重画","Clear"),pad.points.clear),
                         (text("撤回一点","Undo point"),lambda:pad.points.pop() if pad.points else None)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(lambda _,f=fn:(f(),pad.update()))
            bar.addWidget(b)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                             QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(lambda:dlg.accept() if len(pad.points)>=3 else
                                 QtWidgets.QMessageBox.information(dlg,dlg.windowTitle(),text("至少需要三个点。","Use at least three points.")))
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if dlg.exec():
            row["points"] = pad.points
            self.view.raster_key = None
            self.view.update()
            return True
        return False

    def accept(self):
        try:
            p = sheet_artwork(self.pattern) if self.sheet else validate_halide_pattern(self.pattern)
            validate_layer_stock(p, self.film)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.value = p if p["shapes"] or "lighting" in p or "imprint" in p else p["stripe"]
        super().accept()
