"""Batch planning using the same material-window controls and headless sessions."""
from film_foundry.ui.material_lab_window import MaterialLabWindow
from film_foundry.ui.qt import QtCore,QtWidgets
from film_foundry.ui.curve_editor import text


class MaterialBatchDialog(MaterialLabWindow):
    def __init__(self,kind,paths,parent=None,*,load_source=True):
        self._batch_cancel=None;self._planning_batch=True
        super().__init__(kind);self.paths=list(paths)
        self.setWindowTitle(text('批量材料处理 · 实验中','Batch material processing · Experimental'))
        if kind=='peel':
            self.batch_recover=QtWidgets.QCheckBox(text('同时回收负片（自动快速清除）','Also recover negatives (quick clean)'))
            self.centralWidget().layout().addWidget(self.batch_recover)
            self.material_controls['donor_mode'].currentIndexChanged.connect(self._sync_recovery)
            self._sync_recovery()
        self.batch_button=QtWidgets.QPushButton(text(f'处理选中的 {len(paths)} 张…',f'Process {len(paths)} selected images…'))
        self.centralWidget().layout().addWidget(self.batch_button);self.batch_button.clicked.connect(self.start_batch)
        from film_foundry.ui.material_batch_io import install_resume
        install_resume(self)
        if load_source:self._submit(lambda:self.session.open_image(paths[0],1600),text('读取首张图像','Loading first image'))

    def _sync(self):
        super()._sync()
        if hasattr(self,'batch_recover'):self._sync_recovery()
        # Batch controls describe a future fresh sheet, independent of preview stage.
        for group in (self.material_group,self.process_group,self.defect_group,self.finish_group):group.setEnabled(not self.busy)
        for c in list(self.process_controls.values())+list(self.defect_controls.values())+list(self.finish_controls.values()):c.setEnabled(not self.busy)
        if self.kind!='plate':
            self.direction.setEnabled(not self.busy)
            self.shortage_enabled.setEnabled(not self.busy)
            self.shortage_strength.setEnabled(not self.busy and self.shortage_enabled.isChecked())
            self.process_controls['reagent_load'].setEnabled(not self.busy and not self.shortage_enabled.isChecked())
            for control in self.operation_controls.get('peel',{}).values():control.setEnabled(not self.busy)
        self.seconds.setEnabled(not self.busy)
        if self.kind=='plate':
            for op,controls in self.operation_controls.items():
                for key,control in controls.items():
                    control.setEnabled(not self.busy and not (op=='load_gilding' and key=='gold_load' and self.gold_intent['enabled'].isChecked()))
        if not self.busy:self._batch_cancel=None
        if hasattr(self,'batch_button'):
            self.resume_batch_button.setEnabled(not self.busy)
            self.batch_button.setEnabled(not self.busy or self._batch_cancel is not None)
            self.batch_button.setText(text('停止批量处理','Stop batch') if self._batch_cancel else text(f'处理选中的 {len(self.paths)} 张…',f'Process {len(self.paths)} selected images…'))

    def _sync_recovery(self,*_):
        eligible=self.material_controls['donor_mode'].currentData()=='silver_negative'
        self.batch_recover.setVisible(eligible)
        self.batch_recover.setEnabled(eligible and not self.busy)

    def start_batch(self,output=None):
        if isinstance(output,bool):output=None
        if self._batch_cancel:self._batch_cancel.cancel();return
        if self.busy:return
        if output is None:
            from film_foundry.ui.output_destination import OutputDestinationDialog
            from film_foundry.ui.inline_editor import present_inline_editor
            from film_foundry.ui.material_processing import batch_processing_details
            dialog=OutputDestinationDialog(text(f'已选 {len(self.paths)} 张',f'{len(self.paths)} images selected'),self.centralWidget(),details=batch_processing_details(self))
            present_inline_editor(self.centralWidget(),dialog,lambda:self.start_batch(dialog.directory))
            return
        material=self.material_values()
        steps=self._standard_plan(material)
        if self.kind=='plate':
            steps.extend((op,self._operation_parameters(op,fresh=True)) for op in
                         ('load_gilding','gild','rinse_gilding','finish','surface','weather'))
        else:
            if self.kind=='peel' and material['donor_mode']=='silver_negative' and self.batch_recover.isChecked():
                steps.append(('recover_negative',{'actions':[{'tool':'auto'}]}))
            steps.append(('handling',self._operation_parameters('handling',fresh=True)))
        if self.leak_strength.value():
            exposure_index=next(i for i,(op,_) in enumerate(steps) if op=='expose')
            steps.insert(exposure_index+1,('light_leak',self._operation_parameters('light_leak',fresh=True)))
        steps=[(op,self.session.bath_for_lot(op,params)) for op,params in steps]
        size=self.work_size.value();view=self.conditions();seed=int(self.seed.value())
        from film_foundry.app.workspace_jobs import process_material_photos
        from film_foundry.app.control import CancelFlag,WorkflowControl
        self._batch_cancel=CancelFlag();control=WorkflowControl(cancel_requested=self._batch_cancel.requested)
        from film_foundry.ui.material_batch_io import capture_report
        invert_photo = getattr(self, 'batch_invert_photo', self.session.invert_photo)
        adjustments=dict(self.session.scan_adjustments);storage_precision=self.session.storage_precision
        self._submit(lambda:capture_report(self,lambda:process_material_photos(self.kind,self.paths,output,material,steps,view,size,seed,on_result=self.result_ready.emit,control=control,scan_adjustments=adjustments,storage_precision=storage_precision,invert_photo=invert_photo)),text('批量处理中…','Processing batch…'),render=False)

    def closeEvent(self,event):
        if self._batch_cancel:self._batch_cancel.cancel()
        super().closeEvent(event)
