"""Execution status shared by workbench and reusable recipe editors."""
from film_foundry.app.film_process_capabilities import describe_formation_execution
from film_foundry.ui.qt import QtWidgets
from film_foundry.ui.curve_editor import text


def preview_omissions(config, mode):
    if mode not in ('full', 'develop', 'develop_latent'):
        return ""
    inactive = describe_formation_execution(config)['inactive_fields']
    if not inactive:
        return ""
    from film_foundry.ui.process_operations_editor import KINDS
    from film_foundry.ui.i18n import tr
    recipe = config.chemistry
    labels = []
    if 'chemistry.process_events' in inactive:
        for event in (recipe.process_events or {}).get('events', ()):
            kind = event['kind']
            labels.append(text(*KINDS[kind]) if kind in KINDS else kind)
    baths = tuple(recipe.process_steps or ()) + tuple(recipe.bath_overrides or ())
    if 'chemistry.process_events' in inactive and any((row.get('solution') or {}).get('secondary') for row in baths):
        labels.append(text('同浴次反应', 'Secondary bath reactions'))
    intent = (recipe.effect_intent or {})
    for field in ('uneven_development', 'silver_plating', 'silver_retention', 'dye_damage_strength', 'reticulation_strength'):
        amount = getattr(recipe, field)
        if field in intent.get('amounts', {}):
            amount = intent.get('enabled', True) and intent['amounts'][field]
        if 'chemistry.' + field in inactive and (amount or any(row.get(field) for row in baths)):
            labels.append(tr('label.' + field))
    if 'chemistry.development_adjacency_strength' in inactive and recipe.development_adjacency_strength:
        labels.append(text('显影邻接', 'Development adjacency'))
    if ('film.dir_material_response_matrix' in inactive and mode != 'develop_latent'
            and config.film.effective_record_count == 3 and recipe.dir_process_effectiveness != 0
            and any(max(row) > 0 for row in config.film.dir_material_response_matrix)):
        from film_foundry.core.film_process.recipe import resolve_program_key
        from film_foundry.core.media import config_medium_process
        program = resolve_program_key(recipe, mode=config.mode, material_process=config_medium_process(config))
        if program in ('color_negative','color_negative_bleach_bypass') or (program == 'color_reversal' and recipe.dir_process_effectiveness):
            labels.append(text('材料 DIR 响应', 'Material DIR response'))
    return ' · '.join(dict.fromkeys(labels))


class FormationExecutionBadge(QtWidgets.QToolButton):
    def __init__(self, parent=None, *, formal_job=False):
        super().__init__(parent)
        self.formal_job = formal_job
        self.setAutoRaise(True)
        self.setAccessibleName(text('形成模型', 'Formation model'))

    def set_config(self, config):
        info = describe_formation_execution(config)
        if not info['lower_order_enabled']:
            title = text('完整形成', 'Full formation')
            tip = text('按配方执行已开启的材料响应、药浴与事故。', 'Runs the enabled material responses, baths and incidents.')
        elif info['basic_formation_only']:
            title = text('基础快速冲洗', 'Basic fast processing')
            tip = text('只保留主反应、简化颗粒、灰雾与简化密度药痕。滚动、局部接触、污染操作、乳剂损伤、复杂残留水洗、同浴次反应、邻接与 DIR 不参与。',
                       'Retains primary reactions, simplified grain, fog and density staining. Omits rotary/local contact, contamination operations, emulsion damage, detailed residue/wash, secondary bath reactions, adjacency and DIR.')
        else:
            title = text('兼容降阶', 'Legacy reduced') + ' ' + info['profile_id'].rsplit('_', 1)[-1]
            tip = text('使用已保存的历史降阶方案；不自动升级到基础快速冲洗。', 'Uses the saved historical reduction profile without upgrading it.')
        tip += '\n' + text('扫描规则与输出尺寸不因降阶改变。编辑器保留完整配方，未参与的设置可供完整模式使用。',
                            'Reduction does not change scan rules or output dimensions. Editors retain the full recipe for full-mode reuse.')
        self.setText((text('正式算法 · ', 'Job model · ') if self.formal_job else '') + title)
        self.setToolTip(tip)
        self.execution_info = info


def set_editor_execution_context(editor, config):
    from copy import deepcopy
    editor._execution_config = deepcopy(config)
    editor.formation_badge.set_config(config)
    # Processing policy follows the current job without replacing material or
    # chemistry drafts when the same embedded editor is revisited.
    if editor._base_config is not None:
        editor._base_config.processing = deepcopy(config.processing)
        editor._base_config.fast_mode = config.fast_mode
    inactive = {path.rsplit('.', 1)[-1] for path in editor.formation_badge.execution_info['inactive_fields']}
    for label in editor.controls_scroller.content.qt.findChildren(QtWidgets.QWidget):
        original = label.property('formationBaseTooltip')
        if original is None:
            original = label.toolTip()
            label.setProperty('formationBaseTooltip', original)
        omitted = any(key in original.splitlines() for key in inactive)
        suffix = text('\n本次形成不使用此参数；保留用于完整模式。', '\nNot used by this formation profile; retained for full mode.') if omitted else ''
        label.setToolTip(original + suffix)
