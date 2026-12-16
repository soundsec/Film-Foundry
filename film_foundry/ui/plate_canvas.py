"""Interactive registration view in film coordinates, with adjacent factory pitches."""
from dataclasses import replace
import numpy as np
from film_foundry.contracts.edge_composition import barcode_occurrences, field_text
from film_foundry.ui.qt import QtCore, QtGui, QtWidgets
from film_foundry.ui.curve_editor import text
from film_foundry.ui.typography import ui_font, ui_px
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.formed_film_border import _strip_fields


class PlateCanvas(QtWidgets.QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor=editor
        self.drag=None
        self.tiles={}
        self.photo=None
        self.setMinimumHeight(184)
        self.setMouseTracking(True)

    def set_context(self,config):
        self.editor.show_field(config)
        if getattr(self, "config", None) != config:
            self.config=config
            self.tiles.clear()
        self.update()

    def gate_width(self):
        return self.width()*.61

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"config") and not getattr(self.editor,"source_size",None):
            self.editor.show_field(self.config)

    def geometry_units(self):
        half=self.config.format_key=="half_frame" and self.config.factory_repeat=="stock_frame"
        gate=self.gate_width()
        pitch=gate*2 if half else gate
        start=(self.width()-gate)/2
        second=half and self.frame_index()%2==0
        origin=start-(pitch/2 if second else 0)+self.config.loading_offset*gate
        belt=min(90.,(self.height()-self.caption_height()-8-33)/2)
        return pitch,origin,belt,start,gate

    def frame_index(self):
        c=self.config
        return c.frame_number if c.frame_number is not None else c.strip_frame_index if c.strip_frame_index is not None else 1

    def tile_number(self,delta):
        half=self.config.format_key=="half_frame" and self.config.factory_repeat=="stock_frame"
        index=self.frame_index()
        return max(0,min(9999,((index+1)//2 if half else index)+delta))

    def tile(self,delta):
        pitch,_,belt,_,_ = self.geometry_units()
        # The editor enlarges both belts to the same height. Lay out type at
        # that aspect ratio so the subsequent display transform is isotropic.
        width = max(2, min(2400,round(2*pitch*self.devicePixelRatioF())))
        span = max(1,round(width*belt/max(1.,pitch)))
        if getattr(self, "_raster_size", None) != (width,span):
            self._raster_size = width,span
            self.tiles.clear()
        if delta not in self.tiles:
            from film_foundry.contracts.edge_design import double_pitch
            from film_foundry.core.composed_film_plate import half_plate_fields
            c=self.config
            half=c.format_key=="half_frame" and c.factory_repeat=="stock_frame"
            number=self.tile_number(delta)
            c=replace(c,format_key="135" if half else c.format_key,enabled=True,transport_axis="horizontal",
                      sprocket_count=c.sprocket_count*2 if half and c.sprocket_count else c.sprocket_count,
                      frame_data=None if delta else c.frame_data,
                      loading_offset=0,strip_frame_index=number,frame_number=number if c.frame_number is not None else None)
            if half:
                c=half_plate_fields(replace(c,edge_design=double_pitch(c.edge_design)), (self.frame_index()-1)%2)
            design = c.edge_design
            if design:
                design = {key: dict(side, margin=.5, intrusion=0.)
                          if side["margin"] or side["intrusion"] else side
                          for key,side in design.items()}
            view = replace(c, edge_design=design, rebate_height_ratio=.5,
                           formation_mode="native" if c.formation_mode=="sprocket_panorama" else c.formation_mode)
            layout=resolve_film_border_layout(view,(2*span,width),strip_coordinates=True)
            marks,holes,_=_strip_fields(c,layout,c.stock_label or "FILM FOUNDRY")
            d=np.clip(marks,0,1)[...,None]
            rgb=(24+d*np.array([208,151,76],np.float32))*(1-holes[...,None])+holes[...,None]*224
            pixels=np.ascontiguousarray(rgb,dtype=np.uint8)
            cuts = layout.edge_rows
            if not pixels.size:
                pixels = np.zeros((1,1,3),np.uint8)
            h,w=pixels.shape[:2]
            image=QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888).copy()
            self.tiles[delta]=(image,cuts)
        return self.tiles[delta]

    def caption_height(self):
        return QtGui.QFontMetrics(ui_font("label", self.font()), self).height() + ui_px(4)

    def top(self,side,belt):
        return self.caption_height() if side=="top" else self.height()-belt-8

    def mark_rect(self,side,slot,delta=0):
        pitch,origin,belt,_,gate=self.geometry_units()
        if slot[0]=="field":
            pitch=gate
        _,x,y,w,h,_=slot[:6]
        return QtCore.QRectF(origin+pitch*(delta+x/1000),self.top(side,belt)+belt*y/1000,pitch*w/1000,belt*h/1000)

    def copies(self,side,slot):
        if slot[0]=="field" and slot[5]!="film_size":
            # A data back has one stamp per picture. No EXIF is known for neighbouring frames.
            half = self.config.format_key=="half_frame" and self.config.factory_repeat=="stock_frame"
            yield self.mark_rect(side,slot, int(half and self.frame_index()%2 == 0))
            return
        offsets=set()
        for tile in range(-2,3):
            positions=barcode_occurrences(slot,self.tile_number(tile)) if slot[0]=="barcode" else [(slot[1],None)]
            for left,_ in positions:
                offsets.add(tile*1000+left-slot[1])
        for offset in sorted(offsets):
            r=self.mark_rect(side,slot,offset/1000)
            if r.right()>=0 and r.left()<self.width():
                yield r

    def paintEvent(self,event):
        if not hasattr(self,"config"):return
        p=QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        pitch,origin,belt,start,gate=self.geometry_units()
        p.fillRect(self.rect(),self.palette().window())
        if self.photo is not None and not self.photo.isNull():
            gate_rect=QtCore.QRectF(start,self.top("top",belt)+belt,gate,
                                   self.top("bottom",belt)-self.top("top",belt)-belt)
            if gate_rect.height()>0:
                size=self.photo.size().scaled(gate_rect.size().toSize(),QtCore.Qt.AspectRatioMode.KeepAspectRatio)
                dest=QtCore.QRectF(0,0,size.width(),size.height())
                dest.moveCenter(gate_rect.center())
                p.drawPixmap(dest,self.photo,QtCore.QRectF(self.photo.rect()))
        for delta in range(-2,3):
            x=origin+delta*pitch
            if x>=self.width() or x+pitch<=0:continue
            tile,cuts=self.tile(delta)
            for i,side in enumerate(("top","bottom")):
                r=QtCore.QRectF(x,self.top(side,belt),pitch,belt)
                if cuts[i]:
                    p.drawImage(r,tile,QtCore.QRectF(0,i*cuts[0],tile.width(),cuts[i]))
                else:
                    p.fillRect(r,self.palette().alternateBase())
        p.setFont(ui_font("label", self.font()))
        header = self.caption_height()
        for x0,x1,label in ((0,start,text("前一格","Previous")),(start,start+gate,text("当前片门","Current gate")),(start+gate,self.width(),text("后一格","Next"))):
            p.setPen(self.palette().text().color())
            p.drawText(QtCore.QRectF(x0,0,x1-x0,header),QtCore.Qt.AlignmentFlag.AlignCenter,label)
            p.setPen(self.palette().mid().color());p.drawLine(int(x0),header,int(x0),self.height()-8)
        if self.editor.active.isChecked() and self.editor.selected:
            # Ghost boxes are editor-only. They let missing fields be positioned
            # on a blank design without inventing exposure values in the strip.
            missing = []
            for side in ("top", "bottom"):
                for slot in self.editor.plate[side]:
                    if slot[0]=="field" and not field_text(self.config, slot[5]):
                        missing.append((side,slot))
            if missing:
                p.setPen(QtGui.QPen(QtGui.QColor("#d9bc84"),1,QtCore.Qt.PenStyle.DashLine))
                for side,slot in missing:
                    title = self.editor.field_label(slot[5])
                    for r in self.copies(side,slot):
                        p.drawRect(r)
                        if r.height()>=p.fontMetrics().height():
                            p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter,
                                       p.fontMetrics().elidedText(title, QtCore.Qt.TextElideMode.ElideRight, int(r.width())))
            side,i=self.editor.selected
            slot=self.editor.plate[side][i]
            copies=list(self.copies(side,slot))
            if not copies:
                r=self.mark_rect(side,slot)
                p.setPen(QtGui.QPen(self.palette().highlight().color(),2,QtCore.Qt.PenStyle.DashLine))
                p.drawRect(r)
                note = QtCore.QRectF(0,header,self.width(),self.height()-header)
                p.drawText(note,QtCore.Qt.AlignmentFlag.AlignCenter | QtCore.Qt.TextFlag.TextWordWrap,
                           text("此段无条码 · 虚线为排版位置","No code on this stretch · dashed outline marks the template position"))
            for r in copies:
                p.setPen(QtGui.QPen(self.palette().highlight().color(),2))
                p.drawRect(r)
                p.fillRect(QtCore.QRectF(r.right()-4,r.bottom()-4,8,8),self.palette().highlight())

    def mousePressEvent(self,e):
        if e.button()!=QtCore.Qt.MouseButton.LeftButton or not self.editor.active.isChecked():return
        pt=e.position()
        for side in ("top","bottom"):
            for i in reversed(range(len(self.editor.plate[side]))):
                slot=self.editor.plate[side][i]
                copies=list(self.copies(side,slot))
                if not copies and self.editor.selected==(side,i):
                    copies=[self.mark_rect(side,slot)]
                for r in copies:
                    if r.adjusted(-4,-4,4,4).contains(pt):
                        self.editor.select(side,i)
                        resize=(r.bottomRight()-pt).manhattanLength()<13
                        self.drag=(pt,list(slot),side,resize)
                        return

    def mouseMoveEvent(self,e):
        if not self.drag:return
        pt,original,side,resize=self.drag
        pitch,_,belt,_,gate=self.geometry_units()
        if original[0]=="field":
            pitch=gate
        move=e.position()-pt
        _,x,y,w,h,_=original[:6]
        dx,dy=round(move.x()*1000/pitch),round(move.y()*1000/belt)
        if resize:
            w=max(1,min(1000-x,w+dx));h=max(1,min(1000-y,h+dy))
        else:
            dest="top" if e.position().y()<self.height()/2 else "bottom"
            x=max(0,min(1000-w,x+dx))
            y=max(0,min(1000-h,y+dy+round((self.top(side,belt)-self.top(dest,belt))*1000/belt)))
            side=dest
        self.editor.place(side,x,y,w,h)

    def mouseReleaseEvent(self,e):
        self.drag=None
