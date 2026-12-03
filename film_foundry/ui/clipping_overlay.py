"""Disposable preview marks. Source pixmaps and export arrays stay untouched."""
import sys

import cv2
import numpy as np
from film_foundry.ui.qt import QtCore,QtGui,QtWidgets


class _MaskItem(QtWidgets.QGraphicsPixmapItem):
    def __init__(self,parent):
        super().__init__(parent);self.clip_rect=QtCore.QRectF()
        self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
        self.setZValue(1)

    def paint(self,painter,option,widget=None):
        painter.save();painter.setClipRect(self.clip_rect,QtCore.Qt.ClipOperation.IntersectClip)
        super().paint(painter,option,widget);painter.restore()


class ClippingOverlay(QtCore.QObject):
    def __init__(self,view,settings):
        super().__init__(view);self.view=view;self.settings=settings;self.key=None
        self.item=_MaskItem(view._image);self.item.hide()
        settings.changed.connect(self.sync)

    def sync(self,*_):
        options=self.settings.values
        if self.view.source is None or not (options['shadows'] or options['highlights']):
            if self.key is not None:
                self.item.setPixmap(QtGui.QPixmap())
                self.key=None
            self.item.hide();return
        source,offset,rect=self.view.clipping_region()
        key=(source.cacheKey(),options['shadows'],options['highlights'])
        if key!=self.key:
            self.item.setPixmap(_clipping_mask(source,options['shadows'],options['highlights']))
            self.key=key
        self.item.setPos(offset);self.item.clip_rect=rect;self.item.show();self.item.update()


def _clipping_mask(pixmap,shadows,highlights):
    if pixmap.isNull():return QtGui.QPixmap()
    image=pixmap.toImage()
    # Native little-endian RGB32 is B,G,R,padding. Endpoint tests are symmetric
    # in the three channels, so it can be read directly.
    padded=sys.byteorder=='little' and image.format()==QtGui.QImage.Format.Format_RGB32
    if not padded:image=image.convertToFormat(QtGui.QImage.Format.Format_RGB888)
    h,w=image.height(),image.width()
    channels=4 if padded else 3
    pixels=np.frombuffer(image.constBits(),np.uint8).reshape(h,image.bytesPerLine())[:,:w*channels].reshape(h,w,channels)
    mask=QtGui.QImage(w,h,QtGui.QImage.Format.Format_Indexed8)
    mask.setColorTable([QtGui.qRgba(0,0,0,0),QtGui.qRgba(45,100,255,210),QtGui.qRgba(255,65,45,210)])
    mask.fill(0)
    indices=np.frombuffer(mask.bits(),np.uint8).reshape(h,mask.bytesPerLine())[:,:w]
    rows=max(1,262144//w)
    for y in range(0,h,rows):
        block=pixels[y:y+rows]
        dest=indices[y:y+rows]
        if shadows:
            inside=cv2.inRange(block,(1,1,1,0)[:channels],(255,)*channels)
            dest[inside==0]=1
        if highlights:
            inside=cv2.inRange(block,(0,)*channels,(254,254,254,255)[:channels])
            dest[inside==0]=2
    return QtGui.QPixmap.fromImage(mask)
