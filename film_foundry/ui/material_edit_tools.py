"""Shared operations for all seven experimental material pages."""
from weakref import ref

from film_foundry.app.edit_actions import ActionRegistry
from film_foundry.app.material_history import capture,changed,restore
from film_foundry.app.material_scan import render_material_scan
from film_foundry.ui.qt import QtGui,QtWidgets, literal_caption
from film_foundry.ui.action_icons import IconButton
from film_foundry.ui.image_view import ImageView
from film_foundry.ui.curve_editor import text
from film_foundry.ui.comparison_view import comparison_choice


def display_image(encoded):
    """An owned Qt raster that can cross the worker/GUI thread boundary."""
    pixels=ImageView.display_pixels(encoded)
    h,w=pixels.shape[:2]
    image=QtGui.QImage(pixels.data,w,h,pixels.strides[0],QtGui.QImage.Format.Format_RGB888)
    return image.convertToFormat(QtGui.QImage.Format.Format_RGB32)


def source_display_image(image,turns):
    encoded=render_material_scan(image.copy(),{'rotation_quarters':turns})
    return display_image(encoded)


def _rotate_display_image(image,direction):
    """Turn the full-resolution raster without holding the GUI's Python interpreter lock."""
    import cv2
    import numpy as np
    if image.depth()!=32:
        image=image.convertToFormat(QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    turns=direction%4
    if not turns:return image
    size=image.size().transposed() if turns!=2 else image.size()
    turned=QtGui.QImage(size,image.format())
    if turned.isNull():
        raise MemoryError("Could not allocate rotated preview")
    def pixels(frame,buffer):
        return np.ndarray((frame.height(),frame.width(),4),dtype=np.uint8,buffer=buffer,
                          strides=(frame.bytesPerLine(),4,1))
    rotation={1:cv2.ROTATE_90_CLOCKWISE,2:cv2.ROTATE_180,3:cv2.ROTATE_90_COUNTERCLOCKWISE}[turns]
    cv2.rotate(pixels(image,image.constBits()),rotation,dst=pixels(turned,turned.bits()))
    turned.setDevicePixelRatio(image.devicePixelRatio())
    turned.setColorSpace(image.colorSpace())
    return turned


class MaterialEditTools:
    def __init__(self,owner,layout,options):
        self.owner=owner;self.history=None;self.restoring=False;self.actions=ActionRegistry();self.buttons={}
        self.source_ref=None;self._source_turns=0
        for key,zh,en,callback in (
            ('edit.undo','撤回','Undo',lambda:self.travel(False)),('edit.redo','重做','Redo',lambda:self.travel(True)),
            ('image.rotate_left','左转','Rotate left',lambda:self.rotate(-1)),('image.rotate_right','右转','Rotate right',lambda:self.rotate(1))):
            self.actions.register(key,callback,lambda k=key:self.available(k))
            detail = (text('本次工作可撤回最近 3 次材料操作，已保存文件保留。', 'Undo up to 3 material actions in this session. Saved files remain.')
                      if key.startswith('edit.') else text('旋转用于观看和图像导出。', 'Rotate the view and image export.'))
            button = IconButton(key.split('.')[1], text(zh, en), detail)
            button.clicked.connect(lambda _=False, k=key: self.actions.invoke(k))
            if key.startswith('image.'):
                button.setParent(owner);button.hide()
            else:layout.addWidget(button)
            self.buttons[key]=button
        self.comparison=comparison_choice(owner.viewer);options.addWidget(self.comparison)
        self.trials=QtWidgets.QToolButton();self.trials.setText(text('试条…','Test strip…'))
        from film_foundry.ui.material_test_strip import open_material_strip
        self.trials.clicked.connect(lambda:open_material_strip(owner));options.addWidget(self.trials)
        from film_foundry.ui.work_preview_history import install_material
        from film_foundry.ui.work_shortcuts import WorkShortcuts,annotate
        install_material(owner,options)
        owner.closed.connect(owner.preview_history.dispose)
        owner.work_shortcuts=WorkShortcuts(owner)
        annotate(self)
        self.quick=QtWidgets.QToolButton();self.quick.setText(text('快速配置','Quick settings'));self.quick.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu=QtWidgets.QMenu(self.quick)
        for key in ('image.rotate_left','image.rotate_right'):
            button=self.buttons[key]
            menu.addAction(literal_caption(button.accessibleName()), button.click)
        from film_foundry.ui.formal_region import open_material_region
        menu.addAction(text('局部正式尺度预览…','Formal-scale region preview…'),lambda:open_material_region(owner))
        from film_foundry.ui.material_checkpoints import open_checkpoints
        menu.addAction(text('工序检查点…','Process checkpoints…'),lambda:open_checkpoints(owner))
        from film_foundry.ui.parameter_pins import open_pins
        menu.addAction(text("钉选参数…","Pinned parameters…"),lambda:open_pins(owner,film=False))
        menu.addAction(literal_caption(text('扫描与成片','Scan & output')),owner.open_scan_controls)
        menu.addAction(text('材料标靶预览','Material target preview'),owner.open_target_preview)
        menu.addAction(text('载入材料定义','Load material definition'),owner.load_definition)
        self.quick.setMenu(menu);options.addWidget(self.quick);options.addStretch();self.sync()

    def available(self,key):
        if self.owner.busy or self.history is None:return False
        if key=='edit.undo':return self.history.can_undo
        if key=='edit.redo':return self.history.can_redo
        return self.owner.session.image is not None or self.owner.session.state is not None or self.owner.session.group is not None

    def sync(self):
        for key,button in self.buttons.items():button.setEnabled(self.available(key))
        self.quick.setEnabled(not self.owner.busy)
        self.trials.setEnabled(not self.owner.busy and (self.owner.session.image is not None or self.owner.session.state is not None or self.owner.session.group is not None))
        self.comparison.setEnabled(self.owner.session.image is not None)

    def before_submit(self):
        if not self.restoring:self.record_draft()
        self.sync()

    def snapshot(self):
        from film_foundry.ui.material_workspace_state import capture as draft
        return {**capture(self.owner.session),'draft':draft(self.owner)}

    def record_draft(self):
        from film_foundry.app.edit_actions import SnapshotHistory
        current=self.snapshot()
        if self.history is None:self.history=SnapshotHistory(current,limit=4)
        else:
            prior=self.history.items[self.history.position]
            if changed(prior,current) or any(prior['draft'][key]!=current['draft'][key] for key in ('values','view')):self.history.push(current)
        self.sync()

    def completed(self):
        if self.restoring:
            from film_foundry.ui.material_workspace_state import restore as restore_draft
            restore_draft(self.owner,self.history.items[self.history.position]['draft'])
            self.owner.request_preview()
        else:self.record_draft()
        self.restoring=False;self.sync_source();self.sync()

    def source_current(self):
        session=self.owner.session
        return (session.image is None or
                (self.owner.viewer.original is not None and self.source_ref is not None
                 and self.source_ref() is session.image
                 and self._source_turns==session.scan_adjustments.get('rotation_quarters',0)))

    def sync_source(self,*,as_result=False,prepared=None):
        session=self.owner.session
        turns=session.scan_adjustments.get('rotation_quarters',0)
        viewer=self.owner.viewer
        if session.image is None:
            self.source_ref=None
            if viewer.original is not None:viewer.set_original(None,as_result=as_result)
            return True
        available=viewer.original is not None and self.source_ref is not None and self.source_ref() is session.image
        if not available and prepared is None and session.image.shape[0]*session.image.shape[1]>1_000_000:
            # Direct workspace restores can arrive outside a running load job.
            if as_result and viewer.source is not None:
                viewer.clear_image(text('正在准备来源预览…','Preparing source preview…'))
            elif viewer.original is not None:
                viewer.set_original(None)
            self.owner.request_preview()
            return False
        if not self.owner.isVisible() and not self.source_current():
            self.owner._view_pending=True
            return False
        if available:
            quarter_turns=(turns-self._source_turns)%4
            if not quarter_turns:
                if as_result and viewer.result is not viewer.original:viewer.set_original(viewer.original,as_result=True)
                return True
            picture=viewer.original.transformed(QtGui.QTransform().rotate(90*quarter_turns))
        elif prepared is not None:
            picture=QtGui.QPixmap.fromImage(prepared)
        else:
            picture=QtGui.QPixmap.fromImage(source_display_image(session.image,turns))
        viewer.set_original(picture,as_result=as_result)
        self.source_ref=ref(session.image);self._source_turns=turns
        return True

    def travel(self,redo):
        self.record_draft()
        snapshot=self.history.redo() if redo else self.history.undo();self.restoring=True
        self.owner._submit(lambda:restore(self.owner.session,snapshot),text('恢复材料状态…','Restoring material…'),body_index=snapshot['draft']['body_index'])

    def rotate(self,direction):
        owner=self.owner
        if owner.busy:return
        session=owner.session
        turns=(session.scan_adjustments.get('rotation_quarters',0)+direction)%4
        def apply():session.scan_adjustments={**session.scan_adjustments,'rotation_quarters':turns}
        label=text('旋转观察图像…','Rotating observation…')
        viewer=owner.viewer
        fresh=session.state is None and session.group is None
        current=(viewer.result is viewer.original if fresh else
                 owner._observation_key()==getattr(owner,'_last_observation_key',None))
        diagnostic=owner._inspection_key()!='image'
        if not current or viewer.result is None or not self.source_current() or diagnostic:
            owner._submit(apply,label)
            return
        # Rotation is the scanner's final lossless quarter-turn. Both displayed
        # rasters can follow it directly when the rest of their inputs still match.
        transform=QtGui.QTransform().rotate(90*(direction%4))
        if any(p is not None and p.width()*p.height()>1_000_000 for p in (viewer.original, viewer.result)):
            # QImages share the displayed pixels until transformed. Workers never access QPixmaps.
            source=viewer.original.toImage() if viewer.original is not None else None
            result=None if fresh else viewer.result.toImage()
            photo_id=id(session.image)
            def rotate_frames():
                original=_rotate_display_image(source,direction) if source is not None else None
                observed=original if fresh else _rotate_display_image(result,direction)
                return observed,(photo_id,turns,original)
            owner._submit(apply,label,display_rotation=rotate_frames)
            return
        self.record_draft()
        original=viewer.original.transformed(transform) if viewer.original is not None else None
        result=original if fresh else viewer.result.transformed(transform)
        apply()
        viewer.set_pixmap_pair(original,result,lossless_rotation=True)
        self._source_turns=turns
        if fresh:owner._unexposed_preview_key=(id(session.image),turns)
        else:
            index=max(0,owner.body_choice.currentIndex())
            owner.inspector.probe.publish(index,owner.conditions())
            from film_foundry.ui.work_preview_history import prepare_material,publish_material
            publish_material(owner,prepare_material(owner,index),label)
            owner._last_observation_key=owner._observation_key()
        self.record_draft()

    def present_rotation(self,picture,image,turns):
        owner=self.owner
        original=QtGui.QPixmap.fromImage(picture) if picture is not None else None
        fresh=owner.session.state is None and owner.session.group is None
        result=original if fresh else QtGui.QPixmap.fromImage(image)
        owner.viewer.set_pixmap_pair(original,result,lossless_rotation=True)
        self._source_turns=turns
        if fresh:owner._unexposed_preview_key=(id(owner.session.image),turns)
