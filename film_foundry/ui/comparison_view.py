"""Cached source/result inspection; switching never invokes image processing."""
import numpy as np
from film_foundry.ui.qt import QtCore,QtGui,QtWidgets
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.curve_editor import text


class ComparisonView(ImageView):
    MODES=('result','side_by_side','wipe')
    histogram_pixels=QtCore.Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.original=None;self.result=None;self.mode='result';self.divider=.5
        self.rotation_quarters=0;self._holding=False;self._wiping=False
        self.held_preview=None
        self._keyboard_source=False
        self._press=None;self._aligned=None;self._rotated=None;self._statistics_key=None
        self._statistics_signal=QtCore.QMetaMethod.fromSignal(self.histogram_pixels)
        self._pixels_signal=QtCore.QMetaMethod.fromSignal(self.pixels_changed)
        self._pixels_key=None
        self._wipe_key=None;self._wipe_x=0
        self._divider_timer = QtCore.QTimer(self)
        self._divider_timer.setSingleShot(True)
        self._divider_timer.timeout.connect(self._present)

    def _frames_changed(self,*,preserve_view=False):
        self._aligned=None
        self._rotated=None
        self._present(preserve_view=preserve_view)

    def set_original(self,image,*,as_result=False):
        self.original=image if image is None or isinstance(image,QtGui.QPixmap) else self.pixmap(image)
        if as_result:self.result=self.original
        self._frames_changed()

    def show_array(self,array):
        self.show_pixmap(self.pixmap(array))

    def show_pixmap(self,pixmap):
        self.result=pixmap;self._frames_changed()

    def set_pair(self,original,result,*,rotation=None,preserve_view=False):
        self.original=original if isinstance(original,QtGui.QPixmap) else self.pixmap(original)
        self.result=self.pixmap(result)
        if rotation is not None:self.rotation_quarters=int(rotation)%4
        self._frames_changed(preserve_view=preserve_view)

    def set_pixmap_pair(self,original,result,*,lossless_rotation=False):
        if lossless_rotation:
            # Histograms survive a permutation. Spatial pixel subscribers still
            # receive the newly oriented frame through pixels_changed.
            for before,after in ((self.result,result),(self.original,original)):
                if before is not None and after is not None and before.cacheKey()==self._statistics_key:
                    self._statistics_key=after.cacheKey()
                    break
        self.original=original;self.result=result
        self._holding=False;self._frames_changed()

    def set_rotation(self,quarters):
        quarters=int(quarters)%4
        if quarters==self.rotation_quarters:return
        self.rotation_quarters=quarters;self._frames_changed()

    def set_comparison_mode(self,mode):
        if mode not in self.MODES:raise ValueError('Unknown preview comparison')
        self.mode=mode;self._holding=False;self._wiping=False;self._present()

    def set_source_held(self,held):
        held=bool(held) and self.original is not None
        if held==self._keyboard_source:return
        self._keyboard_source=held;self._present()

    def clear_image(self,message=''):
        self._divider_timer.stop()
        self._wipe_key=None
        self.held_preview=None
        self.original=self.result=self._rotated=self._aligned=None;self._holding=False;self._keyboard_source=False;self._statistics_key=None
        self._wiping=False;self._press=None
        self._pixels_key=None
        super().clear_image(message)

    def displayed_result(self):
        result=self.result or self.original
        if result is None or not self.rotation_quarters:return result
        if self._rotated is None:
            self._rotated=result.transformed(QtGui.QTransform().rotate(90*self.rotation_quarters))
        return self._rotated

    def _aligned_original(self,result):
        if self._aligned is not None:return self._aligned
        if self.original is None:original=result
        elif self.rotation_quarters:
            original=self.original.transformed(QtGui.QTransform().rotate(90*self.rotation_quarters))
        else:original=self.original
        if original.size()==result.size() and original.devicePixelRatio()==1 and not original.hasAlphaChannel():
            self._aligned=original
            return original
        aligned=QtGui.QPixmap(result.size());aligned.fill(QtGui.QColor('#222222'))
        scaled=original.scaled(result.size(),QtCore.Qt.AspectRatioMode.KeepAspectRatio,QtCore.Qt.TransformationMode.SmoothTransformation)
        painter=QtGui.QPainter(aligned);painter.drawPixmap((aligned.width()-scaled.width())//2,(aligned.height()-scaled.height())//2,scaled);painter.end()
        self._aligned=aligned
        return aligned

    def _wipe_canvas(self,original,result):
        width,height=result.width(),result.height()
        x=round(width*self.divider)
        pair=(original.cacheKey(),result.cacheKey())
        if self.source is not None and self._wipe_key==(*pair,self.source.cacheKey()):
            if x==self._wipe_x:return self.source
            # Release the scene's shared handle before painting. A snapshot retained
            # by a caller still detaches normally, preserving its original pixels.
            canvas=QtGui.QPixmap(self.source)
            self._image.setPixmap(QtGui.QPixmap())
            self.source=None
            left=min(self._wipe_x,x)
            right=min(width,max(self._wipe_x,x)+1)
        else:
            canvas=QtGui.QPixmap(width,height)
            left,right=0,width
        region=QtCore.QRect(left,0,right-left,height)
        painter=QtGui.QPainter(canvas)
        painter.setClipRect(region)
        painter.fillRect(region,QtGui.QColor('#222222'))
        painter.drawPixmap(0,0,result)
        painter.save()
        painter.setClipRect(0,0,x,height,QtCore.Qt.ClipOperation.IntersectClip)
        painter.drawPixmap(0,0,original)
        painter.restore()
        painter.setPen(QtGui.QPen(QtGui.QColor('white'),1))
        painter.drawLine(x,0,x,height)
        painter.end()
        self._wipe_key=(*pair,canvas.cacheKey());self._wipe_x=x
        return canvas

    def _present(self,*,preserve_view=False):
        self._divider_timer.stop()
        result=self.displayed_result()
        if result is None:
            if self.source is not None:
                self.clear_image()
            return
        w,h=result.width(),result.height()
        original=None
        if self.held_preview is None and (self._keyboard_source or self._holding or self.mode!='result'):
            original=self._aligned_original(result)
        previous_size=self.source.deviceIndependentSize() if self.source is not None else None
        region=self._view_region() if preserve_view else None
        if self.held_preview is not None:canvas=self.held_preview
        elif self._keyboard_source:canvas=original
        elif self.mode=='result':canvas=original if self._holding else result
        elif self.mode=='wipe':
            canvas=self._wipe_canvas(original,result)
        else:
            canvas=QtGui.QPixmap(w*2,h);canvas.fill(QtGui.QColor('#222222'))
            painter=QtGui.QPainter(canvas)
            painter.drawPixmap(0,0,original);painter.drawPixmap(w,0,result)
            painter.end()
        same=previous_size==canvas.deviceIndependentSize()
        self.source=canvas;self._sync_source()
        if not same:self._restore_view_region(region)
        # Comparisons are display layouts, not a new image to meter. Dragging
        # the divider reuses the result histogram without rescanning pixels.
        measured=self.held_preview or (original if self._keyboard_source or self.mode=='result' and self._holding else result)
        key=measured.cacheKey()
        histogram=self._statistics_key!=key and self.isSignalConnected(self._statistics_signal)
        spatial=self._pixels_key!=key and self.isSignalConnected(self._pixels_signal)
        if not histogram and not spatial:return
        image=measured.toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
        pixels=np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*3].reshape(image.height(),image.width(),3)
        if histogram:
            self._statistics_key=key
            self.histogram_pixels.emit(pixels)
        if spatial:
            self._pixels_key=key
            self.pixels_changed.emit(pixels)

    def draw_probe_points(self,painter,points):
        if self.result is None or self.held_preview is not None or self._keyboard_source or self._holding:
            return
        width,height=self.result.width(),self.result.height()
        painter.save()
        transform=painter.worldTransform()
        painter.resetTransform()
        for i,x,y in points:
            if not (0<=x<width and 0<=y<height):continue
            q=self.rotation_quarters
            if q==1:x,y=height-1-y,x
            elif q==2:x,y=width-1-x,height-1-y
            elif q==3:x,y=y,width-1-x
            displayed=self.displayed_result().width()
            if self.mode=='side_by_side':x+=displayed
            if self.mode=='wipe' and x<displayed*self.divider:continue
            marker=transform.map(QtCore.QPointF(x+.5,y+.5))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            for color,stroke in (('#181818',3),('#ffffff',1)):
                painter.setPen(QtGui.QPen(QtGui.QColor(color),stroke))
                painter.drawEllipse(marker,5,5)
            painter.drawText(marker+QtCore.QPointF(7,-4),str(i))
        painter.restore()

    def drawForeground(self,painter,rect):
        super().drawForeground(painter,rect)
        overlay=getattr(self,'probe_overlay',None)
        if overlay:overlay(painter)

    def _move_divider(self,event):
        if self.source is not None:
            width=self.source.width()
            divider=min(1.,max(0.,self.mapToScene(event.position().toPoint()).x()/width))
            moved=round(self.divider*width)!=round(divider*width)
            self.divider=divider
            if moved and not self._divider_timer.isActive():
                # Mouse moves can arrive faster than Qt presents a frame.
                self._divider_timer.start(0)

    def clipping_region(self):
        if self.held_preview is not None or self._keyboard_source or self.mode=='result':return super().clipping_region()
        result=self.displayed_result();rect=QtCore.QRectF(result.rect());offset=QtCore.QPointF()
        if self.mode=='side_by_side':offset.setX(result.width())
        else:rect.setLeft(round(result.width()*self.divider))
        return result,offset,rect

    def mousePressEvent(self,event):
        if event.button()==QtCore.Qt.MouseButton.LeftButton and self.original is not None:
            self._press=event.position()
            if self.mode=='wipe' and self.held_preview is None and not self._keyboard_source:
                x=self.mapFromScene(QtCore.QPointF(self.source.width()*self.divider,0)).x()
                if abs(event.position().x()-x)<=14:
                    self._wiping=True;self._move_divider(event);event.accept();return
            elif self.mode=='result':self._holding=True;self._present()
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._wiping:self._move_divider(event);event.accept();return
        if self._holding and self._press is not None and (event.position()-self._press).manhattanLength()>QtWidgets.QApplication.startDragDistance():
            self._holding=False;self._present()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self._wiping:
            self._move_divider(event)
            self._wiping=False;self._press=None
            if self._divider_timer.isActive():self._present()
            event.accept();return
        if self._holding:self._holding=False;self._present()
        self._press=None;super().mouseReleaseEvent(event)

    def focusOutEvent(self,event):
        self._wiping=False;self._press=None
        self.set_source_held(False)
        if self._holding:self._holding=False;self._present()
        super().focusOutEvent(event)


def comparison_choice(view,parent=None):
    combo=QtWidgets.QComboBox(parent)
    for key,zh,en in (('result','对比：单图','Compare: single'),('side_by_side','对比：并列','Compare: side by side'),('wipe','对比：切分（拖线）','Compare: split (drag)')):
        combo.addItem(text(zh,en),key)
    combo.setToolTip(text('并列：左原图、右结果。切分：拖动分界线。单图：按住左键看原图，松开恢复；拖动仍可平移。对比模式的直方图统计结果。','Side by side: source left, result right. Split: drag divider. Single: hold left mouse for source, release for result; drag to pan. Comparison histograms meter the result.'))
    combo.currentIndexChanged.connect(lambda:view.set_comparison_mode(combo.currentData()))
    return combo
