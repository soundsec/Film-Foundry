"""Factory plate design, working in one pitch before camera loading offset."""
from copy import deepcopy
from math import gcd
from pathlib import Path
from film_foundry.contracts.edge_barcode import code128c_modules
from film_foundry.contracts.edge_composition import (FREE_KINDS, BAR_STYLES, NUMBERS, SYMBOLS, PRINT_FIELDS, field_text,
    BAR_SOURCES, barcode_digits,
    normalize_composition, reference_plates, read_plate, plate_code)
from film_foundry.contracts.edge_marks import EdgeMarkPattern
from film_foundry.core.barcode_layout import barcode_plan, fit_bar_dimensions, visible_barcodes
from film_foundry.core.film_border import vertical_transport
from film_foundry.core.formed_film_border import barcode_windows, half_frame_plate
from film_foundry.ui.typography import ui_px
from film_foundry.ui.curve_editor import text
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets as W
from film_foundry.ui.plate_canvas import PlateCanvas


NAMES={"text":("文字","Text"),"number":("片序","Frame"),"barcode":("条码","Barcode"),
       "direction":("符号","Symbol"),"stencil":("绘制字符","Drawn glyph"),"field":("拍摄参数与底片尺寸","Capture & dimensions")}
FIELD_NAMES={"aperture":("光圈","Aperture"),"shutter":("快门速度","Shutter speed"),
             "focal_length":("焦距","Focal length"),"iso":("感光度","ISO"),"film_size":("底片尺寸","Film size")}
TEMPLATES=[("双轨 · 窄边码","Twin track · narrow"),("双轨 · 高边码","Twin track · tall"),("疏排 · 片序下箭头","Spaced · numbered arrow"),
           ("拍摄记录 · EXIF 与尺寸","Capture · EXIF and size"),
           ("满排夹号 · 批号码与片序码","Centred number · batch and frame codes")]
BAR_NAMES={"batch_frame":("批号 + 片序","Batch + frame"),"batch":("批号","Batch"),
           "frame":("片序","Frame"),"custom":("自定义数字","Custom digits")}
STYLES={"blocks":"装饰 · 双轨","staggered_blocks":"装饰 · 疏条","paired_blocks":"装饰 · 密条",
        "code128c":"Code 128 C","legacy":"装饰 · 旧式",
        "plain":"数字","arrow":"箭头","A":"数字 A","A_arrow":"数字 A 下箭头","triangle":"实心三角",
        "double_arrow":"双箭头","chevron":"双折线","outline_pentagon":"空心五边形","outline_triangle":"空心三角",
        "previous_A_arrow":"前一片序 A 下箭头"}


class EdgeCompositionEditor(W.QWidget):
    changed=QtCore.Signal()
    numbersRequested=QtCore.Signal()

    def __init__(self,initial,config,loading=None):
        super().__init__()
        self.config=config
        self.legacy=initial if initial and not initial.get("version") else None
        self.plate=self.convert(initial) if initial else reference_plates()[0]
        self._legacy_auto_codes={}
        self._saved_dimensions={}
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
        for key,zh,en in (("print_sans","平滑印刷体","Print sans"),("sans","细线印刷体","Light sans"),
                          ("grid","方格体","Square grid"),("rounded","旧圆笔黑体","Legacy rounded")):
            self.font.addItem(text(zh,en),key)
        self.font.setToolTip(text("平滑印刷体在框内等比居中，拉宽文字框会增加留白。",
                                  "Print sans keeps letter proportions and centres the text in its box."))
        line.addWidget(self.font);line.addStretch()
        self.canvas=PlateCanvas(self);box.addWidget(self.canvas,1)
        self.canvas.setToolTip(text("拖动组件移动，拖右下角改变宽高。片边等高放大，实际比例见片边预览。",
                                    "Drag to move, resize at the lower right. Both edges are enlarged to equal height. See the strip preview for scale."))
        line=row();self.add_menu=W.QToolButton();self.add_menu.setText(text("添加组件","Add mark"))
        menu=W.QMenu(self.add_menu)
        for kind in FREE_KINDS:
            if kind != "field":
                menu.addAction(text(*NAMES[kind]),lambda checked=False,k=kind:self.add(k))
        self.add_menu.setMenu(menu);self.add_menu.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup);line.addWidget(self.add_menu)
        self.fields_button = W.QToolButton()
        self.fields_button.setText(text("拍摄参数","Capture data"))
        fields = W.QMenu(self.fields_button)
        for key in PRINT_FIELDS:
            fields.addAction(text(*FIELD_NAMES[key]),lambda checked=False,k=key:self.add("field",k))
        self.fields_button.setMenu(fields)
        self.fields_button.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.fields_button.setToolTip(text("按每张原片的 EXIF 打印，缺少的项目留空。底片尺寸取自片边设置。",
                                           "Print selected EXIF for each photo. Missing values stay blank. Film dimensions come from edge settings."))
        line.addWidget(self.fields_button)
        self.items=W.QComboBox();line.addWidget(self.items,1)
        self.side=W.QComboBox();self.side.addItems([text("上边","Top"),text("下边","Bottom")]);line.addWidget(self.side)
        self.remove=button(line,"移除","Remove",self.delete)
        line=row();self.coords=[]
        for title in ("X","Y",text("宽","Width"),text("高","Height")):
            label=W.QLabel(title)
            if len(self.coords)==2:self.width_label=label
            line.addWidget(label);spin=W.QSpinBox();spin.setRange(0,1000);line.addWidget(spin);self.coords.append(spin)
            spin.setToolTip(text("每格宽、每条片边高各计为 1000 单位。","One pitch and one rebate height each span 1000 units."))
            spin.valueChanged.connect(self.edit_coords)
        line=row();self.content=W.QLineEdit();self.content.setMaxLength(32)
        self.content.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[A-Za-z ]*"),self.content))
        self.content.setPlaceholderText(text("留空使用材料名","Leave blank for stock name"));line.addWidget(self.content)
        self.style=W.QComboBox();line.addWidget(self.style)
        self.readout=W.QLabel()
        line.addWidget(self.readout)
        self.bar_size=W.QComboBox();line.addWidget(self.bar_size)
        self.bar_size.addItems([text("条码高度…","Bar height…"),text("窄 · 孔外","Narrow · outside holes"),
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
        self.bar_source=W.QComboBox()
        self.bar_source.setMinimumWidth(ui_px(148))
        self.bar_source.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.bar_source.setToolTip(text("内容以印码起点所在的厂印格为准，跨格仍使用同一组数字。",
                                        "A split code keeps the frame number at its start."))
        self.bar_source.activated.connect(self.set_bar_source)
        self.bar_digits=W.QLineEdit()
        self.bar_digits.setMaxLength(32)
        self.bar_digits.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[0-9]*"),self.bar_digits))
        self.bar_digits.setToolTip(text("输入 2–32 位偶数个数字，可保留前导零。",
                                        "Enter an even number of digits (2–32). Leading zeros are preserved."))
        self.bar_digits.textEdited.connect(self.set_digits)
        self.bar_digits.editingFinished.connect(self.finish_digits)
        self.quiet_label=W.QLabel(text("每侧留白","Clear margin per side"))
        self.quiet=W.QSpinBox()
        self.quiet.setRange(10,32)
        self.quiet.setSuffix(text(" 单元"," modules"))
        self.quiet.setKeyboardTracking(False)
        self.quiet.valueChanged.connect(self.set_quiet)
        for widget in (self.bar_source,self.bar_digits,self.quiet_label,self.quiet):
            line.addWidget(widget)
        line.addStretch()
        line=row()
        self.bar_metric=W.QCheckBox(text("按毫米排码","Size in mm"))
        self.bar_metric.setToolTip(text("拖动右下角可改变容纳框，框内条码按指定的毫米尺寸排布。",
                                        "Drag the lower right corner to resize the box. The code retains its specified dimensions."))
        self.bar_metric.toggled.connect(self.set_bar_metric)
        line.addWidget(self.bar_metric)
        self.length_mm=W.QDoubleSpinBox()
        self.length_mm.setDecimals(3)
        self.length_mm.setRange(.1,100.)
        self.length_mm.setSingleStep(.1)
        self.length_mm.setToolTip(text("设定含两侧留白的目标长度。数字码仅重复完整码，剩余空间留白。",
                                       "Requested length including both margins. Only whole numeric codes repeat. Unused space remains blank."))
        self.module_mm=W.QDoubleSpinBox()
        self.module_mm.setDecimals(3)
        self.module_mm.setRange(.01,1.)
        self.module_mm.setSingleStep(.001)
        self.module_mm.setToolTip(text("一个最小单元的宽度。拖动容纳框不改变这个数值。",
                                       "Width of a single module. Resizing the box keeps this width."))
        self.length_label=W.QLabel(text("目标长度","Target length"))
        self.module_label=W.QLabel(text("最窄条宽","Narrow bar"))
        for label,spin in ((self.length_label,self.length_mm),(self.module_label,self.module_mm)):
            spin.setKeyboardTracking(False)
            spin.setSuffix(" mm")
            line.addWidget(label)
            line.addWidget(spin)
        self.length_mm.valueChanged.connect(lambda value:self.set_bar_dimension("length_mm",value))
        self.module_mm.valueChanged.connect(lambda value:self.set_bar_dimension("module_mm",value))
        self.fit_bar=button(line,"适配码框","Fit box",self.fit_barcode)
        self.fit_bar.setToolTip(text("按指定长度扩宽码框，尽量保持中心位置。长度和条宽不变。",
                                     "Enlarge the box to the requested length, keeping its centre where possible. Code dimensions stay fixed."))
        line.addStretch()
        self.bar_status=W.QLabel()
        self.bar_status.setWordWrap(True)
        self.bar_status.setToolTip(text("建议按每个最窄条至少 2 像素安排宽度。冲洗、齿孔遮挡及缩放也会影响读码。",
                                        "Allow 2 pixels per narrow bar. Processing, perforations and resampling also affect reading."))
        box.addWidget(self.bar_status)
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
        self._legacy_auto_codes.clear()
        self._saved_dimensions.clear()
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
                slot=self.plate[s][i]
                title=FIELD_NAMES[slot[5]] if slot[0]=="field" else NAMES[slot[0]]
                self.items.addItem(f"{label} · {i+1}  {text(*title)}",(s,i))
            self.items.setCurrentIndex(keys.index(self.selected) if self.selected else -1)
        self.font.setCurrentIndex(self.font.findData(self.plate["font"]))
        for widget in [*self.coords,self.remove,self.side]:widget.setEnabled(bool(keys))
        slot=self.slot()
        kind=slot[0] if slot else None
        self.content.setVisible(kind=="text");self.draw.setVisible(kind=="stencil")
        self.bar_size.setVisible(kind=="barcode")
        for widget in (self.period,self.period_label):widget.setVisible(kind=="barcode")
        if kind=="barcode":
            with QtCore.QSignalBlocker(self.period):self.period.setValue(slot[6]/1000 if len(slot)>=7 else 1.)
        metric=kind=="barcode" and len(slot)==8 and "length_mm" in slot[7]
        self.width_label.setText(text("框宽","Box width") if metric else text("宽","Width"))
        self.bar_metric.setVisible(kind=="barcode" and slot[5]!="legacy")
        with QtCore.QSignalBlocker(self.bar_metric):self.bar_metric.setChecked(metric)
        for widget in (self.length_label,self.length_mm,self.module_label,self.module_mm,self.fit_bar):
            widget.setVisible(metric)
        if metric:
            with QtCore.QSignalBlocker(self.length_mm):self.length_mm.setValue(slot[7]["length_mm"])
            with QtCore.QSignalBlocker(self.module_mm):self.module_mm.setValue(slot[7]["module_mm"])
        coded=kind=="barcode" and slot[5]=="code128c"
        custom=coded and len(slot)==8 and slot[7]["source"]=="custom"
        self.bar_status.setVisible(kind=="barcode")
        self.bar_source.setVisible(coded)
        self.bar_digits.setVisible(custom)
        for widget in (self.quiet_label,self.quiet):widget.setVisible(coded and len(slot)==8)
        if coded:
            options=slot[7] if len(slot)==8 else None
            self.bar_source.clear()
            if options is None:
                self.bar_source.addItem(text("旧版 · 批号 + 片序","Legacy · batch + frame"),"legacy")
            for key in BAR_SOURCES:
                self.bar_source.addItem(text(*BAR_NAMES[key]),key)
            if options:
                self.bar_source.setCurrentIndex(self.bar_source.findData(options["source"]))
                with QtCore.QSignalBlocker(self.quiet):self.quiet.setValue(options["quiet"])
                if custom and self.bar_digits.text()!=options["digits"]:
                    self.bar_digits.setText(options["digits"])
        options={"number":NUMBERS,"barcode":BAR_STYLES,"direction":SYMBOLS,"field":PRINT_FIELDS}.get(kind,())
        self.readout.setVisible(kind=="field")
        self.show_field(getattr(self.canvas,"config",self.config))
        self.style.setVisible(bool(options))
        if slot:
            self.side.setCurrentIndex(int(self.selected[0]=="bottom"))
            for spin,v,limit,low in zip(self.coords,slot[1:5],(1000-slot[3],1000-slot[4],1000-slot[1],1000-slot[2]),(0,0,1,1)):
                with QtCore.QSignalBlocker(spin):spin.setRange(low,limit);spin.setValue(v)
            if kind=="text":self.content.setText(slot[5])
            self.style.clear()
            for o in options:
                if kind=="field":
                    self.style.addItem(text(*FIELD_NAMES[o]),o)
                    continue
                zh="数字下箭头" if (kind,o)==("number","arrow") else STYLES[o]
                en = o.replace("_"," ")
                if kind=="barcode":
                    en = "Code 128 C" if o=="code128c" else "Decorative · "+en
                self.style.addItem(text(zh,en),o)
            self.style.setCurrentIndex(self.style.findData(slot[5]))
        self.canvas.update()

    def show_field(self, config):
        slot = self.slot()
        if slot and slot[0]=="barcode":
            self.show_barcode(config,slot)
        if slot and slot[0]=="field":
            field = slot[5]
            value = field_text(config,field)
            if not value:
                value = (text("未设置尺寸，留空","No dimensions · blank") if field=="film_size" else
                         text("缺少此项 EXIF，留空","No EXIF value · blank"))
            self.readout.setText(value)

    @staticmethod
    def _plate_number(config):
        half = half_frame_plate(config)
        if half:
            return half[0]
        if config.frame_number is not None:
            return config.frame_number
        return config.strip_frame_index if config.strip_frame_index is not None else 1

    def _barcode_conflict(self,slot,config):
        # Relative starts repeat modulo gcd, even for fractional frame periods.
        # This tests boxes across the reel without iterating over all frames.
        for mark in self.plate[self.selected[0]]:
            if mark is slot or mark[2]+mark[4] <= slot[2] or slot[2]+slot[4] <= mark[2]:
                continue
            if mark[0]=="number" and config.frame_number is None:
                continue
            x, width, period = mark[1], mark[3], mark[6] if len(mark)>=7 else 1000
            if mark[0]=="field" and half_frame_plate(config):
                x, width, period = x/2, width/2, 500
            cycle = gcd(period,slot[6])
            gap = (x-slot[1]) % cycle
            if gap < slot[3] or cycle-gap < width:
                return True
        return False

    def _pitch_pixels(self,config):
        size=getattr(self,"source_size",None)
        if size:
            pitch=size[1] if vertical_transport(config,*size) else size[0]
            origin=text("按原片","Source")
        else:
            pitch=round(self.canvas.gate_width())
            origin=text("按预览","Preview")
        return pitch*(2 if half_frame_plate(config) else 1),origin

    def _automatic_width(self,config,slot):
        pitch,origin=self._pitch_pixels(config)
        digits=barcode_digits(slot,config.factory_batch,self._plate_number(config))
        count=len(code128c_modules(digits,slot[7]["quiet"]))
        step=round(pitch*slot[3]/1000)//count
        minimum=(2000*count+slot[3]-1)//slot[3]
        parts=[text(f"{count} 单元",f"{count} modules")]
        if step<2:
            parts.append(text(f"{origin}宽度不足，建议每厂印格 ≥ {minimum} px",
                              f"{origin} too narrow. Allow ≥ {minimum} px per pitch"))
        else:
            parts.append(text(f"{origin}最窄条 {step} px",f"{origin} · {step} px per module"))
        return parts

    def _metric_width(self,config,slot):
        plan=barcode_plan(slot,config)
        pitch,origin=self._pitch_pixels(config)
        step=pitch*plan.module_mm/plan.pitch_mm
        self.fit_bar.setEnabled(plan.required_width>slot[3] and slot[3]<1000)
        parts=[text(f"框宽 {plan.box_mm:.3f} mm",f"Box {plan.box_mm:.3f} mm")]
        if slot[5]=="code128c":
            if plan.repeats:
                parts.append(text(f"实排 {plan.length_mm:.3f} mm（{plan.repeats} 份）",
                                  f"Print {plan.length_mm:.3f} mm (×{plan.repeats})"))
            else:
                parts.append(text(f"放不下一份完整码，至少需 {plan.min_length_mm:.3f} mm",
                                  f"One complete code needs {plan.min_length_mm:.3f} mm"))
        elif not plan.units:
            parts.append(text(f"不足一个单元，至少需 {plan.module_mm:.3f} mm",
                              f"One full module needs {plan.module_mm:.3f} mm"))
        else:
            parts.append(text(f"实排 {plan.length_mm:.3f} mm",f"Print {plan.length_mm:.3f} mm"))
        if plan.required_width>1000:
            parts.append(text(f"单格最多容纳 {plan.pitch_mm:g} mm",f"One pitch allows {plan.pitch_mm:g} mm"))
        elif plan.required_width>slot[3]:
            parts.append(text("框宽不足，可点「适配码框」","Box too narrow. Choose Fit box"))
        if step<2:
            parts.append(text(f"{origin}窄条仅 {step:.2f} px，建议至少 2 px",
                              f"{origin} · {step:.2f} px per narrow bar. Aim for 2 px"))
        else:
            parts.append(text(f"{origin}窄条 {step:.2f} px",f"{origin} · {step:.2f} px per narrow bar"))
        return parts

    def show_barcode(self,config,slot):
        coded=slot[5]=="code128c"
        side = (config.edge_design or {}).get(self.selected[0])
        if not self.active.isChecked() or not config.factory_marks or (side and not (side["margin"] or side["intrusion"])):
            label = text("此侧未印码","Not printed on this edge")
        elif not coded:
            label=text("装饰条纹不编码数字","Decorative bars carry no numeric payload")
        else:
            owners = dict.fromkeys(owner for index, start, end in barcode_windows(config)
                                   for _, owner in visible_barcodes(slot, config, index, start, end))
            values = [barcode_digits(slot,config.factory_batch,owner) for owner in owners]
            label = " / ".join(dict.fromkeys(values)) or text("当前片门无印码","No code in this gate")
            if (values and config.frame_number is None and config.strip_frame_index is None
                    and (len(slot)<8 or slot[7]["source"] in ("batch_frame","frame"))):
                label=text("首格示例 ","First frame ")+label
        if len(slot)<8:
            note=text("旧版缩放。选择内容后改用等宽单元。","Legacy scaling. Choose a source to use uniform modules.") if coded else text("按框宽自动排布","Auto-fit to box")
            self.bar_status.setText(f"{label} · {note}")
            return
        parts=[label]
        if "length_mm" in slot[7]:
            parts.extend(self._metric_width(config,slot))
        elif coded:
            parts.extend(self._automatic_width(config,slot))
        if slot[6]<slot[3]:
            parts.append(text("重复周期过短，条码框重叠","Repeat spacing overlaps the code box"))
        elif self._barcode_conflict(slot,config):
            parts.append(text("部分格位与其他组件框重叠","Overlaps another mark on some frames"))
        self.bar_status.setText(" · ".join(parts))

    @staticmethod
    def field_label(key):
        return text(*FIELD_NAMES[key])

    def select(self,s,i):
        self.selected=s,i;self.refresh_controls()

    def pick(self,i):
        if i>=0:self.select(*self.items.itemData(i))

    def slot(self):
        return self.plate[self.selected[0]][self.selected[1]] if self.selected else None

    def add(self,kind,field="aperture"):
        side=self.selected[0] if self.selected else "top"
        opt={"barcode":"code128c","number":"plain","direction":"arrow","text":"","stencil":"","field":field}[kind]
        if kind=="stencil":
            opt=self.glyph(None)
            if opt is None:return
        if len(self.plate[side])>=40:return
        width = 460 if kind=="barcode" else 260 if kind=="text" else 85
        if kind=="field":
            width = dict(aperture=135,shutter=195,focal_length=180,iso=215,film_size=268)[field]
        # Prefer an empty stretch of the outer data lane. Still allow overlap
        # on a full plate so every component remains freely positionable.
        y = 50 if side=="top" else 685
        x = 25
        for item in sorted(self.plate[side], key=lambda s:s[1]):
            if item[2]+item[4]<=y or item[2]>=y+260:
                continue
            if x + width <= item[1]:
                break
            x = max(x, item[1]+item[3]+15)
        slot=[kind,min(x,1000-width),y,width,260,opt]
        if kind=="barcode":
            slot.extend([1000,{"source":"batch_frame","quiet":10}])
        self.plate[side].append(slot)
        self.selected=side,len(self.plate[side])-1
        if kind=="number":self.numbersRequested.emit()
        self.commit()

    def delete(self):
        if self.selected:
            slot=self.plate[self.selected[0]].pop(self.selected[1])
            self._legacy_auto_codes.pop(id(slot),None)
            self._saved_dimensions.pop(id(slot),None)
            self.selected=None
            self.commit()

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

    @staticmethod
    def _dimensions(slot):
        if len(slot)!=8 or "length_mm" not in slot[7]:
            return {}
        return {key:slot[7][key] for key in ("length_mm","module_mm")}

    def set_bar_metric(self,enabled):
        slot=self.slot()
        if not slot or slot[0]!="barcode" or slot[5]=="legacy":return
        if enabled:
            dimensions=self._saved_dimensions.pop(id(slot),None)
            if dimensions is None:
                dimensions=fit_bar_dimensions(slot,getattr(self.canvas,"config",self.config))
            if len(slot)<8:
                self._legacy_auto_codes[id(slot)]=len(slot)
                options={"source":"batch_frame","quiet":10} if slot[5]=="code128c" else {}
                slot[6:]=[slot[6] if len(slot)>=7 else 1000,options]
            slot[7].update(dimensions)
            self.commit()
            return
        if len(slot)!=8:return
        options=slot[7]
        self._saved_dimensions[id(slot)]=self._dimensions(slot)
        options.pop("length_mm",None)
        options.pop("module_mm",None)
        # A round trip through the physical controls must not implicitly
        # upgrade a saved six- or seven-field legacy code's rasterizer.
        old_size=self._legacy_auto_codes.pop(id(slot),None)
        if not options or (old_size and options=={"source":"batch_frame","quiet":10}):
            slot[6:]=[slot[6]] if old_size==7 or slot[6]!=1000 else []
        self.commit()

    def set_bar_dimension(self,key,value):
        slot=self.slot()
        if slot and len(slot)==8 and key in slot[7]:
            slot[7][key]=value
            self.commit()

    def fit_barcode(self):
        slot=self.slot()
        if not slot or slot[0]!="barcode" or len(slot)!=8:return
        plan=barcode_plan(slot,getattr(self.canvas,"config",self.config))
        _,x,y,w,h=slot[:5]
        width=min(1000,plan.required_width)
        if width<=w:return
        left=min(1000-width,max(0,round(x+(w-width)/2)))
        self.place(self.selected[0],left,y,width,h)

    def set_option(self,option):
        slot=self.slot()
        if not slot:return
        if slot[0]=="barcode" and option!=slot[5]:
            self._legacy_auto_codes.pop(id(slot),None)
            self._saved_dimensions.pop(id(slot),None)
            period=slot[6] if len(slot)>=7 else 1000
            dimensions=self._dimensions(slot)
            if option=="code128c":
                slot[6:]=[period,{"source":"batch_frame","quiet":10,**dimensions}]
            elif dimensions and option!="legacy":
                slot[6:]=[period,dimensions]
            else:
                slot[6:]=[] if period==1000 else [period]
        slot[5]=option
        self.commit()

    def set_bar_source(self,index):
        source=self.bar_source.itemData(index)
        slot=self.slot()
        if not slot or slot[5]!="code128c" or source not in BAR_SOURCES:return
        period=slot[6] if len(slot)>=7 else 1000
        options={"source":source,"quiet":slot[7]["quiet"] if len(slot)==8 else 10,**self._dimensions(slot)}
        if source=="custom":
            config=getattr(self.canvas,"config",self.config)
            options["digits"]=barcode_digits(slot,config.factory_batch,self._plate_number(config))
        slot[6:]=[period,options]
        self.commit()
        if source=="custom":
            self.bar_digits.setFocus()
            self.bar_digits.selectAll()

    def set_digits(self,digits):
        if not digits or len(digits)%2:
            self.bar_status.setText(text("请填偶数位数字（2–32 位），未完成时保留上次有效值。",
                                         "Enter 2–32 digits in pairs. The previous valid value is retained."))
            return
        self.slot()[7]["digits"]=digits
        self.commit()

    def finish_digits(self):
        slot=self.slot()
        if slot and len(slot)==8 and slot[7].get("source")=="custom":
            self.bar_digits.setText(slot[7]["digits"])
            self.show_field(getattr(self.canvas,"config",self.config))

    def set_quiet(self,units):
        slot=self.slot()
        if slot and slot[5]=="code128c" and len(slot)==8:
            slot[7]["quiet"]=units
            self.commit()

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
            if len(slot)==8:slot[6]=units
            else:slot[6:]=[] if units==1000 else [units]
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
