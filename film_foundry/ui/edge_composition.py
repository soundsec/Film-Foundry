"""Factory plate design, working in one pitch before camera loading offset."""
from copy import deepcopy
from pathlib import Path
from film_foundry.contracts.edge_composition import (FREE_KINDS, BAR_STYLES, NUMBERS, SYMBOLS,
    normalize_composition, reference_plates, read_plate, plate_code)
from film_foundry.contracts.edge_marks import EdgeMarkPattern
from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets as W
from film_foundry.ui.plate_canvas import PlateCanvas


NAMES={"text":("文字","Text"),"number":("片序","Frame"),"barcode":("条码","Barcode"),
       "direction":("符号","Symbol"),"stencil":("绘制字符","Drawn glyph")}
TEMPLATES=[("双轨 · 窄边码","Twin track · narrow"),("双轨 · 高边码","Twin track · tall"),("疏排 · 片序下箭头","Spaced · numbered arrow")]
STYLES={"blocks":"双轨","staggered_blocks":"疏条","paired_blocks":"密条","code128c":"Code 128 C","legacy":"旧式",
        "plain":"数字","arrow":"箭头","A":"数字 A","A_arrow":"数字 A 下箭头","triangle":"实心三角",
        "double_arrow":"双箭头","chevron":"双折线","outline_pentagon":"空心五边形","outline_triangle":"空心三角",
        "previous_A_arrow":"前一片序 A 下箭头"}


class EdgeCompositionEditor(W.QWidget):
    changed=QtCore.Signal()
    numbersRequested=QtCore.Signal()

    def __init__(self,initial,config,loading):
        super().__init__()
        self.config=config
        self.legacy=initial if initial and not initial.get("version") else None
        self.plate=self.convert(initial) if initial else reference_plates()[0]
        self.selected=None
        box=W.QVBoxLayout(self)
        def row():
            line=W.QHBoxLayout();box.addLayout(line);return line
        def button(line,zh,en,func):
            b=W.QPushButton(text(zh,en));line.addWidget(b);b.clicked.connect(func);return b
        line=row()
        self.active=W.QCheckBox(text("启用自由排布","Use free plate"));self.active.setChecked(initial is not None);line.addWidget(self.active)
        self.presets=W.QComboBox()
        self.presets.addItem(text("选择模板…","Choose template…"))
        for title in TEMPLATES:self.presets.addItem(text(*title))
        line.addWidget(self.presets)
        self.presets.activated.connect(self.use_template)
        self.font=W.QComboBox()
        for key,zh,en in (("sans","细线印刷体","Light sans"),("grid","方格体","Square grid"),("rounded","圆笔黑体","Rounded sans")):
            self.font.addItem(text(zh,en),key)
        line.addWidget(self.font);line.addStretch()
        self.canvas=PlateCanvas(self);box.addWidget(self.canvas,1)
        self.canvas.setToolTip(text("拖动组件移动，拖右下角改变宽高。两侧显示相邻片的连续厂印。","Drag a mark to move it or drag its lower right corner to resize. Adjacent marks repeat along the strip."))
        line=row();line.addWidget(W.QLabel(text("上片偏移","Loading offset")))
        offset=W.QSlider(QtCore.Qt.Orientation.Horizontal);offset.setRange(loading.minimum(),loading.maximum());offset.setValue(loading.value())
        line.addWidget(offset);offset.valueChanged.connect(loading.setValue);loading.valueChanged.connect(offset.setValue)
        line=row();self.add_menu=W.QToolButton();self.add_menu.setText(text("添加组件","Add mark"))
        menu=W.QMenu(self.add_menu)
        for kind in FREE_KINDS:menu.addAction(text(*NAMES[kind]),lambda checked=False,k=kind:self.add(k))
        self.add_menu.setMenu(menu);self.add_menu.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup);line.addWidget(self.add_menu)
        self.items=W.QComboBox();line.addWidget(self.items,1)
        self.side=W.QComboBox();self.side.addItems([text("上边","Top"),text("下边","Bottom")]);line.addWidget(self.side)
        self.remove=button(line,"移除","Remove",self.delete)
        line=row();self.coords=[]
        for title in ("X","Y",text("宽","Width"),text("高","Height")):
            line.addWidget(W.QLabel(title));spin=W.QSpinBox();spin.setRange(0,1000);line.addWidget(spin);self.coords.append(spin)
            spin.setToolTip(text("每格宽、每条片边高各计为 1000 单位。","One pitch and one rebate height each span 1000 units."))
            spin.valueChanged.connect(self.edit_coords)
        line=row();self.content=W.QLineEdit();self.content.setMaxLength(32)
        self.content.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[A-Za-z ]*"),self.content))
        self.content.setPlaceholderText(text("留空使用材料名","Leave blank for stock name"));line.addWidget(self.content)
        self.style=W.QComboBox();line.addWidget(self.style)
        self.bar_size=W.QComboBox();line.addWidget(self.bar_size)
        self.bar_size.addItems([text("条码大小…","Barcode size…"),text("窄 · 孔外","Narrow · outside holes"),
                                text("中","Medium"),text("高 · 进入孔带","Tall · into perforations")])
        self.bar_size.activated.connect(self.size_bar)
        self.period_label=W.QLabel(text("重复周期","Repeat every"));line.addWidget(self.period_label)
        self.period=W.QDoubleSpinBox();self.period.setDecimals(3);self.period.setRange(.125,16)
        self.period.setSingleStep(.125);self.period.setKeyboardTracking(False)
        self.period.setSuffix(text(" 格"," frames"));line.addWidget(self.period)
        self.period.setToolTip(text("以第 1 个厂印格为起点。0.5 格每格两次，2 格隔格一次；半格胶卷的标准厂印格跨两次曝光。",
                                    "From factory frame 1: 0.5 repeats twice per frame, 2 every other frame. A standard half-frame stock pitch spans two exposures."))
        self.period.valueChanged.connect(self.set_period)
        self.draw=button(line,"编辑点阵…","Edit glyph…",self.edit_glyph)
        line.addStretch()
        line=row()
        for zh,en,fn in (("保存排版…","Save plate…",self.save),("读取排版…","Load plate…",self.load),
                         ("复制编码","Copy code",self.copy),("粘贴编码","Paste code",self.paste)):
            button(line,zh,en,fn)
        self.items.currentIndexChanged.connect(self.pick)
        self.side.activated.connect(self.move_side)
        self.content.textEdited.connect(lambda s:self.set_option(s.upper()))
        self.style.activated.connect(lambda _:self.set_option(self.style.currentData()))
        self.font.activated.connect(self.set_font)
        self.active.toggled.connect(lambda _:self.changed.emit())
        self.refresh_controls()

    def convert(self,plate):
        if plate.get("version")==2:return deepcopy(plate)
        free={"version":2,"font":plate["font"]}
        for side in ("top","bottom"):
            free[side]=[]
            for kind,a,b in plate[side]:
                option={"barcode":self.config.factory_barcode,"number":"plain","text":"","direction":self.config.advance_marker_style}[kind]
                if option=="none":continue
                if kind=="direction" and option=="legacy":option="arrow"
                if kind=="text":
                    stencil=self.config.factory_pattern_top if side=="top" or self.config.factory_pattern_linked else self.config.factory_pattern_bottom
                    if stencil:kind,option="stencil",stencil
                x=min(999,round(a*10));w=max(1,round(b*10)-x)
                free[side].append([kind,x,40 if side=="top" else 720,w,240,option])
        return free

    def value(self):
        return deepcopy(self.legacy or self.plate) if self.active.isChecked() else None

    def commit(self):
        self.legacy=None
        self.active.setChecked(True)
        self.refresh_controls()
        self.changed.emit()

    def replace_plate(self,plate):
        self.plate=deepcopy(plate);self.selected=None
        if any(s[0]=="number" for side in ("top","bottom") for s in plate[side]):self.numbersRequested.emit()
        self.commit()

    def use_template(self,i):
        if i:self.replace_plate(reference_plates()[i-1])
        self.presets.setCurrentIndex(0)

    def refresh_controls(self):
        keys=[(s,i) for s in ("top","bottom") for i in range(len(self.plate[s]))]
        if self.selected not in keys:self.selected=keys[0] if keys else None
        with QtCore.QSignalBlocker(self.items):
            self.items.clear()
            for s,i in keys:
                label=text("上边","Top") if s=="top" else text("下边","Bottom")
                self.items.addItem(f"{label} · {i+1}  {text(*NAMES[self.plate[s][i][0]])}",(s,i))
            self.items.setCurrentIndex(keys.index(self.selected) if self.selected else -1)
        self.font.setCurrentIndex(self.font.findData(self.plate["font"]))
        for widget in [*self.coords,self.remove,self.side]:widget.setEnabled(bool(keys))
        slot=self.slot()
        kind=slot[0] if slot else None
        self.content.setVisible(kind=="text");self.draw.setVisible(kind=="stencil")
        self.bar_size.setVisible(kind=="barcode")
        for widget in (self.period,self.period_label):widget.setVisible(kind=="barcode")
        if kind=="barcode":
            with QtCore.QSignalBlocker(self.period):self.period.setValue(slot[6]/1000 if len(slot)==7 else 1.)
        options={"number":NUMBERS,"barcode":BAR_STYLES,"direction":SYMBOLS}.get(kind,())
        self.style.setVisible(bool(options))
        if slot:
            self.side.setCurrentIndex(int(self.selected[0]=="bottom"))
            for spin,v,limit,low in zip(self.coords,slot[1:5],(1000-slot[3],1000-slot[4],1000-slot[1],1000-slot[2]),(0,0,1,1)):
                with QtCore.QSignalBlocker(spin):spin.setRange(low,limit);spin.setValue(v)
            if kind=="text":self.content.setText(slot[5])
            self.style.clear()
            for o in options:
                zh="数字下箭头" if (kind,o)==("number","arrow") else STYLES[o]
                self.style.addItem(text(zh,o.replace("_"," ")),o)
            self.style.setCurrentIndex(self.style.findData(slot[5]))
        self.canvas.update()

    def select(self,s,i):
        self.selected=s,i;self.refresh_controls()

    def pick(self,i):
        if i>=0:self.select(*self.items.itemData(i))

    def slot(self):
        return self.plate[self.selected[0]][self.selected[1]] if self.selected else None

    def add(self,kind):
        side=self.selected[0] if self.selected else "top"
        opt={"barcode":"blocks","number":"plain","direction":"arrow","text":"","stencil":""}[kind]
        if kind=="stencil":
            opt=self.glyph(None)
            if opt is None:return
        if len(self.plate[side])>=40:return
        self.plate[side].append([kind,300,50 if side=="top" else 680,260 if kind in ("text","barcode") else 85,260,opt])
        self.selected=side,len(self.plate[side])-1
        if kind=="number":self.numbersRequested.emit()
        self.commit()

    def delete(self):
        if self.selected:
            self.plate[self.selected[0]].pop(self.selected[1]);self.selected=None;self.commit()

    def place(self,side,x,y,w,h):
        slot=self.slot()
        if slot is None:return
        if side!=self.selected[0]:
            if len(self.plate[side])>=40:return
            self.plate[self.selected[0]].pop(self.selected[1]);self.plate[side].append(slot)
            self.selected=side,len(self.plate[side])-1
        slot[1:5]=[x,y,w,h];self.commit()

    def edit_coords(self):
        if self.selected:self.place(self.selected[0],*(c.value() for c in self.coords))

    def move_side(self,i):
        if self.selected:self.place(("top","bottom")[i],*self.slot()[1:5])

    def set_option(self,option):
        if self.selected:self.slot()[5]=option;self.commit()

    def size_bar(self,i):
        if i and self.selected:
            _,x,_,w,_,_=self.slot()[:6]
            h=(190,290,445)[i-1]
            self.place(self.selected[0],x,35 if self.selected[0]=="top" else 965-h,w,h)
        self.bar_size.setCurrentIndex(0)

    def set_period(self,value):
        slot=self.slot()
        if slot and slot[0]=="barcode":
            units=round(value*1000)
            slot[6:]=[] if units==1000 else [units]
            self.commit()

    def set_font(self):
        self.plate["font"]=self.font.currentData();self.commit()

    def glyph(self,code):
        from .edge_mark_editor import EdgeMarkGrid
        dialog=W.QDialog(self);dialog.setWindowTitle(text("绘制字符","Draw glyph"));layout=W.QVBoxLayout(dialog)
        grid=EdgeMarkGrid(dialog)
        if code:grid.load(EdgeMarkPattern.decode(code))
        scroll=W.QScrollArea();scroll.setWidget(grid);layout.addWidget(scroll)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        dialog.resize(610,260)
        if dialog.exec():return grid.pattern().encode()

    def edit_glyph(self):
        code=self.glyph(self.slot()[5])
        if code:self.set_option(code)

    def copy(self):
        W.QApplication.clipboard().setText(plate_code(self.plate))

    def import_code(self,code):
        try:self.replace_plate(read_plate(code))
        except (ValueError,RecursionError) as exc:W.QMessageBox.warning(self,text("排版编码无效","Invalid plate code"),str(exc))

    def paste(self):
        self.import_code(W.QApplication.clipboard().text())

    def save(self):
        path,_=W.QFileDialog.getSaveFileName(self,text("保存边字排版","Save plate"),"","Film Foundry (*.ffplate)")
        if path:
            file=QtCore.QSaveFile(path)
            data=plate_code(self.plate).encode()
            if not file.open(QtCore.QIODevice.OpenModeFlag.WriteOnly) or file.write(data)!=len(data) or not file.commit():
                W.QMessageBox.warning(self,self.windowTitle(),file.errorString())

    def load(self):
        path,_=W.QFileDialog.getOpenFileName(self,text("读取边字排版","Load plate"),"","Film Foundry (*.ffplate)")
        if path:
            try:
                with Path(path).open("rb") as f:self.import_code(f.read(120001).decode("utf8"))
            except (OSError,UnicodeError) as exc:W.QMessageBox.warning(self,self.windowTitle(),str(exc))
